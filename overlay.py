#!/usr/bin/env python3
"""
Ponteiro (Muse) — Independent Virtual Arrow Overlay with Soft Contour Glow
Draws Muse's own virtual arrow pointer at (mx, my) without touching the user's cursor.
"""

import json
import os
import signal
import socket
import time
import threading
from pathlib import Path

import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

CONFIG_DIR = Path.home() / ".config" / "ponteiro-muse"
CONFIG_FILE = CONFIG_DIR / "config.json"
PID_FILE = CONFIG_DIR / "overlay.pid"
SOCK_FILE = CONFIG_DIR / "ponteiro.sock"

DEFAULT_CONFIG = {
    "color": "#3B82F6",
    "alpha": 0.55,
}

# Arrow tip offset inside the transparent window
PAD = 14
WIN_W = 54
WIN_H = 54


def hex_to_rgb(hex_color: str) -> tuple[float, float, float]:
    h = hex_color.strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) != 6:
        return (0.0, 0.9, 1.0)
    try:
        return (
            int(h[0:2], 16) / 255.0,
            int(h[2:4], 16) / 255.0,
            int(h[4:6], 16) / 255.0,
        )
    except ValueError:
        return (0.0, 0.9, 1.0)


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


def trace_arrow_path(cr: cairo.Context, ox: float, oy: float):
    """Sleek, compact modern pointer arrow with tip at (ox, oy)."""
    points = [
        (0.0, 0.0),
        (0.0, 15.2),
        (3.8, 11.8),
        (6.6, 17.8),
        (8.6, 16.9),
        (5.8, 10.9),
        (10.8, 10.9),
    ]
    cr.new_path()
    cr.move_to(ox + points[0][0], oy + points[0][1])
    for px, py in points[1:]:
        cr.line_to(ox + px, oy + py)
    cr.close_path()


class MusePointerOverlay(Gtk.Window):
    def __init__(self, init_x: int = 500, init_y: int = 500):
        super().__init__(type=Gtk.WindowType.POPUP)
        self.cfg = load_config()
        self.rgb = hex_to_rgb(self.cfg["color"])
        self.alpha = float(self.cfg.get("alpha", 0.45))
        self.mx = init_x
        self.my = init_y
        self.last_activity = time.time()
        GLib.timeout_add(1000, self.check_idle)

        self.set_app_paintable(True)
        self.set_decorated(False)
        self.set_keep_above(True)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_accept_focus(False)
        self.set_can_focus(False)
        self.set_default_size(WIN_W, WIN_H)

        screen = self.get_screen()
        visual = screen.get_rgba_visual()
        if visual is not None and screen.is_composited():
            self.set_visual(visual)

        self.connect("draw", self.on_draw)
        self.connect("realize", self.on_realize)
        self.move(self.mx - PAD, self.my - PAD)

    def on_realize(self, widget):
        empty_region = cairo.Region()
        self.get_window().input_shape_combine_region(empty_region, 0, 0)
        self.get_window().set_override_redirect(True)

    def set_virtual_pos(self, x: int, y: int):
        self.mx = x
        self.my = y
        self.last_activity = time.time()
        if not self.get_visible():
            self.show_all()
        self.move(x - PAD, y - PAD)
        return False

    def check_idle(self):
        if time.time() - self.last_activity > 15 and self.get_visible():
            self.hide()
        return True

    def reload_config(self):
        self.cfg = load_config()
        self.rgb = hex_to_rgb(self.cfg["color"])
        self.alpha = float(self.cfg.get("alpha", 0.45))
        self.queue_draw()
        return False

    def on_draw(self, widget, cr: cairo.Context):
        cr.set_operator(cairo.OPERATOR_SOURCE)
        cr.set_source_rgba(0, 0, 0, 0)
        cr.paint()

        cr.set_operator(cairo.OPERATOR_OVER)
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)

        r, g, b = self.rgb
        a = self.alpha

        def trace_arrow():
            pts = [
                (0.0, 0.0),
                (0.0, 22.0),
                (5.4, 17.0),
                (9.4, 25.5),
                (12.2, 24.2),
                (8.2, 15.7),
                (15.4, 15.7),
            ]
            cr.new_path()
            cr.move_to(PAD + pts[0][0], PAD + pts[0][1])
            for px, py in pts[1:]:
                cr.line_to(PAD + px, PAD + py)
            cr.close_path()

        for width, pass_alpha in [(9.0, a * 0.08), (5.5, a * 0.16), (2.6, a * 0.30)]:
            trace_arrow()
            cr.set_source_rgba(r, g, b, pass_alpha)
            cr.set_line_width(width)
            cr.stroke()

        trace_arrow()
        grad = cairo.LinearGradient(PAD, PAD, PAD + 15.0, PAD + 25.0)
        grad.add_color_stop_rgba(0.0, 0.12, 0.16, 0.24, 0.96)
        grad.add_color_stop_rgba(1.0, 0.05, 0.07, 0.12, 0.96)
        cr.set_source(grad)
        cr.fill_preserve()

        cr.set_source_rgba(1.0, 1.0, 1.0, 0.94)
        cr.set_line_width(1.3)
        cr.stroke()

        return False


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
                    x = int(req["x"])
                    y = int(req["y"])
                    GLib.idle_add(win.set_virtual_pos, x, y)
                    conn.sendall(b'{"ok":true}\n')
                elif cmd == "pos":
                    resp = json.dumps({"x": win.mx, "y": win.my}) + "\n"
                    conn.sendall(resp.encode("utf-8"))
                elif cmd == "reload":
                    GLib.idle_add(win.reload_config)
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
