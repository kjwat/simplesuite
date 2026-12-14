from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from simpletranslate.library import Library, export
from simpletranslate.text import Book, Passage, translatable


class StorageTest(unittest.TestCase):
    def setUp(self):
        home = TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.db = Library(Path(home.name))
        self.file = self.db.root/"a.txt"
        self.file.write_text("Lorem")
        self.doc = self.db.create(Book("Book", [Passage("Lorem"), Passage("Ipsum")]), self.file)

    def test_persistence(self):
        _, ps = self.db.read(self.doc)
        ps[1].bookmark, ps[1].note = True, "line 2"
        self.db.mark(ps[1])
        self.db.position(self.doc, 1)
        self.db.edit(ps[0], "Lorem!")
        self.db.metadata(self.doc, "Renamed", "Poet", "1630", "Latin")
        meta, ps = Library(self.db.root).read(self.doc)
        self.assertEqual((meta["title"], meta["position"]), ("Renamed", 1))
        self.assertTrue(ps[1].bookmark)
        self.assertEqual(ps[1].note, "line 2")
        self.assertEqual(ps[0].text, "Lorem!")
        for ext in ("md", "html", "txt"):
            path = self.file.with_name("export."+ext)
            self.assertEqual(export(path, meta, ps, {1: "<test>"}), 1)
            self.assertIn("test", path.read_text())
            if ext == "html":
                self.assertNotIn("<test>", path.read_text())

    def test_cache_lifecycle(self):
        for kind in ["translation", "analysis"]:
            self.db.cache(self.doc, kind, "key", {"a": 1}, 0)
            self.assertEqual(self.db.lookup(self.doc, kind, "key"), {"a": 1})
        self.db.retranslate(self.doc)
        self.db.cache(self.doc, "translation", "key", {"stale": True}, 0)
        self.assertFalse(self.db.cached(self.doc, "translation"))
        self.assertTrue(self.db.cached(self.doc, "analysis"))
        self.db.remove(self.doc)
        self.assertFalse(self.db.cached(self.doc, "analysis"))
        self.assertFalse(list(self.db.files.iterdir()))
        self.assertTrue(self.file.exists())

    def test_skip_translation_preserves_source(self):
        p = Passage("Menu", spans=[(0, 4, "b")], warning="Check", bookmark=True, note="Keep")
        doc = self.db.create(Book("Page", [p]))
        original = self.db.read(doc)[1][0]
        self.db.edit(original, original.text, "source")
        skipped = self.db.read(doc)[1][0]
        self.assertFalse(translatable(skipped))
        self.db.edit(skipped, skipped.text, "body")
        self.assertEqual(original, self.db.read(doc)[1][0])

    def test_scan(self):
        doc = self.db.create(Book("Mixed", [Passage("", "scan", 1), Passage("II", page=2)]))
        scan = self.db.read(doc)[1][0]
        self.db.transcribe(doc, scan, [Passage("A"), Passage("B")], "Italian")
        self.assertEqual([p.text for p in self.db.read(doc)[1]], ["A", "B", "II"])
        with self.assertRaises(ValueError):
            self.db.transcribe(doc, scan, [Passage("C")], "Italian")

    def test_repeat_import(self):
        from simpletranslate.settings import DEFAULTS
        key = self.db.fingerprint(self.file, DEFAULTS)
        doc = self.db.create(Book("One", [Passage("One")]), self.file, key)
        self.assertEqual(self.db.imported(key), doc)
        self.assertEqual(self.db.create(Book("Two", [Passage("One")]), self.file, key), doc)
        self.assertNotEqual(self.db.fingerprint(self.file, DEFAULTS, True), key)
        self.db.remove(doc)
        self.assertIsNone(self.db.imported(key))

    def test_settings_no_secret(self):
        import os
        from unittest.mock import patch
        from simpletranslate import settings
        with patch.dict(os.environ, XDG_CONFIG_HOME=str(self.db.root)):
            settings.save(dict(settings.DEFAULTS, key="do-not-save", prefetch=7))
            self.assertNotIn("do-not-save", settings.config_path().read_text())
            self.assertEqual(settings.load()["prefetch"], 7)
            with self.assertRaises(ValueError):
                settings.save(dict(settings.DEFAULTS, endpoint="https://user:key@host/v1"))
