#!/usr/bin/env python3
"""
Ponteiro (Muse) v1.0.3 — Modern Codex-style Virtual Pointer Overlay (Linux X11)
Smooth Bezier arrow, soft blue contour glow, drop shadow, tilt/settle, click ripples, and 15s fade auto-hide.
"""

import ctypes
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
import brain  # noqa: E402
import speech_bubble  # noqa: E402
import desktop_effects as effects  # noqa: E402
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
    "cursor_physics": True,
    "chaos_level": 50,
    "ai_vision": True,
    "speech_bubbles": True,
    "sound_enabled": False,
    "notes_enabled": False,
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


def aimed_at_character(dx, dy, target_x, target_y):
    """Compare the motion and target vectors from the same sample origin."""
    norm = math.hypot(dx, dy) * math.hypot(target_x, target_y)
    return norm > 0 and dx * target_x + dy * target_y > 0.72 * norm


class EscapeMonitor:
    """Poll Escape on a dedicated X11 connection without grabbing the keyboard."""
    def __init__(self):
        self.sample = (0.0, False)
        self.typing_until = 0.0
        self.stop = threading.Event()
        threading.Thread(target=self._poll, daemon=True).start()

    def _poll(self):
        try:
            x = ctypes.CDLL("libX11.so.6")
        except OSError:
            return
        display = ctypes.c_void_p
        x.XOpenDisplay.argtypes = [ctypes.c_char_p]
        x.XOpenDisplay.restype = display
        x.XKeysymToKeycode.argtypes = [display, ctypes.c_ulong]
        x.XKeysymToKeycode.restype = ctypes.c_ubyte
        x.XQueryKeymap.argtypes = [display, ctypes.POINTER(ctypes.c_ubyte)]
        x.XCloseDisplay.argtypes = [display]
        conn = x.XOpenDisplay(None)
        if not conn:
            return
        try:
            code = x.XKeysymToKeycode(conn, 0xff1b)
            keys = (ctypes.c_ubyte * 32)()
            since = None
            previous = 0
            presses = []
            while code and not self.stop.is_set():
                if not x.XQueryKeymap(conn, keys):
                    return
                now = time.monotonic()
                if keys[code // 8] & (1 << (code % 8)):
                    since = now if since is None else since
                else:
                    since = None
                down = int.from_bytes(keys, "little") & ~(1 << code)
                count = (down & ~previous).bit_count()
                previous = down
                if count:
                    presses = [t for t in presses if now - t < 1.2] + [now] * count
                    if len(presses) >= 5:
                        self.typing_until = now + 12
                self.sample = now, since is not None and now - since >= 1.2
                self.stop.wait(0.03)
        finally:
            x.XCloseDisplay(conn)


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
        self.cursor_physics = bool(self.cfg.get("cursor_physics", True))
        self.ai_vision = bool(self.cfg.get("ai_vision", True))
        self.speech_bubbles = bool(self.cfg.get("speech_bubbles", True))
        self.custom_cursor = None
        self.char_pack = None
        self.skel_rig = skeleton_rig.InvincibleRig()
        self.stage3d = None
        self.bubble = speech_bubble.ComicSpeechBubble()
        self.note = effects.EdgeNote()
        self.delivery = None
        self.next_note = 0.0
        self.focused = False
        self.marks = set()
        self.last_step = None
        self.last_effect_pose = None
        self.connect("destroy", self._dispose_effects)
        self.connect("hide", self._clear_effects)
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
        self.visual_plan = None
        self.brain = brain.DesktopBrain()
        self._frame_counter = 0
        self._mouse_near = False
        self._wave_cooldown_until = 0.0
        self.anger = 0.0
        self.escape = EscapeMonitor()
        self.connect("destroy", lambda *_: self.escape.stop.set())
        self.calm_until = 0.0
        self.escape_held = False
        self.hit_cooldown_until = 0.0
        self.flung_active = False
        self.flung_x = 0.0
        self.flung_y = 0.0
        self.flung_vx = 0.0
        self.flung_vy = 0.0
        self.flung_until = 0.0
        self.auto_start = 0.0
        self.auto_dur = 1.0
        self.auto_sx = init_x
        self.auto_sy = init_y
        self.auto_tx = init_x
        self.auto_ty = init_y
        self.auto_pause_until = 0.0

        # Real 60fps 2D physics state (Celeste / Gnomelets / Shimeji)
        self.area = self.workarea(init_x, init_y)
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
        self.brain.refresh_async(self.get_scale_factor() or 1, min_interval=0.0)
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
        self.delivery = None
        self.flung_active = False
        self.auto_next_pose = self.auto_next_plat = None
        self.auto_active = False
        self.visual_plan = None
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
        self.area = self.workarea(x, y)
        x, y = self.clamp_to_screen(x, y)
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

    def workarea(self, x, y):
        monitor = self.get_display().get_monitor_at_point(int(x), int(y))
        rect = monitor.get_workarea()
        return rect.x, rect.y, rect.width, rect.height

    def clamp_to_screen(self, x, y):
        left, top, width, height = self.area
        m = int(self.effective_size() * 0.96) if self.is_character_style() else 16
        m = min(m, width // 2, height // 2)
        return (max(left + m, min(left + width - m, int(x))),
                max(top + m, min(top + height - m, int(y))))

    def _steer(self, dx, dy, elapsed):
        # Tangential acceleration fades near the endpoint. Brake before the boundary.
        progress = min(1, max(0, elapsed / self.auto_dur))
        bend = 4 * progress * (1 - progress) * min(1, math.hypot(dx, dy) / 180)
        turn = bend * (1 if self.auto_sx < self.auto_tx else -1)
        px, py = self.fx + self.vx * .22, self.fy + self.vy * .22
        bx, by = self.clamp_to_screen(round(px), round(py))
        return (-dy * turn * .95 + (bx - round(px)) * 28,
                dx * turn * .95 + (by - round(py)) * 28)

    @property
    def pace(self):
        return self.brain.pace(self.chaos_level)

    def _query_window_rect(self, win_id: str) -> tuple[int, int, int, int] | None:
        return self.brain.get_window_rect(win_id)

    def _clear_effects(self, *_):
        self.delivery = None
        self.note.hide()
        for mark in tuple(self.marks):
            mark.destroy()

    def _dispose_effects(self, *_):
        self._clear_effects()
        self.note.destroy()

    def _cue(self, cue):
        if self.cfg.get("sound_enabled") and not self.focused:
            effects.play(cue)

    def _effects(self):
        pose = self.auto_pose
        changed = pose != self.last_effect_pose
        self.last_effect_pose = pose
        if changed and pose in ("dash", "punch", "land"):
            self._cue(pose)
        if pose != "walk":
            self.last_step = None
        walking = pose == "walk" and (self.last_step is None or abs(self.mx - self.last_step) >= 34)
        if walking or (changed and pose == "land"):
            if walking:
                self.last_step = self.mx
            if len(self.marks) < 16 and self.get_screen().is_composited():
                mark = effects.GroundMark(self.mx, self.my, not walking, self.facing)
                self.marks.add(mark)
                mark.connect("destroy", self.marks.discard)
        if self.delivery and (pose != "fly" or self.brain.active_wid != self.delivery["window"]):
            self.delivery = None
            if not self.note.pin.get_active():
                self.note.hide()
        if self.delivery and self.delivery["carrying"]:
            if not self.note.get_visible() or self.note.pin.get_active():
                self.delivery = None
            else:
                self.note.place(self.mx + self.delivery["offset"], self.my + 8, self.area)

    def _delivery_flight(self, now, x, y):
        self.auto_tx, self.auto_ty = self.clamp_to_screen(x, y)
        self.auto_pose, self.auto_start = "fly", now
        self.auto_dur = max(.7, math.hypot(self.fx - self.auto_tx, self.fy - self.auto_ty) / 300)
        self.auto_pause_until = 0
        self.auto_next_pose = self.auto_next_plat = None

    def _start_delivery(self, plan, now):
        rect = self.brain.get_window_rect(plan["window"])
        if not rect:
            return False
        x, y, w, h = rect
        ox, oy, sw, sh = self.area
        left, right = max(x, ox), min(x + w, ox + sw)
        top, bottom = max(y, oy), min(y + h, oy + sh)
        if right - left < self.note.WIDTH or bottom - top < 180:
            return False
        from_left = self.last_user_mx > (left + right) / 2
        edge = ox if from_left else ox + sw
        target = left + 148 if from_left else right - 148
        self.delivery = dict(window=plan["window"], text=plan["note"], carrying=False,
                             offset=-self.note.WIDTH // 2, target=(target, top + 100))
        self._delivery_flight(now, edge, min(bottom - 60, top + 350))
        return True

    def _advance_delivery(self, now):
        item = self.delivery
        if not item:
            return False
        if (self.auto_pose != "fly" or self.brain.active_wid != item["window"]
                or math.hypot(self.fx - self.auto_tx, self.fy - self.auto_ty) > 12):
            self.delivery = None
            if item["carrying"] and not self.note.pin.get_active():
                self.note.hide()
            return False
        if not item["carrying"]:
            item["carrying"] = True
            self.note.present_note(item["text"], self.fx + item["offset"], self.fy + 8, self.area)
            self._delivery_flight(now, *item["target"])
        else:
            self.delivery = None
            self.next_note = time.monotonic() + 90
            self.auto_pose, self.auto_start, self.auto_dur = "read", now, 2.5
            self.vx = self.vy = 0
            self._cue("note")
        return True

    def pick_next_auto_action(self):
        now = time.time()
        scr = self.get_screen()
        self.area = self.workarea(self.fx, self.fy)
        ox, oy, sw, sh = self.area
        m = int(self.effective_size() * 0.96) if self.is_character_style() else 60
        self.brain.refresh_async(self.get_scale_factor() or 1)
        self.auto_sx, self.auto_sy = self.clamp_to_screen(int(round(self.fx)), int(round(self.fy)))
        self.fx, self.fy = float(self.auto_sx), float(self.auto_sy)

        if self._advance_delivery(now):
            return

        if self.visual_plan:
            plan, self.visual_plan = self.visual_plan, None
            if ((self.ai_vision or plan.get("quiet")) and self.auto_pose == "fly" and self.auto_next_pose == plan["action"]
                    and math.hypot(self.fx - self.auto_tx, self.fy - self.auto_ty) < 12):
                self.auto_next_pose = None
                self.auto_pose, self.auto_start, self.auto_dur = plan["action"], now, plan["dur"]
                self.vx = self.vy = 0
                if self.speech_bubbles and plan.get("speech"):
                    self.bubble.say(plan["speech"], duration=3.8)
                return
            if self.auto_pose == "fly":
                self.auto_next_pose = None

        # Transition smoothly through a brief superhero landing crouch before walking/sitting/sleeping!
        if self.auto_next_pose is not None:
            kind = self.auto_next_pose
            plat = self.auto_next_plat
            if self.auto_pose in ("fly", "dash", "jump", "fall") and kind in ("walk", "sit", "sleep"):
                self.auto_pose = "land"
                self.auto_start = now
                self.auto_dur = 0.24
                self.vx *= 0.25
                self.vy = 0.0
                return
            self.auto_next_pose = None
            self.auto_next_plat = None
            self.auto_pose = kind
            self.auto_start = now
            self.vx *= 0.2
            self.vy = 0.0
            self.auto_win_id = plat["id"] if plat else None
            self.auto_win_rect = self._query_window_rect(self.auto_win_id) if self.auto_win_id else None
            if kind == "walk" and plat:
                self.auto_tx = random.randint(plat["x1"], max(plat["x1"] + 20, plat["x2"]))
                self.auto_ty = plat["y"]
                self.auto_dur = max(1.0, min(2.8, abs(self.auto_tx - self.auto_sx) / 125.0))
            elif kind == "climb" and plat:
                self.auto_tx = self.auto_sx
                self.auto_ty = max(oy + m, plat["y"])
                self.auto_dur = max(1.0, min(2.4, abs(self.auto_ty - self.auto_sy) / 85.0))
            elif kind in ("sit", "hang", "sleep"):
                self.auto_tx, self.auto_ty = self.auto_sx, self.auto_sy
                self.auto_dur = random.uniform(2.8, 5.2) / self.pace
            else:
                self.auto_tx, self.auto_ty = self.auto_sx, self.auto_sy
                self.auto_dur = 1.4
            return

        # Wake up naturally with a stretch & yawn if he was sleeping
        if self.auto_pose == "sleep":
            self.auto_pose = "yawn"
            self.auto_start = now
            self.auto_dur = 1.25
            self.auto_next_pose = None
            self.auto_next_plat = None
            return

        self.auto_win_id = None
        self.auto_win_rect = None
        if (self.last_user_mx >= 0 and self._physics_allowed(now)
                and self.brain.attack_randomly(self.chaos_level)):
            self.auto_tx, self.auto_ty = self.last_user_mx, self.last_user_my
            self.auto_pose, self.auto_start, self.auto_dur = "chase", now, 2.6
            self.auto_pause_until = 0.0
            return
        plan = self.brain.decide_next_action(
            self.fx - ox, self.fy - oy, sw, sh, m, self.last_user_mx - ox, self.last_user_my - oy,
            origin=(ox, oy), desktop=(scr.get_width(), scr.get_height()), chaos=self.chaos_level,
            ai_vision=self.ai_vision, anger=self.anger, focused=self.focused,
            notes=(self.cfg.get("notes_enabled", False) and not self.note.get_visible()
                   and time.monotonic() >= self.next_note),
        )
        if plan.get("note") and self._start_delivery(plan, now):
            return
        plan["tx"] += ox
        plan["ty"] += oy
        if plan["platform"]:
            plat = plan["platform"]
            plat["x1"] += ox
            plat["x2"] += ox
            plat["y"] += oy
        if plan.get("visual") or plan.get("quiet"):
            self.visual_plan = plan
        elif self.speech_bubbles and plan.get("speech"):
            self.bubble.say(plan["speech"], duration=3.8)
        kind = plan["action"]
        plat = plan["platform"]
        travel = plan["travel"]
        self.auto_last_kind = kind
        self.auto_start = now

        if travel == "none":
            if self.chaos_level == 0:
                self.vx = self.vy = 0
            self.auto_pose = kind
            self.auto_tx, self.auto_ty = self.auto_sx, self.auto_sy
            self.auto_dur = max(.72, plan["dur"] / self.pace)
        elif travel == "jump":
            self.auto_pose = "jump"
            self.auto_tx, self.auto_ty = self.clamp_to_screen(plan["tx"], plan["ty"])
            dist = math.hypot(self.auto_tx - self.auto_sx, self.auto_ty - self.auto_sy)
            self.auto_dur = max(0.55, min(1.15, dist / 380.0))
            g = 1350.0
            self.vx = (self.auto_tx - self.auto_sx) / self.auto_dur
            self.vy = (self.auto_ty - self.auto_sy - 0.5 * g * (self.auto_dur ** 2)) / self.auto_dur
            self.auto_next_pose = kind if kind in ("walk", "sit", "sleep") else None
            self.auto_next_plat = plat
        else:
            self.auto_pose = "dash" if travel == "dash" else "fly"
            self.auto_tx, self.auto_ty = self.clamp_to_screen(plan["tx"], plan["ty"])
            dist = math.hypot(self.auto_tx - self.auto_sx, self.auto_ty - self.auto_sy)
            spd_ref = 460.0 if self.auto_pose == "dash" else 280.0
            self.auto_dur = max(0.65, dist / spd_ref)
            self.auto_next_pose = kind if kind not in ("fly", "dash") else None
            self.auto_next_plat = plat

    def check_idle(self):
        self.note.expire()
        if self.auto_active and self.get_visible() and self.animations:
            self.brain.refresh_async(self.get_scale_factor() or 1)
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

    def _calm(self, now):
        self.anger = 0.0
        self.delivery = None
        self.visual_plan = None
        self.flung_active = False
        self.auto_next_pose = self.auto_next_plat = self.auto_win_id = None
        self.auto_pose = "sit"
        self.auto_start, self.auto_dur = now, 3.0
        self.auto_pause_until = 0.0
        self.vx = self.vy = 0.0
        self.last_user_mx = self.last_user_my = -1
        self.calm_until = now + 10.0
        self.bubble.hide()

    @property
    def chaos_level(self):
        level = self.cfg.get("chaos_level", 50)
        return min(100, max(0, level)) if isinstance(level, (float, int)) else 0

    def _physics_allowed(self, now):
        stamp, held = self.escape.sample
        left, top, width, height = self.area
        inside = (left <= self.last_user_mx < left + width
                  and top <= self.last_user_my < top + height)
        return (not self.focused and inside and self.cursor_physics and self.chaos_level > 0 and self.gdk_pointer is not None
                and not held and time.monotonic() - stamp < 0.2
                and now >= self.calm_until and not self.cfg.get("read_only")
                and not self.cfg.get("allowed_bounds")
                and not (CONFIG_DIR / "locked").exists())

    def _catch_cursor(self, now, dx, dy):
        self.auto_start = now
        self.auto_next_pose, self.auto_next_plat = "laugh", None
        self.brain.next_attack = max(self.brain.next_attack, time.monotonic() + 15)
        self.flung_x, self.flung_y = self.last_user_mx, self.last_user_my
        if self.anger >= 80 or random.random() < self.chaos_level * .007:
            self.auto_pose, self.auto_dur = "punch", 0.42
            angle = math.atan2(dy, dx) + random.uniform(-0.22, 0.22)
            self.flung_active = True
            self.flung_vx = math.cos(angle) * 8600.0
            self.flung_vy = math.sin(angle) * 8600.0
            self.flung_until = now + 1.15
            if self.speech_bubbles:
                self.bubble.say("Mandei longe! 💥", 2.4)
        else:
            self.auto_pose, self.auto_dur = "grab_cursor", random.uniform(1.2, 2.2)
            self.vx = self.vy = 0.0
        self.anger = 0.0

    def _move_cursor(self, now, dt):
        screen = self.get_screen()
        left, top, width, height = self.area
        right, bottom = left + width - 1, top + height - 1
        if self.flung_active:
            if now >= self.flung_until:
                self.flung_active = False
                return
            drag = 0.985 ** (dt * 60)
            self.flung_vx *= drag
            self.flung_vy *= drag
            self.flung_x += self.flung_vx * dt
            self.flung_y += self.flung_vy * dt
            if not left + 12 <= self.flung_x <= right - 12:
                self.flung_vx *= -0.86
            if not top + 12 <= self.flung_y <= bottom - 12:
                self.flung_vy *= -0.86
            self.flung_x = max(left + 12, min(right - 12, self.flung_x))
            self.flung_y = max(top + 12, min(bottom - 12, self.flung_y))
        else:
            elapsed = now - self.auto_start
            if elapsed >= self.auto_dur:
                if self.speech_bubbles:
                    self.bubble.say("Tá livre! 😂", 2.2)
                self.pick_next_auto_action()
                return
            angle = elapsed * 4.5
            dx = self.fx + self.facing * (38 + 28 * math.cos(angle)) - self.flung_x
            dy = self.fy - 35 + 22 * math.sin(angle) - self.flung_y
            max_step = min(9.0, 320 * dt)
            scale = min(1.0, max_step / max(1.0, math.hypot(dx, dy)))
            self.flung_x = max(left, min(right, self.flung_x + dx * scale))
            self.flung_y = max(top, min(bottom, self.flung_y + dy * scale))
        try:
            _, x, y, mask = screen.get_root_window().get_device_position(self.gdk_pointer)
            buttons = (Gdk.ModifierType.BUTTON1_MASK | Gdk.ModifierType.BUTTON2_MASK
                       | Gdk.ModifierType.BUTTON3_MASK)
            if mask & buttons or math.hypot(x - self.last_user_mx, y - self.last_user_my) > 8:
                self._calm(now)
                return
            x, y = round(self.flung_x), round(self.flung_y)
            self.gdk_pointer.warp(screen, x, y)
            self.last_user_mx, self.last_user_my = x, y
        except (GLib.Error, TypeError, RuntimeError):
            self._calm(now)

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
                if self._frame_counter % 60 == 0:
                    self.area = self.workarea(self.fx, self.fy)
                focused = self.brain.in_focus(self.escape.typing_until)
                if focused and not self.focused:
                    self._calm(now)
                    self.auto_dur = .3
                    if not self.note.pin.get_active():
                        self.note.hide()
                    self.brain.pop_ai_plan()
                self.focused = focused
                allowed = self._physics_allowed(now)
                held = self.escape.sample[1]
                attacking = self.flung_active or self.auto_pose in ("angry", "chase", "grab_cursor", "punch")
                if (held and not self.escape_held) or (attacking and not allowed):
                    self._calm(now)
                if held:
                    self.calm_until = now + 10.0
                    self.auto_start = now
                self.escape_held = held
                controlling = self.flung_active or self.auto_pose == "grab_cursor"
                if controlling:
                    self._move_cursor(now, dt_phys)

                # 1. Mouse awareness + 2-way physical collision with Andre's cursor!
                if self.gdk_pointer is not None and not controlling and now - self.last_mouse_poll > 0.025:
                    sample_dt = now - self.last_mouse_poll
                    self.last_mouse_poll = now
                    try:
                        _, ux, uy = self.gdk_pointer.get_position()
                        dx_m = (ux - self.last_user_mx) if self.last_user_mx >= 0 else 0.0
                        dy_m = (uy - self.last_user_my) if self.last_user_my >= 0 else 0.0
                        aimed = allowed and sample_dt < 0.12 and aimed_at_character(
                            dx_m, dy_m, self.fx - self.last_user_mx, self.fy - self.last_user_my
                        )
                        # Preserve the original thresholds in pixels per 30 Hz sample.
                        uspd = math.hypot(dx_m, dy_m) / (30 * sample_dt)
                        self.last_user_mx, self.last_user_my = ux, uy
                        allowed = self._physics_allowed(now)
                        aimed = aimed and allowed
                        mdist = math.hypot(ux - self.fx, uy - self.fy)
                        self.brain.note_user_mouse_activity(uspd)
                        if allowed:
                            self.anger = self.brain.update_mood(self.anger, mdist, uspd, min(.1, sample_dt))
                            if self.auto_pose in ("idle", "sit", "read", "hero_pose") and mdist < 165 and uspd > 7 and self.anger >= 8:
                                self.auto_pose = "shrug" if self.anger >= 30 else "curious"
                                self.auto_start, self.auto_dur = now, 1.1
                        self._mouse_near = mdist < 340.0
                        if mdist < 320.0:
                            dx_u = (ux - self.fx) * self.facing
                            dy_u = uy - self.fy
                            self.look_angle = max(-0.55, min(0.55, math.atan2(dy_u, max(40.0, abs(dx_u)))))
                            if mdist < 240.0 and self.auto_pose in ("sit", "idle", "wave", "sleep", "hero_pose", "happy", "curious", "read"):
                                self.facing = 1 if ux >= self.fx else -1
                                # Gentle cursor approach calms anger & triggers friendly wave/smile
                                if now >= self.calm_until and mdist < 165.0 and 0.8 < uspd < 5.5 and self.auto_pose in ("sit", "idle", "hero_pose") and now > self._wave_cooldown_until:
                                    self._wave_cooldown_until = now + 7.5
                                    self.auto_pose = random.choice(("wave", "happy", "salute"))
                                    self.auto_start = now
                                    self.auto_dur = 1.9
                                    if self.speech_bubbles:
                                        self.bubble.say(random.choice(["E aí, chefe! 😄", "De boa por aqui!", "Opa! 👋"]), 2.6)
                        else:
                            self.look_angle *= 0.90

                        # DIRECT PHYSICAL HIT: user slammed cursor into Invincible!
                        if (allowed and self.anger >= 78 - .36 * self.chaos_level
                                and self.auto_pose in ("curious", "shrug", "idle", "sit", "read") and mdist < 165):
                            self.auto_next_pose = self.auto_win_id = None
                            self.auto_pose, self.auto_start, self.auto_dur = "angry", now, .60
                        elif aimed and mdist < 64.0 and uspd > 13.0 and now > self.hit_cooldown_until and self.auto_pose not in ("angry", "chase", "punch"):
                            self.hit_cooldown_until = now + 0.65
                            self.anger = min(100.0, self.anger + 34)
                            self.auto_next_pose = None
                            self.auto_win_id = None
                            self.auto_pose = "hit"
                            self.auto_start = now
                            self.auto_dur = 0.52
                            ang = math.atan2(dy_m, dx_m) if uspd > 0.1 else math.atan2(self.fy - uy, self.fx - ux)
                            imp = min(980.0, 420.0 + uspd * 14.0)
                            self.vx = math.cos(ang) * imp
                            self.vy = math.sin(ang) * imp - 120.0
                            self.facing = -1 if self.vx > 0 else 1
                            if self.speech_bubbles:
                                lines = ["Ei! Olha esse mouse! 😠", "Ai! Para de me bater!", "Opa, calma aí! 💥"]
                                self.bubble.say(lines[min(len(lines) - 1, int(self.anger // 34) - 1)], 2.4)
                        elif aimed and mdist < 85.0 and 7.0 < uspd <= 13.0 and now > self.dodge_cooldown_until and self.auto_pose not in ("hit", "angry", "chase", "punch"):
                            # Playful acrobatic dodge away from medium poke!
                            self.dodge_cooldown_until = now + 1.5
                            self.auto_pose = "dodge"
                            self.auto_next_pose = None
                            self.auto_win_id = None
                            self.auto_start = now
                            self.auto_dur = 0.55
                            ang = math.atan2(self.fy - uy, self.fx - ux) + random.uniform(-0.35, 0.35)
                            tx, ty = self.clamp_to_screen(int(self.fx + math.cos(ang) * 240), int(self.fy + math.sin(ang) * 170))
                            self.auto_tx, self.auto_ty = tx, ty
                            self.vx, self.vy = math.cos(ang) * 520.0, math.sin(ang) * 410.0
                    except Exception:
                        pass

                # 2. Window-ride tracking (hermes-chan / Shimeji): stay glued if user drags the window!
                if self.auto_win_id and self.auto_win_id != "dock" and now - self.auto_last_win_poll > 0.75:
                    self.auto_last_win_poll = now
                    self.brain.refresh_async(self.get_scale_factor() or 1)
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

                # 3. Real 60fps Continuous 2D Physics step (ZERO teleport, realistic drag/gravity/bounce!)
                if now >= self.auto_pause_until:
                    elapsed = now - self.auto_start
                    if self.auto_pose in ("fly", "dash", "dodge"):
                        k_f = 24.0 if self.auto_pose in ("dash", "dodge") else 13.5
                        c_f = 6.8 if self.auto_pose in ("dash", "dodge") else 5.4
                        ax = k_f * (self.auto_tx - self.fx) - c_f * self.vx
                        ay = k_f * (self.auto_ty - self.fy) - c_f * self.vy
                        curve_x, curve_y = self._steer(self.auto_tx - self.fx, self.auto_ty - self.fy, elapsed)
                        ax += curve_x
                        ay += curve_y
                        # Cap acceleration & speed so motion is always silky smooth
                        max_a = 2400.0 if self.auto_pose in ("dash", "dodge") else 1500.0
                        amag = math.hypot(ax, ay)
                        if amag > max_a:
                            ax *= max_a / amag
                            ay *= max_a / amag
                        self.vx += ax * dt_phys
                        self.vy += ay * dt_phys
                        max_v = 780.0 if self.auto_pose in ("dash", "dodge") else 480.0
                        vmag = math.hypot(self.vx, self.vy)
                        if vmag > max_v:
                            self.vx *= max_v / vmag
                            self.vy *= max_v / vmag
                        self.fx += self.vx * dt_phys
                        self.fy += self.vy * dt_phys
                        if abs(self.vx) > 15.0:
                            self.facing = 1 if self.vx > 0 else -1
                            self.tilt_target = max(-0.26, min(0.26, self.vy * 0.00045 * self.facing + self.vx * 0.00028))
                            self.last_move_ts = now
                        dist_rem = math.hypot(self.auto_tx - self.fx, self.auto_ty - self.fy)
                        if (dist_rem < 12.0 and vmag < 160.0) or elapsed >= self.auto_dur + 1.2:
                            # ZERO teleport: keep exact continuous (fx, fy) and transition cleanly!
                            if self.auto_next_pose is None:
                                self.auto_pause_until = now + random.uniform(0.35, 1.0) / self.pace
                            self.pick_next_auto_action()
                    elif self.auto_pose == "hit":
                        # Knockback physics with air drag + gravity
                        self.vx *= (0.94 ** (dt_phys * 60.0))
                        self.vy = self.vy * (0.95 ** (dt_phys * 60.0)) + 480.0 * dt_phys
                        self.fx += self.vx * dt_phys
                        self.fy += self.vy * dt_phys
                        if elapsed >= self.auto_dur:
                            if self.anger >= 78 - .36 * self.chaos_level and allowed:
                                self.auto_pose = "angry"
                                self.auto_start = now
                                self.auto_dur = 0.60
                                if self.speech_bubbles:
                                    self.bubble.say("Ah é?! Agora você vai ver! 😤", 2.4)
                            else:
                                self.pick_next_auto_action()
                    elif self.auto_pose == "angry":
                        self.vx *= 0.80
                        self.vy *= 0.80
                        if self.last_user_mx >= 0:
                            self.facing = 1 if self.last_user_mx >= self.fx else -1
                        if elapsed >= self.auto_dur:
                            self.auto_sx, self.auto_tx = self.fx, self.last_user_mx
                            self.auto_pose = "chase"
                            self.auto_start = now
                            self.auto_dur = 2.6
                    elif self.auto_pose == "chase":
                        # Furious pursuit of Andre's real cursor!
                        tx = float(self.last_user_mx if self.last_user_mx >= 0 else self.fx)
                        ty = float(self.last_user_my if self.last_user_my >= 0 else self.fy)
                        dx_c, dy_c = tx - self.fx, ty - self.fy
                        dist_c = math.hypot(dx_c, dy_c) or 1.0
                        curve_x, curve_y = self._steer(dx_c, dy_c, elapsed)
                        self.vx += (curve_x + dx_c / dist_c * 2400.0 - self.vx * 3.2) * dt_phys
                        self.vy += (curve_y + dy_c / dist_c * 2400.0 - self.vy * 3.2) * dt_phys
                        spd_c = math.hypot(self.vx, self.vy)
                        if spd_c > 880.0:
                            self.vx *= 880.0 / spd_c
                            self.vy *= 880.0 / spd_c
                        self.fx += self.vx * dt_phys
                        self.fy += self.vy * dt_phys
                        self.facing = 1 if dx_c >= 0 else -1
                        self.tilt_target = max(-0.30, min(0.30, self.vy * 0.0004 * self.facing))
                        self.last_move_ts = now
                        if dist_c < 62.0:
                            self._catch_cursor(now, dx_c, dy_c)
                        elif elapsed >= self.auto_dur:
                            self.anger = 0.0
                            self.pick_next_auto_action()
                    elif self.auto_pose == "jump":
                        # Real parabolic gravity arc (g = 1350 px/s^2)
                        self.vy += 1350.0 * dt_phys
                        self.fx += self.vx * dt_phys
                        self.fy += self.vy * dt_phys
                        if abs(self.vx) > 10.0:
                            self.facing = 1 if self.vx > 0 else -1
                            self.tilt_target = max(-0.22, min(0.22, self.vy * 0.0003 * self.facing))
                            self.last_move_ts = now
                        if elapsed >= self.auto_dur:
                            self.vx *= 0.25
                            self.vy = 0.0
                            self.pick_next_auto_action()
                    elif self.auto_pose == "fall":
                        self.vy = min(820.0, self.vy + 1450.0 * dt_phys)
                        self.fy += self.vy * dt_phys
                        if elapsed >= self.auto_dur:
                            self.vy = -140.0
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
                            self.auto_pause_until = now + random.uniform(0.5, 1.4) / self.pace
                            self.pick_next_auto_action()
                    else:
                        # Friction / aerodynamic settle for land, sit, hang, wave, hero_pose, sleep, flip
                        self.vx *= 0.84
                        self.vy *= 0.84
                        self.fx += self.vx * dt_phys
                        self.fy += self.vy * dt_phys
                        if elapsed >= self.auto_dur:
                            if self.auto_pose != "land":
                                self.auto_pause_until = now + random.uniform(0.35, 1.1) / self.pace
                            self.pick_next_auto_action()

                    # Strict full-sprite screen-border clamp with soft elastic bounce (NEVER exits screen!)
                    nx, ny = self.clamp_to_screen(int(round(self.fx)), int(round(self.fy)))
                    hit_wall = (nx != int(round(self.fx))) or (ny != int(round(self.fy)))
                    if hit_wall:
                        wall_spd = math.hypot(self.vx, self.vy)
                        if nx != int(round(self.fx)):
                            self.vx *= -0.45 if self.auto_pose == "hit" else 0
                        if ny != int(round(self.fy)):
                            self.vy *= -0.45 if self.auto_pose == "hit" else 0
                        if self.auto_pose == "hit" and wall_spd > 240.0:
                            self.auto_pose = "dizzy"
                            self.auto_start = now
                            self.auto_dur = 1.6
                            if self.speech_bubbles:
                                self.bubble.say("Ai! Essa parede doeu! 😵", 2.5)
                    if nx != round(self.fx):
                        self.fx = float(nx)
                    if ny != round(self.fy):
                        self.fy = float(ny)
                    if nx != self.mx or ny != self.my:
                        self.mx, self.my = nx, ny
                        pad, _, _ = self.win_metrics()
                        self.move(nx - pad, ny - pad)
                self._effects()
                if self.speech_bubbles:
                    self.bubble.update_position(self.mx, self.my, self.effective_size())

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
        previous_style = self.style
        if self.flung_active or self.auto_pose in ("angry", "chase", "grab_cursor", "punch"):
            self._calm(time.time())
        self.cfg = load_config()
        self.rgb = hex_to_rgb(self.cfg["color"])
        self.alpha = float(self.cfg.get("alpha", 0.85))
        self.glow_strength = float(self.cfg.get("glow", 0.75))
        self.animations = bool(self.cfg.get("animations", True))
        self.base_size = float(self.cfg.get("size", 34))
        self.style = str(self.cfg.get("style", "codex-black"))
        self.permanent = bool(self.cfg.get("permanent", True))
        self.cursor_physics = bool(self.cfg.get("cursor_physics", True))
        self.ai_vision = bool(self.cfg.get("ai_vision", True))
        self.speech_bubbles = bool(self.cfg.get("speech_bubbles", True))
        if not self.ai_vision or not self.cfg.get("notes_enabled"):
            self.note.hide()
            self.delivery = None
        if not self.animations or previous_style != self.style:
            self._clear_effects()
        if not self.ai_vision:
            self.brain.pop_ai_plan()
        if self.chaos_level == 0 and self.auto_active:
            self._calm(time.time())
            self.auto_pose = "idle"
        if self.char_pack is None or self.style != previous_style:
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
            elif self.auto_active and self.auto_pose in (
                "touch", "walk", "sit", "hang", "climb", "jump", "flip", "wave", "sleep",
                "fly", "fall", "dodge", "dash", "land", "hero_pose", "hit", "dizzy",
                "angry", "chase", "punch", "laugh", "curious", "happy", "peek",
                "lean", "yawn", "grab_cursor", "read", "cheer", "shrug", "salute",
            ):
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
