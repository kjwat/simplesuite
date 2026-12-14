"""Exercise GTK with disposable files and a loopback test Chat Completions endpoint."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time

from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from simpletranslate.app import App, Window
from simpletranslate.widgets import Gtk, GLib, Gdk, contents


class Fixture(BaseHTTPRequestHandler):
    calls = []
    omit_block = False
    gate = None
    truncate = False

    def stream(self, value, body, gate):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.end_headers()

        def event(**data):
            self.wfile.write(b"data: "+json.dumps(data).encode()+b"\r\n\r\n")
            self.wfile.flush()

        def delta(text):
            event(choices=[dict(index=0, delta=dict(content=text), finish_reason=None)])

        verify = "draft" in value
        end = len(value["source_units"])
        if verify:
            assert value["draft"] == "First line.\n\nNext reading."
            answer = dict(passage_id=value["passage_id"], language="Latin",
                          blocks=[dict(through=end, translation="Verified together.")])
            delta(json.dumps(answer))
            assert gate["review"].wait(12)
        else:
            delta('{"passage_id":"'+value["passage_id"]+'","language":"Latin","blocks":[')
            assert gate["first"].wait(12)
            delta('{"through":1,"translation":"First line."}, {"through":2,"translation":"Next')
            assert gate["draft"].wait(12)
            delta(' reading."}]}')
        truncated = verify and self.truncate
        event(choices=[dict(index=0, delta={}, finish_reason="length" if truncated else "stop")])
        event(choices=[], usage=dict(prompt_tokens=1328,
              completion_tokens=body["max_tokens"] if truncated else 50,
              completion_tokens_details=dict(reasoning_tokens=31)))
        self.wfile.write(b"data: [DONE]\n\n")


    def log_message(self, *args):
        pass

    def do_POST(self):
        assert self.path == "/v1/chat/completions"
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        system, user = [m["content"] for m in body["messages"]]
        if isinstance(user, str) and "source_units" in json.loads(user):
            assert body.get("stream") is True
            if self.gate is not None:
                self.calls.append(body)
                try:
                    self.stream(json.loads(user), body, self.gate)
                except (BrokenPipeError, ConnectionResetError):
                    pass  # Cancel closed this response while the server was paused.
                return
        if isinstance(user, list):
            assert user[1]["image_url"]["url"].startswith("data:image/png;base64,")
            answer = dict(text="Clara dies", language="Latin", script="Latin", uncertain="Check dies")
        elif "selected" in json.loads(user):
            value = json.loads(user)
            assert "example" not in system.lower()
            answer = dict(lemma="dies", meaning="day", pronunciation="di.eːs",
                          part_of_speech="noun", morphology="nominative singular",
                          syntactic_function="Subject of the clause")
        elif "draft" in json.loads(user):
            value = json.loads(user)
            assert "second-pass" in system and value["draft"] == "first reading"
            blocks = [dict(through=unit["id"], translation="test "+unit["text"].replace("\n", " "))
                      for unit in value["source_units"]]
            if self.omit_block:
                blocks.pop()
            answer = dict(language="Latin", passage_id=value["passage_id"], blocks=blocks)
        else:
            value = json.loads(user)
            assert "source_units" in value and "lines" not in value
            answer = dict(language="Latin", passage_id=value["passage_id"],
                          blocks=[dict(through=len(value["source_units"]), translation="first reading")])
        self.calls.append(body)
        data = json.dumps({"choices": [{"message": {"content": json.dumps(answer)}}],
                           "usage": {"prompt_tokens": 30, "completion_tokens": 10}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(data)


def wait(condition=lambda: False, timeout=5, required=True):
    end = time.monotonic()+timeout
    while time.monotonic() < end:
        while GLib.MainContext.default().pending():
            GLib.MainContext.default().iteration(False)
        if condition():
            return
        time.sleep(.01)
    if required:
        raise AssertionError(f"GTK timed out waiting for {condition}")


def descendants(widget):
    yield widget
    child = widget.get_first_child()
    while child:
        yield from descendants(child)
        child = child.get_next_sibling()


def find(w, cls, name=None):
    return next(c for c in descendants(w) if isinstance(c, cls) and
                (name is None or c.get_label() == name))


def modal(title):
    def get():
        return next((w for w in Gtk.Window.list_toplevels()
                     if w.get_visible() and (w.get_title() or "").startswith(title)), None)
    wait(get)
    wait(lambda: get().get_mapped())
    # Give the compositor a frame to place the transient before driving it.
    wait(timeout=.08, required=False)
    return get()


def stream_checks(win, tmp):
    # Withhold the rest of a real SSE response. No complete-response parser
    # can pass these checks by returning an entire mocked answer.
    path = tmp/"Progressive.txt"
    path.write_text("Clara dies.\n\nAltera pars.")
    before = len(Fixture.calls)
    gate = Fixture.gate = {k: threading.Event() for k in ("first", "draft", "review")}
    win.open_file(path)
    wait(lambda: len(Fixture.calls) == before+1 and "Reasoning" in win.activity.get_text())
    start = win.activity.get_text()
    wait(lambda: start != win.activity.get_text())
    assert not win.rows[0][2].get_visible()
    gate["first"].set()
    wait(lambda: win.rows[1][2].get_text() == "Next")
    doc = win.meta["id"]
    assert win.rows[0][2].get_text() == "First line."
    assert len(next(iter(win.db.cached(doc, "partial").values()))["blocks"]) == 1
    assert not win.translations and not win.db.cached(doc, "draft")
    win.jump(1)
    win.zoom(1)
    wait(lambda: win.rows[1][2].get_text() == "Next")
    win.dictionary(0, win.rows[0][1], (6, 10), 60, 10)
    wait(lambda: win.popup and not win.awaiting)
    assert "nominative" in find(win.popup, Gtk.Label).get_text()
    win.dismiss()
    assert len(Fixture.calls) == before+2  # one lookup, one translation
    win.stop.emit("clicked")
    wait(lambda: not win.flights and win.retry.get_sensitive())
    assert "cancelled" in win.notice.get_text().lower()
    assert win.rows[0][2].get_text() == "First line."
    assert "Incomplete" in win.rows[0][3].get_text()
    assert not win.rows[1][2].get_visible()
    win.open_doc(doc, 0)
    wait(lambda: not win.loading and win.paused)
    assert win.rows[0][2].get_text() == "First line."
    assert len(Fixture.calls) == before+2
    gate["draft"].set()
    Fixture.truncate = True
    win.retry.emit("clicked")
    wait(lambda: len(Fixture.calls) == before+4 and "Verifying" in win.activity.get_text())
    assert win.rows[1][2].get_text() == "Next reading."
    assert win.rows[0][2].get_text() == "First line."
    assert win.db.cached(doc, "draft") and not win.db.cached(doc, "partial")
    assert not win.db.cached(doc, "translation")
    win.toggle()
    assert not win.rows[0][2].get_visible()
    win.toggle()
    win.zoom(-1)
    gate["review"].set()
    wait(lambda: win.paused and not win.flights)
    assert "Verification error · Output-token limit" in win.notice.get_text()
    assert "finish_reason=length" in win.notice.get_text()
    assert "31 reasoning" in win.db.last_translation()
    assert win.rows[1][2].get_text() == "Next reading."
    win.open_doc(doc, 0)
    wait(lambda: not win.loading and win.paused)
    assert len(Fixture.calls) == before+4
    assert win.rows[0][2].get_text() == "First line."
    Fixture.truncate = False
    win.retry.emit("clicked")
    wait(lambda: win.translations.get(1) == "Verified together." and not win.flights)
    assert not win.rows[0][2].get_visible() and not win.rows[1][3].get_visible()
    assert len(Fixture.calls) == before+5
    assert not win.db.cached(doc, "draft") and not win.db.cached(doc, "failure")
    Fixture.gate = None
    print("OK progressive English, navigation, cancellation, restart, truncated review and Retry", flush=True)


def prefetch_checks(win):
    from simpletranslate.text import Book, Passage
    # One tall heading per viewport. The first two have the same content and
    # identity, so three positions need only two draft/verification pairs.
    rows = [Passage((f"Chapter {i}\n"*40).strip(), "heading") for i in (1, 1, 2, 3, 4, 5, 6)]
    before = len(Fixture.calls)
    doc = win.db.create(Book("Prefetch", rows))
    win.open_doc(doc, 0)
    wait(lambda: not win.loading and not win.scrolling and 2 in win.translations and not win.flights)
    for _ in range(5):
        win.prefetch()
    assert set(win.translations) == {0, 1, 2}
    assert len(Fixture.calls) == before+4
    win.jump(1)
    wait(lambda: 3 in win.translations and not win.flights)
    assert len(Fixture.calls) == before+6
    win.settings()
    settings = modal("Settings")
    find(settings, Gtk.CheckButton, "Prefetch upcoming passages").set_active(False)
    find(settings, Gtk.Button, "Apply").emit("clicked")
    wait(lambda: not win.loading and win.cfg["prefetch"] == 0)
    win.jump(4)
    wait(lambda: not win.scrolling and 4 in win.translations and not win.flights)
    assert len(Fixture.calls) == before+8 and 5 not in win.translations
    print("OK two-window lookahead, identical windows, redraw and opt-out", flush=True)


def run(tmp, url):
    for key in ("CACHE", "DATA", "CONFIG"):
        os.environ["XDG_"+key+"_HOME"] = str(tmp/key)
    app = App()
    assert app.register()
    win = Window(app)
    win.present()
    wait(lambda: win.get_mapped())
    print("Display", type(win.get_display()).__name__, flush=True)
    path = tmp/"Liber.txt"
    path.write_text("\n\n".join(f"Clara dies {i}." for i in range(80)))
    win.open_file(path)
    wait(lambda: len(win.ps) == 80)
    win.session_keys[url] = ""
    win.configure(dict(win.cfg, enabled=True, endpoint=url, prefetch=2))
    wait(lambda: all(i in win.translations for i in range(3)))
    assert len(Fixture.calls) < 30
    for i in range(3):
        box, source, english, marker = win.rows[i]
        wait(lambda: english.get_height() > 0)
        assert source.get_next_sibling() == english
        assert english.get_text() == "test " + source.get_text() == f"test Clara dies {i}."
        assert english.compute_bounds(box)[1].get_y() >= source.get_height()
        assert source.get_width() == english.get_width() <= win.cfg["measure"] * win.cfg["size"]
    win.jump(1)
    win.mark()
    win.annotate()
    note = modal("Passage note")
    find(note, Gtk.TextView).get_buffer().set_text("A note")
    find(note, Gtk.Button, "Save").emit("clicked")
    assert win.db.read(win.meta["id"])[1][1].note == "A note"
    win.dictionary(1, win.rows[1][1], (6, 10), 60, 10)
    wait(lambda: win.popup and not win.awaiting)
    header = find(win.popup, Gtk.Label)
    wait(lambda: header.get_width() > 0 and "nominative singular" in header.get_text())
    assert header.get_text().split() == "dies di.eːs · noun · nominative singular".split()
    assert header.get_layout().get_line_count() == 1
    texts = [w.get_text() for w in descendants(win.popup) if isinstance(w, Gtk.Label)]
    assert "day" in texts and "Illustrative examples" not in texts
    assert "Subject of the clause" in texts and "Syntax in this passage" in texts
    assert "Part of speech" not in texts and "Morphology" not in texts
    assert win.db.cached(win.meta["id"], "analysis")
    win.dismiss()
    count = len(Fixture.calls)
    win.dictionary(1, win.rows[1][1], (6, 10), 60, 10)
    wait(lambda: not win.awaiting)
    assert len(Fixture.calls) == count
    win.dismiss()
    win.toggle()
    assert not win.rows[1][2].get_visible()
    win.toggle()
    # The nested compositor may constrain a window to an 800 px output.
    win.cfg["measure"] = 30
    win.zoom(1)
    win.set_default_size(1260, 760)
    wait(lambda: win.rows[1][2].get_width() == win.cfg["size"] * win.cfg["measure"])
    assert win.rows[1][1].get_width() == win.rows[1][2].get_width()
    win.cfg["measure"] = 40
    win.set_default_size(720, 750)
    win.render(1)
    wait(lambda: 0 < win.rows[1][2].get_width() == win.reader.get_width() - 2 * win.cfg["margin"] < 800)
    assert win.rows[1][1].get_width() == win.rows[1][2].get_width()
    win.jump(65)
    wait(lambda: 65 in win.translations)
    win.browse("Search")
    search = modal("Search")
    find(search, Gtk.SearchEntry).set_text("dies 72")
    wait(lambda: any(isinstance(w, Gtk.Label) and "dies 72" in w.get_text()
                     for w in descendants(search)))
    search.close()
    win.settings()
    settings = modal("Settings")
    find(settings, Gtk.Button, "Apply").emit("clicked")
    wait(lambda: not settings.get_visible())
    win.new_text("New text")
    modal("New text").close()
    win.metadata()
    modal("Document details").close()
    verse = tmp/"Verse.txt"
    verse.write_text("illa novat formas, donec sua membra teneri 260\n\n"
                     "sentit et in partes diversas bracchia tendi.")
    before = len(Fixture.calls)
    win.open_file(verse)
    wait(lambda: len(win.ps) == 2 and len(win.translations) == 2)
    assert not win.rows[0][2].get_visible()
    assert win.rows[0][1].get_text().endswith("260")
    assert win.rows[1][2].get_text().startswith("test illa novat")
    assert "260" not in win.rows[1][2].get_text()
    assert len(win.db.cached(win.meta["id"], "translation")) == 1
    assert len(Fixture.calls) == before + 2
    win.open_doc(win.meta["id"], 1)
    wait(lambda: not win.loading and win.index == 1 and len(win.translations) == 2)
    assert len(Fixture.calls) == before + 2
    # A failed check should pause and keep displaying the draft.
    recovery = tmp/"Recovery.txt"
    recovery.write_text("Clara dies.\n\nPrima pars,\n\naltera pars.")
    Fixture.omit_block = True
    before = len(Fixture.calls)
    win.open_file(recovery)
    wait(lambda: win.retry.get_visible() and not win.awaiting)
    assert "covered 1 of 2" in win.notice.get_text()
    assert not win.translations
    assert "Verification error" in win.notice.get_text()
    assert win.rows[2][2].get_text() == "first reading"
    assert "unverified" in win.rows[2][3].get_text()
    assert not win.db.cached(win.meta["id"], "translation")
    assert len(win.db.cached(win.meta["id"], "draft")) == 1
    win.prefetch()
    assert not win.awaiting and len(Fixture.calls) == before + 2
    Fixture.omit_block = False
    win.retry.emit("clicked")
    wait(lambda: len(win.translations) == 3 and not win.awaiting)
    assert win.translations == {0: "test Clara dies.", 1: "", 2: "test Prima pars, altera pars."}
    assert len(Fixture.calls) == before + 3 and not win.retry.get_visible()
    assert len(win.db.cached(win.meta["id"], "translation")) == 1
    assert not win.db.cached(win.meta["id"], "draft")
    stream_checks(win, tmp)
    image = tmp/"scan.png"
    img = Image.new("RGB", (920, 240), "white")
    ImageDraw.Draw(img).text((40, 50), "The sun is shining brightly.", "black",
                             font=ImageFont.truetype("DejaVuSerif.ttf", 52))
    img.save(image)
    win.crop(str(image))
    crop = modal("Select a region")
    wait(timeout=.15, required=False)
    find(crop, Gtk.Button, "Read region").emit("clicked")
    page = modal("Interpret image")
    edit = find(page, Gtk.TextView)
    wait(lambda: "shining brightly" in contents(edit))
    find(page, Gtk.Button, "Use Vision…").emit("clicked")
    ask = modal("Use Vision")
    find(ask, Gtk.Button, "Use Vision").emit("clicked")
    wait(lambda: contents(edit) == "Clara dies")
    edit.get_buffer().set_text("Clara dies!")
    find(page, Gtk.Button, "Read corrected text").emit("clicked")
    wait(lambda: win.translations.get(0) == "test Clara dies!")
    win.image_box.set_expanded(True)
    wait(lambda: win.picture.get_paintable() is not None)
    img = img.crop((0, 0, 900, 200))
    img.save(image)
    win.get_clipboard().set(Gdk.Texture.new_from_filename(str(image)))
    win.paste()
    page = modal("Interpret image")
    wait(lambda: bool(contents(find(page, Gtk.TextView))))
    page.close()
    win.get_clipboard().set("Text from the clipboard")
    win.paste()
    pasted = modal("New text")
    assert contents(find(pasted, Gtk.TextView)) == "Text from the clipboard"
    pasted.close()
    prefetch_checks(win)
    win.close()
    print("OK GTK, translation, cache, dictionary, search, notes, navigation, crop, OCR,"
          " vision, correction, image comparison and clipboard", flush=True)


if __name__ == "__main__":
    errors = []
    def report(*args):
        errors.append(args)
        sys.__excepthook__(*args)
    sys.excepthook = report
    with tempfile.TemporaryDirectory() as tmp, ThreadingHTTPServer(("127.0.0.1", 0), Fixture) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        run(Path(tmp), f"http://127.0.0.1:{server.server_port}/v1")
        server.shutdown()
    assert not errors
