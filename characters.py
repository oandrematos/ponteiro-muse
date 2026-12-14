#!/usr/bin/env python3
"""
Pluggable Character Pack loader & Cairo renderer for Ponteiro (Muse).
Drop any new character folder into characters/<id>/ with manifest.json + PNG sprites
(fly.png, touch.png, punch.png, stand.png) and it appears automatically in ponteiro config!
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
        for pose_key in ("fly", "touch", "punch", "stand"):
            p = self.folder / f"{pose_key}.png"
            if p.is_file():
                self.surfaces[pose_key] = cairo.ImageSurface.create_from_png(str(p))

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
        # Map pose to sprite key
        if pose == "touch":
            key = "touch"
        elif pose == "punch":
            key = "punch"
        elif pose in ("walk", "sit", "sleep", "wave"):
            key = "stand"
        else:
            key = "fly"

        surf = self.surfaces.get(key) or self.surfaces.get("fly") or next(iter(self.surfaces.values()))
        sw, sh = surf.get_width(), surf.get_height()
        sc = size / float(max(1, sh))

        hx_n, hy_n = self.hotspots.get(key, [0.5, 0.5])
        hx = sw * float(hx_n)
        hy = sh * float(hy_n)

        bob = math.sin(t_now * 2.8) * 3.5 if pose in ("idle", "fly", "wave", "sleep") else 0.0
        walk_bob = abs(math.sin(t_now * 10.0)) * -5.0 if pose == "walk" else 0.0
        walk_tilt = math.sin(t_now * 10.0) * 0.08 if pose == "walk" else 0.0
        extra_rot = (pose_p * 2.0 * math.pi) if pose == "flip" else 0.0
        scale_x = float(facing)
        scale_y = 1.0

        # Subtle squash & stretch on touch/punch/jump
        if pose == "touch":
            lung = math.sin(min(1.0, pose_p) * math.pi)
            scale_x *= 1.0 + 0.06 * lung
            scale_y *= 1.0 - 0.04 * lung
        elif pose == "punch":
            lung = math.sin(min(1.0, pose_p) * math.pi)
            scale_x *= 1.0 + 0.10 * lung
            scale_y *= 1.0 - 0.05 * lung

        ox = side_offset if pose in ("idle", "fly") else 0.0
        oy = bob + walk_bob + (scroll_dir * 7.0 * math.sin(pose_p * math.pi) if pose == "scroll" else 0.0)
        if pose == "hang":
            oy += size * 0.65

        r, g, b = glow_rgb
        gs = max(0.0, min(1.0, glow_strength)) * op

        cr.save()
        cr.translate(ox, oy)
        cr.rotate(tilt_rad + walk_tilt + extra_rot)
        cr.scale(scale_x, scale_y)

        # Subtle aura glow behind character
        if gs > 0.01:
            gcx = (sw * 0.5 - hx) * sc
            gcy = (sh * 0.5 - hy) * sc
            grad = cairo.RadialGradient(gcx, gcy, 6.0, gcx, gcy, size * 0.62)
            grad.add_color_stop_rgba(0.0, r, g, b, 0.28 * gs)
            grad.add_color_stop_rgba(0.55, r, g, b, 0.10 * gs)
            grad.add_color_stop_rgba(1.0, r, g, b, 0.0)
            cr.set_source(grad)
            cr.arc(gcx, gcy, size * 0.62, 0, 2 * math.pi)
            cr.fill()

        cr.scale(sc, sc)
        cr.set_source_surface(surf, -hx, -hy)
        cr.get_source().set_filter(cairo.FILTER_BEST)
        cr.paint_with_alpha(op)
        cr.restore()

        # Animated Zzz bubbles when sleeping (Fidget style)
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
