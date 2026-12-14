#!/usr/bin/env python3
"""
Real 60fps 2D Articulated Skeletal Rig + 6-Node Verlet Cloth Cape for Ponteiro (Muse).
Invincible (animated series) rendered as true hierarchical bones/joints with anatomical
cel-shaded muscles/suit segments, smooth joint-angle interpolation (zero sprite snapping),
real head look-at tracking, and 6-segment Verlet physics cape.
"""

import math
import cairo


def _lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * min(1.0, max(0.0, t))


def _ink(cr: cairo.Context, w: float, op: float):
    cr.set_source_rgba(0.03, 0.04, 0.07, 0.98 * op)
    cr.set_line_width(w)
    cr.set_line_join(cairo.LINE_JOIN_ROUND)
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    cr.stroke()


def _fill_ink(cr: cairo.Context, r: float, g: float, b: float, op: float, lw: float):
    cr.set_source_rgba(r, g, b, 0.99 * op)
    cr.fill_preserve()
    _ink(cr, lw, op)


def _draw_muscle_limb(
    cr: cairo.Context,
    x1: float, y1: float,
    x2: float, y2: float,
    w1: float, w2: float,
    color: tuple[float, float, float],
    shade: tuple[float, float, float],
    op: float,
    lw: float,
):
    """Draw a tapered anatomical muscle segment between joint (x1,y1) and (x2,y2) with cel-shading."""
    dx, dy = x2 - x1, y2 - y1
    length = max(0.001, math.hypot(dx, dy))
    nx, ny = -dy / length, dx / length
    mx, my = (x1 + x2) * 0.5, (y1 + y2) * 0.5
    bulge = max(w1, w2) * 1.12

    cr.new_path()
    cr.move_to(x1 + nx * w1, y1 + ny * w1)
    cr.curve_to(mx + nx * bulge, my + ny * bulge, mx + nx * bulge, my + ny * bulge, x2 + nx * w2, y2 + ny * w2)
    cr.arc(x2, y2, w2, math.atan2(ny, nx), math.atan2(-ny, -nx))
    cr.curve_to(mx - nx * bulge, my - ny * bulge, mx - nx * bulge, my - ny * bulge, x1 - nx * w1, y1 - ny * w1)
    cr.close_path()
    _fill_ink(cr, color[0], color[1], color[2], op, lw)

    # Cel-shadow highlight strip on one side
    cr.new_path()
    cr.move_to(x1 - nx * w1 * 0.3, y1 - ny * w1 * 0.3)
    cr.line_to(x2 - nx * w2 * 0.3, y2 - ny * w2 * 0.3)
    cr.line_to(x2 - nx * w2 * 0.85, y2 - ny * w2 * 0.85)
    cr.line_to(x1 - nx * w1 * 0.85, y1 - ny * w1 * 0.85)
    cr.close_path()
    cr.set_source_rgba(shade[0], shade[1], shade[2], 0.45 * op)
    cr.fill()


class InvincibleRig:
    """True 60fps skeletal rig with interpolated joint angles + 6-node Verlet cloth cape."""

    def __init__(self):
        # Current joint angles (radians, smoothly interpolated every frame at 60fps!)
        self.j = {
            "torso": 0.0,
            "head": 0.0,
            "l_sh": 0.4, "l_elb": 0.3,
            "r_sh": -0.4, "r_elb": 0.3,
            "l_hip": 0.2, "l_knee": 0.3,
            "r_hip": -0.2, "r_knee": 0.3,
            "body_y": 0.0,
        }
        self._last_t = 0.0
        # 6-node Verlet cape chain in local rig space: [x, y, prev_x, prev_y]
        self.cape = [[-i * 8.0, -14.0 + i * 3.0, -i * 8.0, -14.0 + i * 3.0] for i in range(6)]
        # Spring-damper squash & stretch
        self.sx = 1.0
        self.sy = 1.0
        self.svx = 0.0
        self.svy = 0.0
        self._last_pose = "idle"
        self.particles: list[dict] = []

    def _target_joints(self, pose: str, t: float, pose_p: float, vx: float, vy: float, look_angle: float) -> dict:
        w = t * 9.5
        if pose == "walk":
            sw = math.sin(w)
            return {
                "torso": 0.14 + abs(sw) * 0.04,
                "head": -0.06 + look_angle * 0.25,
                "l_sh": -sw * 0.75, "l_elb": -0.55 - max(0.0, -sw) * 0.35,
                "r_sh": sw * 0.75, "r_elb": -0.55 - max(0.0, sw) * 0.35,
                "l_hip": sw * 0.78, "l_knee": max(0.05, -math.cos(w) * 0.95 + 0.35),
                "r_hip": -sw * 0.78, "r_knee": max(0.05, math.cos(w) * 0.95 + 0.35),
                "body_y": -abs(sw) * 5.0 - 44.0,
            }
        if pose in ("fly", "dodge"):
            spd = min(1.0, math.hypot(vx, vy) / 420.0)
            return {
                "torso": 0.55 + spd * 0.45,
                "head": -0.45 - spd * 0.25 + look_angle * 0.2,
                "l_sh": -1.35 - spd * 0.35, "l_elb": -0.25,
                "r_sh": -1.50 - spd * 0.35, "r_elb": -0.15,
                "l_hip": 0.25 + math.sin(t * 4.5) * 0.08, "l_knee": 0.65,
                "r_hip": 0.05 + math.cos(t * 4.5) * 0.08, "r_knee": 0.25,
                "body_y": math.sin(t * 3.8) * 4.5 - 24.0,
            }
        if pose == "jump":
            return {
                "torso": 0.22,
                "head": -0.15,
                "l_sh": -2.2, "l_elb": -0.4,
                "r_sh": 0.7, "r_elb": -0.9,
                "l_hip": -0.85, "l_knee": 1.35,
                "r_hip": 0.35, "r_knee": 0.45,
                "body_y": -38.0,
            }
        if pose == "fall":
            return {
                "torso": -0.15,
                "head": 0.20,
                "l_sh": -2.5 + math.sin(t * 14.0) * 0.25, "l_elb": -0.5,
                "r_sh": -2.1 + math.cos(t * 14.0) * 0.25, "r_elb": -0.5,
                "l_hip": -0.4, "l_knee": 0.9,
                "r_hip": 0.2, "r_knee": 0.5,
                "body_y": -20.0,
            }
        if pose == "sit":
            swing = math.sin(t * 3.2) * 0.16
            return {
                "torso": -0.05,
                "head": look_angle * 0.45,
                "l_sh": 0.35, "l_elb": -0.2,
                "r_sh": 0.15, "r_elb": -0.5,
                "l_hip": -1.45, "l_knee": 1.45 + swing,
                "r_hip": -1.35, "r_knee": 1.35 - swing,
                "body_y": -20.0,
            }
        if pose == "hang":
            sw = math.sin(t * 2.8) * 0.12
            return {
                "torso": sw,
                "head": look_angle * 0.35,
                "l_sh": -2.95, "l_elb": -0.15,
                "r_sh": -2.85, "r_elb": -0.15,
                "l_hip": -0.15 + sw, "l_knee": 0.55,
                "r_hip": 0.10 + sw, "r_knee": 0.25,
                "body_y": 36.0,
            }
        if pose == "climb":
            cl = math.sin(t * 8.0)
            return {
                "torso": 0.18,
                "head": -0.25,
                "l_sh": -2.2 + cl * 0.65, "l_elb": -0.85,
                "r_sh": -2.2 - cl * 0.65, "r_elb": -0.85,
                "l_hip": -0.7 - cl * 0.55, "l_knee": 1.25,
                "r_hip": -0.7 + cl * 0.55, "r_knee": 1.25,
                "body_y": -10.0,
            }
        if pose == "sleep":
            return {
                "torso": 1.42,
                "head": 0.15 + math.sin(t * 2.0) * 0.04,
                "l_sh": -1.2, "l_elb": -1.4,
                "r_sh": -0.9, "r_elb": -1.5,
                "l_hip": -0.55, "l_knee": 1.05,
                "r_hip": -0.40, "r_knee": 0.90,
                "body_y": -11.0,
            }
        if pose == "touch":
            return {
                "torso": 0.42,
                "head": -0.25,
                "l_sh": 0.55, "l_elb": -0.4,
                "r_sh": -0.85, "r_elb": -0.05,
                "l_hip": 0.15, "l_knee": 0.45,
                "r_hip": -0.25, "r_knee": 0.35,
                "body_y": -26.0,
            }
        if pose == "punch":
            lung = math.sin(min(1.0, pose_p) * math.pi)
            return {
                "torso": 0.48 + lung * 0.22,
                "head": -0.30,
                "l_sh": 0.95, "l_elb": -1.25,
                "r_sh": -1.35 - lung * 0.20, "r_elb": -0.05,
                "l_hip": 0.45, "l_knee": 0.35,
                "r_hip": -0.55, "r_knee": 0.65,
                "body_y": -24.0,
            }
        if pose == "wave":
            return {
                "torso": 0.04,
                "head": look_angle * 0.35,
                "l_sh": 0.25, "l_elb": -0.45,
                "r_sh": -2.45 + math.sin(t * 11.0) * 0.35, "r_elb": -0.65 + math.cos(t * 11.0) * 0.25,
                "l_hip": 0.08, "l_knee": 0.18,
                "r_hip": -0.08, "r_knee": 0.18,
                "body_y": math.sin(t * 3.4) * 4.0 - 32.0,
            }
        # idle / hover breathing
        return {
            "torso": 0.12 + math.sin(t * 2.6) * 0.04,
            "head": look_angle * 0.40,
            "l_sh": 0.32 + math.sin(t * 2.6) * 0.06, "l_elb": -0.45,
            "r_sh": -0.28 - math.sin(t * 2.6) * 0.06, "r_elb": -0.55,
            "l_hip": 0.12, "l_knee": 0.32,
            "r_hip": -0.10, "r_knee": 0.18,
            "body_y": math.sin(t * 3.2) * 5.0 - 30.0,
        }

    def step(self, t_now: float, pose: str, pose_p: float, vx: float, vy: float, facing: int, look_angle: float, size: float):
        if self._last_t <= 0.0:
            self._last_t = t_now
        dt = min(0.04, max(0.002, t_now - self._last_t))
        self._last_t = t_now

        if pose != self._last_pose:
            self._last_pose = pose
            if pose in ("walk", "sit", "sleep"):
                self.sx, self.sy = 1.22, 0.80
            elif pose in ("jump", "dodge"):
                self.sx, self.sy = 0.84, 1.20
            elif pose == "punch":
                self.sx, self.sy = 1.18, 0.86

        # Spring-damper squash & stretch (Hooke's law)
        k, c = 260.0, 18.0
        self.svx += (-k * (self.sx - 1.0) - c * self.svx) * dt
        self.svy += (-k * (self.sy - 1.0) - c * self.svy) * dt
        self.sx += self.svx * dt
        self.sy += self.svy * dt

        # Smooth 60fps joint interpolation (zero pose snapping!)
        tgt = self._target_joints(pose, t_now, pose_p, vx, vy, look_angle)
        blend = min(1.0, dt * (22.0 if pose in ("punch", "touch", "dodge") else 12.0))
        for k_j, v_t in tgt.items():
            self.j[k_j] = _lerp(self.j[k_j], v_t, blend)

        # 6-node Verlet Cloth Cape Physics!
        s = size / 100.0
        seg_len = 9.5 * s
        # Pin node 0 to shoulders
        tor = self.j["torso"]
        sh_x = math.sin(tor) * 16.0 * s - 4.0 * s
        sh_y = self.j["body_y"] * s - math.cos(tor) * 16.0 * s
        self.cape[0] = [sh_x, sh_y, sh_x, sh_y]

        wind_x = (-vx * facing * 0.09 - 90.0 - math.sin(t_now * 6.5) * 35.0) * s
        grav_y = (260.0 - vy * 0.06 + math.cos(t_now * 5.2) * 28.0) * s

        for i in range(1, len(self.cape)):
            nx, ny, px, py = self.cape[i]
            cvx = (nx - px) * 0.90
            cvy = (ny - py) * 0.90
            self.cape[i][2] = nx
            self.cape[i][3] = ny
            self.cape[i][0] = nx + cvx + wind_x * (dt * dt) * 18.0
            self.cape[i][1] = ny + cvy + grav_y * (dt * dt) * 18.0

        # Distance constraints (4 iterations for crisp cloth feel)
        for _ in range(4):
            for i in range(1, len(self.cape)):
                ax, ay = self.cape[i - 1][0], self.cape[i - 1][1]
                bx, by = self.cape[i][0], self.cape[i][1]
                dx, dy = bx - ax, by - ay
                d = max(0.001, math.hypot(dx, dy))
                diff = (d - seg_len) / d
                self.cape[i][0] -= dx * diff
                self.cape[i][1] -= dy * diff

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
        s = size / 100.0
        lw = 1.65 * s

        # Colors (Invincible animated series palette)
        BLUE = (0.12, 0.44, 0.88)
        BLUE_SH = (0.06, 0.24, 0.58)
        DARK = (0.09, 0.11, 0.16)
        DARK_SH = (0.04, 0.05, 0.08)
        YELLOW = (0.98, 0.82, 0.14)
        YELLOW_SH = (0.78, 0.58, 0.04)
        SKIN = (0.96, 0.77, 0.64)

        extra_rot = (pose_p * 2.0 * math.pi) if pose == "flip" else 0.0

        cr.save()
        cr.rotate(tilt_rad + extra_rot)
        cr.scale(float(facing) * self.sx, self.sy)

        # 1. 6-Node Verlet Physics Yellow Cape (smooth ribbon polygon)
        top_pts = []
        bot_pts = []
        for i, node in enumerate(self.cape):
            w_rib = (4.5 + i * 2.6) * s
            top_pts.append((node[0], node[1] - w_rib * 0.35))
            bot_pts.append((node[0] - 2.0 * s, node[1] + w_rib))
        cr.new_path()
        cr.move_to(*top_pts[0])
        for pt in top_pts[1:]:
            cr.line_to(*pt)
        for pt in reversed(bot_pts):
            cr.line_to(*pt)
        cr.close_path()
        _fill_ink(cr, YELLOW[0], YELLOW[1], YELLOW[2], op, lw)

        # Hierarchical skeleton positions
        hip_x, hip_y = 0.0, self.j["body_y"] * s
        tor = self.j["torso"]
        sh_x = hip_x + math.sin(tor) * 20.0 * s
        sh_y = hip_y - math.cos(tor) * 20.0 * s

        def fk_limb(ox, oy, a1, l1, a2, l2):
            jx = ox + math.sin(a1) * l1
            jy = oy + math.cos(a1) * l1
            ex = jx + math.sin(a1 + a2) * l2
            ey = jy + math.cos(a1 + a2) * l2
            return jx, jy, ex, ey

        # 2. Back Arm (left) & Back Leg (left)
        le_x, le_y, lh_x, lh_y = fk_limb(sh_x - 2.0 * s, sh_y, self.j["l_sh"], 13.0 * s, self.j["l_elb"], 12.0 * s)
        _draw_muscle_limb(cr, sh_x - 2.0 * s, sh_y, le_x, le_y, 3.8 * s, 3.2 * s, DARK, DARK_SH, op, lw * 0.9)
        _draw_muscle_limb(cr, le_x, le_y, lh_x, lh_y, 3.1 * s, 2.8 * s, YELLOW, YELLOW_SH, op, lw * 0.9)

        lk_x, lk_y, lf_x, lf_y = fk_limb(hip_x - 2.5 * s, hip_y + 2.0 * s, self.j["l_hip"], 16.0 * s, self.j["l_knee"], 16.0 * s)
        _draw_muscle_limb(cr, hip_x - 2.5 * s, hip_y + 2.0 * s, lk_x, lk_y, 4.8 * s, 3.8 * s, BLUE, BLUE_SH, op, lw * 0.95)
        _draw_muscle_limb(cr, lk_x, lk_y, lf_x, lf_y, 3.6 * s, 3.0 * s, YELLOW, YELLOW_SH, op, lw * 0.95)

        # 3. Torso (Athletic V-taper + yellow 'i' emblem + black side panels)
        cr.save()
        cr.translate(hip_x, hip_y)
        cr.rotate(tor)
        cr.new_path()
        cr.move_to(-8.5 * s, -22.0 * s)
        cr.curve_to(-2.0 * s, -24.5 * s, 5.0 * s, -24.5 * s, 9.5 * s, -21.0 * s)
        cr.curve_to(8.5 * s, -10.0 * s, 6.5 * s, -3.0 * s, 5.5 * s, 3.5 * s)
        cr.curve_to(0.0, 5.5 * s, -4.5 * s, 5.0 * s, -6.5 * s, 3.0 * s)
        cr.close_path()
        _fill_ink(cr, BLUE[0], BLUE[1], BLUE[2], op, lw)

        # Black side ribs
        cr.new_path()
        cr.move_to(-8.0 * s, -18.0 * s)
        cr.line_to(-4.5 * s, -17.0 * s)
        cr.line_to(-4.0 * s, 2.0 * s)
        cr.line_to(-6.2 * s, 2.5 * s)
        cr.close_path()
        cr.set_source_rgba(DARK[0], DARK[1], DARK[2], 0.98 * op)
        cr.fill()

        # Yellow 'i' chest emblem
        cr.new_path()
        cr.move_to(-5.5 * s, -21.5 * s)
        cr.line_to(7.5 * s, -20.5 * s)
        cr.line_to(4.5 * s, -12.5 * s)
        cr.line_to(-2.5 * s, -13.0 * s)
        cr.close_path()
        _fill_ink(cr, YELLOW[0], YELLOW[1], YELLOW[2], op, lw * 0.75)

        cr.new_path()
        cr.move_to(-1.2 * s, -12.0 * s)
        cr.line_to(3.4 * s, -11.8 * s)
        cr.line_to(2.8 * s, 1.5 * s)
        cr.line_to(-1.6 * s, 1.2 * s)
        cr.close_path()
        _fill_ink(cr, YELLOW[0], YELLOW[1], YELLOW[2], op, lw * 0.75)
        cr.restore()

        # 4. Front Leg (right)
        rk_x, rk_y, rf_x, rf_y = fk_limb(hip_x + 2.5 * s, hip_y + 2.0 * s, self.j["r_hip"], 16.0 * s, self.j["r_knee"], 16.0 * s)
        _draw_muscle_limb(cr, hip_x + 2.5 * s, hip_y + 2.0 * s, rk_x, rk_y, 5.0 * s, 4.0 * s, BLUE, BLUE_SH, op, lw)
        _draw_muscle_limb(cr, rk_x, rk_y, rf_x, rf_y, 3.8 * s, 3.2 * s, YELLOW, YELLOW_SH, op, lw)

        # 5. Head (Rotates independently to track cursor! Yellow cowl + white goggles + spiky black hair)
        cr.save()
        cr.translate(sh_x + math.sin(tor) * 7.5 * s, sh_y - math.cos(tor) * 7.5 * s)
        cr.rotate(tor + self.j["head"])
        # Cowl
        cr.new_path()
        cr.move_to(-6.5 * s, -3.0 * s)
        cr.curve_to(-6.5 * s, -10.5 * s, 7.5 * s, -10.5 * s, 7.5 * s, -2.0 * s)
        cr.curve_to(7.5 * s, 4.0 * s, 4.0 * s, 7.5 * s, 0.5 * s, 7.8 * s)
        cr.curve_to(-3.5 * s, 7.5 * s, -6.5 * s, 3.0 * s, -6.5 * s, -3.0 * s)
        cr.close_path()
        _fill_ink(cr, YELLOW[0], YELLOW[1], YELLOW[2], op, lw)

        # Jaw / mouth (skin)
        cr.new_path()
        cr.move_to(-2.5 * s, 1.5 * s)
        cr.line_to(6.2 * s, 1.5 * s)
        cr.curve_to(5.0 * s, 6.5 * s, 2.5 * s, 7.5 * s, 0.2 * s, 7.5 * s)
        cr.curve_to(-2.2 * s, 7.0 * s, -3.2 * s, 4.5 * s, -2.5 * s, 1.5 * s)
        cr.close_path()
        _fill_ink(cr, SKIN[0], SKIN[1], SKIN[2], op, lw * 0.7)

        # White goggles
        for gx, gw in [(0.2 * s, 3.8 * s), (5.0 * s, 3.2 * s)]:
            cr.new_path()
            cr.move_to(gx - gw * 0.55, -2.2 * s)
            cr.line_to(gx + gw * 0.55, -3.0 * s)
            cr.line_to(gx + gw * 0.45, 0.8 * s)
            cr.line_to(gx - gw * 0.45, 0.6 * s)
            cr.close_path()
            _fill_ink(cr, 0.95, 0.98, 1.0, op, lw * 0.75)

        # Spiky black hair
        cr.new_path()
        cr.move_to(-6.8 * s, -4.5 * s)
        cr.line_to(-8.5 * s, -10.5 * s)
        cr.line_to(-3.5 * s, -8.5 * s)
        cr.line_to(-1.5 * s, -13.5 * s)
        cr.line_to(2.0 * s, -9.5 * s)
        cr.line_to(5.5 * s, -12.5 * s)
        cr.line_to(7.5 * s, -4.5 * s)
        cr.curve_to(2.0 * s, -6.5 * s, -2.5 * s, -6.5 * s, -6.8 * s, -4.5 * s)
        cr.close_path()
        _fill_ink(cr, DARK[0], DARK[1], DARK[2], op, lw * 0.85)
        cr.restore()

        # 6. Front Arm (right) — reaches directly to hotspot on touch/punch!
        re_x, re_y, rh_x, rh_y = fk_limb(sh_x + 2.5 * s, sh_y, self.j["r_sh"], 13.5 * s, self.j["r_elb"], 12.5 * s)
        _draw_muscle_limb(cr, sh_x + 2.5 * s, sh_y, re_x, re_y, 4.0 * s, 3.4 * s, DARK, DARK_SH, op, lw)
        _draw_muscle_limb(cr, re_x, re_y, rh_x, rh_y, 3.3 * s, 3.0 * s, YELLOW, YELLOW_SH, op, lw)

        # Fist / finger glow on punch
        if pose == "punch":
            cr.new_path()
            cr.arc(rh_x, rh_y, 5.2 * s, 0, 2 * math.pi)
            _fill_ink(cr, 1.0, 0.92, 0.35, op, lw)

        cr.restore()

        # Sleep Zzz
        if pose == "sleep":
            cr.save()
            cr.select_font_face("Sans", cairo.FONT_SLANT_ITALIC, cairo.FONT_WEIGHT_BOLD)
            for idx_z in range(3):
                zp = (t_now * 0.65 + idx_z * 0.33) % 1.0
                cr.set_font_size(10.0 + idx_z * 3.0)
                cr.set_source_rgba(0.95, 0.98, 1.0, (1.0 - zp) * 0.92 * op)
                cr.move_to(12.0 + zp * 18.0, -34.0 * s - zp * 24.0)
                cr.show_text("Z")
            cr.restore()

        # Comic punch impact burst
        if pose == "punch" and pose_p < 1.0:
            burst_r = 16.0 + 32.0 * pose_p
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
