"""Local imports, editable recognition and screen-region selection."""
import io
from pathlib import Path
import tempfile

from gi.repository import Gio
from PIL import Image

from . import api, capture, importers, ocr
from .settings import xdg
from .text import Book, paragraphs, segment
from .widgets import (Gtk, Gdk, GLib, button, buttons, column, confirm, contents, dialog,
                      editor, label, row, scroll)


class Inputs:
    def choose(self, scans=False):
        picker = Gtk.FileDialog(title="Open as scans" if scans else "Open document")
        filters = Gio.ListStore.new(Gtk.FileFilter)
        filt = Gtk.FileFilter()
        filt.set_name("Books, text and images")
        for ext in importers.EXTENSIONS:
            filt.add_suffix(ext[1:])
        filters.append(filt)
        all_files = Gtk.FileFilter()
        all_files.set_name("All files")
        all_files.add_pattern("*")
        filters.append(all_files)
        picker.set_filters(filters)

        def opened(dialog, result):
            try:
                self.open_file(dialog.open_finish(result).get_path(), scans)
            except GLib.Error as exc:
                if not exc.matches(Gtk.dialog_error_quark(), Gtk.DialogError.DISMISSED):
                    self.status(exc.message)
        picker.open(self, None, opened)

    def open_file(self, name, scans=False):
        if not name:
            self.status("Choose a local file.")
            return
        path = Path(name)
        cfg = self.cfg
        self.status("Importing "+path.name+"…")

        def work():
            identity = self.db.fingerprint(path, cfg, scans)
            existing = self.db.imported(identity)
            if existing:
                return existing
            book = importers.parse(path, cfg["length"], cfg["alignment"], scans)
            return self.db.create(book, path, identity)
        self.workers.submit(work, lambda doc: self.open_doc(doc, review=True), self.status)

    def paste(self):
        clipboard = self.get_clipboard()
        def received(cb, result, image):
            try:
                if image:
                    self.paste_image(cb.read_texture_finish(result))
                else:
                    self.new_text(cb.read_text_finish(result) or "")
            except GLib.Error as exc:
                self.status(exc.message)
        formats = clipboard.get_formats()
        if any(t.is_a(Gdk.Texture) for t in formats.get_gtypes()) or any(
                mime.startswith("image/") for mime in formats.get_mime_types()):
            clipboard.read_texture_async(None, received, True)
        else:
            clipboard.read_text_async(None, received, False)

    def paste_image(self, texture):
        if texture:
            self.import_image(texture.save_to_png_bytes().get_data(), "Clipboard image")

    def import_image(self, data, title):
        cfg = self.cfg
        def work():
            with tempfile.NamedTemporaryFile(suffix=".png", dir=xdg("CACHE", ".cache")) as tmp:
                tmp.write(data)
                tmp.flush()
                path = Path(tmp.name)
                book = importers.parse(path)
                book.title = title
                identity = self.db.fingerprint(path, cfg)
                return self.db.imported(identity) or self.db.create(book, path, identity)
        self.workers.submit(work, lambda doc: self.open_doc(doc, review=True), self.status)

    def drop(self, target, item, x, y):
        if isinstance(item, Gdk.FileList):
            for file in item.get_files():
                self.open_file(file.get_path())
        elif isinstance(item, Gdk.Texture):
            self.paste_image(item)
        elif isinstance(item, str):
            self.new_text(item)
        else:
            return False
        return True

    def new_text(self, value=""):
        win, box = dialog(self, "New text", 640, 520)
        title = Gtk.Entry(placeholder_text="Title")
        box.append(title)
        edit = editor(value)
        box.append(scroll(edit))
        box.append(label(self.disclosure(), "dim-label"))

        def accept():
            text = contents(edit)
            if not text.strip():
                edit.grab_focus()
                return
            cfg = self.cfg
            name = title.get_text().strip() or text.strip().splitlines()[0][:60]
            win.close()
            def work():
                ps = list(segment(paragraphs(text), cfg["length"], cfg["alignment"]))
                identity = self.db.fingerprint(text, cfg)
                return self.db.imported(identity) or self.db.create(Book(name, ps), fingerprint=identity)
            self.workers.submit(work, self.open_doc, self.status)
        buttons(box, win, "Read", accept)
        win.present()
        edit.grab_focus()

    def screenshot(self):
        self.status("Select a region in the screenshot tool.")
        try:
            capture.capture(self.crop, self.status)
        except GLib.Error as exc:
            self.status(exc.message)

    def crop(self, path):
        # Some portals only offer a full-screen image. Always allow a local crop.
        win, box = dialog(self, "Select a region", 940, 640)
        tex = Gdk.Texture.new_from_filename(path)
        view = Gtk.Overlay(vexpand=True)
        view.set_child(Gtk.Picture(paintable=tex, content_fit=Gtk.ContentFit.CONTAIN, can_shrink=True))
        outline = Gtk.Frame(halign=Gtk.Align.START, valign=Gtk.Align.START, visible=False)
        outline.add_css_class("crop")
        view.add_overlay(outline)
        region = {}

        def begin(gesture, x, y):
            width, height = view.get_width(), view.get_height()
            scale = min(width/tex.get_width(), height/tex.get_height())
            region.update(x=x, y=y, scale=scale, ox=(width-scale*tex.get_width())/2,
                          oy=(height-scale*tex.get_height())/2)

        def move(gesture, dx, dy):
            x, y = region["x"], region["y"]
            scale = region["scale"]
            a, c = sorted(max(0, min(tex.get_width(), round((v-region["ox"])/scale)))
                          for v in (x, x+dx))
            b, d = sorted(max(0, min(tex.get_height(), round((v-region["oy"])/scale)))
                          for v in (y, y+dy))
            region["rect"] = (a, b, c, d)
            outline.set_margin_start(round(region["ox"]+a*scale))
            outline.set_margin_top(round(region["oy"]+b*scale))
            outline.set_size_request(round((c-a)*scale), round((d-b)*scale))
            outline.set_visible(True)

        def accept():
            rect = region.get("rect", (0, 0, tex.get_width(), tex.get_height()))
            if rect[2]-rect[0] < 2 or rect[3]-rect[1] < 2:
                return
            with Image.open(path) as image:
                buf = io.BytesIO()
                image.crop(rect).save(buf, "PNG")
            win.close()
            self.import_image(buf.getvalue(), "Screen capture")
        view.set_cursor_from_name("crosshair")
        drag = Gtk.GestureDrag()
        drag.connect("drag-begin", begin)
        drag.connect("drag-update", move)
        view.add_controller(drag)
        box.append(view)
        box.append(label("Drag to crop, or keep the whole capture. Only this region enters the library."))
        buttons(box, win, "Read region", accept)
        win.present()

    def show_image(self, p):
        name = self.meta["file"]
        show = bool(p.page and Path(name).suffix in importers.IMAGES | {".pdf"})
        self.image_box.set_visible(show)
        if not show or not self.image_box.get_expanded():
            return
        path = self.db.files/name
        token = (name, p.page)
        if token == self.preview:
            return
        self.preview = token
        self.picture.set_paintable(None)

        def loaded(data):
            if token == self.preview:
                self.picture.set_paintable(Gdk.Texture.new_from_bytes(GLib.Bytes.new(data)))
        self.workers.submit(lambda: ocr.page_image(path, p.page), loaded, self.status)

    def interpret(self, i):
        self.jump(i)
        p = self.ps[i]
        meta, cfg, ps = self.meta, self.cfg, self.ps
        win, box = dialog(self, f"Interpret image  ·  Page {p.page}", 1000, 680)
        bar = row()
        lang = Gtk.Entry(text=cfg["ocr"], max_width_chars=14)
        lang.set_tooltip_text("Tesseract language packs, for example ita or fra+lat")
        bar.append(label("OCR languages"))
        bar.append(lang)
        local = button("Read locally", lambda: run_local())
        vision = button("Use Vision…", lambda: run_vision())
        bar.append(local)
        bar.append(vision)
        box.append(bar)
        split = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL, vexpand=True, position=455)
        picture = Gtk.Picture(can_shrink=True, content_fit=Gtk.ContentFit.CONTAIN)
        viewport = Gtk.ScrolledWindow(hexpand=True, vexpand=True)
        viewport.set_child(picture)
        split.set_start_child(viewport)
        zoom = Gtk.ToggleButton(label="Full size")
        zoom.connect("toggled", lambda w: picture.set_can_shrink(not w.get_active()))
        bar.append(zoom)
        edit = editor("")
        split.set_end_child(scroll(edit))
        box.append(split)
        info = label("Opening original…")
        box.append(info)
        box.append(label(self.disclosure(), "dim-label"))
        state = {"png": None, "language": "", "uncertain": ""}
        path = self.db.files/meta["file"]

        def busy(on):
            for w in (local, vision, edit, ok):
                w.set_sensitive(not on)

        def failure(message):
            busy(False)
            info.set_text(message)

        def result(answer):
            busy(False)
            edit.get_buffer().set_text(answer["text"])
            state.update(language=answer.get("language", ""), uncertain=answer.get("uncertain", ""))
            info.set_text("   ·   ".join(filter(None, [state["language"] or "Language unknown",
                                                      answer["script"]+" script", state["uncertain"]])))

        def run_local():
            if not state["png"]:
                return
            code = lang.get_text()
            busy(True)
            info.set_text("Recognizing locally with Tesseract…")
            self.workers.submit(lambda: ocr.recognize(state["png"], code), result, failure)

        def run_vision():
            if not state["png"]:
                return
            def send():
                busy(True)
                info.set_text("Reading with "+cfg["vision"]+"…")
                job = api.task(cfg, meta, ps, i, png=state["png"])
                self.request(job, result, failure, True)
            confirm(win, "Send this page image and document metadata to "+cfg["endpoint"]+
                    " for transcription? Cached readings are reused.", "Use Vision", send)

        def loaded(data):
            if not win.get_visible():
                return
            state["png"] = data
            picture.set_paintable(Gdk.Texture.new_from_bytes(GLib.Bytes.new(data)))
            run_local()

        def accept():
            parts = list(segment(paragraphs(contents(edit)), cfg["length"], cfg["alignment"]))
            if not parts:
                info.set_text("Enter text or try a different recognition method.")
                return
            parts[0].warning = state["uncertain"]
            self.db.transcribe(meta["id"], p, parts, state["language"])
            win.close()
            self.open_doc(meta["id"], i)
        ok = buttons(box, win, "Read corrected text", accept)
        busy(True)
        win.present()
        self.workers.submit(lambda: ocr.page_image(path, p.page), loaded, failure)
