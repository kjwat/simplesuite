"""Unicode text boundaries, local hints and passage segmentation."""
import re
import unicodedata
from dataclasses import dataclass, field, replace


@dataclass
class Passage:
    text: str
    role: str = "body"
    page: int = 0
    spans: list = field(default_factory=list)  # character offsets, end exclusive, b/i/sup/sub
    warning: str = ""
    id: int = 0
    bookmark: bool = False
    note: str = ""


@dataclass
class Book:
    title: str
    passages: list
    author: str = ""
    language: str = ""
    period: str = ""


HEADING = re.compile(r"^(?:#{1,6}\s|(?:chapter|book|liber|libro|livre|capitolo|canto|"
                     r"chant|acte?|scène|kapitel|gesang|buch|глава|caput|part|section)\b)", re.I)
URL = re.compile(r"(?:©\s*)?(?:(?:https?://|www\.)\S+|[\w.-]+\.[a-z]{2,}/\S*)", re.I)


def translatable(p):
    """Keep page numbers, ornaments and standalone web addresses local."""
    return (p.role not in ("scan", "source") and any(c.isalpha() for c in p.text)
            and not URL.fullmatch(p.text.strip()))


def paragraphs(text):
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    for block in re.split(r"\n[ \t]*\n+", text.strip("\n")):
        lines = block.strip("\n").splitlines()
        if not lines or not block.strip():
            continue
        if len(lines[0]) < 120 and HEADING.match(lines[0].strip()):
            yield Passage(lines.pop(0).strip(), "heading")
        if lines and any(s.strip() for s in lines):
            yield Passage("\n".join(lines).rstrip())


def reading_text(text):
    """Reflow long, regularly filled lines of page prose without moving word offsets."""
    lines = text.split("\n")
    if len(lines) < 3 or any(not s or s[0].isspace() or s.startswith(("—", "–")) for s in lines):
        return text
    lengths = [len(s.rstrip()) for s in lines[:-1]]
    longest = max(lengths)
    if longest < 50 or min(lengths) < .72 * longest:
        return text
    # Verse and dialogue often start each new line with a capital.
    if sum(s[0].islower() for s in lines[1:]) * 2 < len(lengths):
        return text
    # A printed hyphen already separates the two pieces. Keep the original
    # character count for dictionary lookups without drawing an extra space.
    return text.replace("-\n", "-\u200b").replace("\n", " ")


def segment(items, limit, alignment):
    """Keep indentation, hard breaks and inline emphasis across splits."""
    if limit < 1:
        raise ValueError("Passage length must be positive.")
    for p in items:
        if p.role == "scan":
            yield p
            continue
        start = 0
        while start < len(p.text):
            end = min(start + limit, len(p.text))
            line = p.text.find("\n", start, end) if alignment == "Lines" else -1
            if line >= 0:
                end = line + 1
            elif end < len(p.text):
                fragment = p.text[start:end]
                for pattern in (r"""[.!?…。؟]["'”’»)]*\s""", r"(?<!-)\n", r"(?<!-)\s"):
                    cuts = list(re.finditer(pattern, fragment))
                    if cuts and cuts[-1].end() >= limit // 3:
                        end = start + cuts[-1].end()
                        break
            part = p.text[start:end].rstrip()
            if part.strip():
                spans = [(max(a-start, 0), min(b-start, len(part)), style)
                         for a, b, style in p.spans if a < start + len(part) and b > start]
                yield replace(p, text=part, spans=spans)
            start = end


def word_at(text, i):
    """GTK positions are Unicode characters after converting Pango byte indices."""
    def letter(j):
        return 0 <= j < len(text) and unicodedata.category(text[j])[0] in "LMN"

    def inside(j):
        return letter(j) or (0 < j < len(text)-1 and text[j] in "'’ʼ‐‑-" and
                             letter(j-1) and letter(j+1))

    if not inside(i):
        return None
    a, b = i, i+1
    while inside(a-1):
        a -= 1
    while inside(b):
        b += 1
    return a, b


HINTS = {
    "Latin": "et est in ad non sed qui ut cum quod esse atque ab per sunt quam orum eius",
    "Italian": "il nel che di la della per le del una mi si gli non era con nella",
    "French": "le la les et une dans pour des est se du au de que ne pas je avec",
    "Spanish": "el la las los una que de del en por con es al y no como",
    "German": "die der das ein in ist den des zu mit von und nicht ich sie sich er",
    "English": "the is in to on an a it he and by of for not so that his",
    "Old English": "þæt þā þe ond þa wæs se æfter",
    "Middle English": "whan shal hath hir swich hem nat soote",
}


def identify(text):
    sample = text[:5000]
    scripts = {}
    for ch in sample:
        if ch.isalpha():
            name = unicodedata.name(ch, "Unknown").split()[0].title()
            scripts[name] = scripts.get(name, 0) + 1
    script = max(scripts, key=scripts.get, default="Unknown")
    if script != "Latin":
        language = {"Greek": "Greek", "Cyrillic": "Russian", "Hangul": "Korean",
                    "Hebrew": "Hebrew", "Arabic": "Arabic"}.get(script, "")
        return language, script
    words = re.findall(r"[^\W\d_]+", sample.casefold())
    scores = {}
    for name, terms in HINTS.items():
        vocabulary = set(terms.split())
        scores[name] = sum(w in vocabulary for w in words)
    best = max(scores, key=scores.get)
    return (best if scores[best] > 1 else ""), script
