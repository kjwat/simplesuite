"""Pango hit testing and rendering of a bounded window of parallel passages."""
from dataclasses import dataclass, field
import time

from . import api
from .text import reading_text, word_at
from .widgets import (Gdk, Gtk, GLib, Pango, button, clear, column, idle, label, pad,
                      row, scroll, short)

PAGE = 16


@dataclass
class Flight:
    job: api.Task
    reviewing: bool
    started: float = field(default_factory=time.monotonic)
    cancel: api.Cancellation = field(default_factory=api.Cancellation)
    preview: tuple = ((), 0)
    shown: tuple = ()
    first_text: float = 0.

    def receive(self, blocks, saved):
        # The GTK timer samples an immutable snapshot, never one idle per token.
        self.preview = blocks, saved


HEADER_FIELDS = ("pronunciation", "part_of_speech", "morphology")
CORE_FIELDS = ("lemma", "syntactic_function", "meaning")
BODY_FIELDS = [*CORE_FIELDS, *(key for key in api.FIELDS if key not in (*HEADER_FIELDS, *CORE_FIELDS))]


def lookup_heading(heading, text, answer):
    """Keep the selected form and its grammatical summary on a single line."""
    word = " ".join(text.split())
    parts = [" ".join(answer.get(key, "").split()) for key in HEADER_FIELDS]
    summary = " · ".join(part for part in parts if part)
    heading.set_markup("<b><big>" + GLib.markup_escape_text(word) + "</big></b>" +
                       ("   " + GLib.markup_escape_text(summary) if summary else ""))
    heading.set_tooltip_text(heading.get_text())



def typeset(widget, cfg, passage=None, selection=None, numbers=()):
    value = widget.get_text()
    attributes = Pango.AttrList()
    font = Pango.FontDescription()
    font.set_family(cfg[cfg["family"].lower()])
    heading = passage and passage.role == "heading"
    size = cfg["size"] * (1.15 if heading else 1)
    font.set_absolute_size(int(size*Pango.SCALE))
    if heading:
        font.set_weight(Pango.Weight.BOLD)
    attributes.insert(Pango.attr_font_desc_new(font))
    attributes.insert(Pango.attr_line_height_new(cfg["spacing"]))

    def apply(attr, a, b):
        attr.start_index = len(value[:a].encode())
        attr.end_index = len(value[:b].encode())
        attributes.insert(attr)

    if passage:
        for a, b, style in passage.spans:
            if style in ("sub", "sup"):
                apply(Pango.attr_scale_new(.76), a, b)
                apply(Pango.attr_rise_new((4 if style == "sup" else -3)*Pango.SCALE), a, b)
            elif style == "i":
                apply(Pango.attr_style_new(Pango.Style.ITALIC), a, b)
            elif style == "b":
                apply(Pango.attr_weight_new(Pango.Weight.BOLD), a, b)
    for a, b in numbers:
        apply(Pango.attr_scale_new(.8), a, b)
        apply(Pango.attr_foreground_alpha_new(38000), a, b)
    if selection:
        apply(Pango.attr_background_new(29000, 29000, 29000), *selection)
        apply(Pango.attr_foreground_new(65535, 65535, 65535), *selection)
    widget.set_attributes(attributes)


def offset(widget, x, y, clamp=False):
    ox, oy = widget.get_layout_offsets()
    inside, pos, trailing = widget.get_layout().xy_to_index(
        int((x-ox)*Pango.SCALE), int((y-oy)*Pango.SCALE))
    if not inside and not clamp:
        return None
    return len(widget.get_text().encode()[:pos].decode("utf-8"))


def select_words(widget, cfg, p, activate, focus, numbers):
    widget.set_cursor_from_name("text")
    widget.set_focusable(True)
    state = {"start": None, "cursor": 0}

    def begin(gesture, x, y):
        focus()
        widget.grab_focus()
        state.update(x=x, y=y, start=offset(widget, x, y))
        typeset(widget, cfg, p, numbers=numbers)

    def update(gesture, dx, dy, final=False):
        start = state["start"]
        if start is None:
            return
        x, y = state["x"]+dx, state["y"]+dy
        end = offset(widget, x, y, True)
        a, b = sorted((start, end))
        left, right = word_at(p.text, a), word_at(p.text, b)
        if a == b and not left:
            return
        bounds = (left[0] if left else a, right[1] if right else min(b+1, len(p.text)))
        if not p.text[slice(*bounds)].strip():
            return
        state["cursor"] = bounds[0]
        typeset(widget, cfg, p, bounds, numbers)
        if final:
            activate(widget, bounds, x, y)

    gesture = Gtk.GestureDrag()
    gesture.connect("drag-begin", begin)
    gesture.connect("drag-update", update)
    gesture.connect("drag-end", update, True)
    widget.add_controller(gesture)
    keys = Gtk.EventControllerKey()

    def key(controller, keyval, code, mods):
        if keyval not in (Gdk.KEY_Left, Gdk.KEY_Right, Gdk.KEY_Return):
            return False
        i = state["cursor"]
        current = word_at(p.text, i)
        if keyval == Gdk.KEY_Right and current:
            i = current[1]
        elif keyval == Gdk.KEY_Left:
            i -= 1
        while 0 <= i < len(p.text) and not word_at(p.text, i):
            i += -1 if keyval == Gdk.KEY_Left else 1
        bounds = word_at(p.text, i)
        if bounds:
            focus()
            state["cursor"] = bounds[0]
            typeset(widget, cfg, p, bounds, numbers)
            if keyval == Gdk.KEY_Return:
                pos = widget.get_layout().index_to_pos(len(p.text[:i].encode()))
                activate(widget, bounds, pos.x/Pango.SCALE, pos.y/Pango.SCALE)
        return True
    keys.connect("key-pressed", key)
    widget.add_controller(keys)


class ReadingColumn(Gtk.BinLayout):
    """Give a centered column a preferred width without imposing a minimum on the window."""
    width = 0

    def do_measure(self, widget, orientation, for_size):
        child = widget.get_first_child()
        if orientation == Gtk.Orientation.HORIZONTAL:
            minimum = child.measure(orientation, for_size)[0]
            return minimum, max(minimum, self.width), -1, -1
        return child.measure(orientation, min(for_size, self.width))


class Reading:
    def render(self, index):
        self.dismiss()
        # Keep GTK's focus chain valid while replacing the current labels.
        focus = self.get_focus()
        refocus = focus is not None and focus.is_ancestor(self.paper)
        if refocus:
            self.set_focus(self.reader)
        self.epoch += 1
        self.api_queue.pending.clear()
        self.awaiting.clear()
        self.jobs, self.previews, self.wanted = {}, {}, []
        self.update_activity()
        self.rows = {}
        self.scrolling = True
        clear(self.paper)
        if not self.ps:
            self.stack.set_visible_child_name("empty")
            self.set_title("SimpleTranslate")
            self.title.set_text("SimpleTranslate")
            self.location.set_text("")
            self.progress.set_label("–")
            self.image_box.set_visible(False)
            self.scrolling = False
            return
        self.stack.set_visible_child_name("reader")
        self.index = min(max(0, index), len(self.ps)-1)
        self.start = max(0, self.index - 2)
        self.end = min(len(self.ps), self.start + PAGE)
        # Never strand a shared translation behind the Continue reading button.
        windows = self.ps.windows(self.cfg)
        if self.start in windows:
            self.start = windows[self.start].start
        if self.end-1 in windows:
            self.end = windows[self.end-1].end
        self.set_title(self.meta["title"]+" — SimpleTranslate")
        self.title.set_text(self.meta["title"])
        self.column_layout.width = self.cfg["measure"] * self.cfg["size"]
        self.column_layout.layout_changed()
        self.page.set_margin_start(self.cfg["margin"])
        self.page.set_margin_end(self.cfg["margin"])
        if self.start:
            self.paper.append(button("Earlier passages", lambda: self.jump(self.start-1)))
        for i in range(self.start, self.end):
            p = self.ps[i]
            box = column(5)
            self.paper.append(box)
            original = label(reading_text(p.text) if self.page_prose(i) else p.text)
            english = label("", "english")
            english.set_selectable(True)
            if p.role == "scan":
                box.append(label(f"Page {p.page}  ·  Scanned image", "dim-label"))
                box.append(button("Read and correct this page", lambda i=i: self.interpret(i)))
            else:
                numbers = self.ps.sources[i].numbers
                typeset(original, self.cfg, p, numbers=numbers)
                select_words(original, self.cfg, p,
                             lambda w, bounds, x, y, i=i: self.dictionary(i, w, bounds, x, y),
                             lambda i=i: self.focus_passage(i), numbers)
                box.append(original)
                box.append(english)
            marker = short("")
            marker.add_css_class("dim-label")
            box.append(marker)
            self.rows[i] = box, original, english, marker
            if i not in self.translations and i in windows and windows[i].start == i:
                self.restore(self.job_at(i))
            self.refresh(i)
        if self.end < len(self.ps):
            self.paper.append(button("Continue reading", lambda: self.jump(self.end)))
        if refocus and self.ps[self.index].role != "scan":
            self.rows[self.index][1].grab_focus()
        self.focus_passage(self.index, force=True)
        self.align(self.index)

    def page_prose(self, i):
        # EPUB and HTML breaks are explicit markup. PDF and OCR can embed page wraps.
        p = self.ps[i]
        return (p.role == "body" and not self.ps.sources[i].verse
                and p.page and not self.meta["file"].endswith(".epub")
                and self.cfg["alignment"] == "Paragraphs")

    def refresh(self, i):
        if i not in self.rows:
            return
        box, source, english, marker = self.rows[i]
        p = self.ps[i]
        text, state = self.previews.get(i, ("", ""))
        notice = "   ·   ".join(s for s in (state if self.cfg["visible"] else "",
                                  "◆" if p.bookmark else "", p.note, p.warning) if s)
        marker.set_text(notice.replace("\n", " "))
        marker.set_tooltip_text(notice)
        marker.set_visible(bool(notice))
        en = self.translations.get(i, text)
        if english.get_text() != en:
            english.set_text(en)
        english.set_visible(bool(en and self.cfg["visible"]))
        shared = i in self.translations and not en and self.cfg["visible"]
        verse = self.ps.sources[i].verse
        box.set_margin_bottom(26 if english.get_visible() else 2 if verse else 12 if shared else 26)
        if en:
            typeset(english, self.cfg)

    def align(self, i):
        self.scrolling = True
        epoch = self.epoch
        def after_layout():
            if epoch == self.epoch and i in self.rows:
                box = self.rows[i][0]
                ok, bounds = box.compute_bounds(self.paper)
                if ok:
                    self.adjustment.set_value(max(0., bounds.get_y()))
                self.scrolling = False
                self.prefetch()
            return False
        GLib.timeout_add(45, after_layout)

    def on_scroll(self, adj):
        if self.scrolling or not self.ps or not self.rows:
            return
        y = adj.get_value()
        current = self.start
        for i, (box, *_) in self.rows.items():
            ok, bounds = box.compute_bounds(self.paper)
            if ok and bounds.get_y() <= y + 20:
                current = i
        if current != self.index:
            self.focus_passage(current)
        else:
            self.prefetch()

    def chapter(self, direction):
        if not self.ps:
            return
        headings = [i for i, p in enumerate(self.ps) if p.role == "heading"]
        if not headings:
            headings = [i for i, p in enumerate(self.ps)
                        if i == 0 or p.page != self.ps[i-1].page]
        candidates = [i for i in headings if (i-self.index)*direction > 0]
        if candidates:
            self.jump(candidates[0] if direction > 0 else candidates[-1])
        else:
            self.status("No further chapter in this direction.")

    def jump(self, i):
        if not self.ps or not 0 <= i < len(self.ps):
            return
        self.dismiss()
        if i not in self.rows or (i >= self.end-2 and self.end < len(self.ps)):
            self.render(i)
        else:
            self.focus_passage(i)
            self.align(i)

    def focus_passage(self, i, force=False):
        if i == self.index and not force:
            return
        self.index = i
        self.db.position(self.meta["id"], i)
        p = self.ps[i]
        self.progress.set_label(f"{i+1} / {len(self.ps)}")
        self.bookmark.set_icon_name("bookmark-new-symbolic" if not p.bookmark else "user-bookmarks-symbolic")
        self.update_location()
        self.show_image(p)
        self.prefetch()

    def update_location(self):
        p = self.ps[self.index]
        language = self.meta["override"] or self.detected or self.meta["language"] or "Auto"
        self.location.set_text("   ·   ".join(filter(None, [
            language, self.cfg["mode"], f"p. {p.page}" if p.page and
            not self.meta["file"].endswith(".epub") else ""])))

    def request(self, job, success, failure, urgent=False):
        """Interactive lookups and confirmed images take priority over queued passages."""
        if self.cfg["enabled"] and not self.ready:
            failure("Waiting for the system keyring. Try again in a moment.")
            return
        epoch = self.epoch
        key = job.identity
        if key in self.awaiting:
            self.awaiting[key].append((success, failure))
            return
        self.awaiting[key] = [(success, failure)]
        cfg, secret = self.cfg.copy(), self.secret

        def complete(result, failed):
            if epoch == self.epoch:
                for pair in self.awaiting.pop(key, []):
                    pair[int(failed)](result)
            self.prefetch()
            self.update_activity()

        self.spinner.start()
        self.api_queue.submit(lambda: self.client.run(job, cfg, secret),
                              lambda result: complete(result, False),
                              lambda error: complete(error, True), urgent, tag=key)

    def job_at(self, start):
        if start not in self.jobs:
            self.jobs[start] = api.task(self.cfg, self.meta, self.ps, start)
        return self.jobs[start]

    def show_blocks(self, job, blocks, state):
        # A new grouping can merge or split rows. Clear obsolete previews, but
        # never rebuild a source label, its selection or its lookup popover.
        shown = {job.window.breaks[b["through"]-1]-1: (b["translation"], state) for b in blocks}
        for i in range(job.window.start, job.window.end):
            if self.previews.get(i) == shown.get(i):
                continue
            if i in shown:
                self.previews[i] = shown[i]
            else:
                self.previews.pop(i, None)
            self.refresh(i)

    def restore(self, job):
        if answer := job.cached(self.cached.get):
            self.accept(job, answer)
        elif draft := job.draft(self.drafts.get):
            self.show_blocks(job, draft["blocks"], "Draft · unverified")
        else:
            flight = self.flights.get(job.identity)
            partial = self.partials.get(job.digest)
            if flight and flight.preview[0] and not flight.cancel.stopped.is_set():
                self.show_blocks(job, flight.preview[0], "Translating…")
            elif partial and partial.get("passage_id") == job.passage_id:
                try:
                    api.validate_blocks(partial["blocks"], len(job.units), complete=False)
                    self.show_blocks(job, partial["blocks"], "Incomplete")
                except api.Problem:
                    self.show_blocks(job, [], "")
            else:
                self.show_blocks(job, [], "")

    def prefetch(self):
        if not self.ps or self.loading or not self.cfg["visible"]:
            return
        last = self.index
        if not self.scrolling:
            bottom = self.adjustment.get_value() + self.adjustment.get_page_size() - 30
            for i, (box, *_) in self.rows.items():
                ok, bounds = box.compute_bounds(self.paper)
                if ok and box.get_height() and bounds.get_y() < bottom:
                    last = max(i, last)
        self.wanted = [self.job_at(w.start) for w in self.ps.upcoming(self.cfg, self.index, last)]
        if not self.cfg["enabled"] or not self.ready or self.paused:
            return
        # Only submit when a slot is free. Recompute priorities on navigation and
        # each completion instead of queueing speculative work behind stale jobs.
        for job in self.wanted:
            if job.window.start in self.translations or job.identity in self.flights:
                continue
            if answer := job.cached(self.cached.get):
                self.accept(job, answer)
                continue
            incomplete = job.digest in self.partials and job.digest not in self.drafts
            if (job.digest in self.failures or incomplete) and job.identity not in self.retries:
                self.request_error(self.failures.get(job.digest, "Incomplete translation. Retry to replace it."))
                break
            if self.api_queue.pending or self.api_queue.running >= self.api_queue.limit:
                break
            # Wait for the first visible reading before incurring speculative charges.
            if job.window.start > last and any(
                    j.window.start <= last and j.window.start not in self.translations
                    and j.digest not in self.drafts for j in self.wanted):
                break
            self.start_pass(job)
        self.update_activity()

    def start_pass(self, job):
        flight = Flight(job, bool(job.draft(self.drafts.get)))
        self.flights[job.identity] = flight
        automatic = job.identity not in self.retries
        self.retries.discard(job.identity)
        cfg, secret = self.cfg.copy(), self.secret
        if not self.pulse:
            self.pulse = GLib.timeout_add(50, self.tick)
        self.api_queue.submit(
            lambda: self.client.step(job, cfg, secret, flight.reviewing, flight.receive, flight.cancel,
                                     automatic=automatic),
            lambda result: self.finish_pass(flight, result),
            lambda error: self.finish_pass(flight, None, error))

    def tick(self):
        for flight in self.flights.values():
            blocks, _ = flight.preview
            if not blocks or blocks is flight.shown or flight.cancel.stopped.is_set():
                continue
            flight.shown = blocks
            if not flight.first_text:
                flight.first_text = time.monotonic()-flight.started
            for job in self.jobs.values():
                if job.identity == flight.job.identity:
                    self.show_blocks(job, blocks, "Translating…")
        self.update_activity()
        if not self.flights:
            self.pulse = 0
            return False
        return True

    def update_activity(self):
        active = next((self.flights[j.identity] for j in self.wanted if j.identity in self.flights), None)
        self.activity.set_visible(bool(active))
        self.stop.set_visible(bool(self.flights))
        if self.paused:
            self.retry.set_sensitive(not any(f.cancel.stopped.is_set() for f in self.flights.values()))
        if self.flights or self.awaiting:
            self.spinner.start()
        else:
            self.spinner.stop()
        if not active:
            return
        if active.cancel.stopped.is_set():
            stage = "Cancelling"
        elif active.reviewing:
            stage = "Verifying"
        elif active.first_text:
            stage = "Translating"
        else:
            stage = "Reasoning"
        if self.wanted[0].identity != active.job.identity:
            stage = "Ahead · "+stage
        value = f"{stage} · {time.monotonic()-active.started:.1f} s"
        if self.activity.get_text() != value:
            self.activity.set_text(value)

    def finish_pass(self, flight, result, error=None):
        identity = flight.job.identity
        self.flights.pop(identity)
        elapsed = time.monotonic()-flight.started
        matches = [job for job in self.jobs.values() if job.identity == identity]
        if not matches and not self.loading and self.ps and identity[:2] == (
                self.meta["id"], self.meta["generation"]):
            # Keep results from an earlier page available on back-navigation.
            job = flight.job
            if job.window.start < len(self.ps) and job.window.start in self.ps.windows(self.cfg):
                current = self.job_at(job.window.start)
                if current.identity == identity:
                    matches.append(current)
        if matches and not self.loading:
            digest = flight.job.digest
            if error:
                self.failures[digest] = error
                blocks, saved = flight.preview
                if saved:
                    self.partials[digest] = dict(passage_id=flight.job.passage_id, blocks=blocks[:saved])
                for job in matches:
                    self.restore(job)
                if any(j.identity == identity for j in self.wanted):
                    self.request_error(f"{error} · {elapsed:.1f} s")
            else:
                answer, draft = result
                self.failures.pop(digest, None)
                self.partials.pop(digest, None)
                if draft:
                    self.drafts[digest] = answer
                    for job in matches:
                        self.show_blocks(job, answer["blocks"], "Draft · unverified")
                else:
                    for job in matches:
                        self.accept(job, answer)
                if not self.paused and self.wanted and self.wanted[0].identity == identity:
                    stage = "Draft ready" if draft else "Verified" if answer["reviewed"] else "Translated"
                    timing = f" · First English in {flight.first_text:.1f} s" if flight.first_text else ""
                    self.status(f"{stage} in {elapsed:.1f} s"+timing)
        self.prefetch()
        self.update_activity()

    def accept(self, job, answer):
        self.cached[job.digest] = answer
        self.drafts.pop(job.digest, None)
        rows = job.display(answer)
        self.translations.update(rows)
        if answer.get("language"):
            self.detected = answer["language"]
            self.update_location()
        for i in rows:
            self.previews.pop(i, None)
            self.refresh(i)

    def cancel_translation(self):
        for flight in self.flights.values():
            flight.cancel.cancel()
        self.request_error("Cancelled. Completed blocks are saved.")

    def request_error(self, error):
        self.paused = True
        self.status(error)
        self.retry.set_visible(True)
        self.retry.set_sensitive(not any(f.cancel.stopped.is_set() for f in self.flights.values()))

    def resume(self):
        self.retries = {j.identity for j in self.wanted
                        if j.digest in self.failures or j.digest in self.partials}
        self.paused = False
        self.retry.set_visible(False)
        self.status("")
        self.prefetch()

    def dismiss(self):
        if self.popup:
            self.popup.popdown()
            self.popup = None

    def dictionary(self, i, source, bounds, x, y):
        self.dismiss()
        projection = self.ps.sources[i]
        text, _ = projection.selection(*bounds)
        if not text.strip() or not any(ch.isalpha() for ch in text):
            typeset(source, self.cfg, self.ps[i], numbers=projection.numbers)
            return
        pop = Gtk.Popover(autohide=True, has_arrow=True)
        pop.set_parent(source)
        self.popup = pop
        rect = Gdk.Rectangle()
        rect.x, rect.y = max(0, int(x)), max(0, int(y))
        rect.width, rect.height = 2, 5
        pop.set_pointing_to(rect)
        panel = pad(column(9), 7)
        title = row()
        heading = Gtk.Label(xalign=0, single_line_mode=True)
        lookup_heading(heading, text, {})
        # Keep long selections accessible without wrapping or clipping the grammar.
        header = Gtk.ScrolledWindow(hexpand=True, propagate_natural_width=True,
                                    max_content_width=max(240, min(620, self.get_width()-134)))
        header.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.NEVER)
        header.set_child(heading)
        title.append(header)
        title.append(button("Copy selection", lambda: self.get_clipboard().set(text), "edit-copy-symbolic"))
        panel.append(title)
        body = column(5)
        view = scroll(body)
        width = min(350, max(260, self.get_width()-90))
        view.set_size_request(width, 48)
        panel.append(view)
        panel.append(label("Generated analysis · No verified citations", "dim-label"))
        pop.set_child(panel)
        body.append(label("Looking up this passage…"))
        p = self.ps[i]
        def closed(w):
            if self.popup == pop:
                self.popup = None
            typeset(source, self.cfg, p, numbers=projection.numbers)
            idle(w.unparent)
        pop.connect("closed", closed)
        pop.popup()

        def failure(message):
            if self.popup != pop:
                return
            view.set_size_request(width, 100)
            clear(body)
            body.append(label(message))
            body.append(button("API settings", lambda: (self.dismiss(), self.settings())))
            pop.present()

        def result(answer):
            if self.popup != pop:
                return
            lookup_heading(heading, text, answer)
            clear(body)
            for key in BODY_FIELDS:
                if not answer.get(key):
                    continue
                body.append(label(api.FIELDS[key], "dim-label"))
                w = label(answer[key])
                w.set_selectable(True)
                body.append(w)
            height = body.measure(Gtk.Orientation.VERTICAL, width)[1]
            view.set_size_request(width, min(height, 344, max(170, self.get_height()-260)))
            pop.present()
        self.request(api.task(self.cfg, self.meta, self.ps, i, bounds), result, failure, True)
