"""Short-lived X11 decorations, optional notes and synthesized cues."""
import math
import random
import subprocess
import threading
import time
from array import array
from functools import lru_cache

import cairo
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk, Pango


class GroundMark(Gtk.Window):
    """An independent, input-transparent mark that stays where the feet were."""
    def __init__(self, x, y, landing, facing):
        super().__init__(type=Gtk.WindowType.POPUP)
        self.set_accept_focus(False)
        self.set_keep_above(True)
        self.set_app_paintable(True)
        self.set_visual(self.get_screen().get_rgba_visual())
        self.set_size_request(80, 28)
        self.move(int(x) - 40, int(y) - 14)
        self.connect("realize", lambda w: w.get_window().input_shape_combine_region(cairo.Region(), 0, 0))
        self.connect("draw", self.paint)
        self.landing, self.facing = landing, facing
        self.birth = time.monotonic()
        self.show()
        self.timer = GLib.timeout_add(80, self.fade)
        self.connect("destroy", self.cleanup)

    def cleanup(self, *_):
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0

    def fade(self):
        age = time.monotonic() - self.birth
        if age >= 3:
            self.timer = 0
            self.destroy()
            return False
        Gtk.Widget.set_opacity(self, 1 - (age / 3) ** 1.5)
        return True

    def paint(self, _, cr):
        cr.set_operator(cairo.OPERATOR_CLEAR)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)
        cr.translate(40, 14)
        cr.scale(self.facing, 1)
        if self.landing:
            for sign in (-1, 1):
                cr.move_to(2 * sign, 0)
                for x, y in [(12, -3), (17, 1), (34, -1)]:
                    cr.line_to(sign * x, y)
                cr.move_to(17 * sign, 1)
                cr.line_to(21 * sign, 6)
                cr.line_to(28 * sign, 8)
        else:
            cr.rotate(-.18)
            cr.move_to(-7, 0)
            cr.line_to(-4, 0)
            cr.move_to(0, 0)
            cr.line_to(7, 0)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        for shade, width in ((1, 3.5), (.06, 1.6)):
            cr.set_source_rgba(shade, shade, shade, .45)
            cr.set_line_width(width if self.landing else width + 2)
            cr.stroke_preserve()
        return True


class EdgeNote(Gtk.Window):
    WIDTH = 256

    def __init__(self):
        super().__init__(type=Gtk.WindowType.POPUP)
        self.set_accept_focus(False)
        self.set_keep_above(True)
        self.set_resizable(False)
        self.set_name("muse-note")
        css = Gtk.CssProvider()
        css.load_from_data(b"#muse-note {background:#ffdf68; border:3px solid #171927;} "
                           b"#muse-note label {color:#171927; font-weight:bold;}")
        self.get_style_context().add_provider(css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin=9)
        self.add(box)
        self.label = Gtk.Label(xalign=0)
        self.label.get_style_context().add_provider(css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.label.set_line_wrap(True)
        self.label.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        self.label.set_max_width_chars(24)
        self.label.set_size_request(self.WIDTH - 24, -1)
        box.pack_start(self.label, True, True, 0)
        row = Gtk.Box(spacing=6)
        box.pack_start(row, False, False, 0)
        self.pin = Gtk.ToggleButton(label="Fixar")
        self.close_button = Gtk.Button(label="Descartar")
        self.pin.connect("toggled", self.toggle)
        self.close_button.connect("clicked", lambda *_: self.hide())
        for button in (self.pin, self.close_button):
            row.pack_start(button, True, True, 0)
        self.deadline = 0

    def toggle(self, button):
        button.set_label("Soltar" if button.get_active() else "Fixar")
        self.deadline = time.monotonic() + 18

    def place(self, x, y, area):
        ox, oy, width, height = area
        w, h = self.get_size()
        self.move(int(max(ox, min(x, ox + width - w))),
                  int(max(oy, min(y, oy + height - h))))

    def present_note(self, text, x, y, area):
        self.label.set_text(text)
        self.pin.set_active(False)
        self.deadline = time.monotonic() + 18
        self.show_all()
        self.place(x, y, area)

    def expire(self):
        if self.get_visible() and not self.pin.get_active() and time.monotonic() >= self.deadline:
            self.hide()


@lru_cache(maxsize=4)
def synthesize(cue):
    frequency, duration = {"dash": (350, .22), "land": (145, .16),
                           "punch": (215, .13), "note": (880, .32)}[cue]
    samples = array("h")
    noise = random.Random(7)
    for i in range(int(22050 * duration)):
        t = i / 22050
        u = t / duration
        env = min(1, u * 18) * (1 - u) ** 2
        phase = math.tau * frequency * t
        tone = math.sin(phase * (1 - .42 * u))
        if cue == "note":
            tone = .6 * math.sin(phase) + .3 * math.sin(phase * 1.5)
        elif cue == "dash":
            tone = .25 * tone + .15 * noise.uniform(-1, 1)
        elif cue == "punch":
            tone += .55 * noise.uniform(-1, 1)
        samples.append(int(3300 * env * tone))
    return samples.tobytes()


def play(cue):
    def worker():
        try:
            subprocess.run(["paplay", "--raw", "--rate=22050", "--channels=1", "--format=s16le"],
                           input=synthesize(cue), stderr=subprocess.DEVNULL, timeout=2)
        except (OSError, subprocess.TimeoutExpired):
            pass
    threading.Thread(target=worker, daemon=True).start()
