"""Reading preferences, metadata, library and navigation."""
from pathlib import Path

from . import api, library, settings
from .widgets import (Gtk, GLib, button, buttons, clear, column, combo, confirm, contents,
                      dialog, editor, label, pad, row, scroll, selected, short, spin)


class Dialogs:
    def disclosure(self):
        if not self.cfg["enabled"]:
            return "API off  ·  Documents and OCR stay local. Enable translation in Settings."
        mode = "Translation and verification" if self.cfg["verify"] else "Translation"
        return mode+" · Text and context go to "+self.cfg["endpoint"]+". Vision sends confirmed images."

    def settings(self):
        win, box = dialog(self, "Settings", 610, 650)
        tabs = Gtk.Notebook(vexpand=True)
        box.append(tabs)
        cfg = self.cfg.copy()
        fields = {}

        def tab(title):
            nonlocal panel
            panel = pad(column(12), 14)
            tabs.append_page(scroll(panel), Gtk.Label(label=title))

        def add(name, key, options=None):
            value = cfg[key]
            line = row(12)
            line.append(short(name))
            if isinstance(options, list):
                w = combo(options, value)
            elif isinstance(options, tuple):
                w = spin(value, *options)
            elif isinstance(value, bool):
                w = Gtk.Switch(active=value, valign=Gtk.Align.CENTER)
            else:
                w = Gtk.Entry(text=value, width_chars=28)
            fields[key] = w
            line.append(w)
            panel.append(line)
            return w

        panel = None
        tab("Reading")
        add("Theme", "theme", ["System", "Light", "Dark"])
        add("Font", "family", ["Serif", "Sans"])
        add("Serif family", "serif")
        add("Sans family", "sans")
        add("Size (pixels)", "size", (11, 52, 1))
        add("Line spacing", "spacing", (1, 2.5, .05))
        add("Minimum side margins", "margin", (8, 180, 4))
        add("Maximum column width (em)", "measure", (20, 80, 1))
        add("Translation mode", "mode", list(api.MODES))
        panel.append(label("New imports and transcriptions", "heading"))
        add("Align by", "alignment", ["Paragraphs", "Lines"])
        add("Max. passage characters", "length", (100, 6000, 50))
        add("Tesseract languages", "ocr")
        languages = label("Reading installed languages…", "dim-label")
        panel.append(languages)
        from .ocr import packs
        self.workers.submit(packs, lambda values: languages.set_text(
            "Installed packs (join with +)  ·  "+", ".join(values)), languages.set_text)
        tab("API")
        panel.append(label("Translation sends source text, context and metadata. Optional verification "
                           "sends the draft and source in a second billable request. Word lookups send context. "
                           "Vision asks separately before sending a page. HTTP is unencrypted."))
        add("Enable API requests", "enabled")
        add("Base URL", "endpoint")
        secret = Gtk.PasswordEntry(show_peek_icon=True, placeholder_text="New API key (optional)")
        panel.append(secret)
        forget = Gtk.CheckButton(label="Forget this endpoint’s saved key")
        panel.append(forget)
        panel.append(label("Leave blank to use the endpoint’s keyring entry or a keyless local server. "
                           "If the keyring is unavailable, new keys last for this session.", "dim-label"))
        add("Translation model", "translation")
        check = add("Second-pass verification", "verify")
        reviewer = add("Verification model", "verification")
        reviewer.set_placeholder_text("Same as translation")
        reviewer.set_sensitive(check.get_active())
        check.connect("notify::active", lambda w, *_: reviewer.set_sensitive(w.get_active()))
        add("Analysis model", "analysis")
        add("Vision model", "vision")
        add("Context (approx. tokens)", "context", (2048, 1000000, 512))
        add("Output tokens per translation or verification", "output_tokens", (256, 128000, 256))
        panel.append(label("Includes reasoning. The model limit and space left in Context can "
                           "lower the amount sent. Larger budgets reserve more of your spending limit.",
                           "dim-label"))
        ahead = Gtk.CheckButton(label="Prefetch upcoming passages", active=bool(cfg["prefetch"]))
        panel.append(ahead)
        count = add("Passages ahead", "prefetch", (1, 24, 1))
        count.set_value(cfg["prefetch"] or settings.DEFAULTS["prefetch"])
        count.set_sensitive(ahead.get_active())
        ahead.connect("toggled", lambda w: count.set_sensitive(w.get_active()))
        add("Concurrent requests", "concurrency", (1, 8, 1))
        panel.append(label("Each passage ahead is a whole translation window and can cost two "
                           "requests with verification on. Turn prefetch off to translate only "
                           "the reading area.", "dim-label"))
        tab("Usage")
        inputs, outputs, cost, approx = self.db.totals()
        panel.append(label(f"{inputs:,.0f} input tokens    ·    {outputs:,.0f} output tokens"))
        panel.append(label(f"Estimated spend   ${cost:.6f}    ·    {approx:.0f} estimated token counts"))
        if details := self.db.last_translation():
            panel.append(label("Last translation request", "heading"))
            info = label(details)
            info.set_selectable(True)
            panel.append(info)
        panel.append(label("Enter USD prices per million tokens. Rates apply to future requests "
                           "across all models. Zero disables pricing or the limit."))
        add("Input USD / million", "input_price", (0, 10000, .001))
        add("Output USD / million", "output_price", (0, 10000, .001))
        add("Lifetime limit (USD)", "limit", (0, 1000000, .01))
        panel.append(label("The limit uses estimates and reserves space for replies. Provider "
                           "billing, tokenization, image costs and failed requests may differ.", "dim-label"))
        error = label("")
        box.append(error)

        def accept():
            for key, widget in fields.items():
                if isinstance(widget, Gtk.Switch):
                    value = widget.get_active()
                elif isinstance(widget, Gtk.DropDown):
                    value = selected(widget)
                elif isinstance(widget, Gtk.SpinButton):
                    widget.update()
                    value = type(cfg[key])(widget.get_value())
                else:
                    value = widget.get_text().strip()
                cfg[key] = value
            if not ahead.get_active():
                cfg["prefetch"] = 0
            cfg["endpoint"] = cfg["endpoint"].rstrip("/")
            if not cfg["serif"] or not cfg["sans"]:
                error.set_text("Specify both typeface families.")
                return
            try:
                settings.save(cfg)
            except (ValueError, OSError) as exc:
                error.set_text(str(exc))
                return
            new = "" if forget.get_active() else secret.get_text().strip() or None
            self.configure(cfg, new)
            win.close()
        buttons(box, win, "Apply", accept)
        win.present()

    def metadata(self):
        if not self.ps:
            return
        win, box = dialog(self, "Document details", 470, -1)
        fields = []
        for title, key in [("Title", "title"), ("Author", "author"),
                           ("Period or literary register", "period"), ("Language override", "override")]:
            box.append(label(title))
            entry = Gtk.Entry(text=self.meta[key])
            box.append(entry)
            fields.append(entry)
        fields[-1].set_placeholder_text("Automatic, or e.g. Medieval Italian")
        box.append(label("Text form"))
        form = combo(["Automatic", "Poetry", "Prose"], self.meta["form"])
        box.append(form)
        box.append(label("Poetry reads across line breaks and keeps the original lineation.", "dim-label"))
        box.append(label("These details guide translation and word analysis.", "dim-label"))

        def accept():
            values = [entry.get_text().strip() for entry in fields]
            if not values[0]:
                return
            self.db.metadata(self.meta["id"], *values, selected(form))
            win.close()
            self.open_doc(self.meta["id"], self.index)
        buttons(box, win, "Save", accept)
        win.present()

    def annotate(self, edit=False):
        if not self.ps:
            return
        i, p = self.index, self.ps[self.index]
        if edit and p.role == "scan":
            self.interpret(i)
            return
        win, box = dialog(self, "Correct original" if edit else "Passage note", 550, 400)
        value = editor(p.text if edit else p.note)
        box.append(scroll(value))
        if edit:
            translate = Gtk.CheckButton(label="Translate this passage", active=p.role != "source")
            if p.role in ("body", "source"):
                box.append(translate)
            box.append(label("A changed passage uses plain text. Its translation and context "
                             "will be recalculated when needed.", "dim-label"))

        def accept():
            text = contents(value)
            if edit and not text.strip():
                return
            win.close()
            if edit:
                role = p.role
                if role in ("body", "source"):
                    role = "body" if translate.get_active() else "source"
                if text != p.text or role != p.role:
                    self.db.edit(p, text, role)
                    self.open_doc(self.meta["id"], i)
            else:
                p.note = text.strip()
                self.db.mark(p)
                self.refresh(i)
        buttons(box, win, "Save", accept)
        win.present()

    def mark(self):
        if self.ps:
            p = self.ps[self.index]
            p.bookmark = not p.bookmark
            self.db.mark(p)
            self.refresh(self.index)
            self.bookmark.set_icon_name("user-bookmarks-symbolic" if p.bookmark else "bookmark-new-symbolic")
            self.status("Bookmark added" if p.bookmark else "Bookmark removed")

    def browse(self, mode="Library"):
        win, box = dialog(self, mode, 560, 560)
        modes = ["Library", "Contents", "Bookmarks & notes", "Search"]
        choice = combo(modes, mode)
        box.append(choice)
        entry = Gtk.SearchEntry(placeholder_text="Find text or translation")
        box.append(entry)
        results = column(3)
        area = scroll(results)
        box.append(area)
        controls = row()
        box.append(controls)
        state = {"serial": 0}

        def display(rows, offset=0):
            clear(results)
            clear(controls)
            area.get_vadjustment().set_value(0)
            if not rows:
                results.append(label("No matches." if entry.get_text() else "No entries yet.", "dim-label"))
            for key, value in rows[offset:offset+75]:
                def choose(key=key):
                    win.close()
                    if selected(choice) == "Library":
                        self.open_doc(key)
                    else:
                        self.jump(key)
                w = button("", choose)
                w.set_child(short(value.replace("\n", "   ")))
                w.add_css_class("flat")
                results.append(w)
            if offset:
                controls.append(button("Previous", lambda: display(rows, offset-75)))
            controls.append(short(f"{len(rows):,} entries"))
            if offset+75 < len(rows):
                controls.append(button("Next", lambda: display(rows, offset+75)))

        def populate(*args):
            state["serial"] += 1
            serial = state["serial"]
            kind, term = selected(choice), entry.get_text().casefold()
            win.set_title(kind)
            meta, ps, cfg = self.meta, self.ps, self.cfg
            def work():
                if kind == "Library":
                    rows = [(m["id"], m["title"]+"    "+m["author"]) for m in self.db.documents()]
                else:
                    rows = []
                    seen = set()
                    chapters = any(p.role == "heading" for p in ps)
                    translations = {}
                    if ps and term and kind == "Search":
                        translations = api.cached_translations(
                            cfg, meta, ps, self.db.cached(meta["id"], "translation"))
                    for i, p in enumerate(ps):
                        if kind == "Contents":
                            if chapters and p.role != "heading":
                                continue
                            if not chapters and p.page and p.page in seen:
                                continue
                            seen.add(p.page)
                        if kind == "Bookmarks & notes" and not (p.bookmark or p.note):
                            continue
                        source = p.text or f"Page {p.page} · Scan"
                        value = (p.note + "   " if p.note else "") + source
                        if term and term not in value.casefold() and translations:
                            value = translations.get(i, "")
                        if term and term not in value.casefold():
                            continue
                        if term:
                            pos = value.casefold().index(term)
                            value = value[max(0, pos-30):pos+160]
                        rows.append((i, f"{i+1}     {value[:200]}"))
                    return rows
                return [(k, s) for k, s in rows if term in s.casefold()]
            self.workers.submit(work, lambda rows: display(rows) if serial == state["serial"] else None,
                                self.status)
        entry.connect("search-changed", populate)
        entry.connect("stop-search", lambda *_: win.close())
        choice.connect("notify::selected", populate)
        populate()
        win.present()
        entry.grab_focus()

    def goto(self):
        if not self.ps:
            return
        win, box = dialog(self, "Go to passage", 320, -1)
        number = spin(self.index+1, 1, len(self.ps), 1)
        box.append(number)
        buttons(box, win, "Go", lambda: (self.jump(number.get_value_as_int()-1), win.close()))
        win.present()

    def remove(self):
        if not self.ps:
            return
        doc = self.meta["id"]
        def remove():
            self.db.remove(doc)
            self.ps, self.meta = [], {}
            self.render(0)
            self.status("Removed from library")
            self.browse()
        confirm(self, "Remove “"+self.meta["title"]+"”, its library copy, notes, bookmarks and "
                "cached results? Your original file stays in place.", "Remove", remove)

    def retranslate(self):
        if self.ps:
            def go():
                self.db.retranslate(self.meta["id"])
                self.open_doc(self.meta["id"], self.index)
            confirm(self, "Clear translations in all modes for this document? New translations "
                    "are requested progressively when API access is on.", "Retranslate", go)

    def export(self):
        if not self.ps:
            return
        picker = Gtk.FileDialog(title="Export as .txt, .md or .html")
        picker.set_initial_name(self.meta["title"].replace("/", "-")+".html")
        meta, ps, cfg = self.meta, self.ps, self.cfg
        def saved(d, result):
            try:
                name = d.save_finish(result).get_path()
            except GLib.Error:
                return
            def work():
                cached = self.db.cached(meta["id"], "translation")
                translated = api.cached_translations(cfg, meta, ps, cached)
                return library.export(Path(name), meta, ps, translated)
            self.workers.submit(work, lambda missing: self.status(
                f"English covers {len(ps)-missing} passages. {missing} passages without English."), self.status)
        picker.save(self, None, saved)
