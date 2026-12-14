"""Parse local files. Never follow links, execute embedded HTML or fetch resources."""
import re
import threading
import warnings
from pathlib import Path
from zipfile import ZipFile

import fitz
from ebooklib import epub, ITEM_DOCUMENT
from lxml import html
from PIL import Image

from .text import Book, Passage, paragraphs, segment

IMAGES = {".png", ".jpg", ".jpeg", ".tiff", ".tif", ".webp", ".bmp"}
EXTENSIONS = IMAGES | {".pdf", ".epub", ".txt", ".html", ".htm", ".xhtml"}
PDF_LOCK = threading.Lock()  # MuPDF contexts must not be entered concurrently
BLOCKS = set("address article aside blockquote body dd div dl dt figcaption figure footer header "
             "h1 h2 h3 h4 h5 h6 li main ol p pre section table tr ul".split())
STYLES = {"i": "i", "em": "i", "b": "b", "strong": "b", "sup": "sup", "sub": "sub"}


def decode(raw):
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


def html_book(raw, fallback):
    # Prefer UTF-8 even when a fragment lacks a charset declaration.
    encoding = re.search(br'charset\s*=\s*["\x27]?([\w.-]+)', raw[:2048], re.I)
    text = raw.decode(encoding[1].decode(), "replace") if encoding else decode(raw)
    text = re.sub(r"^\s*<\?xml[^>]*\?>", "", text)
    tree = html.document_fromstring(text, parser=html.HTMLParser(no_network=True))
    for el in tree.xpath("//script|//style|//nav|//noscript|//template|//head//script|//*[@hidden]"):
        el.drop_tree()
    title = tree.findtext(".//title") or fallback
    author = tree.xpath('//meta[@name="author"]/@content')
    result = Book(title.strip(), [], author[0] if author else "", tree.get("lang", ""))

    def block(node):
        parts, spans = [], []
        size = 0
        role = "heading" if node.tag in ("h1","h2","h3","h4","h5","h6") else "body"

        def flush():
            nonlocal size
            value = "".join(parts).rstrip()
            if value.strip():
                result.passages.append(Passage(value, role, spans=[
                    (a, min(len(value), b), s) for a, b, s in spans if a < len(value)]))
            parts.clear()
            spans.clear()
            size = 0

        def add(value, styles):
            nonlocal size
            if not value:
                return
            if node.tag != "pre" and value != "\n":
                value = re.sub(r"[ \t\r\n]+", " ", value)
                if not parts or parts[-1].endswith((" ", "\n")):
                    value = value.lstrip(" ")
            if value:
                spans.extend((size, size+len(value), s) for s in styles)
                size += len(value)
                parts.append(value)

        def inline(el, styles):
            add(el.text, styles)
            for child in el:
                if child.tag in BLOCKS:
                    flush()
                    block(child)
                elif child.tag == "br":
                    add("\n", ())
                elif isinstance(child.tag, str):
                    new = (STYLES[child.tag],) if child.tag in STYLES else ()
                    inline(child, styles + new)
                    if child.tag in ("td", "th"):
                        add(" ", ())
                add(child.tail, styles)
        inline(node, ())
        flush()

    body = tree.find("body")
    if body is not None:
        block(body)
    return result


def epub_book(path):
    with ZipFile(path) as z:
        if sum(item.file_size for item in z.infolist()) > 512 * 1024**2:
            raise ValueError("EPUB exceeds the 512 MiB unpacked safety limit.")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", FutureWarning)
        warnings.filterwarnings("ignore", message="In the future version.*ignore_ncx.*")
        book = epub.read_epub(str(path), options={"ignore_ncx": False})

    def field(name, default=""):
        values = book.get_metadata("DC", name)
        return str(values[0][0]) if values and values[0][0] else default

    result = Book(field("title", path.stem), [], field("creator"),
                  field("language"), field("date"))
    labels = {}

    def collect(entries):
        for item in entries:
            if isinstance(item, (list, tuple)):
                collect(item)
            elif getattr(item, "href", "") and getattr(item, "title", ""):
                labels[item.href.split("#")[0]] = item.title
    collect([book.toc])
    for number, (uid, _) in enumerate(book.spine, 1):
        item = book.get_item_with_id(uid)
        if not item or item.get_type() != ITEM_DOCUMENT or isinstance(item, epub.EpubNav):
            continue
        chapter = html_book(item.content, "")
        if not chapter.passages:
            continue
        if chapter.passages[0].role != "heading":
            name = labels.get(item.file_name)
            if name and name.strip() != chapter.passages[0].text.strip():
                chapter.passages.insert(0, Passage(name, "heading"))
        for p in chapter.passages:
            p.page = number
        result.passages.extend(chapter.passages)
    return result


def pdf_book(path, scans=False):
    with PDF_LOCK, fitz.open(str(path)) as pdf:
        if pdf.needs_pass:
            raise ValueError("Unlock this password-protected PDF before importing it.")
        meta = pdf.metadata or {}
        result = Book(meta.get("title") or path.stem, [], meta.get("author") or "")
        toc = {page: name for level, name, page in pdf.get_toc() if level <= 2}
        for n, page in enumerate(pdf, 1):
            start = len(result.passages)
            if not scans:
                blocks = page.get_text("dict", flags=fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES,
                                       sort=True)["blocks"]
                for b in blocks:
                    value, styles = "", []
                    for line in b.get("lines", []):
                        if value:
                            value += "\n"
                        for s in line["spans"]:
                            pos = len(value)
                            value += s["text"]
                            for flag, name in ((2, "i"), (16, "b"), (1, "sup")):
                                if s["flags"] & flag:
                                    styles.append((pos, len(value), name))
                    if value.strip():
                        p = Passage(value.rstrip(), page=n, spans=styles)
                        if value.strip().casefold() == toc.get(n, "").strip().casefold():
                            p.role = "heading"
                        result.passages.append(p)
            if len(result.passages) == start:
                result.passages.append(Passage("", "scan", n))
            elif n in toc and not any(p.role == "heading" for p in result.passages[start:]):
                result.passages.insert(start, Passage(toc[n], "heading", n))
    return result


def parse(path, limit=1000, alignment="Paragraphs", scans=False):
    path = Path(path)
    ext = path.suffix.lower()
    if ext == ".pdf":
        book = pdf_book(path, scans)
    elif ext == ".epub":
        book = epub_book(path)
    elif ext in IMAGES:
        with Image.open(path) as img:
            book = Book(path.stem, [Passage("", "scan", i+1) for i in range(getattr(img, "n_frames", 1))])
    elif ext in (".html", ".htm", ".xhtml"):
        book = html_book(path.read_bytes(), path.stem)
    else:
        book = Book(path.stem, list(paragraphs(decode(path.read_bytes()))))
    book.passages = list(segment(book.passages, limit, alignment))
    if not book.passages:
        raise ValueError("This document contains no readable text or pages.")
    return book
