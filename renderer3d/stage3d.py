#!/usr/bin/env python3
"""
Hardware-Accelerated 3D WebGL2 Stage for Ponteiro (Muse) — Option 1 (invincible-3d).
Runs Three.js inside a transparent click-through WebKit2GTK overlay window on GPU.
"""

import functools
import http.server
import json
import socketserver
import threading
import time
from pathlib import Path

import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("WebKit2", "4.1")
from gi.repository import Gdk, Gtk, WebKit2  # noqa: E402

RENDERER_DIR = Path(__file__).resolve().parent


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format, *args):
        pass


class _ReusableTCPServer(socketserver.TCPServer):
    allow_reuse_address = True


class Stage3DOverlay(Gtk.Window):
    """Transparent click-through WebGL2 3D character window synchronized with MusePointerOverlay."""

    def __init__(self, width: int = 240, height: int = 240):
        super().__init__(type=Gtk.WindowType.POPUP)
        self._w = width
        self._h = height
        self._port = self._start_http_server()
        self._last_js_t = 0.0
        self._last_payload = ""

        self.set_app_paintable(True)
        self.set_decorated(False)
        self.set_resizable(False)
        self.set_keep_above(True)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_accept_focus(False)
        self.set_can_focus(False)
        self.set_size_request(width, height)
        self.set_default_size(width, height)
        self.resize(width, height)

        screen = self.get_screen()
        visual = screen.get_rgba_visual()
        if visual is not None and screen.is_composited():
            self.set_visual(visual)

        css = Gtk.CssProvider()
        css.load_from_data(b"window, window.background { background-color: transparent; background-image: none; border: none; }")
        self.get_style_context().add_provider(css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        self.webview = WebKit2.WebView()
        self.webview.set_background_color(Gdk.RGBA(0, 0, 0, 0))
        st = self.webview.get_settings()
        st.set_enable_webgl(True)
        st.set_hardware_acceleration_policy(WebKit2.HardwareAccelerationPolicy.ALWAYS)
        self.add(self.webview)

        self.connect("realize", self._on_realize)
        self.connect("map-event", lambda *_: self._on_realize(self))
        self.webview.load_uri(f"http://127.0.0.1:{self._port}/invincible3d.html")

    def _start_http_server(self) -> int:
        handler = functools.partial(_QuietHandler, directory=str(RENDERER_DIR))
        self._srv = _ReusableTCPServer(("127.0.0.1", 0), handler)
        port = self._srv.server_address[1]
        threading.Thread(target=self._srv.serve_forever, daemon=True).start()
        return port

    def _on_realize(self, _widget):
        win = self.get_window()
        if win is not None:
            win.input_shape_combine_region(cairo.Region(), 0, 0)
            win.set_override_redirect(True)

    def sync(self, mx: int, my: int, size: float, pose: str, pose_p: float, facing: int, vx: float, vy: float, tilt: float, look: float):
        side = max(180, min(320, int(size * 2.15)))
        if abs(side - self._w) >= 8:
            self._w = self._h = side
            self.set_size_request(side, side)
            self.resize(side, side)
            if self.get_window() is not None:
                self.get_window().resize(side, side)

        # Anchor character feet/center smoothly on (mx, my)
        self.move(int(mx - self._w // 2), int(my - int(self._h * 0.72)))

        now = time.time()
        payload = json.dumps({
            "pose": pose,
            "pose_p": round(pose_p, 3),
            "facing": int(facing),
            "vx": round(vx, 1),
            "vy": round(vy, 1),
            "tilt": round(tilt, 3),
            "look": round(look, 3),
        }, separators=(",", ":"))
        if payload != self._last_payload and (now - self._last_js_t) >= 0.032:
            self._last_js_t = now
            self._last_payload = payload
            try:
                self.webview.evaluate_javascript(f"window.updateState&&window.updateState({payload});", -1, None, None, None, None, None)
            except Exception:
                try:
                    self.webview.run_javascript(f"window.updateState&&window.updateState({payload});", None, None)
                except Exception:
                    pass

    def shutdown(self):
        try:
            self._srv.shutdown()
        except Exception:
            pass
