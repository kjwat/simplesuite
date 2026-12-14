"""SQLite library. Files live under random names so external originals are never modified."""
from contextlib import contextmanager
import html
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import uuid

from .settings import xdg
from .text import Passage
from .syntax import Passages

SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS documents(
 id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT, author TEXT, period TEXT, language TEXT,
 override TEXT DEFAULT '', file TEXT, position INTEGER DEFAULT 0, generation INTEGER DEFAULT 0,
 touched TEXT DEFAULT CURRENT_TIMESTAMP, form TEXT NOT NULL DEFAULT 'Automatic');
CREATE TABLE IF NOT EXISTS imports(
 fingerprint TEXT PRIMARY KEY, doc INTEGER REFERENCES documents ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS passages(
 id INTEGER PRIMARY KEY AUTOINCREMENT, doc INTEGER REFERENCES documents ON DELETE CASCADE,
 page INTEGER, seq INTEGER, text TEXT, role TEXT, spans TEXT, warning TEXT,
 bookmark INTEGER DEFAULT 0, note TEXT DEFAULT '');
CREATE INDEX IF NOT EXISTS reading ON passages(doc, page, seq);
CREATE TABLE IF NOT EXISTS answers(
 doc INTEGER REFERENCES documents ON DELETE CASCADE, kind TEXT, digest TEXT, result TEXT,
 PRIMARY KEY(doc, kind, digest));
CREATE TABLE IF NOT EXISTS usage(
 model TEXT, input INTEGER, output INTEGER, cost REAL, estimated INTEGER,
 stamp TEXT DEFAULT CURRENT_TIMESTAMP);
"""


class Library:
    def __init__(self, root=None):
        self.root = root or xdg("DATA", ".local/share")
        self.files = self.root/"originals"
        self.files.mkdir(mode=0o700, parents=True, exist_ok=True)
        with self.connection() as db:
            db.executescript(SCHEMA)
            if "details" not in {r["name"] for r in db.execute("PRAGMA table_info(usage)")}:
                db.execute("ALTER TABLE usage ADD COLUMN details TEXT")
            if "form" not in {r["name"] for r in db.execute("PRAGMA table_info(documents)")}:
                db.execute("ALTER TABLE documents ADD COLUMN form TEXT NOT NULL DEFAULT 'Automatic'")
            if db.execute("PRAGMA user_version").fetchone()[0] < 2:
                # One-time invalidation of pre-review results. Leave unrelated
                # caches, documents, annotations, positions and usage untouched.
                db.execute("DELETE FROM answers WHERE kind='translation' AND "
                           "json_extract(result, '$.reviewed') IS NOT 1")
                db.execute("PRAGMA user_version=2")

    @contextmanager
    def connection(self):
        db = sqlite3.connect(self.root/"library.sqlite3", timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def insert(db, doc, passages):
        db.executemany("INSERT INTO passages(doc,page,seq,text,role,spans,warning,bookmark,note)"
                       " VALUES(?,?,?,?,?,?,?,?,?)",
                       ((doc, p.page, i, p.text, p.role, json.dumps(p.spans), p.warning,
                         p.bookmark, p.note) for i, p in enumerate(passages)))

    @staticmethod
    def fingerprint(source, cfg, scans=False):
        hasher = hashlib.sha256()
        if isinstance(source, Path):
            hasher.update(source.suffix.lower().encode())
            with source.open("rb") as stream:
                while block := stream.read(1024*1024):
                    hasher.update(block)
        else:
            hasher.update(b"pasted:")
            hasher.update(source.encode())
        return f"{hasher.hexdigest()}:{cfg['alignment']}:{cfg['length']}:{scans}"

    def imported(self, fingerprint):
        with self.connection() as db:
            row = db.execute("SELECT doc FROM imports WHERE fingerprint=?", (fingerprint,)).fetchone()
            return row[0] if row else None

    def create(self, book, source=None, fingerprint=None):
        if not book.passages:
            raise ValueError("Enter some text first.")
        name = uuid.uuid4().hex + source.suffix.lower() if source else ""
        try:
            if source:
                shutil.copyfile(source, self.files/name)
            with self.connection() as db:
                doc = db.execute("INSERT INTO documents(title,author,period,language,file) "
                                 "VALUES(?,?,?,?,?)", (book.title, book.author, book.period,
                                                      book.language, name)).lastrowid
                if fingerprint:
                    db.execute("INSERT INTO imports VALUES(?,?)", (fingerprint, doc))
                self.insert(db, doc, book.passages)
            return doc
        except Exception:
            if name:
                (self.files/name).unlink(missing_ok=True)
            # Concurrent drops can finish importing the same book together.
            existing = self.imported(fingerprint) if fingerprint else None
            if existing:
                return existing
            raise

    def remove(self, doc):
        with self.connection() as db:
            name = db.execute("SELECT file FROM documents WHERE id=?", (doc,)).fetchone()[0]
            db.execute("DELETE FROM documents WHERE id=?", (doc,))
        if name:
            (self.files/Path(name).name).unlink(missing_ok=True)

    def documents(self):
        with self.connection() as db:
            return [dict(row) for row in db.execute(
                "SELECT * FROM documents ORDER BY touched DESC,id DESC")]

    def read(self, doc):
        with self.connection() as db:
            meta = dict(db.execute("SELECT * FROM documents WHERE id=?", (doc,)).fetchone())
            rows = db.execute("SELECT text,role,page,spans,warning,id,bookmark,note "
                              "FROM passages WHERE doc=? ORDER BY page,seq", (doc,))
            entries = (Passage(**{**row, "spans": json.loads(row["spans"])}) for row in rows)
            return meta, Passages(entries, meta["form"])

    def metadata(self, doc, title, author, period, override, form=None):
        with self.connection() as db:
            db.execute("UPDATE documents SET title=?,author=?,period=?,override=?,form=coalesce(?,form) WHERE id=?",
                       (title, author, period, override, form, doc))

    def position(self, doc, index):
        with self.connection() as db:
            db.execute("UPDATE documents SET position=?, touched=strftime('%Y-%m-%d %H:%M:%f','now') WHERE id=?",
                       (index, doc))

    def mark(self, p):
        with self.connection() as db:
            db.execute("UPDATE passages SET bookmark=?, note=? WHERE id=?",
                       (p.bookmark, p.note, p.id))

    def edit(self, p, text, role=None):
        with self.connection() as db:
            if text != p.text:
                db.execute("UPDATE passages SET text=?, spans='[]', warning='' WHERE id=?",
                           (text, p.id))
            if role is not None and role != p.role:
                db.execute("UPDATE passages SET role=? WHERE id=?", (role, p.id))

    def transcribe(self, doc, scan, passages, language):
        if not passages:
            raise ValueError("There is no text to read.")
        for p in passages:
            p.page = scan.page
        passages[0].bookmark, passages[0].note = scan.bookmark, scan.note
        with self.connection() as db:
            if not db.execute("DELETE FROM passages WHERE doc=? AND id=? AND role='scan'",
                              (doc, scan.id)).rowcount:
                raise ValueError("This page has already been read.")
            self.insert(db, doc, passages)
            if language:
                db.execute("UPDATE documents SET language=? WHERE id=? AND language=''",
                           (language, doc))

    def retranslate(self, doc):
        with self.connection() as db:
            db.execute("UPDATE documents SET generation=generation+1 WHERE id=?", (doc,))
            db.execute("DELETE FROM answers WHERE doc=? AND kind IN "
                       "('translation','draft','partial','failure')", (doc,))

    def cached(self, doc, kind):
        with self.connection() as db:
            return {key: json.loads(value) for key, value in db.execute(
                "SELECT digest,result FROM answers WHERE doc=? AND kind=?", (doc, kind))}

    def lookup(self, doc, kind, digest):
        with self.connection() as db:
            row = db.execute("SELECT result FROM answers WHERE doc=? AND kind=? AND digest=?",
                             (doc, kind, digest)).fetchone()
            return json.loads(row[0]) if row else None

    def cache(self, doc, kind, digest, result, generation):
        with self.connection() as db:
            db.execute("INSERT OR REPLACE INTO answers SELECT id,?,?,? FROM documents "
                       "WHERE id=? AND (generation=? OR ? NOT IN ('translation','draft','partial','failure'))",
                       (kind, digest, json.dumps(result), doc, generation, kind))
            if kind in ("translation", "draft") and db.execute("SELECT changes()").fetchone()[0]:
                db.execute("DELETE FROM answers WHERE doc=? AND digest=? AND kind IN "
                           "('draft','partial','failure') AND kind!=?", (doc, digest, kind))

    def charge(self, model, inputs, outputs, cost, estimated, details=None):
        with self.connection() as db:
            db.execute("INSERT INTO usage(model,input,output,cost,estimated,details) VALUES(?,?,?,?,?,?)",
                       (model, inputs, outputs, cost, estimated, details))

    def last_translation(self):
        with self.connection() as db:
            row = db.execute("SELECT details FROM usage WHERE details IS NOT NULL "
                             "ORDER BY rowid DESC LIMIT 1").fetchone()
            return row[0] if row else ""

    def totals(self):
        with self.connection() as db:
            return tuple(db.execute("SELECT total(input),total(output),total(cost),"
                                    "total(estimated) FROM usage").fetchone())


def export(path, meta, passages, translations):
    ext = path.suffix.lower()
    title = meta["title"]
    if ext not in (".txt", ".html", ".md"):
        raise ValueError("Choose .txt, .md or .html for the export.")
    esc = html.escape
    if ext == ".html":
        out = ['<!doctype html><meta charset="utf-8"><title>'+esc(title)+'</title>'
               '<style>body{max-width:38em;margin:4em auto;font:1.24em/1.55 serif}'
               'p,h2{white-space:pre-wrap} .en{color:#494949;font-style:italic;margin-bottom:2em}'
               '</style><h1>'+esc(title)+'</h1>']
    else:
        out = [("# " if ext == ".md" else "")+title]
    missing = 0
    for i, p in enumerate(passages):
        text = p.text if p.role != "scan" else f"[Page {p.page} awaits transcription]"
        en = translations.get(i, "")
        if i not in translations:
            missing += 1
        if ext == ".html":
            tag = "h2" if p.role == "heading" else "p"
            out.append(f"<{tag}>{esc(text)}</{tag}>")
            if en:
                out.append(f'<p class="en" lang="en">{esc(en)}</p>')
        elif ext == ".md":
            out.append(("## " if p.role == "heading" else "")+esc(text).replace("\n", "  \n"))
            if en:
                out.append("> "+esc(en).replace("\n", "  \n> "))
        else:
            out.append(text+("\n"+en if en else ""))
    path.write_text("\n\n".join(out)+"\n", encoding="utf-8")
    return missing
