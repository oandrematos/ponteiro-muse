#!/usr/bin/env python3
"""
Spine-2D Cut-out Skeletal Rig Engine (60fps) for Ponteiro (Muse) — v1.7.0
Mounts HD painted body-part PNGs (head, torso, upper_arm, forearm, thigh, shin_boot)
directly onto a hierarchical 60fps skeleton + 6-node Verlet cloth cape.
- Zero per-frame image scaling (2x retina pre-scaled surface cache + FILTER_FAST).
- True joint-angle interpolation (zero pose snapping, continuous 60fps motion).
- Independent head look-at tracking toward user's cursor.
- Hooke's law spring-damper squash & stretch + landing dust & comic punch burst.
"""

import math
import random
from pathlib import Path

import cairo

RIG_DIR = Path(__file__).resolve().parent / "characters" / "invincible" / "rig"


def _lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * min(1.0, max(0.0, t))


class InvincibleRig:
    """True 60fps Spine-2D cut-out skeletal rig with HD painted limbs + 6-node Verlet cloth cape."""

    def __init__(self, rig_dir: Path = RIG_DIR):
        self.rig_dir = rig_dir
        self.raw_parts: dict[str, cairo.ImageSurface] = {}
        self.scaled_parts: dict[tuple[str, int], tuple[cairo.ImageSurface, float]] = {}

        for name in ("head", "torso", "upper_arm", "forearm", "thigh", "shin_boot"):
            p = self.rig_dir / f"{name}.png"
            if p.is_file():
                self.raw_parts[name] = cairo.ImageSurface.create_from_png(str(p))

        # Hierarchical joint angles (radians, smoothly interpolated every frame at 60fps)
        self.j = {
            "torso": 0.0,
            "head": 0.0,
            "l_sh": 0.35, "l_elb": -0.35,
            "r_sh": -0.35, "r_elb": -0.35,
            "l_hip": 0.15, "l_knee": 0.25,
            "r_hip": -0.15, "r_knee": 0.25,
            "body_y": -32.0,
        }
        self._last_t = 0.0
        # 6-node Verlet cape chain in local rig space: [x, y, prev_x, prev_y]
        self.cape = [[-i * 9.0, -18.0 + i * 3.0, -i * 9.0, -18.0 + i * 3.0] for i in range(6)]
        # Spring-damper squash & stretch
        self.sx = 1.0
        self.sy = 1.0
        self.svx = 0.0
        self.svy = 0.0
        self._last_pose = "idle"
        self.particles: list[dict] = []

    def _get_part(self, name: str, target_h_logical: float) -> tuple[cairo.ImageSurface, float] | None:
        raw = self.raw_parts.get(name)
        if raw is None:
            return None
        target_px = max(12, int(round(target_h_logical * 2.0)))  # 2x retina cached once
        ck = (name, target_px)
        cached = self.scaled_parts.get(ck)
        if cached is not None:
            return cached
        sw, sh = raw.get_width(), raw.get_height()
        sc = target_px / float(max(1, sh))
        nw, nh = max(1, int(round(sw * sc))), max(1, int(round(sh * sc)))
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, nw, nh)
        oc = cairo.Context(surf)
        if name == "shin_boot":
            # Flip boot horizontally so toe points forward (+X) matching head facing
            oc.translate(nw, 0)
            oc.scale(-sc, sc)
        else:
            oc.scale(sc, sc)
        oc.set_source_surface(raw, 0, 0)
        oc.get_source().set_filter(cairo.FILTER_BEST)
        oc.paint()
        res = (surf, 0.5)
        self.scaled_parts[ck] = res
        return res

    def _draw_bone_part(
        self,
        cr: cairo.Context,
        name: str,
        x: float,
        y: float,
        angle: float,
        target_h: float,
        pivot_x_norm: float,
        pivot_y_norm: float,
        op: float,
    ):
        part = self._get_part(name, target_h)
        if part is None:
            return
        surf, psc = part
        pw, ph = surf.get_width(), surf.get_height()
        cr.save()
        cr.translate(x, y)
        cr.rotate(angle)
        cr.scale(psc, psc)
        cr.set_source_surface(surf, -pw * pivot_x_norm, -ph * pivot_y_norm)
        cr.get_source().set_filter(cairo.FILTER_FAST)
        cr.paint_with_alpha(op)
        cr.restore()

    def _spawn_dust(self, t_now: float, count: int = 5):
        for i in range(count):
            ang = math.pi + random.uniform(-0.4, 0.4) if i % 2 == 0 else random.uniform(-0.4, 0.4)
            spd = random.uniform(30.0, 85.0)
            self.particles.append({
                "kind": "dust", "x": random.uniform(-6.0, 6.0), "y": 0.0,
                "vx": math.cos(ang) * spd, "vy": -abs(math.sin(ang) * spd) - 12.0,
                "r": random.uniform(3.0, 6.5), "start": t_now, "dur": random.uniform(0.25, 0.42),
            })

    def _target_joints(self, pose: str, t: float, pose_p: float, vx: float, vy: float, look_angle: float) -> dict:
        # Angle convention: 0 = straight down (+Y), +angle = forward/right (+X), -angle = back/left (-X), +-pi = straight up (-Y).
        # Elbows bend forward (+), knees bend backward (-).
        w = t * 10.0
        if pose == "walk":
            sw = math.sin(w)
            return {
                "torso": 0.14 + abs(sw) * 0.04,
                "head": -0.06 + look_angle * 0.30,
                "l_sh": -sw * 0.72, "l_elb": 0.42 + max(0.0, sw) * 0.35,
                "r_sh": sw * 0.72, "r_elb": 0.42 + max(0.0, -sw) * 0.35,
                "l_hip": sw * 0.72, "l_knee": -max(0.05, -math.cos(w) * 0.85 + 0.25),
                "r_hip": -sw * 0.72, "r_knee": -max(0.05, math.cos(w) * 0.85 + 0.25),
                "body_y": -abs(sw) * 4.5 - 46.0,
            }
        if pose in ("fly", "dodge"):
            spd = min(1.0, math.hypot(vx, vy) / 420.0)
            return {
                "torso": 0.58 + spd * 0.38,
                "head": -0.42 - spd * 0.22 + look_angle * 0.25,
                "l_sh": 1.85 + spd * 0.35, "l_elb": 0.22,
                "r_sh": 2.15 + spd * 0.35, "r_elb": 0.12,
                "l_hip": -0.35 + math.sin(t * 4.5) * 0.08, "l_knee": -0.65,
                "r_hip": -0.10 + math.cos(t * 4.5) * 0.08, "r_knee": -0.22,
                "body_y": math.sin(t * 3.8) * 4.5 - 30.0,
            }
        if pose == "jump":
            return {
                "torso": 0.18,
                "head": -0.12,
                "l_sh": 2.25, "l_elb": 0.35,
                "r_sh": -0.55, "r_elb": 0.85,
                "l_hip": 0.78, "l_knee": -1.25,
                "r_hip": -0.32, "r_knee": -0.40,
                "body_y": -44.0,
            }
        if pose == "fall":
            return {
                "torso": -0.12,
                "head": 0.18,
                "l_sh": 2.45 + math.sin(t * 14.0) * 0.22, "l_elb": 0.40,
                "r_sh": 2.05 + math.cos(t * 14.0) * 0.22, "r_elb": 0.40,
                "l_hip": 0.35, "l_knee": -0.85,
                "r_hip": -0.20, "r_knee": -0.45,
                "body_y": -26.0,
            }
        if pose == "sit":
            swing = math.sin(t * 3.2) * 0.16
            return {
                "torso": -0.04,
                "head": look_angle * 0.45,
                "l_sh": -0.28, "l_elb": 0.25,
                "r_sh": -0.15, "r_elb": 0.45,
                "l_hip": 1.42, "l_knee": -1.42 + swing,
                "r_hip": 1.32, "r_knee": -1.32 - swing,
                "body_y": -22.0,
            }
        if pose == "hang":
            sw = math.sin(t * 2.8) * 0.12
            return {
                "torso": sw,
                "head": look_angle * 0.35,
                "l_sh": 2.95, "l_elb": 0.12,
                "r_sh": 2.85, "r_elb": 0.12,
                "l_hip": 0.12 + sw, "l_knee": -0.48,
                "r_hip": -0.10 + sw, "r_knee": -0.22,
                "body_y": 40.0,
            }
        if pose == "climb":
            cl = math.sin(t * 8.0)
            return {
                "torso": 0.16,
                "head": -0.22,
                "l_sh": 2.15 + cl * 0.55, "l_elb": 0.65,
                "r_sh": 2.15 - cl * 0.55, "r_elb": 0.65,
                "l_hip": 0.65 - cl * 0.50, "l_knee": -1.15,
                "r_hip": 0.65 + cl * 0.50, "r_knee": -1.15,
                "body_y": -14.0,
            }
        if pose == "sleep":
            return {
                "torso": 1.45,
                "head": 0.12 + math.sin(t * 2.0) * 0.04,
                "l_sh": 1.1, "l_elb": 1.2,
                "r_sh": 0.85, "r_elb": 1.3,
                "l_hip": 0.45, "l_knee": -0.95,
                "r_hip": 0.35, "r_knee": -0.80,
                "body_y": -12.0,
            }
        if pose == "touch":
            return {
                "torso": 0.36,
                "head": -0.18,
                "l_sh": -0.45, "l_elb": 0.45,
                "r_sh": 1.15, "r_elb": 0.10,
                "l_hip": -0.18, "l_knee": -0.42,
                "r_hip": 0.22, "r_knee": -0.35,
                "body_y": -32.0,
            }
        if pose == "punch":
            lung = math.sin(min(1.0, pose_p) * math.pi)
            return {
                "torso": 0.38 + lung * 0.22,
                "head": -0.22,
                "l_sh": -0.80, "l_elb": 1.15,
                "r_sh": 1.48 + lung * 0.18, "r_elb": 0.08,
                "l_hip": -0.42, "l_knee": -0.30,
                "r_hip": 0.48, "r_knee": -0.58,
                "body_y": -30.0,
            }
        if pose == "wave":
            return {
                "torso": 0.04,
                "head": look_angle * 0.35,
                "l_sh": -0.22, "l_elb": 0.45,
                "r_sh": 2.45 + math.sin(t * 11.0) * 0.35, "r_elb": 0.50 + math.cos(t * 11.0) * 0.25,
                "l_hip": -0.08, "l_knee": -0.18,
                "r_hip": 0.08, "r_knee": -0.18,
                "body_y": math.sin(t * 3.4) * 4.0 - 38.0,
            }
        return {
            "torso": 0.08 + math.sin(t * 2.6) * 0.035,
            "head": look_angle * 0.42,
            "l_sh": -0.26 - math.sin(t * 2.6) * 0.05, "l_elb": 0.42,
            "r_sh": 0.22 + math.sin(t * 2.6) * 0.05, "r_elb": 0.48,
            "l_hip": -0.12, "l_knee": -0.26,
            "r_hip": 0.10, "r_knee": -0.16,
            "body_y": math.sin(t * 3.2) * 5.0 - 36.0,
        }

    def step(self, t_now: float, pose: str, pose_p: float, vx: float, vy: float, facing: int, look_angle: float, size: float):
        if self._last_t <= 0.0:
            self._last_t = t_now
        dt = min(0.04, max(0.002, t_now - self._last_t))
        self._last_t = t_now

        if pose != self._last_pose:
            self._last_pose = pose
            if pose in ("walk", "sit", "sleep"):
                self.sx, self.sy = 1.20, 0.82
                self._spawn_dust(t_now, 5)
            elif pose in ("jump", "dodge"):
                self.sx, self.sy = 0.84, 1.20
            elif pose == "punch":
                self.sx, self.sy = 1.16, 0.86

        # Spring-damper squash & stretch
        k, c = 260.0, 18.0
        self.svx += (-k * (self.sx - 1.0) - c * self.svx) * dt
        self.svy += (-k * (self.sy - 1.0) - c * self.svy) * dt
        self.sx += self.svx * dt
        self.sy += self.svy * dt

        # Smooth 60fps joint interpolation
        tgt = self._target_joints(pose, t_now, pose_p, vx, vy, look_angle)
        blend = min(1.0, dt * (22.0 if pose in ("punch", "touch", "dodge") else 12.0))
        for k_j, v_t in tgt.items():
            self.j[k_j] = _lerp(self.j[k_j], v_t, blend)

        # 6-node Verlet Cloth Cape Physics
        s = size / 110.0
        seg_len = 11.5 * s
        tor = self.j["torso"]
        sh_x = math.sin(tor) * 26.0 * s - 5.0 * s
        sh_y = self.j["body_y"] * s - math.cos(tor) * 26.0 * s
        self.cape[0] = [sh_x, sh_y, sh_x, sh_y]

        wind_x = (-vx * facing * 0.08 - 95.0 - math.sin(t_now * 6.0) * 35.0) * s
        grav_y = (250.0 - vy * 0.05 + math.cos(t_now * 4.8) * 26.0) * s

        for i in range(1, len(self.cape)):
            nx, ny, px, py = self.cape[i]
            cvx = (nx - px) * 0.90
            cvy = (ny - py) * 0.90
            self.cape[i][2] = nx
            self.cape[i][3] = ny
            self.cape[i][0] = nx + cvx + wind_x * (dt * dt) * 18.0
            self.cape[i][1] = ny + cvy + grav_y * (dt * dt) * 18.0

        for _ in range(4):
            for i in range(1, len(self.cape)):
                ax, ay = self.cape[i - 1][0], self.cape[i - 1][1]
                bx, by = self.cape[i][0], self.cape[i][1]
                dx, dy = bx - ax, by - ay
                d = max(0.001, math.hypot(dx, dy))
                diff = (d - seg_len) / d
                self.cape[i][0] -= dx * diff
                self.cape[i][1] -= dy * diff

        # Update particles
        alive = []
        for p in self.particles:
            if t_now - p["start"] < p["dur"]:
                p["x"] += p["vx"] * dt
                p["y"] += p["vy"] * dt
                p["vx"] *= 0.93
                p["vy"] *= 0.93
                alive.append(p)
        self.particles = alive

    def draw(
        self,
        cr: cairo.Context,
        size: float,
        t_now: float,
        op: float,
        tilt_rad: float = 0.0,
        facing: int = 1,
        pose: str = "idle",
        pose_p: float = 0.0,
        vx: float = 0.0,
        vy: float = 0.0,
        look_angle: float = 0.0,
    ):
        self.step(t_now, pose, pose_p, vx, vy, facing, look_angle, size)
        s = size / 110.0
        extra_rot = (pose_p * 2.0 * math.pi) if pose == "flip" else 0.0

        # Render landing dust particles in world-local coords
        for p in self.particles:
            pp = (t_now - p["start"]) / p["dur"]
            cr.new_path()
            cr.arc(p["x"], p["y"], p["r"] * (0.6 + 0.9 * pp), 0, 2 * math.pi)
            cr.set_source_rgba(0.92, 0.94, 0.97, 0.45 * (1.0 - pp) * op)
            cr.fill()

        cr.save()
        cr.rotate(tilt_rad + extra_rot)
        cr.scale(float(facing) * self.sx, self.sy)

        # 1. 6-Node Verlet Physics Yellow Cape (fuller cel-shaded ribbon)
        top_pts = [(n[0], n[1] - (7.0 + i * 3.4) * s * 0.35) for i, n in enumerate(self.cape)]
        bot_pts = [(n[0] - 3.5 * s, n[1] + (7.5 + i * 3.8) * s) for i, n in enumerate(self.cape)]
        cr.new_path()
        cr.move_to(*top_pts[0])
        for pt in top_pts[1:]:
            cr.line_to(*pt)
        for pt in reversed(bot_pts):
            cr.line_to(*pt)
        cr.close_path()
        cr.set_source_rgba(0.96, 0.80, 0.14, 0.99 * op)
        cr.fill_preserve()
        cr.set_source_rgba(0.05, 0.07, 0.11, 0.96 * op)
        cr.set_line_width(1.8 * s)
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        cr.stroke()

        # Hierarchical skeleton bone anchors
        hip_x, hip_y = 0.0, self.j["body_y"] * s
        tor = self.j["torso"]
        torso_len = 31.0 * s
        sh_x = hip_x + math.sin(tor) * torso_len
        sh_y = hip_y - math.cos(tor) * torso_len

        u_arm_len = 16.5 * s
        f_arm_len = 17.5 * s
        thigh_len = 21.0 * s
        shin_len = 23.0 * s

        def fk(ox, oy, a1, l1):
            return ox + math.sin(a1) * l1, oy + math.cos(a1) * l1

        # 2. Back Arm (left) — HD painted upper_arm + forearm
        ls_x, ls_y = sh_x - 3.0 * s, sh_y + 1.0 * s
        le_x, le_y = fk(ls_x, ls_y, self.j["l_sh"], u_arm_len)
        self._draw_bone_part(cr, "upper_arm", ls_x, ls_y, -self.j["l_sh"], u_arm_len * 1.25, 0.50, 0.14, op * 0.92)
        self._draw_bone_part(cr, "forearm", le_x, le_y, -(self.j["l_sh"] + self.j["l_elb"]), f_arm_len * 1.22, 0.45, 0.10, op * 0.92)

        # 3. Back Leg (left) — HD painted thigh + shin_boot
        lh_x, lh_y = hip_x - 3.5 * s, hip_y + 2.0 * s
        lk_x, lk_y = fk(lh_x, lh_y, self.j["l_hip"], thigh_len)
        self._draw_bone_part(cr, "thigh", lh_x, lh_y, -self.j["l_hip"], thigh_len * 1.22, 0.50, 0.12, op * 0.94)
        self._draw_bone_part(cr, "shin_boot", lk_x, lk_y, -(self.j["l_hip"] + self.j["l_knee"]), shin_len * 1.20, 0.64, 0.12, op * 0.94)

        # 4. Torso — HD painted muscular torso with 'i' emblem
        self._draw_bone_part(cr, "torso", hip_x, hip_y + 4.0 * s, tor, torso_len * 1.38, 0.50, 0.88, op)

        # 5. Front Leg (right) — HD painted thigh + shin_boot
        rh_x, rh_y = hip_x + 3.5 * s, hip_y + 2.0 * s
        rk_x, rk_y = fk(rh_x, rh_y, self.j["r_hip"], thigh_len)
        self._draw_bone_part(cr, "thigh", rh_x, rh_y, -self.j["r_hip"], thigh_len * 1.22, 0.50, 0.12, op)
        self._draw_bone_part(cr, "shin_boot", rk_x, rk_y, -(self.j["r_hip"] + self.j["r_knee"]), shin_len * 1.20, 0.64, 0.12, op)

        # 6. Head — HD painted Mark Grayson head rotating independently to look at cursor!
        neck_x = sh_x + math.sin(tor) * 5.0 * s
        neck_y = sh_y - math.cos(tor) * 5.0 * s
        self._draw_bone_part(cr, "head", neck_x, neck_y, tor + self.j["head"], 27.0 * s, 0.46, 0.88, op)

        # 7. Front Arm (right) — HD painted upper_arm + forearm
        rs_x, rs_y = sh_x + 3.5 * s, sh_y + 1.0 * s
        re_x, re_y = fk(rs_x, rs_y, self.j["r_sh"], u_arm_len)
        self._draw_bone_part(cr, "upper_arm", rs_x, rs_y, -self.j["r_sh"], u_arm_len * 1.25, 0.50, 0.14, op)
        self._draw_bone_part(cr, "forearm", re_x, re_y, -(self.j["r_sh"] + self.j["r_elb"]), f_arm_len * 1.22, 0.45, 0.10, op)

        cr.restore()

        # Sleep Zzz
        if pose == "sleep":
            cr.save()
            cr.select_font_face("Sans", cairo.FONT_SLANT_ITALIC, cairo.FONT_WEIGHT_BOLD)
            for idx_z in range(3):
                zp = (t_now * 0.65 + idx_z * 0.33) % 1.0
                cr.set_font_size(10.0 + idx_z * 3.0)
                cr.set_source_rgba(0.95, 0.98, 1.0, (1.0 - zp) * 0.92 * op)
                cr.move_to(14.0 + zp * 18.0, -34.0 * s - zp * 24.0)
                cr.show_text("Z")
            cr.restore()

        # Comic punch impact burst
        if pose == "punch" and pose_p < 1.0:
            burst_r = 16.0 + 34.0 * pose_p
            ba = (1.0 - pose_p) * op
            cr.save()
            for i in range(10):
                ang = i * (math.pi / 5.0) + 0.15
                cr.new_path()
                cr.move_to(math.cos(ang) * burst_r * 0.4, math.sin(ang) * burst_r * 0.4)
                cr.line_to(math.cos(ang) * burst_r * (1.0 if i % 2 == 0 else 0.7), math.sin(ang) * burst_r * (1.0 if i % 2 == 0 else 0.7))
                cr.set_source_rgba(0.98, 0.88, 0.18, 0.94 * ba)
                cr.set_line_width(3.0)
                cr.set_line_cap(cairo.LINE_CAP_ROUND)
                cr.stroke()
            cr.restore()
