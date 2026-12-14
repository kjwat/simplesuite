import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from simpletranslate.api import Client, Problem, content, translation_format, validate_result, task
from simpletranslate.library import Library
from simpletranslate.settings import DEFAULTS
from simpletranslate.text import Book, Passage, translatable


class ApiTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Library(Path(tmp.name))
        self.doc = self.db.create(Book("Liber", [Passage("Et."), Passage("arma arma")]))
        self.meta, self.ps = self.db.read(self.doc)
        self.cfg = dict(DEFAULTS, enabled=True, input_price=1., output_price=2.)
        self.client = Client(self.db)
        self.job = task(self.cfg, self.meta, self.ps, 0)

    def completion(self, **fields):
        answer = dict(language="Latin", passage_id=self.job.passage_id, constructions="subject")
        answer.update(fields)
        return {"choices": [{"message": {"content": json.dumps(answer)}}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 25}}

    def replies(self):
        return [self.completion(blocks=[dict(through=2, translation="draft")]), self.completion(
            blocks=[dict(through=2, translation="One revised reading.")])]

    def test_context(self):
        def key(selection=None):
            return task(self.cfg, self.meta, self.ps, 1, selection).digest
        initial = key()
        self.assertEqual(self.job.digest, initial)
        self.assertNotEqual(key((0, 4)), key((5, 9)))
        self.cfg["mode"] = "Literal"
        self.assertNotEqual(key(), initial)
        initial = key((0, 4))
        self.db.edit(self.ps[0], "Sed")
        self.meta, self.ps = self.db.read(self.doc)
        self.assertNotEqual(key((0, 4)), initial)
        initial = key()
        self.cfg["endpoint"] = "http://localhost:1234/v1"
        self.assertNotEqual(key(), initial)

    @patch("simpletranslate.api.post")
    def test_usage_cache(self, send):
        from simpletranslate.api import cached_translations
        from simpletranslate.library import export
        send.side_effect = self.replies()
        reviewed = self.client.run(self.job, self.cfg, "")
        display = {0: "", 1: "One revised reading."}
        self.assertEqual(self.job.display(reviewed), display)
        self.assertFalse(self.db.cached(self.doc, "draft"))
        cache = self.db.cached(self.doc, "translation")
        self.assertEqual(cached_translations(self.cfg, self.meta, self.ps, cache), display)
        for ext in ("txt", "md", "html"):
            path = self.db.root / ("out." + ext)
            self.assertEqual(export(path, self.meta, self.ps, display), 0)
            text = path.read_text()
            self.assertEqual(text.count("One revised reading."), 1)
            self.assertLess(text.index("arma arma"), text.index("One revised reading."))
        self.cfg["enabled"] = False
        self.assertEqual(self.client.run(self.job, self.cfg, ""), reviewed)
        self.assertEqual(send.call_count, 2)
        self.assertAlmostEqual(self.db.totals()[2], 0.00030)

    @patch("simpletranslate.api.post")
    def test_limit_checked_for_both_calls_and_resume(self, send):
        from simpletranslate.api import payload_for
        send.side_effect = self.replies()
        p, size = payload_for(self.job, self.cfg)
        self.cfg["limit"] = (size+2*p["max_tokens"]+1)/1e6
        with self.assertRaisesRegex(Problem, "spending limit"):
            self.client.run(self.job, self.cfg, "")
        self.assertEqual(send.call_count, 1)
        self.assertFalse(self.db.cached(self.doc, "translation"))
        self.assertTrue(self.db.cached(self.doc, "draft"))
        self.cfg["limit"] = 0.
        result = Client(self.db).run(self.job, self.cfg, "")
        self.assertTrue(result["reviewed"])
        self.assertEqual(send.call_count, 2)
        self.assertEqual(self.client.reserved, 0)

    @patch("simpletranslate.api.post")
    def test_disabled_mid_draft(self, send):
        send.side_effect = self.replies()
        with self.assertRaisesRegex(Problem, "paused"):
            self.client.run(self.job, self.cfg, "", lambda: False)
        self.assertEqual(send.call_count, 1)
        self.assertTrue(self.db.cached(self.doc, "draft"))
        self.db.retranslate(self.doc)
        self.assertFalse(self.db.cached(self.doc, "draft"))
        self.db.cache(self.doc, "draft", self.job.digest, {"translation": "old"}, 0)
        self.assertFalse(self.db.cached(self.doc, "draft"))

    def test_invalidate_old_translations(self):
        # A real previous schema has no user_version and no review flag.
        self.db.cache(self.doc, "translation", "previous", dict(translation="old"), 0)
        self.db.cache(self.doc, "analysis", "lookup", dict(lemma="arma"), 0)
        self.db.position(self.doc, 1)
        with self.db.connection() as db:
            db.execute("PRAGMA user_version=0")
        new = Library(self.db.root)
        self.assertFalse(new.cached(self.doc, "translation"))
        self.assertTrue(new.cached(self.doc, "analysis"))
        self.assertEqual(new.read(self.doc)[0]["position"], 1)
        for old in (dict(translation="old"), dict(lines=[dict(id=1, translation="old")]),
                    dict(reviewed=True, blocks=[dict(through=1, translation="unfinished")])):
            old.update(passage_id=self.job.passage_id)
            self.assertIsNone(self.job.cached({self.job.digest: old}.get))

    @patch("simpletranslate.api.post")
    def test_incomplete_review_then_retry(self, send):
        first, reviewed = self.replies()
        send.side_effect = [first, self.completion(blocks=[dict(through=1, translation="part")]), reviewed]
        with self.assertRaisesRegex(Problem, "covered 1 of 2"):
            self.client.run(self.job, self.cfg, "")
        self.assertFalse(self.db.cached(self.doc, "translation"))
        self.assertTrue(self.client.run(self.job, self.cfg, "")["reviewed"])
        self.assertEqual(send.call_count, 3)
        self.assertEqual(self.db.totals()[:2], (300, 75))

    @patch("simpletranslate.api.post")
    def test_reject_unmatched_translation(self, send):
        for answer in [dict(blocks=[dict(through=2, translation="arms")], passage_id="other"),
                       dict(blocks=[dict(through=2, translation="arms")], passage_id=None),
                       dict(blocks=[dict(through=2, translation="an entire neighbouring paragraph " * 30)])]:
            send.return_value = self.completion(**answer)
            with self.assertRaisesRegex(Problem, "Translation"):
                self.client.run(self.job, self.cfg, "")
            self.assertFalse(self.db.cached(self.doc, "translation"))
            self.assertFalse(self.db.cached(self.doc, "draft"))
        send.side_effect = [self.replies()[0], self.completion(
            blocks=[dict(through=2, translation="English")], passage_id="other")]
        with self.assertRaisesRegex(Problem, "different passage ID"):
            self.client.run(self.job, self.cfg, "")
        self.assertFalse(self.db.cached(self.doc, "translation"))

    def test_bad_alignment(self):
        for ids in ([1], [1, 1], [2, 1], [0, 2], [3], [True, 2], ["2"], []):
            value = dict(blocks=[dict(through=n, translation="block") for n in ids])
            with self.assertRaises(Problem):
                validate_result("translation", json.dumps(value), 2)
        for raw in ('{"blocks":[{"through":2,"translation":" "}]}',
                    '{"blocks":[{"through":1,"through":2,"translation":"text"}]}'):
            with self.assertRaises(Problem):
                validate_result("translation", raw, 2)

    @patch("urllib.request.OpenerDirector.open")
    def test_wire_both_passes(self, send):
        from unittest.mock import MagicMock
        replies = []
        for answer in self.replies():
            response = MagicMock()
            response.__enter__.return_value.read.return_value = json.dumps(answer).encode()
            replies.append(response)
        send.side_effect = replies
        self.client.run(self.job, self.cfg, "")
        a, b = [json.loads(call.args[0].data) for call in send.call_args_list]
        self.assertIn("source_units", json.loads(a["messages"][1]["content"]))
        self.assertIn("draft", json.loads(b["messages"][1]["content"]))
        for payload in (a, b):
            self.assertTrue(payload["stream"])
            self.assertTrue(payload["stream_options"]["include_usage"])
            key = "blocks"
            fmt = payload["response_format"]["json_schema"]
            self.assertTrue(fmt["strict"])
            self.assertIn(key, fmt["schema"]["required"])
            self.assertNotIn("lines", fmt["schema"]["properties"])
            self.assertEqual(fmt["schema"]["properties"]["passage_id"]["enum"], [self.job.passage_id])
        for endpoint in ("http://127.0.0.1:8000/v1", "https://api.openai.com.example.com/v1"):
            self.assertIsNone(translation_format(self.job, dict(self.cfg, endpoint=endpoint)))
        self.assertIsNone(translation_format(self.job, dict(self.cfg, translation="custom-model")))

    def test_model_parameters(self):
        from simpletranslate.api import payload_for
        cfg = dict(self.cfg, translation="gpt-5.4-mini")
        for draft in (None, dict(blocks=[dict(through=2, translation="draft")])):
            payload, _ = payload_for(self.job, cfg, draft)
            self.assertNotIn("max_tokens", payload)
            self.assertEqual(payload["max_completion_tokens"], 16384)
            self.assertEqual(payload["reasoning_effort"], "low")
            self.assertIn("response_format", payload)

    def test_multilingual_windows(self):
        for words in (("La reine, à qui l’enfant confie sa peur,", "le prend dans ses bras."),
                      ("ἡ δὲ κόρη τὰς τοῦ πατρὸς φωνὰς", "ἀκούει καὶ πρὸς τὴν θύραν τρέχει."),
                      ("Dass die blinde Frau am andern Ufer", "den Ruf des Kindes hört,", "weiß der Fischer nicht.")):
            ps = list(map(Passage, words))
            for mode in ("Literal", "Literary", "Interlinear", "Grammatical"):
                cfg = dict(self.cfg, mode=mode)
                jobs = [task(cfg, self.meta, ps, i) for i in range(len(ps))]
                self.assertEqual(len({j.digest for j in jobs}), 1)
                self.assertEqual(jobs[0].units, ("\n".join(words),))

    def test_ornaments_and_unread_rows(self):
        ps = [Passage("+"), Passage("© exemple.org/wiki/Un_livre"), Passage("[318]")]
        self.assertFalse(any(translatable(p) for p in ps))
        self.assertTrue(translatable(Passage("Ὦ")))
        ps.extend([Passage("Le jour."), Passage("private", "source"), Passage("La nuit.")])
        data = json.loads(task(self.cfg, self.meta, ps, 3).prompt)
        self.assertEqual(data["target"], "Le jour.")
        self.assertNotIn("reference_only", data)

    @patch("simpletranslate.api.post")
    def test_analysis_in_context(self, send):
        rows = [Passage("Rex " * 20) for _ in range(40)]
        rows.append(Passage("260 arma arma"))
        job = task(self.cfg, self.meta, rows, 40, (9, 13))
        prompt = json.loads(job.prompt)
        self.assertEqual(prompt["character_range"], [5, 9])
        self.assertEqual(prompt["selected"], "arma")
        self.assertEqual(len(prompt["reference_only"]["before"].split()), 800)
        self.assertNotIn("260", job.prompt)
        answer = dict(lemma="arma", meaning="arms", pronunciation="ar.ma", syntactic_function="Object",
                      part_of_speech="noun", morphology="neuter plural")
        send.return_value = dict(choices=[dict(message=dict(content=json.dumps(answer)))])
        self.assertEqual(self.client.run(job, self.cfg, ""), answer)
        self.assertNotIn("example", send.call_args.args[2]["messages"][0]["content"].lower())
        self.cfg["enabled"] = False
        self.assertEqual(self.client.run(job, self.cfg, ""), answer)
        self.assertEqual(send.call_count, 1)
        with self.assertRaises(Problem):
            validate_result("analysis", json.dumps(dict(answer, syntactic_function="")))
        self.assertEqual(validate_result("analysis", json.dumps(dict(answer, examples=[{}]))), answer)

    @patch("simpletranslate.api.post")
    def test_one_pair_of_requests_during_redraw(self, send):
        from threading import Event
        from concurrent.futures import ThreadPoolExecutor
        start, finish = Event(), Event()
        replies = iter(self.replies())
        def response(*args):
            start.set()
            finish.wait(timeout=2)
            return next(replies)
        send.side_effect = response
        with ThreadPoolExecutor(max_workers=2) as workers:
            first = workers.submit(self.client.run, self.job, self.cfg, "")
            self.assertTrue(start.wait(timeout=1))
            second = workers.submit(self.client.run, task(self.cfg, self.meta, self.ps, 1), self.cfg, "")
            finish.set()
            self.assertEqual(first.result(), second.result())
        self.assertEqual(send.call_count, 2)

    @patch("urllib.request.OpenerDirector.open")
    def test_rate_limit(self, send):
        send.side_effect = HTTPError("http://localhost", 429, "slow down", {}, None)
        with self.assertRaisesRegex(Problem, "429"):
            self.client.run(task(self.cfg, self.meta, self.ps, 0), self.cfg, "")
        self.assertFalse(self.db.cached(self.doc, "translation"))

    def test_invalid(self):
        for obj in [{}, {"choices": []}, {"choices": [{"finish_reason": "length"}]}]:
            with self.assertRaises(Problem):
                content(obj)
        for s in ('[]', 'bad', '{}', '{"translation":9}', '{"translation":" "}'):
            with self.assertRaises(Problem):
                validate_result("translation", s)
        with self.assertRaises(Problem):
            validate_result("analysis", '{"lemma":"word","meaning":""}')
        self.assertEqual(validate_result("translation", '\x60\x60\x60json\n{"translation":"ok"}\n\x60\x60\x60')["translation"], "ok")


    @patch("simpletranslate.api.post")
    def test_malformed_output_is_charged_but_not_cached(self, send):
        send.return_value = {"choices": [{"message": {"content": "invalid"}}],
                             "usage": {"prompt_tokens": 8, "completion_tokens": 4}}
        job = task(self.cfg, self.meta, self.ps, 0)
        with self.assertRaises(Problem):
            self.client.run(job, self.cfg, "")
        self.assertEqual(self.db.totals()[:2], (8, 4))
        self.assertEqual(self.db.cached(self.doc, "translation"), {})
        self.assertEqual(self.client.reserved, 0)

    @patch("urllib.request.OpenerDirector.open")
    def test_connection_failure(self, send):
        send.side_effect = TimeoutError()
        with self.assertRaisesRegex(Problem, "Connection"):
            self.client.run(task(self.cfg, self.meta, self.ps, 1), self.cfg, "")
        self.assertEqual(self.client.reserved, 0)

    def test_small_context_fits_both_passes(self):
        from simpletranslate.api import payload_for
        ps = [Passage("λόγος " * 7 + "λόγος.") for _ in range(100)]
        cfg = dict(self.cfg, context=2048)
        job = task(cfg, self.meta, ps, 0)
        for draft in (None, dict(blocks=[dict(through=len(job.units), translation="A sentence of several words. " * len(job.units))])):
            payload, cost = payload_for(job, cfg, draft)
            self.assertLessEqual(cost+payload["max_tokens"], cfg["context"])
            self.assertGreaterEqual(payload["max_tokens"], 256)
            self.assertIn("literary English", payload["messages"][0]["content"])
            data = json.loads(payload["messages"][1]["content"])
            self.assertEqual(next(iter(data)), "source_units")
            if draft:
                self.assertEqual(data["draft"], draft["blocks"][0]["translation"])

    @patch("simpletranslate.api.post")
    def test_independent_verification_model(self, send):
        cfg = dict(self.cfg, verification="gpt-5.4")
        job = task(cfg, self.meta, self.ps, 0)
        self.assertNotEqual(job.digest, self.job.digest)
        send.side_effect = self.replies()
        self.assertTrue(self.client.run(job, cfg, "")["reviewed"])
        first, second = (call.args[2] for call in send.call_args_list)
        self.assertEqual(first["model"], cfg["translation"])
        self.assertEqual(second["model"], "gpt-5.4")
        self.assertIn("max_completion_tokens", second)
        same = dict(self.cfg, verification=self.cfg["translation"])
        self.assertEqual(task(same, self.meta, self.ps, 0).digest, self.job.digest)

    @patch("simpletranslate.api.post")
    def test_optional_verification(self, send):
        cfg = dict(self.cfg, verify=False, verification="unused")
        job = task(cfg, self.meta, self.ps, 0)
        send.return_value = self.replies()[1]
        result = self.client.run(job, cfg, "")
        self.assertFalse(result["reviewed"])
        self.assertEqual(job.display(result), {0: "", 1: "One revised reading."})
        self.assertFalse(self.db.cached(self.doc, "draft"))
        self.assertIn("source_units", json.loads(send.call_args.args[2]["messages"][1]["content"]))
        self.assertEqual(task(dict(cfg, verification="another"), self.meta, self.ps, 0).digest, job.digest)
        cached = self.db.cached(self.doc, "translation")
        self.assertIsNone(self.job.cached(cached.get))
        self.assertEqual(job.cached(cached.get), result)
        self.assertEqual(send.call_count, 1)
