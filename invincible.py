#!/usr/bin/env python3
"""
Invincible — High-detail animated-series comic vector renderer (Cairo) for Ponteiro (Muse).
Heroic proportions, cel-shading, iconic blue/yellow/black 'i' suit, goggles, tousled hair, and billowing cape.
Hotspot is at (0, 0) (fingertip on touch, fist on punch, feet on walk/sit).
"""

import math
import cairo


def _ink(cr: cairo.Context, width: float, op: float):
    cr.set_source_rgba(0.03, 0.04, 0.07, 0.98 * op)
    cr.set_line_width(width)
    cr.set_line_join(cairo.LINE_JOIN_ROUND)
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    cr.stroke()


def _fill_ink(cr: cairo.Context, r: float, g: float, b: float, op: float, lw: float):
    cr.set_source_rgba(r, g, b, 0.99 * op)
    cr.fill_preserve()
    _ink(cr, lw, op)


def draw_invincible(
    cr: cairo.Context,
    size: float,
    t_now: float,
    op: float,
    glow_rgb: tuple[float, float, float],
    glow_strength: float,
    tilt_rad: float = 0.0,
    pose: str = "idle",  # "idle" | "fly" | "touch" | "punch" | "scroll" | "walk" | "sit" | "hang" | "flip" | "wave"
    pose_p: float = 0.0,
    scroll_dir: int = 1,
    side_offset: float = 0.0,
):
    """
    Draw detailed animated-series Invincible at (0, 0) hotspot.
    `size` is character height in logical px (default ~110).
    """
    s = size / 110.0
    bob = math.sin(t_now * 2.8) * 3.0 * s if pose in ("idle", "fly", "wave") else 0.0
    cape_w1 = math.sin(t_now * 5.2) * 6.0 * s
    cape_w2 = math.cos(t_now * 4.1) * 4.5 * s
    extra_rot = (pose_p * 2.0 * math.pi) if pose == "flip" else 0.0

    if pose == "touch":
        lung = math.sin(min(1.0, pose_p) * math.pi)
        cx, cy = -34.0 * s + 7.0 * s * (1.0 - lung), -32.0 * s + 5.0 * s * (1.0 - lung)
    elif pose == "punch":
        lung = math.sin(min(1.0, pose_p) * math.pi)
        cx, cy = -38.0 * s - 5.0 * s * (1.0 - lung), -24.0 * s
    elif pose == "scroll":
        cx, cy = -30.0 * s, -28.0 * s + scroll_dir * 7.0 * s * math.sin(pose_p * math.pi)
    elif pose in ("walk", "sit"):
        cx, cy = 0.0, -48.0 * s
    elif pose == "hang":
        cx, cy = 0.0, 34.0 * s
    elif pose == "climb":
        cx, cy = -14.0 * s, 0.0
    elif pose == "jump":
        cx, cy = -16.0 * s, -36.0 * s
    else:
        cx, cy = -34.0 * s + side_offset * s, -34.0 * s + bob

    r, g, b = glow_rgb
    gs = max(0.0, min(1.0, glow_strength)) * op

    cr.save()
    cr.translate(cx, cy)
    cr.rotate(tilt_rad + extra_rot)

    # 0. Soft aura glow behind character
    if gs > 0.01:
        pat = cairo.RadialGradient(0.0, -4.0 * s, 6.0 * s, 0.0, -4.0 * s, 62.0 * s)
        pat.add_color_stop_rgba(0.0, r, g, b, 0.30 * gs)
        pat.add_color_stop_rgba(0.55, r, g, b, 0.12 * gs)
        pat.add_color_stop_rgba(1.0, r, g, b, 0.0)
        cr.set_source(pat)
        cr.arc(0.0, -4.0 * s, 62.0 * s, 0, 2 * math.pi)
        cr.fill()

    # 1. Billowing Yellow/Gold Cape (with cel-shaded inner fold)
    cr.new_path()
    cr.move_to(-6.0 * s, -16.0 * s)
    cr.curve_to(-26.0 * s, -22.0 * s + cape_w1 * 0.4, -48.0 * s, -6.0 * s + cape_w1, -54.0 * s, 16.0 * s + cape_w1)
    cr.curve_to(-42.0 * s, 20.0 * s + cape_w2, -26.0 * s, 18.0 * s + cape_w2 * 0.5, -18.0 * s, 14.0 * s)
    cr.curve_to(-12.0 * s, 12.0 * s, -8.0 * s, 6.0 * s, -6.0 * s, 4.0 * s)
    cr.close_path()
    _fill_ink(cr, 0.96, 0.78, 0.07, op, 2.0 * s)

    # Cape cel-shadow fold
    cr.new_path()
    cr.move_to(-10.0 * s, -4.0 * s)
    cr.curve_to(-28.0 * s, 2.0 * s + cape_w1 * 0.5, -42.0 * s, 10.0 * s + cape_w1 * 0.8, -51.0 * s, 15.0 * s + cape_w1)
    cr.curve_to(-38.0 * s, 18.0 * s + cape_w2, -24.0 * s, 16.0 * s, -12.0 * s, 10.0 * s)
    cr.close_path()
    cr.set_source_rgba(0.76, 0.56, 0.03, 0.65 * op)
    cr.fill()

    # 2. Heroic Athletic Legs (thigh + knee + calf + yellow boot)
    walk_sw = math.sin(t_now * 9.5) * 11.0 if pose == "walk" else (math.sin(t_now * 3.2) * 3.5 if pose in ("sit", "hang") else 0.0)
    for idx_l, (hx, hy) in enumerate([(-6.0, 15.0), (4.0, 17.0)]):
        sw = walk_sw if idx_l == 0 else -walk_sw
        if pose == "sit":
            kx, ky = hx + 11.0, hy + 10.0
            fx, fy = kx + 2.0 + sw * 0.4, ky + 15.0
        elif pose == "walk":
            kx, ky = hx + sw * 0.6, hy + 14.0
            fx, fy = hx + sw, hy + 28.0
        else:
            kx, ky = hx - 12.0 + sw * 0.3, hy + 14.0
            fx, fy = hx - 22.0 + sw * 0.5, hy + 28.0

        # Thigh (dark blue-black / blue)
        cr.new_path()
        cr.move_to((hx - 5.0) * s, hy * s)
        cr.curve_to((hx - 4.0) * s, (hy + 7.0) * s, (kx - 4.0) * s, ky * s, (kx - 3.5) * s, ky * s)
        cr.line_to((kx + 4.5) * s, ky * s)
        cr.curve_to((hx + 5.0) * s, (hy + 6.0) * s, (hx + 5.0) * s, hy * s, (hx + 5.0) * s, hy * s)
        cr.close_path()
        _fill_ink(cr, 0.10, 0.36, 0.84, op, 1.8 * s)

        # Lower leg + Yellow boot
        cr.new_path()
        cr.move_to((kx - 3.5) * s, ky * s)
        cr.line_to((fx - 3.0) * s, fy * s)
        cr.line_to((fx + 5.5) * s, (fy + 2.5) * s)
        cr.line_to((kx + 4.0) * s, ky * s)
        cr.close_path()
        _fill_ink(cr, 0.98, 0.80, 0.08, op, 1.8 * s)

    # 3. Heroic Torso (V-tapered athletic chest + cel shading + Invincible 'i' emblem)
    cr.new_path()
    cr.move_to(-13.0 * s, -15.0 * s)  # left shoulder
    cr.curve_to(-2.0 * s, -18.0 * s, 8.0 * s, -16.0 * s, 13.0 * s, -12.0 * s)  # chest top / right shoulder
    cr.curve_to(12.0 * s, -2.0 * s, 9.0 * s, 8.0 * s, 7.0 * s, 17.0 * s)  # right rib/waist
    cr.curve_to(0.0 * s, 20.0 * s, -6.0 * s, 19.0 * s, -10.0 * s, 16.0 * s)  # pelvis
    cr.curve_to(-12.0 * s, 6.0 * s, -14.0 * s, -4.0 * s, -13.0 * s, -15.0 * s)  # left rib
    cr.close_path()
    _fill_ink(cr, 0.11, 0.40, 0.88, op, 2.1 * s)

    # Black suit side panels (classic Invincible dark navy/black torso sides)
    cr.new_path()
    cr.move_to(-12.5 * s, -11.0 * s)
    cr.curve_to(-8.0 * s, -2.0 * s, -7.0 * s, 8.0 * s, -9.5 * s, 15.5 * s)
    cr.line_to(-12.0 * s, 8.0 * s)
    cr.close_path()
    cr.set_source_rgba(0.06, 0.09, 0.15, 0.96 * op)
    cr.fill()

    # Iconic Yellow 'i' Chest Emblem (upper yellow yoke + vertical bar)
    cr.new_path()
    cr.move_to(-10.0 * s, -14.5 * s)
    cr.line_to(10.5 * s, -12.0 * s)
    cr.line_to(6.0 * s, -3.5 * s)
    cr.line_to(-5.5 * s, -4.5 * s)
    cr.close_path()
    _fill_ink(cr, 0.98, 0.80, 0.08, op, 1.5 * s)

    # Vertical 'i' stem on chest
    cr.new_path()
    cr.move_to(-2.0 * s, -3.0 * s)
    cr.line_to(3.2 * s, -2.5 * s)
    cr.line_to(2.2 * s, 12.0 * s)
    cr.line_to(-2.8 * s, 11.5 * s)
    cr.close_path()
    _fill_ink(cr, 0.98, 0.80, 0.08, op, 1.4 * s)

    # 4. Back Arm (bent muscular arm)
    cr.new_path()
    cr.move_to(-11.0 * s, -12.0 * s)
    cr.curve_to(-20.0 * s, -6.0 * s, -24.0 * s, 2.0 * s, -25.0 * s, 10.0 * s)
    cr.set_source_rgba(0.10, 0.36, 0.84, 0.98 * op)
    cr.set_line_width(7.2 * s)
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    cr.stroke_preserve()
    _ink(cr, 1.8 * s, op)

    # Back yellow glove
    cr.new_path()
    cr.arc(-25.0 * s, 10.0 * s, 4.4 * s, 0, 2 * math.pi)
    _fill_ink(cr, 0.98, 0.80, 0.08, op, 1.6 * s)

    # 5. Detailed Head (Sculpted jaw + yellow cowl + angular white goggles + tousled black hair)
    hx, hy = 5.0 * s, -27.0 * s
    # Neck
    cr.new_path()
    cr.rectangle(hx - 4.5 * s, hy + 7.0 * s, 8.5 * s, 7.0 * s)
    _fill_ink(cr, 0.11, 0.40, 0.88, op, 1.6 * s)

    # Head/Cowl shape (heroic jaw)
    cr.new_path()
    cr.move_to(hx - 10.0 * s, hy - 5.0 * s)
    cr.curve_to(hx - 10.0 * s, hy - 14.0 * s, hx + 11.0 * s, hy - 14.0 * s, hx + 11.0 * s, hy - 4.0 * s)
    cr.curve_to(hx + 11.0 * s, hy + 5.0 * s, hx + 6.0 * s, hy + 11.0 * s, hx + 1.0 * s, hy + 11.5 * s)
    cr.curve_to(hx - 5.0 * s, hy + 11.0 * s, hx - 10.0 * s, hy + 4.0 * s, hx - 10.0 * s, hy - 5.0 * s)
    cr.close_path()
    _fill_ink(cr, 0.98, 0.80, 0.08, op, 2.0 * s)

    # Lower face (skin tone chin/mouth)
    cr.new_path()
    cr.move_to(hx - 5.5 * s, hy + 2.5 * s)
    cr.curve_to(hx - 1.0 * s, hy + 1.5 * s, hx + 5.0 * s, hy + 1.5 * s, hx + 8.0 * s, hy + 3.0 * s)
    cr.curve_to(hx + 6.5 * s, hy + 9.0 * s, hx + 3.0 * s, hy + 11.0 * s, hx + 0.5 * s, hy + 11.0 * s)
    cr.curve_to(hx - 3.5 * s, hy + 10.5 * s, hx - 6.0 * s, hy + 7.0 * s, hx - 5.5 * s, hy + 2.5 * s)
    cr.close_path()
    _fill_ink(cr, 0.96, 0.77, 0.64, op, 1.5 * s)

    # Confident smirk/mouth line
    cr.new_path()
    cr.move_to(hx - 1.5 * s, hy + 6.5 * s)
    cr.curve_to(hx + 1.0 * s, hy + 7.2 * s, hx + 3.5 * s, hy + 6.8 * s, hx + 5.0 * s, hy + 5.8 * s)
    _ink(cr, 1.3 * s, op)

    # Angular White/Ice-Blue Goggles (iconic Invincible lenses)
    for idx_g, (gx, gy, gw) in enumerate([(hx - 2.2 * s, hy - 2.0 * s, 5.2 * s), (hx + 6.2 * s, hy - 2.0 * s, 4.6 * s)]):
        cr.new_path()
        cr.move_to(gx - gw * 0.6, gy - 2.2 * s)
        cr.line_to(gx + gw * 0.6, gy - 3.2 * s)
        cr.line_to(gx + gw * 0.45, gy + 2.2 * s)
        cr.line_to(gx - gw * 0.45, gy + 1.8 * s)
        cr.close_path()
        _fill_ink(cr, 0.94, 0.98, 1.0, op, 1.5 * s)

    # Tousled Spiky Black Hair (top of cowl open, Mark Grayson hair)
    cr.new_path()
    cr.move_to(hx - 10.5 * s, hy - 6.0 * s)
    cr.line_to(hx - 13.0 * s, hy - 14.0 * s)
    cr.line_to(hx - 6.0 * s, hy - 11.5 * s)
    cr.line_to(hx - 4.0 * s, hy - 19.0 * s)
    cr.line_to(hx + 1.5 * s, hy - 13.0 * s)
    cr.line_to(hx + 6.5 * s, hy - 18.5 * s)
    cr.line_to(hx + 8.0 * s, hy - 11.5 * s)
    cr.line_to(hx + 13.0 * s, hy - 13.5 * s)
    cr.line_to(hx + 10.0 * s, hy - 5.5 * s)
    cr.curve_to(hx + 4.0 * s, hy - 8.5 * s, hx - 4.0 * s, hy - 8.5 * s, hx - 10.5 * s, hy - 6.0 * s)
    cr.close_path()
    _fill_ink(cr, 0.06, 0.08, 0.13, op, 1.7 * s)

    # 6. Front Arm (articulated shoulder -> elbow -> hand at hotspot (0, 0) on touch/punch!)
    target_x = (-cx) * math.cos(-tilt_rad) - (-cy) * math.sin(-tilt_rad)
    target_y = (-cx) * math.sin(-tilt_rad) + (-cy) * math.cos(-tilt_rad)

    sh_x, sh_y = 9.0 * s, -10.0 * s
    if pose in ("touch", "punch"):
        hand_x, hand_y = target_x, target_y
        elb_x, elb_y = (sh_x + hand_x) * 0.5 - 3.0 * s, (sh_y + hand_y) * 0.5 + 4.0 * s
    elif pose == "hang":
        hand_x, hand_y = 3.0 * s, -34.0 * s
        elb_x, elb_y = 14.0 * s, -22.0 * s
    elif pose == "climb":
        climb_y = math.sin(t_now * 9.0) * 8.0 * s
        hand_x, hand_y = 14.0 * s, -16.0 * s + climb_y
        elb_x, elb_y = 11.0 * s, -8.0 * s + climb_y * 0.5
    elif pose == "wave":
        hand_x, hand_y = (22.0 + math.sin(t_now * 12.0) * 6.0) * s, (-26.0 + math.cos(t_now * 12.0) * 3.5) * s
        elb_x, elb_y = 18.0 * s, -12.0 * s
    else:
        hand_x, hand_y = 24.0 * s, 2.0 * s
        elb_x, elb_y = 16.0 * s, -1.0 * s

    # Blue upper arm + forearm
    cr.new_path()
    cr.move_to(sh_x, sh_y)
    cr.line_to(elb_x, elb_y)
    cr.line_to(hand_x, hand_y)
    cr.set_source_rgba(0.11, 0.40, 0.88, 0.99 * op)
    cr.set_line_width(7.6 * s)
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    cr.set_line_join(cairo.LINE_JOIN_ROUND)
    cr.stroke_preserve()
    _ink(cr, 1.8 * s, op)

    # Yellow Glove / Finger / Punch Fist
    if pose == "punch":
        cr.new_path()
        cr.arc(hand_x, hand_y, 7.2 * s, 0, 2 * math.pi)
        _fill_ink(cr, 0.98, 0.80, 0.08, op, 2.0 * s)
    elif pose == "touch":
        cr.new_path()
        cr.arc(hand_x, hand_y, 4.2 * s, 0, 2 * math.pi)
        _fill_ink(cr, 0.98, 0.80, 0.08, op, 1.6 * s)
    else:
        cr.new_path()
        cr.arc(hand_x, hand_y, 4.8 * s, 0, 2 * math.pi)
        _fill_ink(cr, 0.98, 0.80, 0.08, op, 1.6 * s)

    cr.restore()

    # 7. Comic Impact Star-Burst at (0, 0) during punch
    if pose == "punch" and pose_p < 1.0:
        burst_r = (14.0 + 28.0 * pose_p) * s
        ba = (1.0 - pose_p) * op
        cr.save()
        for i in range(10):
            ang = i * (math.pi / 5.0) + 0.15
            r1 = burst_r * 0.42
            r2 = burst_r * (1.0 if i % 2 == 0 else 0.70)
            cr.new_path()
            cr.move_to(math.cos(ang) * r1, math.sin(ang) * r1)
            cr.line_to(math.cos(ang) * r2, math.sin(ang) * r2)
            cr.set_source_rgba(0.98, 0.85, 0.12, 0.92 * ba)
            cr.set_line_width(3.0 * s)
            cr.set_line_cap(cairo.LINE_CAP_ROUND)
            cr.stroke()
        cr.restore()
