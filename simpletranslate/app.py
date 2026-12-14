"""Native GTK4 application window and command routing."""
from . import api, settings
from .widgets import (Gdk, GLib, Gtk, Workers, button, column, label, pad, row,
                      scroll, short)
from gi.repository import Gio
from .dialogs import Dialogs
from .inputs import Inputs
from .library import Library
from .reading import Reading, ReadingColumn
from .text import identify

APP_ID = "org.simplesuite.Simpletranslate"
CSS = b"""
headerbar { min-height: 38px; }
headerbar button { min-height: 26px; min-width: 26px; }
.paper { background-color: @theme_base_color; color: @theme_text_color; }
.english { opacity: 0.76; }
.status { font-size: 0.91em; }
.title-3 { font-weight: bold; font-size: 1.15em; }
.heading { font-weight: bold; }
.crop { border: 2px solid #555; background-color: rgba(100,100,100,0.25); }
.intro { font-family: serif; font-size: 2em; }
"""


class Window(Gtk.ApplicationWindow, Reading, Inputs, Dialogs):
    def __init__(self, app):
        super().__init__(application=app, title="SimpleTranslate")
        self.set_default_size(875, 800)
        self.db = Library()
        self.client = api.Client(self.db)
        self.cfg = settings.load()
        self.workers, self.api_queue = Workers(2), Workers(self.cfg["concurrency"])
        self.ready = self.paused = self.scrolling = self.loading = False
        self.index = self.epoch = self.serial = self.key_serial = 0
        self.secret = self.detected = ""
        self.meta, self.rows, self.awaiting = {}, {}, {}
        self.ps, self.cached, self.translations = [], {}, {}
        self.drafts, self.partials, self.failures = {}, {}, {}
        self.jobs, self.previews, self.flights = {}, {}, {}
        self.wanted, self.pulse = [], 0
        self.retries = set()
        self.popup = self.preview = None
        self.session_keys = {}
        css = Gtk.CssProvider()
        css.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_display(self.get_display(), css,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.set_icon_name(APP_ID)
        root = column()
        self.set_child(root)
        self.header()
        self.image_box = Gtk.Expander(label="Original page", visible=False)
        self.picture = Gtk.Picture(can_shrink=True, content_fit=Gtk.ContentFit.CONTAIN)
        self.picture.set_size_request(-1, 240)
        preview = Gtk.ScrolledWindow(min_content_height=240, max_content_height=240)
        preview.set_child(self.picture)
        comparison = column(2)
        full = Gtk.ToggleButton(label="Full size", halign=Gtk.Align.END)
        full.connect("toggled", lambda w: self.picture.set_can_shrink(not w.get_active()))
        comparison.append(full)
        comparison.append(preview)
        self.image_box.set_child(comparison)
        self.image_box.connect("notify::expanded", lambda *_: self.show_image(
            self.ps[self.index]) if self.ps else None)
        root.append(self.image_box)
        self.stack = Gtk.Stack(vexpand=True)
        root.append(self.stack)
        empty = column(17)
        empty.set_valign(Gtk.Align.CENTER)
        empty.set_halign(Gtk.Align.CENTER)
        for text, style in [("SimpleTranslate", "intro"),
                            ("Open a book, paste a passage or capture a page.", "dim-label")]:
            w = label(text, style)
            w.set_halign(Gtk.Align.CENTER)
            empty.append(w)
        actions = row(10)
        actions.set_halign(Gtk.Align.CENTER)
        for name, action in [("Open", self.choose), ("Paste", self.paste),
                             ("Capture", self.screenshot), ("Library", self.browse)]:
            actions.append(button(name, action))
        empty.append(actions)
        self.stack.add_named(empty, "empty")
        self.paper = column()
        self.paper.set_margin_top(30)
        self.paper.set_margin_bottom(52)
        self.page = Gtk.Box(halign=Gtk.Align.CENTER)
        self.column_layout = ReadingColumn()
        self.page.set_layout_manager(self.column_layout)
        self.page.append(self.paper)
        self.reader = scroll(self.page)
        self.reader.add_css_class("paper")
        self.adjustment = self.reader.get_vadjustment()
        self.adjustment.connect("value-changed", self.on_scroll)
        self.stack.add_named(self.reader, "reader")
        root.append(Gtk.Separator())
        footer = pad(row(4), 5)
        footer.add_css_class("status")
        root.append(footer)
        self.spinner = Gtk.Spinner()
        footer.append(self.spinner)
        self.activity = Gtk.Label(visible=False)
        self.activity.set_tooltip_text("Time before English appears includes the network, reasoning "
                                       "and structured fields. The provider does not time these separately.")
        footer.append(self.activity)
        self.stop = button("Cancel translation and verification", self.cancel_translation,
                           "process-stop-symbolic")
        self.stop.set_visible(False)
        footer.append(self.stop)
        self.notice = short("")
        footer.append(self.notice)
        self.retry = button("Retry", self.resume)
        self.retry.set_visible(False)
        footer.append(self.retry)
        footer.append(button("Settings (Ctrl+,)", self.settings, "emblem-system-symbolic"))
        self.location = Gtk.Label()
        self.location.set_ellipsize(3)
        self.location.set_max_width_chars(38)
        footer.append(self.location)
        footer.append(button("Previous passage", lambda: self.jump(self.index-1), "go-previous-symbolic"))
        self.progress = button("–", self.goto)
        self.progress.add_css_class("flat")
        footer.append(self.progress)
        footer.append(button("Next passage", lambda: self.jump(self.index+1), "go-next-symbolic"))
        drop = Gtk.DropTarget(actions=Gdk.DragAction.COPY)
        drop.set_gtypes([Gdk.FileList, Gdk.Texture, str])
        drop.connect("drop", self.drop)
        self.add_controller(drop)
        self.connect("close-request", self.shutdown)
        self.configure(self.cfg)

    def header(self):
        header = Gtk.HeaderBar()
        self.title = short("SimpleTranslate")
        self.title.set_hexpand(False)
        self.title.set_max_width_chars(38)
        self.title.add_css_class("heading")
        header.set_title_widget(self.title)
        self.set_titlebar(header)
        header.pack_start(button("Open (Ctrl+O)", self.choose, "document-open-symbolic"))
        header.pack_start(button("Library", self.browse, "folder-symbolic"))
        header.pack_start(button("Contents", lambda: self.browse("Contents"), "view-list-symbolic"))
        header.pack_start(button("Capture region (Ctrl+Shift+S)", self.screenshot, "camera-photo-symbolic"))
        menu = Gio.Menu()
        menu_button = Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu)
        header.pack_end(menu_button)
        header.pack_end(button("Find (Ctrl+F)", lambda: self.browse("Search"), "edit-find-symbolic"))
        self.bookmark = button("Bookmark (Ctrl+B)", self.mark, "bookmark-new-symbolic")
        header.pack_end(self.bookmark)
        self.eye = button("Toggle translation (Ctrl+T)", self.toggle, "view-reveal-symbolic")
        header.pack_end(self.eye)

        def action(name, callback, *shortcuts):
            a = Gio.SimpleAction.new(name, None)
            a.connect("activate", lambda *_: callback())
            self.add_action(a)
            if shortcuts:
                self.get_application().set_accels_for_action("win."+name, list(shortcuts))
            return "win."+name
        action("open", self.choose, "<Ctrl>o")
        action("bookmark", self.mark, "<Ctrl>b")
        action("search", lambda: self.browse("Search"), "<Ctrl>f")
        action("capture", self.screenshot, "<Ctrl><Shift>s")
        action("dismiss", self.dismiss, "Escape")
        action("next", lambda: self.jump(self.index+1), "Page_Down")
        action("previous", lambda: self.jump(self.index-1), "Page_Up")
        action("bigger", lambda: self.zoom(1), "<Ctrl>plus", "<Ctrl>equal", "<Ctrl>KP_Add")
        action("smaller", lambda: self.zoom(-1), "<Ctrl>minus", "<Ctrl>KP_Subtract")
        groups = [
            [("New text…", "new", self.new_text), ("Paste", "paste", self.paste, "<Ctrl>v"),
             ("Open PDF as scans…", "scans", lambda: self.choose(True))],
            [("Document details & language…", "details", self.metadata),
             ("Correct original…", "correct", lambda: self.annotate(True)),
             ("Add or edit note…", "note", self.annotate),
             ("Bookmarks & notes", "marks", lambda: self.browse("Bookmarks & notes")),
             ("Previous chapter", "prevchapter", lambda: self.chapter(-1), "<Alt>Left"),
             ("Next chapter", "nextchapter", lambda: self.chapter(1), "<Alt>Right"),
             ("Go to passage…", "goto", self.goto, "<Ctrl>g")],
            [("Toggle translation", "toggle", self.toggle, "<Ctrl>t"),
             ("Retranslate document…", "retranslate", self.retranslate),
             ("Export bilingual text…", "export", self.export),
             ("Remove from library…", "remove", self.remove)],
            [("Fullscreen", "fullscreen", self.fullscreen_toggle, "F11"),
             ("Settings…", "settings", self.settings, "<Ctrl>comma")]]
        for group in groups:
            section = Gio.Menu()
            for name, *args in group:
                section.append(name, action(*args))
            menu.append_section(None, section)

    def fullscreen_toggle(self):
        if self.is_fullscreen():
            self.unfullscreen()
        else:
            self.fullscreen()

    def status(self, text):
        text = text or self.disclosure()
        self.notice.set_text(text.replace("\n", " "))
        self.notice.set_tooltip_text(text)

    def configure(self, cfg, new_key=None):
        self.cfg = cfg
        self.key_serial += 1
        serial = self.key_serial
        endpoint = cfg["endpoint"]
        self.ready = not cfg["enabled"]
        self.secret = ""
        self.api_queue.limit = cfg["concurrency"]
        self.eye.set_icon_name("view-reveal-symbolic" if cfg["visible"] else "view-conceal-symbolic")
        gtk = Gtk.Settings.get_default()
        if cfg["theme"] == "System":
            gtk.reset_property("gtk-application-prefer-dark-theme")
        else:
            gtk.set_property("gtk-application-prefer-dark-theme", cfg["theme"] == "Dark")
        self.status("")
        if self.ps:
            self.open_doc(self.meta["id"], self.index)

        def ready(key, message=""):
            if serial == self.key_serial:
                self.ready = True
                self.secret = key
                self.session_keys[endpoint] = key
                if message:
                    self.status(message)
                self.prefetch()

        def access():
            if new_key is not None:
                settings.keyring(endpoint, new_key)
                return new_key
            return settings.keyring(endpoint)
        if new_key is None and endpoint in self.session_keys:
            ready(self.session_keys[endpoint])
        elif new_key is not None or cfg["enabled"]:
            self.workers.submit(access, ready, lambda error: ready(
                new_key or "", "Keyring unavailable. Using session credentials only. "+error))

    def open_doc(self, doc, position=None, review=False):
        self.serial += 1
        self.loading = True
        self.retries.clear()
        serial = self.serial
        self.epoch += 1
        self.api_queue.pending.clear()
        self.awaiting.clear()
        self.wanted = []
        self.update_activity()
        def work():
            meta, ps = self.db.read(doc)
            ps.windows(self.cfg)
            cached = [self.db.cached(doc, kind) for kind in ("translation", "draft", "partial", "failure")]
            hint = meta["language"] or identify(" ".join(p.text for p in ps[:12]))[0]
            return meta, ps, cached, hint

        def failed(message):
            if self.serial == serial:
                self.loading = False
                self.status(message)

        def loaded(data):
            if self.serial != serial:
                return
            self.loading = False
            self.meta, self.ps, cached, self.detected = data
            self.cached, self.drafts, self.partials, self.failures = cached
            self.translations = {}
            self.paused = False
            self.retry.set_visible(False)
            self.status("")
            self.render(self.meta["position"] if position is None else position)
            if review and self.ps[self.index].role == "scan":
                self.interpret(self.index)
        self.workers.submit(work, loaded, failed)

    def zoom(self, delta):
        self.cfg["size"] = min(52, max(11, self.cfg["size"]+delta))
        settings.save(self.cfg)
        if self.ps:
            self.render(self.index)

    def toggle(self):
        self.cfg["visible"] = not self.cfg["visible"]
        settings.save(self.cfg)
        self.eye.set_icon_name("view-reveal-symbolic" if self.cfg["visible"] else "view-conceal-symbolic")
        for i in self.rows:
            self.refresh(i)
        if self.cfg["visible"]:
            self.prefetch()
        else:
            self.wanted = []
            self.update_activity()
        if self.ps:
            self.align(self.index)

    def shutdown(self, *_):
        self.dismiss()
        if self.pulse:
            GLib.source_remove(self.pulse)
        for flight in self.flights.values():
            flight.cancel.cancel()
        self.workers.stop()
        self.api_queue.stop()
        return False


class App(Gtk.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_OPEN)

    def do_activate(self):
        win = self.get_active_window()
        if not win:
            win = Window(self)
            docs = win.db.documents()
            if docs:
                win.open_doc(docs[0]["id"])
        win.present()

    def do_open(self, files, count, hint):
        win = self.get_active_window() or Window(self)
        win.present()
        for file in files:
            win.open_file(file.get_path())
