#!/usr/bin/env python3
"""
Comic-book Speech Bubble Overlay for Ponteiro (Muse) — v2.0.0
Stays hidden (0% CPU) when idle; pops up with crisp comic ink outline
above Invincible's head and auto-clamps inside screen borders.
"""

import math
import time

import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gtk  # noqa: E402


class ComicSpeechBubble(Gtk.Window):
    def __init__(self):
        super().__init__(type=Gtk.WindowType.POPUP)
        self.text = ""
        self.show_until = 0.0
        self.show_start = 0.0
        self._w = 270
        self._h = 74

        self.set_app_paintable(True)
        self.set_decorated(False)
        self.set_resizable(False)
        self.set_keep_above(True)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_accept_focus(False)
        self.set_can_focus(False)
        self.set_size_request(self._w, self._h)
        self.resize(self._w, self._h)

        scr = self.get_screen()
        vis = scr.get_rgba_visual()
        if vis is not None and scr.is_composited():
            self.set_visual(vis)

        css = Gtk.CssProvider()
        css.load_from_data(b"window, window.background { background-color: transparent; background-image: none; border: none; }")
        self.get_style_context().add_provider(css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        self.connect("draw", self.on_draw)
        self.connect("realize", self._on_realize)
        self.connect("map-event", lambda *_: self._on_realize(self))

    def _on_realize(self, _w):
        win = self.get_window()
        if win is not None:
            win.input_shape_combine_region(cairo.Region(), 0, 0)
            win.set_override_redirect(True)

    def say(self, text: str, duration: float = 3.6):
        t = (text or "").strip()
        if not t:
            return
        self.text = t[:58]
        now = time.time()
        self.show_start = now
        self.show_until = now + max(1.8, duration)
        if not self.get_visible():
            self.show_all()
        self.queue_draw()

    def update_position(self, anchor_x: int, anchor_y: int, char_size: float):
        now = time.time()
        if not self.text or now >= self.show_until:
            if self.get_visible():
                self.hide()
            return
        scr = self.get_screen()
        sw, sh = scr.get_width(), scr.get_height()
        bx = max(12, min(sw - self._w - 12, int(anchor_x - self._w // 2)))
        by = int(anchor_y - char_size * 1.05 - self._h)
        if by < 12:
            by = min(sh - self._h - 12, int(anchor_y + 24))
        self.move(bx, by)
        self.queue_draw()

    def on_draw(self, _widget, cr: cairo.Context):
        cr.set_operator(cairo.OPERATOR_CLEAR)
        cr.paint()
        if not self.text:
            return True
        now = time.time()
        if now >= self.show_until:
            return True

        # Smooth fade-in (150ms) and fade-out (300ms)
        alpha = min(1.0, (now - self.show_start) / 0.15)
        rem = self.show_until - now
        if rem < 0.30:
            alpha = min(alpha, max(0.0, rem / 0.30))

        cr.set_operator(cairo.OPERATOR_OVER)
        cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        cr.set_font_size(12.5)

        # Wrap into at most 2 clean lines
        words = self.text.split()
        lines = []
        cur = ""
        for w in words:
            cand = (cur + " " + w).strip()
            if cr.text_extents(cand).width <= self._w - 34 or not cur:
                cur = cand
            else:
                lines.append(cur)
                cur = w
        if cur:
            lines.append(cur)
        lines = lines[:2]

        max_tw = max(cr.text_extents(ln).width for ln in lines)
        bw = max(90.0, min(self._w - 12.0, max_tw + 26.0))
        bh = 26.0 + (len(lines) - 1) * 16.0
        bx = (self._w - bw) / 2.0
        by = 6.0
        rad = 11.0

        # Comic drop shadow
        cr.save()
        cr.translate(2.5, 3.0)
        self._trace_bubble(cr, bx, by, bw, bh, rad)
        cr.set_source_rgba(0.04, 0.06, 0.10, 0.32 * alpha)
        cr.fill()
        cr.restore()

        # Crisp cream-white comic bubble + ink border
        self._trace_bubble(cr, bx, by, bw, bh, rad)
        cr.set_source_rgba(1.0, 0.99, 0.94, 0.97 * alpha)
        cr.fill_preserve()
        cr.set_source_rgba(0.07, 0.09, 0.14, 0.96 * alpha)
        cr.set_line_width(2.2)
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        cr.stroke()

        # Text
        cr.set_source_rgba(0.07, 0.09, 0.14, 0.98 * alpha)
        for idx, ln in enumerate(lines):
            ext = cr.text_extents(ln)
            tx = bx + (bw - ext.width) / 2.0
            ty = by + 17.5 + idx * 16.0
            cr.move_to(tx, ty)
            cr.show_text(ln)

        return True

    def _trace_bubble(self, cr: cairo.Context, x: float, y: float, w: float, h: float, r: float):
        cx = x + w / 2.0
        cr.new_path()
        cr.arc(x + r, y + r, r, math.pi, 1.5 * math.pi)
        cr.arc(x + w - r, y + r, r, 1.5 * math.pi, 2.0 * math.pi)
        cr.arc(x + w - r, y + h - r, r, 0.0, 0.5 * math.pi)
        # Comic speech tail pointing down
        cr.line_to(cx + 7.0, y + h)
        cr.line_to(cx - 1.0, y + h + 10.0)
        cr.line_to(cx - 5.0, y + h)
        cr.arc(x + r, y + h - r, r, 0.5 * math.pi, math.pi)
        cr.close_path()
