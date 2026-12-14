import shutil
import tempfile
import unittest
from pathlib import Path

import fitz
from ebooklib import epub
from PIL import Image, ImageDraw, ImageFont

from simpletranslate.importers import parse
from simpletranslate.ocr import recognize, page_image
from simpletranslate.text import word_at, identify, reading_text, segment, Passage


class ImportTest(unittest.TestCase):
    def test_page_wraps(self):
        prose = ("Les cœurs furent donc alors nomades comme les régiments. D’un premier à\n"
                 "un cinquième bulletin de la Grande-Armée, une femme pouvait être\n"
                 "successivement amante, épouse, mère et veuve.")
        display = reading_text(prose)
        self.assertEqual(display, prose.replace("\n", " "))
        self.assertEqual(display.index("épouse"), prose.index("épouse"))
        verse = "Nel mezzo del cammin di nostra vita\nmi ritrovai per una selva oscura\nché la diritta via era smarrita."
        self.assertEqual(reading_text(verse), verse)
        self.assertEqual(reading_text(prose.replace("\nun", "\n  un")), prose.replace("\nun", "\n  un"))

    def test_split_on_sentence_before_printed_wrap(self):
        text = "Qui rendirent les militaires si séduisants ? Les femmes furent-\nelles entraînées vers eux ?"
        parts = list(segment([Passage(text)], 70, "Paragraphs"))
        self.assertTrue(parts[0].text.endswith("?"))
        self.assertTrue(parts[1].text.startswith("Les femmes"))

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)

    def test_utf_and_lines(self):
        p = self.path / "canto.txt"
        p.write_text("Canto I\nNel mezzo del cammin\n  di nostra vita\n\nÈ così.", encoding="utf-16")
        book = parse(p, alignment="Lines")
        self.assertEqual(book.passages[0].role, "heading")
        self.assertEqual(book.passages[2].text, "  di nostra vita")
        self.assertEqual(book.passages[-1].text, "È così.")
        self.assertEqual(identify("καὶ τὸ φῶς")[1], "Greek")
        self.assertEqual(word_at("l’âme.", 3), (0, 5))
        self.assertEqual(word_at("τίς;", 2), (0, 4))

    def test_html(self):
        p = self.path / "read.html"
        p.write_text('<h1>Étude</h1><p>Et <i>tu</i><br/>Brute?</p><script>skip</script>')
        parts = parse(p).passages
        self.assertEqual([x.text for x in parts], ["Étude", "Et tu\nBrute?"])
        self.assertEqual(parts[-1].spans, [(3, 5, "i")])
        self.assertTrue(all(len(x.text) <= 5 for x in parse(p, limit=5).passages))

    def test_epub_spine(self):
        p = self.path / "book.epub"
        book = epub.EpubBook()
        book.set_identifier("test")
        book.set_language("it")
        book.set_title("Opera")
        book.add_author("Dante")
        for n in ("a", "b"):
            book.add_item(epub.EpubHtml(uid=n, file_name=n+".xhtml", title=n,
                                       content=f"<h1>{n}</h1><p>Vita</p>"))
        book.spine = ["b", "a"]
        book.add_item(epub.EpubNcx())
        epub.write_epub(str(p), book)
        read = parse(p)
        self.assertEqual(read.author, "Dante")
        self.assertEqual([x.text for x in read.passages], ["b", "Vita", "a", "Vita"])

    def test_mixed_pdf(self):
        p = self.path / "mixed.pdf"
        with fitz.open() as pdf:
            pdf.new_page().insert_text((75, 100), "Veni vidi vici")
            pdf.new_page()
            pdf.set_toc([[1, "Liber I", 1]])
            pdf.save(str(p))
        self.assertEqual([x.role for x in parse(p).passages], ["heading", "body", "scan"])
        self.assertEqual(parse(p, scans=True).passages[0].role, "scan")
        self.assertTrue(page_image(p, 2).startswith(b"\x89PNG"))

    @unittest.skipUnless(shutil.which("tesseract"), "Tesseract unavailable")
    def test_images_and_real_ocr(self):
        image = Image.new("RGB", (950, 200), "white")
        ImageDraw.Draw(image).text((30, 50), "The sun is shining brightly.", "black",
                                   font=ImageFont.truetype("DejaVuSerif.ttf", 56))
        for ext in ("png", "webp", "jpeg", "tiff"):
            path = self.path / ("image." + ext)
            image.save(path)
            self.assertEqual(parse(path).passages[0].role, "scan")
        result = recognize(page_image(path, 1), "eng")
        self.assertIn("shining brightly", result["text"])
