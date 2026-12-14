"""Small native widgets and main-loop dispatch helpers."""
from collections import deque
import threading
import traceback

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gtk, Gdk, GLib, Pango


def column(space=0):
    return Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=space)


def row(space=6):
    return Gtk.Box(spacing=space)


def pad(widget, n):
    widget.set_margin_start(n)
    widget.set_margin_end(n)
    widget.set_margin_top(n)
    widget.set_margin_bottom(n)
    return widget


def label(text, style=None):
    w = Gtk.Label(label=text, xalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR)
    if style:
        w.add_css_class(style)
    return w


def short(text):
    return Gtk.Label(label=text, xalign=0, ellipsize=Pango.EllipsizeMode.END, hexpand=True)


def button(name, action, icon=None):
    w = Gtk.Button()
    if icon:
        w.set_icon_name(icon)
        w.set_tooltip_text(name)
        w.add_css_class("flat")
    else:
        w.set_label(name)
    w.connect("clicked", lambda b: action())
    return w


def scroll(widget):
    w = Gtk.ScrolledWindow(vexpand=True, hexpand=True)
    w.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    w.set_child(widget)
    return w


def clear(box):
    while box.get_first_child():
        box.remove(box.get_first_child())


def combo(names, active):
    w = Gtk.DropDown.new_from_strings(list(names))
    w.set_selected(list(names).index(active) if active in names else 0)
    return w


def selected(drop):
    return drop.get_selected_item().get_string()


def spin(value, low, high, step):
    w = Gtk.SpinButton.new_with_range(low, high, step)
    w.set_value(value)
    return w


def editor(text):
    w = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, top_margin=12, bottom_margin=12,
                     left_margin=12, right_margin=12, pixels_below_lines=4)
    w.get_buffer().set_text(text)
    return w


def contents(view):
    buf = view.get_buffer()
    return buf.get_text(*buf.get_bounds(), False)


def dialog(parent, title, width=500, height=350):
    win = Gtk.Window(title=title, transient_for=parent, modal=True, destroy_with_parent=True)
    win.set_default_size(width, height)
    box = pad(column(12), 16)
    win.set_child(box)
    return win, box


def buttons(box, win, name, action):
    bar = row()
    bar.set_halign(Gtk.Align.END)
    bar.append(button("Cancel", win.close))
    ok = button(name, action)
    bar.append(ok)
    box.append(bar)
    return ok


def confirm(parent, prompt, name, action):
    win, box = dialog(parent, name, 400, -1)
    box.append(label(prompt))

    def accept():
        win.close()
        action()
    buttons(box, win, name, accept)
    win.present()


def idle(action, *args):
    def run():
        action(*args)
        return False
    GLib.idle_add(run)


class Workers:
    """Bounded queues controlled only by the GTK thread. Workers never touch GTK."""
    def __init__(self, limit=2):
        self.limit = limit
        self.running = 0
        self.pending = deque()
        self.closed = False

    def submit(self, work, done, fail, urgent=False, tag=None):
        enqueue = self.pending.appendleft if urgent else self.pending.append
        enqueue((tag, work, done, fail))
        self.pump()

    def discard(self, predicate):
        removed = [item[0] for item in self.pending if predicate(item[0])]
        self.pending = deque(item for item in self.pending if not predicate(item[0]))
        return removed

    def pump(self):
        while self.pending and self.running < self.limit and not self.closed:
            self.running += 1
            threading.Thread(target=self.execute, args=self.pending.popleft()[1:], daemon=True).start()

    def execute(self, work, done, fail):
        try:
            value = work()
        except Exception as exc:
            value = str(exc) or type(exc).__name__
            done = fail
        idle(self.finish, done, value)

    def finish(self, callback, value):
        self.running -= 1
        if not self.closed:
            try:
                callback(value)
            except Exception:
                traceback.print_exc()
            self.pump()

    def stop(self):
        self.closed = True
        self.pending.clear()
