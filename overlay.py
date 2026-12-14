#!/usr/bin/env python3
"""
Ponteiro (Muse) v1.0.3 — Modern Codex-style Virtual Pointer Overlay (Linux X11)
Smooth Bezier arrow, soft blue contour glow, drop shadow, tilt/settle, click ripples, and 15s fade auto-hide.
"""

import json
import math
import os
import signal
import socket
import threading
import time
from pathlib import Path

import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

import xcursor  # noqa: E402

CONFIG_DIR = Path.home() / ".config" / "ponteiro-muse"
CONFIG_FILE = CONFIG_DIR / "config.json"
PID_FILE = CONFIG_DIR / "overlay.pid"
SOCK_FILE = CONFIG_DIR / "ponteiro.sock"

DEFAULT_CONFIG = {
    "style": "codex-black",
    "color": "#3B82F6",
    "alpha": 0.85,
    "size": 34,
    "glow": 0.75,
    "animations": True,
    "trail": False,
}

# Generous canvas padding so glow + shadow + 26px click ripple never clip
PAD = 38
WIN_W = 116
WIN_H = 116


def hex_to_rgb(hex_color: str) -> tuple[float, float, float]:
    h = hex_color.strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) != 6:
        return (0.231, 0.510, 0.965)
    try:
        return (
            int(h[0:2], 16) / 255.0,
            int(h[2:4], 16) / 255.0,
            int(h[4:6], 16) / 255.0,
        )
    except ValueError:
        return (0.231, 0.510, 0.965)


def load_config() -> dict:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    if not CONFIG_FILE.exists():
        CONFIG_FILE.write_text(json.dumps(DEFAULT_CONFIG, indent=2) + "\n")
        return dict(DEFAULT_CONFIG)
    try:
        data = json.loads(CONFIG_FILE.read_text())
        cfg = dict(DEFAULT_CONFIG)
        cfg.update(data)
        return cfg
    except Exception:
        return dict(DEFAULT_CONFIG)


def trace_modern_arrow(cr: cairo.Context, size: float):
    """
    Modern tailless arrow (Codex-like): filled triangle with rounded
    corners, no tail stem. Hotspot at (0, 0), normalized to height=34,
    scaled by size/34.0.
    """
    s = size / 34.0
    cr.new_path()
    # Rounded tip at top-left, hotspot (0, 0)
    cr.move_to(0.0 * s, 3.0 * s)
    cr.curve_to(0.0 * s, 0.6 * s, 2.2 * s, -0.4 * s, 4.2 * s, 0.9 * s)
    # Right diagonal edge down to the wing
    cr.line_to(25.5 * s, 17.5 * s)
    # Rounded wing tip, curving back inward
    cr.curve_to(27.6 * s, 19.1 * s, 26.8 * s, 21.6 * s, 24.2 * s, 21.7 * s)
    cr.line_to(15.0 * s, 22.1 * s)
    # Inner notch: straight diagonal down-left, no tail stem
    cr.line_to(7.6 * s, 29.6 * s)
    # Rounded bottom-left corner
    cr.curve_to(5.6 * s, 31.6 * s, 2.4 * s, 31.8 * s, 1.2 * s, 29.9 * s)
    cr.curve_to(0.4 * s, 28.6 * s, 0.0 * s, 27.0 * s, 0.0 * s, 25.0 * s)
    # Left vertical edge back up to the tip
    cr.line_to(0.0 * s, 3.0 * s)
    cr.close_path()


class MusePointerOverlay(Gtk.Window):
    def __init__(self, init_x: int = 600, init_y: int = 400):
        super().__init__(type=Gtk.WindowType.POPUP)
        self.cfg = load_config()
        self.rgb = hex_to_rgb(self.cfg["color"])
        self.alpha = float(self.cfg.get("alpha", 0.85))
        self.glow_strength = float(self.cfg.get("glow", 0.75))
        self.animations = bool(self.cfg.get("animations", True))
        self.base_size = float(self.cfg.get("size", 34))
        self.style = str(self.cfg.get("style", "codex-black"))
        self.custom_cursor = None
        self.load_style_surface()

        self.mx = init_x
        self.my = init_y
        self.last_activity = time.time()
        self.opacity = 1.0
        self.fade_mode = None  # "in" | "out" | None
        self.fade_start = 0.0

        # Motion tilt & settle state
        self.tilt_rad = 0.0
        self.tilt_target = 0.0
        self.last_move_ts = 0.0

        # Active click ripples: list of dicts {start, duration, r0, r1, color, double_ring}
        self.ripples = []
        self.press_start = 0.0
        self.scroll_pulse_start = 0.0
        self.scroll_dir = 1

        self.anim_timer_id = None

        self.set_app_paintable(True)
        self.set_decorated(False)
        self.set_resizable(False)
        self.set_keep_above(True)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_accept_focus(False)
        self.set_can_focus(False)
        self.set_size_request(WIN_W, WIN_H)
        self.set_default_size(WIN_W, WIN_H)
        self.resize(WIN_W, WIN_H)

        screen = self.get_screen()
        visual = screen.get_rgba_visual()
        if visual is not None and screen.is_composited():
            self.set_visual(visual)

        css = Gtk.CssProvider()
        css.load_from_data(b"window, window.background { background-color: transparent; background-image: none; border: none; box-shadow: none; }")
        self.get_style_context().add_provider(css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        self.connect("draw", self.on_draw)
        self.connect("realize", self.on_realize)
        self.connect("map-event", lambda *_: self.on_realize(self))
        self.move(self.mx - PAD, self.my - PAD)

        # Idle auto-hide check every 1s (0% CPU overhead)
        GLib.timeout_add(1000, self.check_idle)

    def effective_size(self) -> float:
        scale_factor = self.get_scale_factor() or 1
        if scale_factor >= 2:
            return self.base_size
        root = Gdk.get_default_root_window()
        if root is not None:
            rh = root.get_height()
            if rh > 1200:
                return self.base_size * min(1.65, max(1.0, rh / 2160.0 + 0.55))
        return self.base_size

    def on_realize(self, widget):
        empty_region = cairo.Region()
        self.get_window().input_shape_combine_region(empty_region, 0, 0)
        self.get_window().set_override_redirect(True)

    def ensure_anim_loop(self):
        if self.anim_timer_id is None:
            self.anim_timer_id = GLib.timeout_add(16, self.on_anim_tick)

    def wake_up(self):
        self.last_activity = time.time()
        if not self.get_visible():
            self.opacity = 0.0 if self.animations else 1.0
            self.resize(WIN_W, WIN_H)
            self.show_all()
            self.move(self.mx - PAD, self.my - PAD)
            if self.animations:
                self.fade_mode = "in"
                self.fade_start = time.time()
                self.ensure_anim_loop()
        elif self.fade_mode == "out":
            self.fade_mode = "in"
            self.fade_start = time.time()
            self.ensure_anim_loop()

    def set_virtual_pos(self, x: int, y: int):
        dx = x - self.mx
        dy = y - self.my
        self.mx = x
        self.my = y
        self.wake_up()
        self.move(x - PAD, y - PAD)

        if self.animations and (abs(dx) + abs(dy) > 1):
            # Subtle tilt in horizontal movement direction (max 8 degrees)
            max_tilt = math.radians(8.0)
            self.tilt_target = max(-max_tilt, min(max_tilt, dx * 0.0045))
            self.last_move_ts = time.time()
            self.ensure_anim_loop()
        return False

    def trigger_click(self, kind: str = "left"):
        self.wake_up()
        if not self.animations:
            return False
        now = time.time()
        self.press_start = now
        if kind == "double":
            self.ripples.append({"start": now, "dur": 0.35, "r0": 6.0, "r1": 26.0, "rgb": self.rgb, "double": False})
            self.ripples.append({"start": now + 0.11, "dur": 0.35, "r0": 6.0, "r1": 28.0, "rgb": self.rgb, "double": False})
        elif kind == "right":
            self.ripples.append({"start": now, "dur": 0.38, "r0": 6.0, "r1": 26.0, "rgb": (0.66, 0.33, 0.97), "double": True})
        else:
            self.ripples.append({"start": now, "dur": 0.35, "r0": 6.0, "r1": 26.0, "rgb": self.rgb, "double": False})
        self.ensure_anim_loop()
        return False

    def trigger_scroll(self, direction: str = "down"):
        self.wake_up()
        if not self.animations:
            return False
        self.scroll_pulse_start = time.time()
        self.scroll_dir = -1 if direction == "up" else 1
        self.ensure_anim_loop()
        return False

    def check_idle(self):
        if time.time() - self.last_activity > 15.0 and self.get_visible() and self.fade_mode != "out":
            if self.animations:
                self.fade_mode = "out"
                self.fade_start = time.time()
                self.ensure_anim_loop()
            else:
                self.hide()
        return True

    def on_anim_tick(self):
        now = time.time()
        keep_running = False

        # Fade in / out
        if self.fade_mode == "in":
            t = min(1.0, (now - self.fade_start) / 0.15)
            self.opacity = t
            if t >= 1.0:
                self.fade_mode = None
            else:
                keep_running = True
        elif self.fade_mode == "out":
            t = min(1.0, (now - self.fade_start) / 0.25)
            self.opacity = 1.0 - t
            if t >= 1.0:
                self.fade_mode = None
                self.hide()
                self.anim_timer_id = None
                return False
            keep_running = True

        # Tilt & spring settle
        if now - self.last_move_ts > 0.08:
            self.tilt_target = 0.0
        self.tilt_rad += (self.tilt_target - self.tilt_rad) * 0.28
        if abs(self.tilt_rad) > 0.002 or abs(self.tilt_target) > 0.002:
            keep_running = True
        else:
            self.tilt_rad = 0.0

        # Press dip (90ms dip + 140ms spring back)
        if self.press_start > 0 and now - self.press_start < 0.25:
            keep_running = True

        # Scroll pulse
        if self.scroll_pulse_start > 0 and now - self.scroll_pulse_start < 0.25:
            keep_running = True

        # Active ripples
        self.ripples = [rp for rp in self.ripples if now - rp["start"] < rp["dur"]]
        if self.ripples:
            keep_running = True

        self.queue_draw()
        if not keep_running:
            self.anim_timer_id = None
            return False
        return True

    def load_style_surface(self):
        self.custom_cursor = None
        if self.style in ("codex-black", "codex-white"):
            return
        themes = dict(xcursor.list_cursor_themes())
        cpath = themes.get(self.style)
        if cpath is None:
            return
        parsed = xcursor.load_xcursor_image(cpath)
        if parsed is None:
            return
        surf, w, h, xhot, yhot = parsed
        data = surf.get_data()
        min_y, max_y = h, 0
        for yy in range(h):
            row_off = yy * w * 4
            for xx in range(w):
                if data[row_off + xx * 4 + 3] > 20:
                    if yy < min_y:
                        min_y = yy
                    if yy > max_y:
                        max_y = yy
        vis_h = max(16, max_y - min_y + 1) if max_y >= min_y else h
        self.custom_cursor = (surf, w, h, xhot, yhot, vis_h)

    def reload_config(self):
        self.cfg = load_config()
        self.rgb = hex_to_rgb(self.cfg["color"])
        self.alpha = float(self.cfg.get("alpha", 0.85))
        self.glow_strength = float(self.cfg.get("glow", 0.75))
        self.animations = bool(self.cfg.get("animations", True))
        self.base_size = float(self.cfg.get("size", 34))
        self.style = str(self.cfg.get("style", "codex-black"))
        self.load_style_surface()
        self.queue_draw()
        return False

    def on_draw(self, widget, cr: cairo.Context):
        cr.set_operator(cairo.OPERATOR_CLEAR)
        cr.paint()

        if self.opacity <= 0.01:
            return True

        cr.set_operator(cairo.OPERATOR_OVER)
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)

        now = time.time()
        size = self.effective_size()
        r, g, b = self.rgb
        op = self.opacity

        # 1. Click ripples around hotspot (PAD, PAD)
        for rp in self.ripples:
            dt = now - rp["start"]
            if dt < 0 or dt >= rp["dur"]:
                continue
            p = dt / rp["dur"]
            ease = 1.0 - (1.0 - p) ** 3
            rad = rp["r0"] + (rp["r1"] - rp["r0"]) * ease
            ra = 0.52 * (1.0 - p) * op
            rr, rg, rb = rp["rgb"]
            cr.new_path()
            cr.arc(PAD, PAD, rad, 0, 2 * math.pi)
            cr.set_source_rgba(rr, rg, rb, ra)
            cr.set_line_width(2.2 * (1.0 - 0.5 * p))
            cr.stroke()
            if rp.get("double") and rad > 9.0:
                cr.new_path()
                cr.arc(PAD, PAD, rad * 0.65, 0, 2 * math.pi)
                cr.set_source_rgba(rr, rg, rb, ra * 0.8)
                cr.set_line_width(1.6)
                cr.stroke()

        # Scroll pulse
        if self.scroll_pulse_start > 0:
            sdt = now - self.scroll_pulse_start
            if sdt < 0.25:
                sp = sdt / 0.25
                sy_off = self.scroll_dir * 10.0 * sp
                sa = 0.55 * (1.0 - sp) * op
                cr.new_path()
                cr.arc(PAD + 4.0, PAD + 4.0 + sy_off, 3.2, 0, 2 * math.pi)
                cr.set_source_rgba(r, g, b, sa)
                cr.fill()

        # Press dip scale pivoting at tip (PAD, PAD)
        scale = 1.0
        if self.press_start > 0:
            pdt = now - self.press_start
            if pdt < 0.09:
                scale = 1.0 - 0.08 * (pdt / 0.09)
            elif pdt < 0.23:
                t = (pdt - 0.09) / 0.14
                scale = 0.92 + 0.08 * (1.0 - (1.0 - t) ** 2)

        if self.custom_cursor is not None:
            surf, cw, ch, xhot, yhot, vis_h = self.custom_cursor
            c_scale = size / float(vis_h)
            gs = max(0.0, min(1.0, self.glow_strength)) * op

            # Drop shadow (0, 4)
            cr.save()
            cr.translate(PAD, PAD + 4.0)
            cr.rotate(self.tilt_rad)
            cr.scale(scale * c_scale, scale * c_scale)
            cr.set_source_rgba(0.0, 0.0, 0.0, 0.28 * op)
            cr.mask_surface(surf, -xhot, -yhot)
            cr.restore()

            # Silhouette-hugging contour glow
            cr.save()
            cr.translate(PAD, PAD)
            cr.rotate(self.tilt_rad)
            cr.scale(scale, scale)
            if gs > 0.01:
                for ring_r, ring_a in [(6.5, 0.04), (4.0, 0.07), (2.0, 0.12)]:
                    cr.set_source_rgba(r, g, b, ring_a * gs)
                    for ang_i in range(8):
                        ang = ang_i * (math.pi / 4.0)
                        ox = math.cos(ang) * ring_r
                        oy = math.sin(ang) * ring_r
                        cr.save()
                        cr.translate(ox, oy)
                        cr.scale(c_scale, c_scale)
                        cr.mask_surface(surf, -xhot, -yhot)
                        cr.restore()

            cr.scale(c_scale, c_scale)
            cr.set_source_surface(surf, -xhot, -yhot)
            pat = cr.get_source()
            pat.set_filter(cairo.FILTER_BEST)
            cr.paint_with_alpha(op)
            cr.restore()
            return True

        # 2. Drop shadow offset (0, 4) with soft multi-pass blur
        cr.save()
        cr.translate(PAD, PAD + 4.0)
        cr.rotate(self.tilt_rad)
        cr.scale(scale, scale)
        for sw, sa in [(7.0, 0.05), (4.5, 0.09), (2.2, 0.16)]:
            trace_modern_arrow(cr, size)
            cr.set_source_rgba(0.0, 0.0, 0.0, sa * op)
            cr.set_line_width(sw)
            cr.stroke()
        trace_modern_arrow(cr, size)
        cr.set_source_rgba(0.0, 0.0, 0.0, 0.22 * op)
        cr.fill()
        cr.restore()

        # 3. Real soft blue contour glow (multi-pass gaussian-like falloff)
        cr.save()
        cr.translate(PAD, PAD)
        cr.rotate(self.tilt_rad)
        cr.scale(scale, scale)
        gs = max(0.0, min(1.0, self.glow_strength)) * op
        if gs > 0.01:
            glow_layers = [
                (20.0, 0.025),
                (16.0, 0.040),
                (12.5, 0.065),
                (9.5, 0.095),
                (6.8, 0.140),
                (4.4, 0.200),
                (2.4, 0.280),
            ]
            for gw, ga in glow_layers:
                trace_modern_arrow(cr, size)
                cr.set_source_rgba(r, g, b, ga * gs)
                cr.set_line_width(gw)
                cr.stroke()

        # 4. Body: codex-white or codex-black (default)
        trace_modern_arrow(cr, size)
        grad = cairo.LinearGradient(0.0, 0.0, 0.0, size)
        if self.style == "codex-white":
            grad.add_color_stop_rgba(0.0, 1.0, 1.0, 1.0, 0.98 * op)
            grad.add_color_stop_rgba(1.0, 0.91, 0.933, 0.969, 0.98 * op)
            cr.set_source(grad)
            cr.fill_preserve()
            cr.set_source_rgba(0.06, 0.09, 0.16, 0.88 * op)
            cr.set_line_width(1.25)
        else:
            grad.add_color_stop_rgba(0.0, 0.10, 0.10, 0.12, 0.98 * op)
            grad.add_color_stop_rgba(1.0, 0.0, 0.0, 0.0, 0.98 * op)
            cr.set_source(grad)
            cr.fill_preserve()
            cr.set_source_rgba(1.0, 1.0, 1.0, 0.92 * op)
            cr.set_line_width(1.5)
        cr.stroke()
        cr.restore()

        return True


def start_ipc_server(win: MusePointerOverlay):
    if SOCK_FILE.exists():
        try:
            SOCK_FILE.unlink()
        except OSError:
            pass

    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(str(SOCK_FILE))
    srv.listen(16)

    def serve():
        while True:
            try:
                conn, _ = srv.accept()
            except OSError:
                break
            try:
                data = conn.recv(4096).decode("utf-8").strip()
                if not data:
                    conn.close()
                    continue
                req = json.loads(data)
                cmd = req.get("cmd")
                if cmd == "move":
                    GLib.idle_add(win.set_virtual_pos, int(req["x"]), int(req["y"]))
                    conn.sendall(b'{"ok":true}\n')
                elif cmd == "click":
                    GLib.idle_add(win.trigger_click, str(req.get("kind", "left")))
                    conn.sendall(b'{"ok":true}\n')
                elif cmd == "scroll":
                    GLib.idle_add(win.trigger_scroll, str(req.get("direction", "down")))
                    conn.sendall(b'{"ok":true}\n')
                elif cmd == "pos":
                    resp = json.dumps({"x": win.mx, "y": win.my}) + "\n"
                    conn.sendall(resp.encode("utf-8"))
                elif cmd == "reload":
                    GLib.idle_add(win.reload_config)
                    conn.sendall(b'{"ok":true}\n')
                elif cmd == "hide":
                    GLib.idle_add(win.hide)
                    conn.sendall(b'{"ok":true}\n')
                else:
                    conn.sendall(b'{"error":"unknown cmd"}\n')
            except Exception as e:
                try:
                    conn.sendall((json.dumps({"error": str(e)}) + "\n").encode("utf-8"))
                except Exception:
                    pass
            finally:
                conn.close()

    t = threading.Thread(target=serve, daemon=True)
    t.start()
    return srv


def main():
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    PID_FILE.write_text(str(os.getpid()))

    win = MusePointerOverlay(init_x=600, init_y=400)
    win.show_all()
    srv = start_ipc_server(win)

    def cleanup():
        try:
            srv.close()
        except Exception:
            pass
        for f in (PID_FILE, SOCK_FILE):
            if f.exists():
                try:
                    f.unlink()
                except OSError:
                    pass

    def handle_sigusr1(signum, frame):
        GLib.idle_add(win.reload_config)

    def handle_sigterm(signum, frame):
        cleanup()
        Gtk.main_quit()

    signal.signal(signal.SIGUSR1, handle_sigusr1)
    signal.signal(signal.SIGTERM, handle_sigterm)
    signal.signal(signal.SIGINT, handle_sigterm)

    try:
        Gtk.main()
    finally:
        cleanup()


if __name__ == "__main__":
    main()
