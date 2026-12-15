#!/usr/bin/env python3
"""
Ponteiro (Muse) v1.0.3 — Modern Codex-style Virtual Pointer Overlay (Linux X11)
Smooth Bezier arrow, soft blue contour glow, drop shadow, tilt/settle, click ripples, and 15s fade auto-hide.
"""

import json
import math
import os
import random
import signal
import socket
import subprocess
import threading
import time
from pathlib import Path

import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

import xcursor  # noqa: E402
import invincible  # noqa: E402
import characters  # noqa: E402
import skeleton_rig  # noqa: E402
try:
    from renderer3d.stage3d import Stage3DOverlay  # noqa: E402
except Exception:
    Stage3DOverlay = None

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
    "permanent": True,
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
        self.permanent = bool(self.cfg.get("permanent", True))
        self.custom_cursor = None
        self.char_pack = None
        self.skel_rig = skeleton_rig.InvincibleRig()
        self.stage3d = None
        self.facing = 1
        self.look_angle = 0.0
        self.load_style_surface()

        self.auto_active = False
        self.auto_pose = None
        self.auto_next_pose = None
        self.auto_next_plat = None
        self.auto_win_id = None
        self.auto_win_rect = None
        self.auto_last_win_poll = 0.0
        self.auto_last_kind = ""
        self._wmctrl_lock = threading.Lock()
        self._wmctrl_rects: dict[str, tuple[int, int, int, int]] = {}
        self._wmctrl_inflight = False
        self._frame_counter = 0
        self._mouse_near = False
        self.auto_start = 0.0
        self.auto_dur = 1.0
        self.auto_sx = init_x
        self.auto_sy = init_y
        self.auto_tx = init_x
        self.auto_ty = init_y
        self.auto_pause_until = 0.0

        # Real 60fps 2D physics state (Celeste / Gnomelets / Shimeji)
        self.fx = float(init_x)
        self.fy = float(init_y)
        self.vx = 0.0
        self.vy = 0.0
        self.phys_last_t = time.time()
        self.last_user_mx = -1
        self.last_user_my = -1
        self.last_mouse_poll = 0.0
        self.dodge_cooldown_until = 0.0
        try:
            self.gdk_pointer = Gdk.Display.get_default().get_default_seat().get_pointer()
        except Exception:
            self.gdk_pointer = None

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
        self.press_kind = "left"
        self.scroll_pulse_start = 0.0
        self.scroll_dir = 1
        self.aside_until = 0.0

        self.anim_timer_id = None

        pad, ww, wh = self.win_metrics()
        self.set_app_paintable(True)
        self.set_decorated(False)
        self.set_resizable(False)
        self.set_keep_above(True)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_accept_focus(False)
        self.set_can_focus(False)
        self.set_size_request(ww, wh)
        self.set_default_size(ww, wh)
        self.resize(ww, wh)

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
        self.move(self.mx - pad, self.my - pad)

        # Idle auto-hide check every 1s (0% CPU overhead)
        self._refresh_wmctrl_async()
        GLib.timeout_add(1000, self.check_idle)

    def is_character_style(self) -> bool:
        return self.char_pack is not None or self.style in ("invincible", "invincible-rig", "invincible-3d")

    def win_metrics(self) -> tuple[int, int, int]:
        if self.is_character_style():
            pad = max(130, int(self.effective_size() * 1.25))
            return pad, pad * 2, pad * 2
        return PAD, WIN_W, WIN_H

    def effective_size(self) -> float:
        if self.is_character_style():
            dflt = self.char_pack.default_size if self.char_pack else 110.0
            return max(72.0, min(160.0, dflt if self.base_size < 55 else self.base_size))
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
            # Native VSync-locked 60Hz GTK3 FrameClock callback!
            self.anim_timer_id = self.add_tick_callback(lambda _w, _fc: self.on_anim_tick())

    def wake_up(self):
        self.last_activity = time.time()
        self.auto_active = False
        self.auto_pose = None
        pad, ww, wh = self.win_metrics()
        if not self.get_visible():
            self.opacity = 0.0 if self.animations else 1.0
            self.set_size_request(ww, wh)
            self.resize(ww, wh)
            self.show_all()
            self.move(self.mx - pad, self.my - pad)
            if self.animations or self.is_character_style():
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
        self.fx = float(x)
        self.fy = float(y)
        self.vx = dx * 30.0
        self.vy = dy * 30.0
        self.wake_up()
        pad, _, _ = self.win_metrics()
        self.move(x - pad, y - pad)

        if self.animations and (abs(dx) + abs(dy) > 1):
            if dx < -2:
                self.facing = -1
            elif dx > 2:
                self.facing = 1
            max_tilt = math.radians(14.0 if self.is_character_style() else 8.0)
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
        self.press_kind = kind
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

    def clamp_to_screen(self, x: int, y: int) -> tuple[int, int]:
        scr = self.get_screen()
        sw, sh = scr.get_width(), scr.get_height()
        m = int(self.effective_size() * 0.85) if self.is_character_style() else 16
        cx = max(m, min(sw - m, int(x)))
        cy = max(m, min(sh - m, int(y)))
        return cx, cy

    def _refresh_wmctrl_async(self):
        """Poll wmctrl -lG in a daemon thread so the 60fps GTK FrameClock NEVER blocks."""
        with self._wmctrl_lock:
            if self._wmctrl_inflight:
                return
            self._wmctrl_inflight = True
        sf = self.get_scale_factor() or 1

        def _worker():
            rects: dict[str, tuple[int, int, int, int]] = {}
            try:
                out = subprocess.check_output(["wmctrl", "-lG"], stderr=subprocess.DEVNULL, text=True, timeout=0.4)
                for line in out.splitlines():
                    parts = line.split(None, 7)
                    if len(parts) >= 7:
                        rects[parts[0]] = (
                            int(parts[2]) // sf,
                            int(parts[3]) // sf,
                            int(parts[4]) // sf,
                            int(parts[5]) // sf,
                        )
            except Exception:
                pass
            with self._wmctrl_lock:
                if rects:
                    self._wmctrl_rects = rects
                self._wmctrl_inflight = False

        threading.Thread(target=_worker, daemon=True).start()

    def detect_platforms(self) -> list[dict]:
        """Return visible X11 window rects & taskbar edge strictly inside screen margins (non-blocking)."""
        platforms = []
        scr = self.get_screen()
        sw, sh = scr.get_width(), scr.get_height()
        m = int(self.effective_size() * 0.85) if self.is_character_style() else 60
        platforms.append({"id": "dock", "x1": m, "y": sh - m, "x2": sw - m, "h": 48})
        self._refresh_wmctrl_async()
        with self._wmctrl_lock:
            rects = dict(self._wmctrl_rects)
        for wid, (x, y, w, h) in rects.items():
            if w > 180 and h > 120 and y < sh - m:
                x1 = max(m, x + 32)
                x2 = min(sw - m, x + w - 32)
                py = max(m, y)
                if x2 > x1 + 40:
                    platforms.append({"id": wid, "x1": x1, "y": py, "x2": x2, "h": min(h, sh - py - m)})
        return platforms

    def _query_window_rect(self, win_id: str) -> tuple[int, int, int, int] | None:
        if not win_id or win_id == "dock":
            return None
        with self._wmctrl_lock:
            return self._wmctrl_rects.get(win_id)

    def pick_next_auto_action(self):
        now = time.time()
        scr = self.get_screen()
        sw, sh = scr.get_width(), scr.get_height()
        m = int(self.effective_size() * 0.85) if self.is_character_style() else 60
        self.auto_sx, self.auto_sy = self.clamp_to_screen(int(round(self.fx)), int(round(self.fy)))
        self.fx, self.fy = float(self.auto_sx), float(self.auto_sy)

        # If we just finished flying to a platform, now perform the queued action there (zero teleport!)
        if self.auto_next_pose is not None:
            kind = self.auto_next_pose
            plat = self.auto_next_plat
            self.auto_next_pose = None
            self.auto_next_plat = None
            self.auto_pose = kind
            self.auto_start = now
            self.vx, self.vy = 0.0, 0.0
            self.auto_win_id = plat["id"] if plat else None
            self.auto_win_rect = self._query_window_rect(self.auto_win_id) if self.auto_win_id else None
            if kind == "walk" and plat:
                self.auto_tx = random.randint(plat["x1"], max(plat["x1"] + 20, plat["x2"]))
                self.auto_ty = plat["y"]
                self.auto_dur = max(0.9, min(2.6, abs(self.auto_tx - self.auto_sx) / 130.0))
            elif kind == "climb" and plat:
                self.auto_tx = self.auto_sx
                self.auto_ty = max(m, plat["y"])
                self.auto_dur = max(1.0, min(2.4, abs(self.auto_ty - self.auto_sy) / 85.0))
            elif kind in ("sit", "hang", "sleep"):
                self.auto_tx, self.auto_ty = self.auto_sx, self.auto_sy
                self.auto_dur = random.uniform(2.8, 5.0)
            else:
                self.auto_tx, self.auto_ty = self.auto_sx, self.auto_sy
                self.auto_dur = 1.2
            return

        self.auto_win_id = None
        self.auto_win_rect = None
        choices = [k for k in ("fly", "walk", "sit", "hang", "climb", "jump", "flip", "wave", "sleep") if k != self.auto_last_kind]
        kind = random.choice(choices)
        self.auto_last_kind = kind
        self.auto_start = now
        plats = self.detect_platforms()
        # Prefer actual windows over dock when available so he interacts with open apps
        win_plats = [p for p in plats if p["id"] != "dock"]
        plat = random.choice(win_plats) if (win_plats and random.random() < 0.75) else random.choice(plats)

        if kind == "fly":
            self.auto_pose = "fly"
            self.auto_tx = random.randint(m, max(m + 20, sw - m))
            self.auto_ty = random.randint(m, max(m + 20, sh - m))
            dist = math.hypot(self.auto_tx - self.auto_sx, self.auto_ty - self.auto_sy)
            self.auto_dur = max(0.9, min(2.4, dist / 280.0))
        elif kind == "jump":
            self.auto_pose = "jump"
            self.auto_tx = random.randint(plat["x1"], max(plat["x1"] + 20, plat["x2"]))
            self.auto_ty = plat["y"]
            dist = math.hypot(self.auto_tx - self.auto_sx, self.auto_ty - self.auto_sy)
            self.auto_dur = max(0.65, min(1.2, dist / 340.0))
            # Launch with real parabolic gravity velocity (Gnomelets / Celeste)
            g = 1200.0
            self.vx = (self.auto_tx - self.auto_sx) / self.auto_dur
            self.vy = (self.auto_ty - self.auto_sy - 0.5 * g * (self.auto_dur ** 2)) / self.auto_dur
        elif kind == "flip":
            self.auto_pose = "flip"
            self.auto_tx, self.auto_ty = self.auto_sx, self.auto_sy
            self.auto_dur = 0.72
        elif kind == "wave":
            self.auto_pose = "wave"
            self.auto_tx, self.auto_ty = self.auto_sx, self.auto_sy
            self.auto_dur = random.uniform(1.6, 2.4)
        else:
            if kind == "climb":
                tx = plat["x1"] if random.random() < 0.5 else plat["x2"]
                ty = min(sh - m, plat["y"] + min(150, plat["h"]))
            else:
                tx = random.randint(plat["x1"], max(plat["x1"] + 20, plat["x2"]))
                ty = plat["y"]
            self.auto_pose = "fly"
            self.auto_tx, self.auto_ty = self.clamp_to_screen(tx, ty)
            dist = math.hypot(self.auto_tx - self.auto_sx, self.auto_ty - self.auto_sy)
            self.auto_dur = max(0.65, min(2.0, dist / 300.0))
            self.auto_next_pose = kind
            self.auto_next_plat = plat

    def check_idle(self):
        idle_sec = time.time() - self.last_activity
        if self.is_character_style() and self.permanent:
            if idle_sec > 4.0 and not self.auto_active and self.get_visible():
                self.auto_active = True
                self.auto_pause_until = 0.0
                self.pick_next_auto_action()
                self.ensure_anim_loop()
            return True
        if idle_sec > 15.0 and self.get_visible() and self.fade_mode != "out":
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

        dt_phys = min(0.05, max(0.004, now - self.phys_last_t))
        self.phys_last_t = now

        if self.is_character_style() and self.get_visible() and self.animations:
            keep_running = True
            if self.auto_active:
                # 1. Mouse awareness: react to Andre's physical cursor (Gdk pointer is ALREADY logical coords!)
                if self.gdk_pointer is not None and now - self.last_mouse_poll > 0.032:
                    self.last_mouse_poll = now
                    try:
                        _, ux, uy = self.gdk_pointer.get_position()
                        mdist = math.hypot(ux - self.fx, uy - self.fy)
                        uspd = math.hypot(ux - self.last_user_mx, uy - self.last_user_my) if self.last_user_mx >= 0 else 0.0
                        self.last_user_mx, self.last_user_my = ux, uy
                        self._mouse_near = mdist < 340.0
                        if mdist < 320.0:
                            dx_u = (ux - self.fx) * self.facing
                            dy_u = uy - self.fy
                            self.look_angle = max(-0.55, min(0.55, math.atan2(dy_u, max(40.0, abs(dx_u)))))
                            if mdist < 240.0 and self.auto_pose in ("sit", "idle", "wave", "sleep"):
                                self.facing = 1 if ux >= self.fx else -1
                        else:
                            self.look_angle *= 0.90
                        if mdist < 72.0 and uspd > 6.0 and now > self.dodge_cooldown_until:
                            # Playful dodge away from cursor poke!
                            self.dodge_cooldown_until = now + 1.4
                            self.auto_pose = "dodge"
                            self.auto_next_pose = None
                            self.auto_win_id = None
                            self.auto_start = now
                            self.auto_dur = 0.50
                            ang = math.atan2(self.fy - uy, self.fx - ux) + random.uniform(-0.35, 0.35)
                            tx, ty = self.clamp_to_screen(int(self.fx + math.cos(ang) * 220), int(self.fy + math.sin(ang) * 160))
                            self.auto_tx, self.auto_ty = tx, ty
                            self.vx, self.vy = math.cos(ang) * 560.0, math.sin(ang) * 440.0
                    except Exception:
                        pass

                # 2. Window-ride tracking (hermes-chan / Shimeji): stay glued if user drags the window!
                if self.auto_win_id and self.auto_win_id != "dock" and now - self.auto_last_win_poll > 0.75:
                    self.auto_last_win_poll = now
                    self._refresh_wmctrl_async()
                    cur_r = self._query_window_rect(self.auto_win_id)
                    if cur_r is None:
                        # Window closed! Fall with gravity then catch mid-air!
                        self.auto_win_id = None
                        self.auto_pose = "fall"
                        self.auto_start = now
                        self.auto_dur = 0.55
                        self.vy = 60.0
                    elif self.auto_win_rect is not None:
                        dx_w = cur_r[0] - self.auto_win_rect[0]
                        dy_w = cur_r[1] - self.auto_win_rect[1]
                        if dx_w != 0 or dy_w != 0:
                            self.fx, self.fy = self.clamp_to_screen(int(self.fx + dx_w), int(self.fy + dy_w))
                            self.auto_tx, self.auto_ty = self.clamp_to_screen(self.auto_tx + dx_w, self.auto_ty + dy_w)
                        self.auto_win_rect = cur_r

                # 3. Real 60fps 2D Physics step
                if now >= self.auto_pause_until:
                    elapsed = now - self.auto_start
                    if self.auto_pose in ("fly", "dodge"):
                        # Hooke's law spring-damper flight toward (auto_tx, auto_ty)
                        k_f = 22.0 if self.auto_pose == "dodge" else 14.0
                        c_f = 6.2 if self.auto_pose == "dodge" else 5.2
                        ax = k_f * (self.auto_tx - self.fx) - c_f * self.vx
                        ay = k_f * (self.auto_ty - self.fy) - c_f * self.vy
                        self.vx += ax * dt_phys
                        self.vy += ay * dt_phys
                        self.fx += self.vx * dt_phys
                        self.fy += self.vy * dt_phys
                        if abs(self.vx) > 15.0:
                            self.facing = 1 if self.vx > 0 else -1
                            self.tilt_target = max(-0.28, min(0.28, self.vx * 0.00055))
                            self.last_move_ts = now
                        if math.hypot(self.auto_tx - self.fx, self.auto_ty - self.fy) < 8.0 or elapsed >= self.auto_dur + 0.5:
                            self.fx, self.fy = float(self.auto_tx), float(self.auto_ty)
                            self.vx, self.vy = 0.0, 0.0
                            if self.auto_next_pose is None:
                                self.auto_pause_until = now + random.uniform(0.5, 1.4)
                            self.pick_next_auto_action()
                    elif self.auto_pose == "jump":
                        # Real gravity arc (Gnomelets / Celeste)
                        self.vy += 1200.0 * dt_phys
                        self.fx += self.vx * dt_phys
                        self.fy += self.vy * dt_phys
                        if abs(self.vx) > 10.0:
                            self.facing = 1 if self.vx > 0 else -1
                        if elapsed >= self.auto_dur:
                            self.fx, self.fy = float(self.auto_tx), float(self.auto_ty)
                            self.vx, self.vy = 0.0, 0.0
                            self.auto_pause_until = now + random.uniform(0.5, 1.4)
                            self.pick_next_auto_action()
                    elif self.auto_pose == "fall":
                        self.vy += 1500.0 * dt_phys
                        self.fy += self.vy * dt_phys
                        if elapsed >= self.auto_dur:
                            self.vy = -120.0
                            self.pick_next_auto_action()
                    elif self.auto_pose in ("walk", "climb"):
                        p = min(1.0, elapsed / max(0.1, self.auto_dur))
                        ease = p * p * (3.0 - 2.0 * p)
                        new_fx = self.auto_sx + (self.auto_tx - self.auto_sx) * ease
                        new_fy = self.auto_sy + (self.auto_ty - self.auto_sy) * ease
                        self.vx = (new_fx - self.fx) / dt_phys
                        self.vy = (new_fy - self.fy) / dt_phys
                        self.fx, self.fy = new_fx, new_fy
                        if abs(self.vx) > 5.0:
                            self.facing = 1 if self.vx > 0 else -1
                        if p >= 1.0:
                            self.vx, self.vy = 0.0, 0.0
                            self.auto_pause_until = now + random.uniform(0.6, 1.6)
                            self.pick_next_auto_action()
                    else:
                        self.vx *= 0.85
                        self.vy *= 0.85
                        if elapsed >= self.auto_dur:
                            self.auto_pause_until = now + random.uniform(0.5, 1.5)
                            self.pick_next_auto_action()

                    nx, ny = self.clamp_to_screen(int(round(self.fx)), int(round(self.fy)))
                    self.fx, self.fy = float(nx), float(ny)
                    if nx != self.mx or ny != self.my:
                        self.mx, self.my = nx, ny
                        pad, _, _ = self.win_metrics()
                        self.move(nx - pad, ny - pad)

        self._frame_counter += 1
        calm_idle = (
            self.is_character_style()
            and self.auto_active
            and self.auto_pose in ("sleep", "sit", "hang")
            and abs(self.vx) < 2.0
            and abs(self.vy) < 2.0
            and not self.ripples
            and self.fade_mode is None
            and not self._mouse_near
            and (self.press_start <= 0 or now - self.press_start >= 0.35)
        )
        if not calm_idle or (self._frame_counter % 2 == 0):
            self.queue_draw()
        if not keep_running:
            self.anim_timer_id = None
            return False
        return True

    def load_style_surface(self):
        self.custom_cursor = None
        self.char_pack = None
        if self.style in ("codex-black", "codex-white"):
            return
        pack_ids = {pid for pid, _ in characters.list_character_packs()}
        if self.style in pack_ids:
            if self.stage3d is not None:
                self.stage3d.hide()
            try:
                self.char_pack = characters.CharacterPack(self.style)
                return
            except Exception:
                self.char_pack = None
        if self.style in ("invincible", "invincible-rig", "invincible-3d"):
            if self.style == "invincible-3d" and Stage3DOverlay is not None:
                if self.stage3d is None:
                    self.stage3d = Stage3DOverlay()
                self.stage3d.show_all()
            elif self.stage3d is not None:
                self.stage3d.hide()
            return
        if self.stage3d is not None:
            self.stage3d.hide()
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
        self.permanent = bool(self.cfg.get("permanent", True))
        self.load_style_surface()
        pad, ww, wh = self.win_metrics()
        self.set_size_request(ww, wh)
        self.resize(ww, wh)
        if self.get_window() is not None:
            self.get_window().resize(ww, wh)
        self.move(self.mx - pad, self.my - pad)
        if self.is_character_style() and self.get_visible() and self.animations:
            self.ensure_anim_loop()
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
        pad, _, _ = self.win_metrics()

        # 1. Click ripples around hotspot (pad, pad)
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
            cr.arc(pad, pad, rad, 0, 2 * math.pi)
            cr.set_source_rgba(rr, rg, rb, ra)
            cr.set_line_width(2.2 * (1.0 - 0.5 * p))
            cr.stroke()
            if rp.get("double") and rad > 9.0:
                cr.new_path()
                cr.arc(pad, pad, rad * 0.65, 0, 2 * math.pi)
                cr.set_source_rgba(rr, rg, rb, ra * 0.8)
                cr.set_line_width(1.6)
                cr.stroke()

        if self.is_character_style():
            cr.set_antialias(cairo.ANTIALIAS_FAST)
            pose = "idle"
            pose_p = 0.0
            if self.press_start > 0:
                pdt = now - self.press_start
                dur = 0.34 if self.press_kind in ("right", "double") else 0.28
                if pdt < dur:
                    pose = "punch" if self.press_kind in ("right", "double") else "touch"
                    pose_p = pdt / dur
            elif self.scroll_pulse_start > 0 and now - self.scroll_pulse_start < 0.25:
                pose = "scroll"
                pose_p = (now - self.scroll_pulse_start) / 0.25
            elif self.auto_active and self.auto_pose in ("walk", "sit", "hang", "climb", "jump", "flip", "wave", "sleep", "fly", "fall", "dodge"):
                pose = self.auto_pose
                pose_p = min(1.0, (now - self.auto_start) / max(0.1, self.auto_dur))
            elif now - self.last_move_ts < 0.15:
                pose = "fly"
            side_off = 32.0 if now < self.aside_until else 0.0
            spd_mag = math.hypot(self.vx, self.vy)
            cr.save()
            cr.translate(pad, pad)
            if self.style == "invincible-3d":
                if self.stage3d is not None:
                    if not self.stage3d.get_visible():
                        self.stage3d.show_all()
                    self.stage3d.sync(
                        self.mx, self.my, size, pose, pose_p,
                        self.facing, self.vx, self.vy, self.tilt_rad, self.look_angle,
                    )
                cr.restore()
                return True
            elif self.style == "invincible-rig":
                self.skel_rig.draw(
                    cr, size, now, op,
                    tilt_rad=self.tilt_rad, facing=self.facing, pose=pose, pose_p=pose_p,
                    vx=self.vx, vy=self.vy, look_angle=self.look_angle,
                )
            elif self.char_pack is not None:
                self.char_pack.draw(
                    cr, size, now, op, (r, g, b), self.glow_strength,
                    tilt_rad=self.tilt_rad, facing=self.facing, pose=pose, pose_p=pose_p,
                    scroll_dir=self.scroll_dir, side_offset=side_off, speed_mag=spd_mag,
                )
            else:
                invincible.draw_invincible(
                    cr, size, now, op, (r, g, b), self.glow_strength,
                    tilt_rad=self.tilt_rad, pose=pose, pose_p=pose_p,
                    scroll_dir=self.scroll_dir, side_offset=side_off,
                )
            cr.restore()
            return True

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
                elif cmd == "aside":
                    win.aside_until = time.time() + 0.85
                    GLib.idle_add(win.ensure_anim_loop)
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
