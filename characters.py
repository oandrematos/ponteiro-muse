#!/usr/bin/env python3
"""
Pluggable 60fps Character Pack Engine for Ponteiro (Muse) — v1.5.1
- Zero blue aura glow on characters (clean anime/game cel-shaded art).
- Smooth pose cross-fade blending (no abrupt cuts between states).
- Continuous 60fps breathing, hover, tilt, stride bounce, and squash & stretch.
"""

import json
import math
from pathlib import Path

import cairo

CHARS_DIR = Path(__file__).resolve().parent / "characters"


def list_character_packs() -> list[tuple[str, str]]:
    """Return sorted list of (id, display_name) for all installed character packs."""
    packs = []
    if not CHARS_DIR.is_dir():
        return packs
    for entry in sorted(CHARS_DIR.iterdir(), key=lambda p: p.name.lower()):
        mf = entry / "manifest.json"
        if entry.is_dir() and mf.is_file():
            try:
                data = json.loads(mf.read_text(encoding="utf-8"))
                packs.append((str(data.get("id", entry.name)), str(data.get("name", entry.name))))
            except Exception:
                packs.append((entry.name, entry.name))
    return packs


class CharacterPack:
    def __init__(self, char_id: str):
        self.char_id = char_id
        self.folder = CHARS_DIR / char_id
        self.manifest = json.loads((self.folder / "manifest.json").read_text(encoding="utf-8"))
        self.default_size = float(self.manifest.get("default_size", 118))
        self.hotspots = self.manifest.get("hotspots", {})
        self.surfaces: dict[str, cairo.ImageSurface] = {}
        self.animations: dict[str, tuple[list[cairo.ImageSurface], float]] = {}

        # Smooth cross-fade state between poses
        self._last_pose = "idle"
        self._prev_surf = None
        self._prev_key = "fly"
        self._blend_start = 0.0
        self._blend_dur = 0.14

        for pose_key in ("fly", "touch", "punch", "stand"):
            p = self.folder / f"{pose_key}.png"
            if p.is_file():
                self.surfaces[pose_key] = cairo.ImageSurface.create_from_png(str(p))

        for anim_key, cfg in self.manifest.get("animations", {}).items():
            frames = []
            for fname in cfg.get("frames", []):
                fp = self.folder / fname
                if fp.is_file():
                    frames.append(cairo.ImageSurface.create_from_png(str(fp)))
            if frames:
                self.animations[anim_key] = (frames, float(cfg.get("fps", 10.0)))

    def _pick_surface(self, pose: str, t_now: float) -> tuple[cairo.ImageSurface, str]:
        if pose == "touch":
            key = "touch"
        elif pose == "punch":
            key = "punch"
        elif pose == "walk" and "walk" in self.animations:
            frames, fps = self.animations["walk"]
            idx = int(t_now * fps) % len(frames)
            return frames[idx], "walk"
        elif pose in ("fly", "idle", "jump", "flip", "climb", "hang") and "fly" in self.animations:
            frames, fps = self.animations["fly"]
            speed = fps * (1.25 if pose in ("fly", "jump") else 0.78)
            idx = int(t_now * speed) % len(frames)
            return frames[idx], "fly"
        elif pose in ("walk", "sit", "sleep", "wave"):
            key = "stand"
        else:
            key = "fly"

        surf = self.surfaces.get(key) or self.surfaces.get("fly") or next(iter(self.surfaces.values()))
        return surf, key

    def _paint_sprite(
        self,
        cr: cairo.Context,
        surf: cairo.ImageSurface,
        key: str,
        size: float,
        ox: float,
        oy: float,
        rot: float,
        scale_x: float,
        scale_y: float,
        alpha: float,
    ):
        sw, sh = surf.get_width(), surf.get_height()
        ref_dim = max(sw * 0.85, sh) if key == "fly" else sh
        sc = size / float(max(1.0, ref_dim))
        hx_n, hy_n = self.hotspots.get(key, [0.5, 0.5])
        hx, hy = sw * float(hx_n), sh * float(hy_n)

        cr.save()
        cr.translate(ox, oy)
        cr.rotate(rot)
        cr.scale(scale_x * sc, scale_y * sc)
        cr.set_source_surface(surf, -hx, -hy)
        cr.get_source().set_filter(cairo.FILTER_BEST)
        cr.paint_with_alpha(alpha)
        cr.restore()

    def draw(
        self,
        cr: cairo.Context,
        size: float,
        t_now: float,
        op: float,
        glow_rgb: tuple[float, float, float],
        glow_strength: float,
        tilt_rad: float = 0.0,
        facing: int = 1,
        pose: str = "idle",
        pose_p: float = 0.0,
        scroll_dir: int = 1,
        side_offset: float = 0.0,
    ):
        surf, key = self._pick_surface(pose, t_now)
        if pose != self._last_pose:
            self._prev_surf, self._prev_key = self._pick_surface(self._last_pose, t_now)
            self._blend_start = t_now
            self._last_pose = pose

        # Continuous 60fps breathing, hover, stride & sway (never static)
        breath = math.sin(t_now * 4.2) * 0.025
        bob = math.sin(t_now * 3.6) * 4.5 if pose in ("idle", "fly", "wave", "sleep") else 0.0
        sway_rot = math.sin(t_now * 2.8) * 0.045 if pose in ("idle", "hang", "wave") else 0.0
        walk_bob = abs(math.sin(t_now * 11.0)) * -5.0 if pose == "walk" else 0.0
        walk_tilt = math.sin(t_now * 11.0) * 0.06 if pose == "walk" else 0.0
        climb_bob = math.sin(t_now * 9.0) * 4.0 if pose == "climb" else 0.0
        extra_rot = (pose_p * 2.0 * math.pi) if pose == "flip" else 0.0

        scale_x = float(facing) * (1.0 - breath * 0.5)
        scale_y = 1.0 + breath

        if pose == "touch":
            lung = math.sin(min(1.0, pose_p) * math.pi)
            scale_x *= 1.0 + 0.08 * lung
            scale_y *= 1.0 - 0.05 * lung
        elif pose == "punch":
            lung = math.sin(min(1.0, pose_p) * math.pi)
            scale_x *= 1.0 + 0.12 * lung
            scale_y *= 1.0 - 0.06 * lung
        elif pose == "jump":
            stretch = math.sin(min(1.0, pose_p) * math.pi)
            scale_x *= 1.0 - 0.05 * stretch
            scale_y *= 1.0 + 0.08 * stretch

        ox = side_offset if pose in ("idle", "fly") else 0.0
        oy = bob + walk_bob + climb_bob + (scroll_dir * 7.0 * math.sin(pose_p * math.pi) if pose == "scroll" else 0.0)
        if pose == "hang":
            oy += size * 0.55

        rot = tilt_rad + walk_tilt + sway_rot + extra_rot

        # Subtle neutral white wind streaks during fast flight/jump (no blue glow)
        if pose in ("fly", "jump") and op > 0.2:
            cr.save()
            for i in range(3):
                wp = (t_now * 3.8 + i * 0.33) % 1.0
                wx = (-facing) * (20.0 + wp * 64.0)
                wy = -size * 0.35 + (i - 1.0) * 16.0
                wa = math.sin(wp * math.pi) * 0.35 * op
                cr.new_path()
                cr.move_to(wx, wy)
                cr.line_to(wx - facing * 20.0, wy + 3.0)
                cr.set_source_rgba(0.95, 0.96, 0.98, wa)
                cr.set_line_width(1.6)
                cr.set_line_cap(cairo.LINE_CAP_ROUND)
                cr.stroke()
            cr.restore()

        # Smooth cross-fade transition between previous pose and current pose (140ms)
        blend_p = min(1.0, (t_now - self._blend_start) / self._blend_dur) if self._prev_surf is not None else 1.0
        if blend_p < 1.0 and self._prev_surf is not None:
            self._paint_sprite(cr, self._prev_surf, self._prev_key, size, ox, oy, rot, scale_x, scale_y, op * (1.0 - blend_p))
            self._paint_sprite(cr, surf, key, size, ox, oy, rot, scale_x, scale_y, op * blend_p)
        else:
            self._prev_surf = None
            self._paint_sprite(cr, surf, key, size, ox, oy, rot, scale_x, scale_y, op)

        # Animated Zzz bubbles when sleeping
        if pose == "sleep":
            cr.save()
            cr.select_font_face("Sans", cairo.FONT_SLANT_ITALIC, cairo.FONT_WEIGHT_BOLD)
            for idx_z in range(3):
                zp = (t_now * 0.7 + idx_z * 0.33) % 1.0
                zx = 14.0 + zp * 18.0 + math.sin(zp * 6.0) * 3.0
                zy = -size * 0.85 - zp * 26.0
                za = (1.0 - zp) * 0.9 * op
                cr.set_font_size(10.0 + idx_z * 3.0)
                cr.set_source_rgba(0.95, 0.98, 1.0, za)
                cr.move_to(zx, zy)
                cr.show_text("Z")
            cr.restore()

        # Comic impact burst at (0, 0) during punch
        if pose == "punch" and pose_p < 1.0:
            burst_r = 16.0 + 30.0 * pose_p
            ba = (1.0 - pose_p) * op
            cr.save()
            for i in range(10):
                ang = i * (math.pi / 5.0) + 0.15
                r1 = burst_r * 0.42
                r2 = burst_r * (1.0 if i % 2 == 0 else 0.72)
                cr.new_path()
                cr.move_to(math.cos(ang) * r1, math.sin(ang) * r1)
                cr.line_to(math.cos(ang) * r2, math.sin(ang) * r2)
                cr.set_source_rgba(0.98, 0.88, 0.18, 0.92 * ba)
                cr.set_line_width(3.2)
                cr.set_line_cap(cairo.LINE_CAP_ROUND)
                cr.stroke()
            cr.restore()
