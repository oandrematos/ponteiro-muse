#!/usr/bin/env python3
"""
Side-by-side live comparison on screen:
- LEFT:  Option 1 — Invincible 3D WebGL2 (Three.js skeletal rig + 3D Verlet cloth cape, 60fps)
- RIGHT: Option 2 — Invincible 2D Frame-by-Frame (traditional cel-shaded animation cycles + 60fps physics)
Cycles through idle -> fly -> walk -> sit -> hang -> punch -> sleep so Diretor Andre can compare live.
"""

import math
import signal
import sys
import time

import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

import characters  # noqa: E402
from renderer3d.stage3d import Stage3DOverlay  # noqa: E402

POSES = [
    ("idle",  "IDLE / HOVER", 3.2),
    ("fly",   "VOO 60FPS",    3.2),
    ("walk",  "ANDANDO",      3.2),
    ("sit",   "SENTADO",      2.8),
    ("hang",  "PENDURADO",    2.8),
    ("punch", "SOCO",         2.2),
    ("sleep", "DORMINDO",     2.8),
]


class Compare2DWindow(Gtk.Window):
    def __init__(self, cx: int, cy: int):
        super().__init__(type=Gtk.WindowType.POPUP)
        self.cx = cx
        self.cy = cy
        self.pack = characters.CharacterPack("invincible-2d")
        self.pose = "idle"
        self.pose_p = 0.0
        self.facing = 1
        self.vx = 0.0
        self.vy = 0.0
        self.label_text = "OPÇÃO 2: 2D FRAME-A-FRAME"

        self.set_app_paintable(True)
        self.set_decorated(False)
        self.set_resizable(False)
        self.set_keep_above(True)
        self.set_skip_taskbar_hint(True)
        self.set_accept_focus(False)
        self.set_visual(self.get_screen().get_rgba_visual())

        css = Gtk.CssProvider()
        css.load_from_data(b"window, window.background { background-color: transparent; background-image: none; border: none; }")
        self.get_style_context().add_provider(css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        self.w = 300
        self.h = 300
        self.set_size_request(self.w, self.h)
        self.resize(self.w, self.h)
        self.move(cx - self.w // 2, cy - self.h // 2)
        self.connect("draw", self.on_draw)
        self.connect("realize", self._on_realize)
        self.show_all()

    def _on_realize(self, _w):
        win = self.get_window()
        if win is not None:
            win.input_shape_combine_region(cairo.Region(), 0, 0)
            win.set_override_redirect(True)

    def on_draw(self, _widget, cr: cairo.Context):
        cr.set_operator(cairo.OPERATOR_CLEAR)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)

        now = time.time()
        # Subtle label pill at bottom
        cr.save()
        cr.set_source_rgba(0.06, 0.09, 0.15, 0.78)
        cr.rectangle(28, self.h - 36, self.w - 56, 26)
        cr.fill()
        cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        cr.set_font_size(12.0)
        cr.set_source_rgba(0.98, 0.85, 0.20, 0.98)
        cr.move_to(44, self.h - 19)
        cr.show_text(self.label_text)
        cr.restore()

        cr.save()
        cr.translate(self.w / 2.0, self.h * 0.68)
        self.pack.draw(
            cr, 128.0, now, 1.0, (0.23, 0.51, 0.96), 0.0,
            tilt_rad=0.0, facing=self.facing, pose=self.pose, pose_p=self.pose_p,
            speed_mag=math.hypot(self.vx, self.vy),
        )
        cr.restore()
        return True


class Label3DWindow(Gtk.Window):
    def __init__(self, cx: int, cy: int):
        super().__init__(type=Gtk.WindowType.POPUP)
        self.label_text = "OPÇÃO 1: 3D WEBGL2 (60FPS)"
        self.set_app_paintable(True)
        self.set_decorated(False)
        self.set_resizable(False)
        self.set_keep_above(True)
        self.set_skip_taskbar_hint(True)
        self.set_accept_focus(False)
        self.set_visual(self.get_screen().get_rgba_visual())
        css = Gtk.CssProvider()
        css.load_from_data(b"window, window.background { background-color: transparent; background-image: none; border: none; }")
        self.get_style_context().add_provider(css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.w, self.h = 260, 32
        self.set_size_request(self.w, self.h)
        self.resize(self.w, self.h)
        self.move(cx - self.w // 2, cy + 114)
        self.connect("draw", self.on_draw)
        self.connect("realize", lambda w: (w.get_window().input_shape_combine_region(cairo.Region(), 0, 0), w.get_window().set_override_redirect(True)))
        self.show_all()

    def on_draw(self, _widget, cr: cairo.Context):
        cr.set_operator(cairo.OPERATOR_CLEAR)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)
        cr.set_source_rgba(0.06, 0.09, 0.15, 0.78)
        cr.rectangle(4, 3, self.w - 8, 26)
        cr.fill()
        cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        cr.set_font_size(12.0)
        cr.set_source_rgba(0.38, 0.80, 1.0, 0.98)
        cr.move_to(18, 20)
        cr.show_text(self.label_text)
        return True


def main():
    dur_total = float(sys.argv[1]) if len(sys.argv) > 1 else 45.0
    scr = Gdk.Screen.get_default()
    sw, sh = scr.get_width(), scr.get_height()
    cx_left = sw // 2 - 165
    cx_right = sw // 2 + 165
    cy = sh // 2

    stage3d = Stage3DOverlay(280, 280)
    stage3d.show_all()
    lbl3d = Label3DWindow(cx_left, cy)
    win2d = Compare2DWindow(cx_right, cy)

    t0 = time.time()
    pose_idx = 0
    pose_t0 = t0

    def tick(_w, _fc):
        nonlocal pose_idx, pose_t0
        now = time.time()
        if now - t0 >= dur_total:
            stage3d.shutdown()
            Gtk.main_quit()
            return False

        pose, pname, pdur = POSES[pose_idx]
        elapsed = now - pose_t0
        if elapsed >= pdur:
            pose_idx = (pose_idx + 1) % len(POSES)
            pose_t0 = now
            pose, pname, pdur = POSES[pose_idx]
            elapsed = 0.0

        pose_p = min(1.0, elapsed / pdur)
        facing = 1 if (int((now - t0) / 6.0) % 2 == 0) else -1
        vx = (280.0 * facing) if pose == "fly" else ((120.0 * facing) if pose == "walk" else 0.0)
        vy = math.sin(now * 3.5) * 40.0 if pose == "fly" else 0.0

        # Gentle orbital motion when flying/walking so André sees real movement!
        dx = int(math.sin(elapsed * 2.4) * 55) if pose in ("fly", "walk") else 0
        dy = int(math.sin(elapsed * 3.2) * 20) if pose == "fly" else 0

        stage3d.sync(cx_left + dx, cy + 50 + dy, 128.0, pose, pose_p, facing, vx, vy, 0.0, 0.0)
        lbl3d.label_text = f"1) 3D WEBGL2 — {pname}"
        lbl3d.queue_draw()

        win2d.move(cx_right + dx - win2d.w // 2, cy + dy - win2d.h // 2)
        win2d.pose = pose
        win2d.pose_p = pose_p
        win2d.facing = facing
        win2d.vx = vx
        win2d.vy = vy
        win2d.label_text = f"2) 2D FRAME-A-FRAME — {pname}"
        win2d.queue_draw()
        return True

    win2d.add_tick_callback(tick)
    signal.signal(signal.SIGTERM, lambda *_: (stage3d.shutdown(), Gtk.main_quit()))
    signal.signal(signal.SIGINT, lambda *_: (stage3d.shutdown(), Gtk.main_quit()))
    Gtk.main()


if __name__ == "__main__":
    main()
