"""Offline contracts and an opt-in, billable two-call test on Ovid, Met. XI.257–265."""
import json
import os
import re
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from simpletranslate import api, settings
from simpletranslate.library import Library
from simpletranslate.text import Book, Passage

# https://www.thelatinlibrary.com/ovid/ovid.met11.shtml
# Normalize spelling and quote punctuation for the reader's edition.
LATIN = """Pronus erat Titan inclinatoque tenebat
Hesperium temone fretum, cum pulchra relicto
Nereis ingreditur consueta cubilia ponto;
vix bene virgineos Peleus invaserat artus: 260
illa novat formas, donec sua membra teneri
sentit et in partes diversas bracchia tendi.
tum demum ingemuit, 'ne' que ait 'sine numine vincis'
exhibita estque Thetis: confessam amplectitur heros
et potitur votis ingentique implet Achille. 265"""

CASES = (
    ("illa novat formas", "She changes her shape again and again", "She innovates her shapes"),
    ("confessam amplectitur heros", "The hero embraces her once she has revealed herself",
     "The hero embraced what was confessed"),
    ("ingentique implet Achille", "And fills her womb with mighty Achilles",
     "Filling Achilles with great joy"),
)


def substantive_errors(english):
    """Flag known role reversals and calques. Other readings require human judgment."""
    text = " ".join(english.casefold().split())
    errors = []
    if re.search(r"innovat\w* (?:her |the )?(?:shape|form)", text):
        errors.append(CASES[0][0])
    if re.search(r"embrac\w* (?:what was confessed|the confession|the confessed one)", text):
        errors.append(CASES[1][0])
    if re.search(r"(?:fill|fulfill)\w* (?:great |mighty )?achilles\b", text):
        errors.append(CASES[2][0])
    return errors


class OvidTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Library(Path(tmp.name))
        doc = self.db.create(Book("Metamorphoses XI", [Passage(s) for s in LATIN.splitlines()],
                                  "Ovid", "Classical Latin", "Augustan poetry"))
        self.meta, self.ps = self.db.read(doc)

    def test_literary_standard_and_active_review(self):
        job = api.task(settings.DEFAULTS, self.meta, self.ps, 4)
        self.assertEqual(job.window.breaks, (6, 9))
        for system in (job.system, job.review):
            for term in ("accomplished classical philologist", "literary English", "false cognates",
                         "Latinate calques", "unnatural collocations", "gratuitous archaisms",
                         "modern bureaucratic diction", "hyperbaton", "pronoun antecedents",
                         "implicit subject", "participial", "case government", "mythological"):
                self.assertIn(term, system)
        self.assertIn("Actively edit the English", job.review)
        for source, good, bad in CASES:
            self.assertIn(source, job.prompt)
            for phrase in (source, good, bad):
                self.assertNotIn(phrase, job.system + job.review)
        self.assertNotIn(" 260", job.prompt)
        self.assertNotIn(" 265", job.prompt)
        self.assertTrue(self.ps[3].text.endswith("260"))

    @patch("simpletranslate.api.post")
    def test_corrected_reading_replaces_draft(self, send):
        # Check the two-stage contract. Only the opt-in test evaluates real output.
        job = api.task(dict(settings.DEFAULTS, enabled=True), self.meta, self.ps, 0)
        def response(**fields):
            answer = dict(passage_id=job.passage_id, language="Latin", **fields)
            return dict(choices=[dict(message=dict(content=json.dumps(answer)))])
        bad = ". ".join(case[2] for case in CASES)
        good = [case[1] for case in CASES]
        send.side_effect = [response(blocks=[dict(through=2, translation=bad)]),
                            response(blocks=[dict(through=1, translation=good[0]),
                                             dict(through=2, translation=", ".join(good[1:]))])]
        result = api.Client(self.db).run(job, dict(settings.DEFAULTS, enabled=True), "")
        rows = job.display(result)
        self.assertEqual([i for i in rows if rows[i]], [5, 8])
        review = json.loads(send.call_args.args[2]["messages"][1]["content"])
        self.assertEqual(review["draft"], bad)
        for source, right, wrong in CASES:
            self.assertIn(source, str(review["source_units"]))
            self.assertIn(right, str(rows))
            self.assertNotIn(wrong, str(rows))

    @unittest.skipUnless(os.environ.get("SIMPLETRANSLATE_LIVE_OVID") == "yes", "billable opt-in")
    def test_live_ovid(self):
        cfg = settings.load()
        self.assertTrue(cfg["enabled"])
        self.assertFalse(cfg["limit"], "Use a separate test budget if a spending limit is set")
        cfg.update(mode="Literary", verify=True)
        cfg["translation"] = os.environ.get("SIMPLETRANSLATE_TEST_MODEL", cfg["translation"])
        key = settings.keyring(cfg["endpoint"])
        job = api.task(cfg, self.meta, self.ps, 4)
        self.assertEqual(job.window.end, len(self.ps))
        with patch("simpletranslate.api.post", wraps=api.post) as calls:
            result = api.Client(self.db).run(job, cfg, key)
            self.assertEqual(calls.call_count, 2)
            review = json.loads(calls.call_args.args[2]["messages"][1]["content"])
        print("Model", cfg["translation"], "usage", self.db.totals()[:2])
        print("Draft", review["draft"])
        print("Constructions", result.get("constructions", ""))
        english = " ".join(t for t in job.display(result).values() if t)
        print("Reviewed", english, flush=True)
        # A smoke check only. Read the entire output for other possible errors.
        for _, _, wrong in CASES:
            self.assertNotIn(wrong.lower(), english.lower())
        self.assertEqual(substantive_errors(english), [])

    def test_role_errors_and_legitimate_variants(self):
        good = [case[1] for case in CASES]
        self.assertFalse(substantive_errors(". ".join(good)))
        for i, (source, expected, bad) in enumerate(CASES):
            altered = list(good)
            altered[i] = bad
            self.assertIn(source, substantive_errors(". ".join(altered)))
        ambiguous = ("She began taking on new shapes. Thetis stood revealed. "
                     "The hero clasped her once she acknowledged defeat and filled "
                     "her womb with mighty Achilles.")
        self.assertEqual(substantive_errors(ambiguous), [])
