#!/usr/bin/env python3
"""
Pluggable 60fps Living Character Engine for Ponteiro (Muse) — v1.6.0
Inspired by Celeste (spring-damper squash & stretch, follow-through, particles),
Fidget, Shimeji-Desktop, hermes-chan, and Gnomelets.
- True 60fps sub-frame cross-fade between animation frames (zero choppy snapping).
- Hooke's law spring-damper scale (F = -k*x - c*v) for organic landings, jumps, dodges & punches.
- 60fps particle system (landing dust puffs, sonic boost air-rings, punch sparks, sleep Zzz).
- Zero blue glow around characters.
"""

import json
import math
import random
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

        # Spring-damper squash & stretch state (Hooke's law: F = -k*x - c*v)
        self.sx = 1.0
        self.sy = 1.0
        self.svx = 0.0
        self.svy = 0.0
        self._last_tick = 0.0

        # Smooth cross-fade state between poses
        self._last_pose = "idle"
        self._prev_surf = None
        self._prev_key = "fly"
        self._blend_start = 0.0
        self._blend_dur = 0.14

        # 60fps Particle pool: {kind, x, y, vx, vy, r, start, dur}
        self.particles: list[dict] = []
        # Pre-scaled surface cache: (id(surf), target_px) -> (scaled_surf, sc)
        self._scaled_cache: dict[tuple[int, int], tuple[cairo.ImageSurface, float]] = {}

        all_pose_keys = (
            "fly", "touch", "punch", "stand", "sit", "hang", "climb", "sleep",
            "land", "jump", "wave", "hero_pose", "dash", "dodge",
            "hit", "dizzy", "angry", "chase", "laugh", "curious", "happy",
            "fall_panic", "peek", "lean", "yawn", "grab_cursor", "read",
            "cheer", "shrug", "salute",
        )
        for pose_key in all_pose_keys:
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

    def trigger_squash(self, target_sx: float, target_sy: float):
        """Inject Celeste-style volume-preserving squash/stretch impulse into spring."""
        self.sx = target_sx
        self.sy = target_sy
        self.svx = (1.0 - target_sx) * 4.0
        self.svy = (1.0 - target_sy) * 4.0

    def spawn_dust(self, t_now: float, count: int = 6, y_off: float = 0.0):
        for i in range(count):
            ang = math.pi + random.uniform(-0.45, 0.45) if i % 2 == 0 else random.uniform(-0.45, 0.45)
            spd = random.uniform(35.0, 95.0)
            self.particles.append({
                "kind": "dust",
                "x": random.uniform(-8.0, 8.0),
                "y": y_off,
                "vx": math.cos(ang) * spd,
                "vy": -abs(math.sin(ang) * spd) - random.uniform(10.0, 30.0),
                "r": random.uniform(3.5, 7.5),
                "start": t_now,
                "dur": random.uniform(0.28, 0.48),
            })

    def spawn_sonic_ring(self, t_now: float, facing: int = 1):
        self.particles.append({
            "kind": "ring",
            "x": -facing * 18.0,
            "y": -20.0,
            "vx": -facing * 45.0,
            "vy": 0.0,
            "r": 12.0,
            "start": t_now,
            "dur": 0.30,
        })

    def _step_physics(self, t_now: float):
        if self._last_tick <= 0.0:
            self._last_tick = t_now
            return
        dt = min(0.05, max(0.001, t_now - self._last_tick))
        self._last_tick = t_now

        # Hooke's law spring-damper returning (sx, sy) elastically to (1.0, 1.0)
        k, c = 260.0, 18.0
        ax = -k * (self.sx - 1.0) - c * self.svx
        ay = -k * (self.sy - 1.0) - c * self.svy
        self.svx += ax * dt
        self.svy += ay * dt
        self.sx += self.svx * dt
        self.sy += self.svy * dt

        # Update particles
        alive = []
        for p in self.particles:
            if t_now - p["start"] < p["dur"]:
                p["x"] += p["vx"] * dt
                p["y"] += p["vy"] * dt
                p["vx"] *= 0.94
                p["vy"] *= 0.94
                alive.append(p)
        self.particles = alive

    def _pick_frames(self, pose: str, t_now: float) -> tuple[cairo.ImageSurface, cairo.ImageSurface | None, float, str]:
        """Return (surf_a, surf_b_or_None, frac, hotspot_key) for silky 60fps intra-cycle blending."""
        if pose == "fall" and "fall_panic" in self.surfaces:
            return self.surfaces["fall_panic"], None, 0.0, "fall_panic"
        if pose == "climb" and "climb" in self.animations:
            frames, fps = self.animations["climb"]
            i0 = int(t_now * fps) % len(frames)
            return frames[i0], None, 0.0, "climb"
        if pose in self.surfaces and pose not in ("fly", "walk", "idle", "stand"):
            return self.surfaces[pose], None, 0.0, pose
        if pose == "walk" and "walk" in self.animations:
            frames, fps = self.animations["walk"]
            i0 = int(t_now * fps) % len(frames)
            return frames[i0], None, 0.0, "walk"
        if pose in ("idle", "hero_pose", "wave") and "idle" in self.animations:
            frames, fps = self.animations["idle"]
            i0 = int(t_now * fps) % len(frames)
            return frames[i0], None, 0.0, "idle"
        if pose in ("fly", "idle", "jump", "flip", "fall", "dodge", "dash", "chase") and "fly" in self.animations:
            frames, fps = self.animations["fly"]
            speed = fps * (1.45 if pose in ("fly", "dash", "chase", "jump", "dodge") else 0.78)
            i0 = int(t_now * speed) % len(frames)
            return frames[i0], None, 0.0, "fly"

        key = "stand" if pose in ("walk", "sit", "sleep", "wave") else "fly"
        surf = self.surfaces.get(key) or self.surfaces.get("fly") or next(iter(self.surfaces.values()))
        return surf, None, 0.0, key

    def _get_prescaled(self, surf: cairo.ImageSurface, key: str, size: float) -> tuple[cairo.ImageSurface, float]:
        target_px = max(32, int(round(size * 2.0)))  # 2x retina crispness, pre-scaled ONCE
        ck = (id(surf), target_px)
        cached = self._scaled_cache.get(ck)
        if cached is not None:
            return cached
        sw, sh = surf.get_width(), surf.get_height()
        ref_dim = max(sw, sh) if key in ("sleep", "fly", "dash", "chase", "hit") else sh
        sc = target_px / float(max(1.0, ref_dim))
        nw, nh = max(1, int(round(sw * sc))), max(1, int(round(sh * sc)))
        out = cairo.ImageSurface(cairo.FORMAT_ARGB32, nw, nh)
        oc = cairo.Context(out)
        oc.scale(sc, sc)
        oc.set_source_surface(surf, 0, 0)
        oc.get_source().set_filter(cairo.FILTER_BEST)
        oc.paint()
        res = (out, 0.5)  # 0.5 logical scale because pre-scaled at 2x
        self._scaled_cache[ck] = res
        return res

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
        if alpha <= 0.01:
            return
        psurf, psc = self._get_prescaled(surf, key, size)
        pw, ph = psurf.get_width(), psurf.get_height()
        hx_n, hy_n = self.hotspots.get(key, [0.5, 0.5])
        hx, hy = pw * float(hx_n), ph * float(hy_n)

        cr.save()
        cr.translate(ox, oy)
        cr.rotate(rot)
        cr.scale(scale_x * psc, scale_y * psc)
        cr.set_source_surface(psurf, -hx, -hy)
        cr.get_source().set_filter(cairo.FILTER_FAST)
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
        speed_mag: float = 0.0,
    ):
        self._step_physics(t_now)

        surf_a, surf_b, frac, key = self._pick_frames(pose, t_now)
        if pose != self._last_pose:
            prev_a, _, _, prev_k = self._pick_frames(self._last_pose, t_now)
            self._prev_surf, self._prev_key = prev_a, prev_k
            self._blend_start = t_now
            self._last_pose = pose
            # State-driven Celeste squash/stretch impulses
            if pose in ("land", "walk", "sit", "sleep"):
                self.trigger_squash(1.24 if pose == "land" else 1.18, 0.78 if pose == "land" else 0.84)
                self.spawn_dust(t_now, count=8 if pose == "land" else 5, y_off=0.0)
            elif pose in ("jump", "dodge", "dash", "chase"):
                self.trigger_squash(0.82, 1.22)
                self.spawn_sonic_ring(t_now, facing)
            elif pose in ("punch", "hit"):
                self.trigger_squash(1.26 if pose == "hit" else 1.18, 0.76 if pose == "hit" else 0.86)
                if pose == "hit":
                    self.spawn_dust(t_now, count=7, y_off=-size * 0.35)
            elif pose == "touch":
                self.trigger_squash(1.10, 0.92)

        # Continuous 60fps living motion (breathing, hover, sway, speed-stretch)
        breath = math.sin(t_now * 4.0) * 0.022
        bob = math.sin(t_now * 3.4) * 4.5 if pose in ("idle", "fly", "wave", "hero_pose") else 0.0
        sway_rot = math.sin(t_now * 2.6) * 0.045 if pose in ("idle", "hang", "wave", "hero_pose") else 0.0
        walk_bob = abs(math.sin(t_now * 10.0)) * -4.5 if pose == "walk" else 0.0
        walk_tilt = math.sin(t_now * 10.0) * 0.045 if pose == "walk" else 0.0
        climb_bob = math.sin(t_now * 8.0) * 3.0 if pose == "climb" else 0.0
        extra_rot = (pose_p * 2.0 * math.pi) if pose == "flip" else 0.0

        # Velocity-based speed stretch (Celeste principle: keep volume constant)
        spd_stretch = min(0.16, speed_mag / 3000.0)
        scale_x = float(facing) * self.sx * (1.0 + spd_stretch - breath * 0.5)
        scale_y = self.sy * (1.0 - spd_stretch * 0.6 + breath)

        ox = side_offset if pose in ("idle", "fly", "hero_pose") else 0.0
        oy = bob + walk_bob + climb_bob + (scroll_dir * 7.0 * math.sin(pose_p * math.pi) if pose == "scroll" else 0.0)
        if pose == "hang" and "hang" not in self.surfaces:
            oy += size * 0.55

        rot = tilt_rad + walk_tilt + sway_rot + extra_rot

        # Subtle neutral white wind streaks + anime speed afterimages during high-speed dash/dodge/fly
        if pose in ("fly", "dash", "jump", "dodge", "fall", "chase", "punch") and speed_mag > 120.0 and op > 0.2:
            if pose in ("dash", "dodge", "chase", "punch") and speed_mag > 260.0:
                for gi, (goff, ga) in enumerate([(18.0, 0.22), (34.0, 0.11)]):
                    self._paint_sprite(cr, surf_a, key, size, ox - facing * goff, oy, rot, scale_x, scale_y, op * ga)
            cr.save()
            for i in range(4):
                wp = (t_now * 4.6 + i * 0.26) % 1.0
                wx = (-facing) * (20.0 + wp * 78.0)
                wy = -size * 0.35 + (i - 1.5) * 15.0
                wa = math.sin(wp * math.pi) * (0.45 if pose == "dash" else 0.32) * op
                cr.new_path()
                cr.move_to(wx, wy)
                cr.line_to(wx - facing * (30.0 if pose == "dash" else 22.0), wy + 2.0)
                cr.set_source_rgba(0.96, 0.97, 0.99, wa)
                cr.set_line_width(1.6)
                cr.set_line_cap(cairo.LINE_CAP_ROUND)
                cr.stroke()
            cr.restore()

        # Render 60fps particles (landing dust puffs & sonic rings)
        for p in self.particles:
            pp = (t_now - p["start"]) / p["dur"]
            pa = (1.0 - pp) * op
            if p["kind"] == "dust":
                cr.new_path()
                cr.arc(p["x"], p["y"], p["r"] * (0.6 + 0.9 * pp), 0, 2 * math.pi)
                cr.set_source_rgba(0.92, 0.94, 0.97, 0.45 * pa)
                cr.fill()
            elif p["kind"] == "ring":
                cr.new_path()
                cr.save()
                cr.translate(p["x"], p["y"])
                cr.scale(0.5, 1.2)
                cr.arc(0, 0, p["r"] * (1.0 + 2.0 * pp), 0, 2 * math.pi)
                cr.restore()
                cr.set_source_rgba(0.96, 0.98, 1.0, 0.50 * pa)
                cr.set_line_width(2.0 * (1.0 - 0.5 * pp))
                cr.stroke()

        # Smooth cross-fade between previous pose and current pose, plus intra-frame smooth blending!
        blend_p = min(1.0, (t_now - self._blend_start) / self._blend_dur) if self._prev_surf is not None else 1.0
        if blend_p < 1.0 and self._prev_surf is not None:
            self._paint_sprite(cr, self._prev_surf, self._prev_key, size, ox, oy, rot, scale_x, scale_y, op * (1.0 - blend_p))
            self._paint_sprite(cr, surf_a, key, size, ox, oy, rot, scale_x, scale_y, op * blend_p)
        else:
            self._prev_surf = None
            if surf_b is not None and 0.15 < frac < 0.85:
                # Subtle 60fps intra-cycle cross-fade eliminates stepping between keyframes
                w_b = (frac - 0.15) / 0.70
                self._paint_sprite(cr, surf_a, key, size, ox, oy, rot, scale_x, scale_y, op * (1.0 - w_b * 0.45))
                self._paint_sprite(cr, surf_b, key, size, ox, oy, rot, scale_x, scale_y, op * (w_b * 0.85))
            else:
                self._paint_sprite(cr, surf_a, key, size, ox, oy, rot, scale_x, scale_y, op)

        # Animated Zzz bubbles when sleeping
        if pose == "sleep":
            cr.save()
            cr.select_font_face("Sans", cairo.FONT_SLANT_ITALIC, cairo.FONT_WEIGHT_BOLD)
            for idx_z in range(3):
                zp = (t_now * 0.65 + idx_z * 0.33) % 1.0
                zx = 14.0 + zp * 20.0 + math.sin(zp * 6.0) * 3.5
                zy = -size * 0.65 - zp * 28.0
                za = (1.0 - zp) * 0.92 * op
                cr.set_font_size(10.0 + idx_z * 3.0)
                cr.set_source_rgba(0.95, 0.98, 1.0, za)
                cr.move_to(zx, zy)
                cr.show_text("Z")
            cr.restore()

        # Spinning dizzy stars above head
        if pose == "dizzy":
            cr.save()
            for si in range(3):
                ang = t_now * 5.2 + si * (2.0 * math.pi / 3.0)
                sx_p = math.cos(ang) * 22.0
                sy_p = -size * 0.96 + math.sin(ang) * 6.5
                cr.new_path()
                cr.arc(sx_p, sy_p, 4.2, 0, 2 * math.pi)
                cr.set_source_rgba(1.0, 0.88, 0.18, 0.95 * op)
                cr.fill_preserve()
                cr.set_source_rgba(0.08, 0.08, 0.12, 0.9 * op)
                cr.set_line_width(1.2)
                cr.stroke()
            cr.restore()

        # Comic impact burst at (0, 0) during punch or hit
        if pose in ("punch", "hit") and pose_p < 1.0:
            burst_r = (24.0 + 66.0 * pose_p) if pose == "punch" else (16.0 + 34.0 * pose_p)
            ba = (1.0 - pose_p) * op
            cr.save()
            for i in range(10):
                ang = i * (math.pi / 5.0) + 0.15
                r1 = burst_r * 0.40
                r2 = burst_r * (1.0 if i % 2 == 0 else 0.72)
                cr.new_path()
                cr.move_to(math.cos(ang) * r1, math.sin(ang) * r1)
                cr.line_to(math.cos(ang) * r2, math.sin(ang) * r2)
                cr.set_source_rgba(0.98, 0.88, 0.18, 0.94 * ba)
                cr.set_line_width(3.2)
                cr.set_line_cap(cairo.LINE_CAP_ROUND)
                cr.stroke()
            cr.restore()
