"""Non-destructive source projections and sentence-aware translation windows."""
from dataclasses import dataclass
import re

from .text import reading_text, translatable

# Only marginal numbers are candidates. Internal quantities, dates in prose,
# punctuation attached to a numeral in running text, and headings stay intact.
NUMBER = r"(?:\[\d{1,5}\]|\(\d{1,5}\)|\d{1,5})"
NUMBER_ROW = re.compile(rf"\s*{NUMBER}\s*")
LEFT = re.compile(rf"^\s*({NUMBER})[.:)]?\s+")
RIGHT = re.compile(rf"\s+({NUMBER})\s*$")
STOP = re.compile(r"""[.?!…。！？؟]['"”’»)]*\s*$""")
ABBREVIATION = re.compile(r"(?:^|\s)(?:[A-Z]|Dr|Mr|Mrs|Mme|Mlle|St|Prof|etc|cf|e\.g|i\.e)\.$")
WINDOW_WORDS = 850


@dataclass(frozen=True)
class Source:
    text: str
    verse: bool
    numbers: tuple  # ranges in the unaltered display text, including marginal spacing
    words: int

    def offset(self, pos):
        return pos - sum(max(0, min(b, pos)-a) for a, b in self.numbers)

    def selection(self, a, b):
        a, b = self.offset(a), self.offset(b)
        return self.text[a:b], (a, b)


def project(p, form, neighbours=False):
    """Keep original offsets for GTK, editing, annotations and bilingual export."""
    text = p.text
    lines = text.split("\n")
    body = p.role == "body"
    marginal = any(LEFT.search(s) or RIGHT.search(s) or NUMBER_ROW.fullmatch(s) for s in lines)
    verse = body and (form == "Poetry" or (
        form == "Automatic" and max(map(len, lines)) <= 140 and
        (marginal or (neighbours if len(lines) == 1 else
                      not p.page or reading_text(text) == text))))
    ranges = []
    if verse and marginal:
        offset = 0
        for line in lines:
            if NUMBER_ROW.fullmatch(line):
                ranges.append((offset, offset+len(line)))
            elif any(c.isalpha() for c in line):
                for match in (LEFT.search(line), RIGHT.search(line)):
                    if match:
                        # A bare year is ambiguous in automatic mode.
                        if form == "Automatic" and re.fullmatch(r"[12]\d{3}", match[1]):
                            continue
                        ranges.append((offset+match.start(), offset+match.end()))
            offset += len(line)+1
        for a, b in reversed(ranges):
            text = text[:a]+text[b:]
    return Source(text, verse, tuple(ranges), len(text.split()))


@dataclass(frozen=True)
class Window:
    start: int
    end: int
    # Exclusive original row ends. A candidate may contain many physical lines.
    breaks: tuple


class Passages(list):
    """Immutable reading order. Rebuilt on import, correction or metadata change."""
    def __init__(self, rows, form="Automatic"):
        super().__init__(rows)
        self.form = form
        short = [p.role == "body" and len(p.text) <= 140 for p in self]
        self.sources = [project(p, form, (i > 0 and short[i-1]) or
                                (i+1 < len(self) and short[i+1])) for i, p in enumerate(self)]
        # OCR often puts a marginal number in a row of its own. Keep that row
        # visible, but don't let it cut a sentence or become a translation target.
        self.marginal = {i for i, src in enumerate(self.sources) if src.numbers and not src.text.strip()}
        self._plans = {}

    def windows(self, cfg):
        detailed = cfg["mode"] in ("Interlinear", "Grammatical")
        key = cfg["context"], detailed
        if key not in self._plans:
            self._plans[key] = self._plan(*key)
        return self._plans[key]

    def _plan(self, context, detailed):
        """Prefer a full stop near 250 words. Never split a stored row."""
        windows = {}
        start = 0
        while start < len(self):
            if not translatable(self[start]):
                start += 1
                continue
            ends = []
            i = start
            words = estimate = 0
            while i < len(self):
                row = self[i]
                if i in self.marginal and self[start].role == "body":
                    i += 1
                    continue
                if i > start and (self[start].role != "body" or row.role != "body"
                                  or not translatable(row)):
                    break
                src = self.sources[i]
                # Conservative allowance for input, draft, revised English and JSON.
                cost = len(src.text.encode())//2 + src.words*(15 if detailed else 7) + 12
                if i > start and (words+src.words > 300 or estimate+cost > context-1550
                                  or i-start >= 144):
                    break
                words += src.words
                estimate += cost
                i += 1
                value = src.text.strip()
                if STOP.search(value) and not ABBREVIATION.search(value):
                    ends.append(i)
                    # Keep short tails in the same request when the whole
                    # remaining passage still fits the 300-word ceiling.
                    if words >= 250 and words+sum(s.words for s in self.sources[i:i+51]) > 300:
                        break
            # If the next sentence cannot fit, leave its beginning in the next
            # window. In an unpunctuated run, carry overlap as read-only context.
            while i-1 in self.marginal:
                i -= 1
            if ends and i > ends[-1] and i < len(self) and self[i].role == "body" and translatable(self[i]):
                i = ends[-1]
            if not ends or ends[-1] != i:
                ends.append(i)
            window = Window(start, i, tuple(ends))
            for idx in range(start, i):
                windows[idx] = window
            start = i
        return windows

    def upcoming(self, cfg, first, last):
        """Visible windows, then up to N more. Cached windows count toward N."""
        windows = self.windows(cfg)
        remaining = cfg["prefetch"]
        i = first
        while i < len(self) and (i <= last or remaining):
            if self[i].role == "scan":
                break
            if i not in windows:
                i += 1
                continue
            if i > last:
                remaining -= 1
            w = windows[i]
            yield w
            i = w.end

    def context(self, start, end, limit=WINDOW_WORDS):
        """Share a word budget across both edges. Never cross private or unread rows."""
        remaining = limit - sum(s.words for s in self.sources[start:end])
        if remaining <= 0 or self[start].role != "body":
            return {}
        sides = []
        for edge, step in ((start-1, -1), (end, 1)):
            words = []
            for i in range(edge, len(self) if step > 0 else -1, step):
                if i in self.marginal:
                    continue
                if self[i].role != "body" or not translatable(self[i]):
                    break
                tokens = self.sources[i].text.split()
                words.extend(tokens if step > 0 else reversed(tokens))
                if len(words) >= remaining:
                    break
            sides.append(words)
        before, after = sides
        left = min(len(before), max(remaining//2, remaining-len(after)))
        right = min(len(after), remaining-left)
        result = {}
        if left:
            result["before"] = " ".join(reversed(before[:left]))
        if right:
            result["after"] = " ".join(after[:right])
        return result

    def units(self, window):
        start = window.start
        parts = []
        for end in window.breaks:
            parts.append("\n".join(s.text for s in self.sources[start:end] if s.text.strip()))
            start = end
        return parts


def prepare(passages, meta):
    if isinstance(passages, Passages) and passages.form == meta.get("form", "Automatic"):
        return passages
    return Passages(passages, meta.get("form", "Automatic"))
