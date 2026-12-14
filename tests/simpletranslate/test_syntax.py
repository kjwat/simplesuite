import unittest
from simpletranslate.settings import DEFAULTS
from simpletranslate.syntax import Passages, project
from simpletranslate.text import Passage


class SyntaxTests(unittest.TestCase):
    def test_number_metadata_and_selection(self):
        text = "260. Arma 3 virumque,\n  [265] cano  270\n275\nTroiae qui primus."
        src = project(Passage(text), "Poetry")
        self.assertEqual(src.text, "Arma 3 virumque,\ncano\n\nTroiae qui primus.")
        self.assertEqual(len(src.numbers), 4)
        for word in ("Arma", "cano", "Troiae"):
            i = text.index(word)
            self.assertEqual(src.selection(i, i+len(word)), (word, (src.text.index(word), src.text.index(word)+len(word))))
        self.assertEqual(src.selection(0, 3)[0], "")
        self.assertEqual(project(Passage(text), "Prose").text, text)
        self.assertEqual(project(Passage("Liber 260", "heading"), "Poetry").text, "Liber 260")
        self.assertEqual(project(Passage("Paris 1848"), "Automatic").text, "Paris 1848")

    def test_window_and_both_edges(self):
        rows = [Passage("α " * 9 + "β.") for _ in range(180)]
        ps = Passages(rows)
        plan = ps.windows(DEFAULTS)
        for i in (0, 70, 179):
            w = plan[i]
            self.assertTrue(w.start <= i < w.end)
            self.assertIs(plan[w.start], plan[w.end-1])
            ctx = ps.context(w.start, w.end)
            words = sum(len(t.split()) for t in ps.units(w))
            self.assertEqual(words+sum(len(t.split()) for t in ctx.values()), 850)
        self.assertTrue(200 <= plan[0].end * 10 <= 300)
        self.assertEqual(set(ps.context(plan[70].start, plan[70].end)), {"before", "after"})
        self.assertLess(ps.windows(dict(DEFAULTS, context=2048))[0].end, plan[0].end)

    def test_no_cut_at_enjambment_or_page(self):
        ps = Passages([Passage("arma " * 210 + "cano."), Passage("nunc " * 20 + "Thetis: 260", page=1),
                       Passage("arma virumque,", page=2), Passage("cano.", page=2)], "Poetry")
        w = ps.windows(DEFAULTS)[2]
        self.assertEqual(w.breaks, (1, 4))
        self.assertNotIn("260", ps.units(w)[1])
        self.assertEqual(len(ps.units(w)), 2)

    def test_boundaries(self):
        for role in ("source", "scan", "heading"):
            ps = Passages([Passage("prima"), Passage("private", role), Passage("ultima")])
            self.assertEqual(ps.windows(DEFAULTS)[0].end, 1)
            self.assertEqual(ps.context(0, 1), {})
            self.assertEqual(ps.context(2, 3), {})

    def test_long_run_has_reproducible_continuations(self):
        ps = Passages([Passage("word " * 12) for _ in range(200)])
        plan = ps.windows(DEFAULTS)
        self.assertGreater(len(set(plan.values())), 1)
        self.assertIn("after", ps.context(0, plan[0].end))
        self.assertIn("before", ps.context(plan[199].start, 200))
        self.assertEqual(sorted(plan), list(range(200)))

    def test_standalone_printed_number_does_not_split_clause(self):
        ps = Passages([Passage("illa novat"), Passage("260"), Passage("formas.")])
        window = ps.windows(DEFAULTS)[0]
        self.assertEqual(window.breaks, (3,))
        self.assertEqual(ps.units(window), ["illa novat\nformas."])
        self.assertEqual(ps.sources[1].text, "")
        self.assertEqual(ps[1].text, "260")
