#!/usr/bin/env python3
"""
Ponteiro (Muse) — Configuration GUI (GTK3)
Live preview & instant apply for style/theme, size, glow color, intensity, alpha, and animations.
"""

import json
import math
import socket
from pathlib import Path

import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gtk  # noqa: E402

import overlay  # noqa: E402
import xcursor  # noqa: E402
import invincible  # noqa: E402
import characters  # noqa: E402
import skeleton_rig  # noqa: E402

CONFIG_FILE = overlay.CONFIG_FILE
SOCK_FILE = overlay.SOCK_FILE


def send_reload():
    if not SOCK_FILE.exists():
        return
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.connect(str(SOCK_FILE))
            s.sendall(b'{"cmd":"reload"}\n')
    except Exception:
        pass


class ConfigWindow(Gtk.Window):
    def __init__(self):
        super().__init__(title="Ponteiro (Muse) — Configurações")
        self.set_default_size(460, 480)
        self.set_border_width(16)
        self.set_position(Gtk.WindowPosition.CENTER)

        self.cfg = overlay.load_config()
        self.themes = xcursor.list_cursor_themes()
        self._loading = True

        vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.add(vbox)

        # Live Preview Box
        frame = Gtk.Frame(label="Preview ao vivo")
        self.preview = Gtk.DrawingArea()
        self.preview.set_size_request(-1, 130)
        self.preview.connect("draw", self.on_draw_preview)
        frame.add(self.preview)
        vbox.pack_start(frame, False, False, 0)

        grid = Gtk.Grid(column_spacing=12, row_spacing=10)
        vbox.pack_start(grid, True, True, 0)

        # 1. Style / Theme
        grid.attach(Gtk.Label(label="Estilo / Tema:", xalign=0), 0, 0, 1, 1)
        self.style_combo = Gtk.ComboBoxText()
        self.style_ids = ["codex-black", "codex-white", "invincible-3d", "invincible-rig"]
        self.style_combo.append("codex-black", "Codex Preto (Padrão)")
        self.style_combo.append("codex-white", "Branco Moderno")
        self.style_combo.append("invincible-3d", "Invincible (3D WebGL2 60fps)")
        self.style_combo.append("invincible-rig", "Invincible (Rig Esquelético 60fps)")
        for cid, cname in characters.list_character_packs():
            self.style_ids.append(cid)
            self.style_combo.append(cid, f"Personagem: {cname}")
        for name, _ in self.themes:
            self.style_ids.append(name)
            self.style_combo.append(name, f"Sistema: {name}")
        cur_style = self.cfg.get("style", "codex-black")
        if cur_style not in self.style_ids:
            cur_style = "codex-black"
        self.style_combo.set_active_id(cur_style)
        self.style_combo.connect("changed", self.on_changed)
        grid.attach(self.style_combo, 1, 0, 1, 1)

        # 2. Size slider
        grid.attach(Gtk.Label(label="Tamanho (px):", xalign=0), 0, 1, 1, 1)
        self.size_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 18, 128, 1)
        self.size_scale.set_value(float(self.cfg.get("size", 34)))
        self.size_scale.set_hexpand(True)
        self.size_scale.connect("value-changed", self.on_changed)
        grid.attach(self.size_scale, 1, 1, 1, 1)

        # 3. Glow Color
        grid.attach(Gtk.Label(label="Cor do Glow:", xalign=0), 0, 2, 1, 1)
        rgba = Gdk.RGBA()
        rgba.parse(self.cfg.get("color", "#3B82F6"))
        self.color_btn = Gtk.ColorButton.new_with_rgba(rgba)
        self.color_btn.connect("color-set", self.on_changed)
        grid.attach(self.color_btn, 1, 2, 1, 1)

        # 4. Glow intensity
        grid.attach(Gtk.Label(label="Intensidade Glow:", xalign=0), 0, 3, 1, 1)
        self.glow_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0.0, 1.0, 0.05)
        self.glow_scale.set_value(float(self.cfg.get("glow", 0.75)))
        self.glow_scale.connect("value-changed", self.on_changed)
        grid.attach(self.glow_scale, 1, 3, 1, 1)

        # 5. Alpha
        grid.attach(Gtk.Label(label="Opacidade (Alpha):", xalign=0), 0, 4, 1, 1)
        self.alpha_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0.3, 1.0, 0.05)
        self.alpha_scale.set_value(float(self.cfg.get("alpha", 0.85)))
        self.alpha_scale.connect("value-changed", self.on_changed)
        grid.attach(self.alpha_scale, 1, 4, 1, 1)

        # 6. Animations switch
        grid.attach(Gtk.Label(label="Animações:", xalign=0), 0, 5, 1, 1)
        self.anim_switch = Gtk.Switch()
        self.anim_switch.set_active(bool(self.cfg.get("animations", True)))
        self.anim_switch.set_halign(Gtk.Align.START)
        self.anim_switch.connect("notify::active", self.on_changed)
        grid.attach(self.anim_switch, 1, 5, 1, 1)

        # 7. Permanent mode switch (Invincible)
        grid.attach(Gtk.Label(label="Modo Permanente (Invincible):", xalign=0), 0, 6, 1, 1)
        self.perm_switch = Gtk.Switch()
        self.perm_switch.set_active(bool(self.cfg.get("permanent", True)))
        self.perm_switch.set_halign(Gtk.Align.START)
        self.perm_switch.connect("notify::active", self.on_changed)
        grid.attach(self.perm_switch, 1, 6, 1, 1)

        # 8. 2-way cursor physics (hit & fling)
        grid.attach(Gtk.Label(label="Física c/ Cursor (bater/arremessar):", xalign=0), 0, 7, 1, 1)
        self.phys_switch = Gtk.Switch()
        self.phys_switch.set_active(bool(self.cfg.get("cursor_physics", True)))
        self.phys_switch.set_halign(Gtk.Align.START)
        self.phys_switch.connect("notify::active", self.on_changed)
        grid.attach(self.phys_switch, 1, 7, 1, 1)

        # 9. Vision-LLM AI (freellmapi)
        grid.attach(Gtk.Label(label="IA c/ Visão de Tela (freellmapi):", xalign=0), 0, 8, 1, 1)
        self.ai_switch = Gtk.Switch()
        self.ai_switch.set_active(bool(self.cfg.get("ai_vision", True)))
        self.ai_switch.set_halign(Gtk.Align.START)
        self.ai_switch.connect("notify::active", self.on_changed)
        grid.attach(self.ai_switch, 1, 8, 1, 1)

        # 10. Comic speech bubbles
        grid.attach(Gtk.Label(label="Balões de Fala HQ:", xalign=0), 0, 9, 1, 1)
        self.bubble_switch = Gtk.Switch()
        self.bubble_switch.set_active(bool(self.cfg.get("speech_bubbles", True)))
        self.bubble_switch.set_halign(Gtk.Align.START)
        self.bubble_switch.connect("notify::active", self.on_changed)
        grid.attach(self.bubble_switch, 1, 9, 1, 1)

        grid.attach(Gtk.Label(label="Agressividade / Caos", xalign=0), 0, 10, 1, 1)
        self.chaos_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 1)
        self.chaos_scale.set_value(self.cfg.get("chaos_level", 50))
        self.chaos_scale.connect("format-value", lambda _, value: f"{value:.0f}%")
        self.chaos_scale.set_tooltip_text("0% observa e acena · 50% equilibrado · 100% mais ativo")
        self.chaos_scale.connect("value-changed", self.on_changed)
        grid.attach(self.chaos_scale, 1, 10, 1, 1)

        self.extra_switches = {}
        for row, (key, title) in enumerate((("notes_enabled", "Bilhetes da visão"),
                                             ("sound_enabled", "Som")), start=11):
            grid.attach(Gtk.Label(label=title, xalign=0), 0, row, 1, 1)
            switch = Gtk.Switch()
            switch.set_active(bool(self.cfg.get(key, False)))
            switch.set_halign(Gtk.Align.START)
            switch.connect("notify::active", self.on_changed)
            grid.attach(switch, 1, row, 1, 1)
            self.extra_switches[key] = switch

        self._loading = False

    def on_changed(self, *_args):
        if self._loading:
            return
        c = self.color_btn.get_rgba()
        hex_col = "#{:02X}{:02X}{:02X}".format(int(c.red * 255), int(c.green * 255), int(c.blue * 255))
        self.cfg["style"] = self.style_combo.get_active_id() or "codex-black"
        self.cfg["size"] = int(round(self.size_scale.get_value()))
        self.cfg["color"] = hex_col
        self.cfg["glow"] = round(self.glow_scale.get_value(), 2)
        self.cfg["alpha"] = round(self.alpha_scale.get_value(), 2)
        self.cfg["animations"] = bool(self.anim_switch.get_active())
        self.cfg["permanent"] = bool(self.perm_switch.get_active())
        self.cfg["chaos_level"] = round(self.chaos_scale.get_value())
        self.cfg["cursor_physics"] = bool(self.phys_switch.get_active())
        self.cfg["ai_vision"] = bool(self.ai_switch.get_active())
        self.cfg["speech_bubbles"] = bool(self.bubble_switch.get_active())

        for key, switch in self.extra_switches.items():
            self.cfg[key] = switch.get_active()

        overlay.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        CONFIG_FILE.write_text(json.dumps(self.cfg, indent=2) + "\n")
        send_reload()
        self.preview.queue_draw()

    def on_draw_preview(self, widget, cr: cairo.Context):
        alloc = widget.get_allocation()
        cr.set_source_rgb(0.09, 0.11, 0.16)
        cr.rectangle(0, 0, alloc.width, alloc.height)
        cr.fill()

        cx = alloc.width / 2.0 - 12.0
        cy = alloc.height / 2.0 - 16.0
        size = float(self.cfg.get("size", 34))
        r, g, b = overlay.hex_to_rgb(self.cfg.get("color", "#3B82F6"))
        gs = float(self.cfg.get("glow", 0.75))
        style = self.cfg.get("style", "codex-black")

        pack_ids = {pid for pid, _ in characters.list_character_packs()}
        if style in pack_ids:
            cr.save()
            cr.translate(alloc.width / 2.0 + 18.0, alloc.height / 2.0 + 36.0)
            pk = characters.CharacterPack(style)
            ch_sz = max(72.0, min(110.0, size if size >= 55 else 96.0))
            pk.draw(cr, ch_sz, 0.0, 1.0, (r, g, b), gs, pose="stand")
            cr.restore()
            return False

        if style == "invincible-rig":
            cr.save()
            cr.translate(alloc.width / 2.0 + 18.0, alloc.height / 2.0 + 36.0)
            rig = skeleton_rig.InvincibleRig()
            ch_sz = max(72.0, min(110.0, size if size >= 55 else 96.0))
            rig.draw(cr, ch_sz, 0.0, 1.0, pose="idle")
            cr.restore()
            return False

        if style == "invincible":
            cr.save()
            cr.translate(alloc.width / 2.0 + 18.0, alloc.height / 2.0 + 18.0)
            ch_sz = max(64.0, min(128.0, size * 2.2 if size < 55 else size))
            invincible.draw_invincible(cr, ch_sz, 0.0, 1.0, (r, g, b), gs, pose="idle")
            cr.restore()
            return False

        if style not in ("codex-black", "codex-white"):
            cpath = dict(self.themes).get(style)
            parsed = xcursor.load_xcursor_image(cpath) if cpath else None
            if parsed:
                surf, w, h, xhot, yhot = parsed
                sc = size / max(16.0, float(h) * 0.65)
                cr.save()
                cr.translate(cx + 12.0, cy + 14.0)
                if gs > 0.01:
                    for rr, ra in [(5.0, 0.05), (2.5, 0.11)]:
                        cr.set_source_rgba(r, g, b, ra * gs)
                        for ai in range(8):
                            ang = ai * (math.pi / 4.0)
                            cr.save()
                            cr.translate(math.cos(ang) * rr, math.sin(ang) * rr)
                            cr.scale(sc, sc)
                            cr.mask_surface(surf, -xhot, -yhot)
                            cr.restore()
                cr.scale(sc, sc)
                cr.set_source_surface(surf, -xhot, -yhot)
                cr.paint()
                cr.restore()
                return False

        cr.save()
        cr.translate(cx, cy)
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        if gs > 0.01:
            for gw, ga in [(14.0, 0.05), (9.0, 0.10), (4.5, 0.20)]:
                overlay.trace_modern_arrow(cr, size)
                cr.set_source_rgba(r, g, b, ga * gs)
                cr.set_line_width(gw)
                cr.stroke()

        overlay.trace_modern_arrow(cr, size)
        grad = cairo.LinearGradient(0, 0, 0, size)
        if style == "codex-white":
            grad.add_color_stop_rgba(0, 1, 1, 1, 0.98)
            grad.add_color_stop_rgba(1, 0.91, 0.933, 0.969, 0.98)
            cr.set_source(grad)
            cr.fill_preserve()
            cr.set_source_rgba(0.06, 0.09, 0.16, 0.9)
            cr.set_line_width(1.25)
        else:
            grad.add_color_stop_rgba(0, 0.10, 0.10, 0.12, 0.98)
            grad.add_color_stop_rgba(1, 0.0, 0.0, 0.0, 0.98)
            cr.set_source(grad)
            cr.fill_preserve()
            cr.set_source_rgba(1, 1, 1, 0.92)
            cr.set_line_width(1.5)
        cr.stroke()
        cr.restore()
        return False


def main():
    win = ConfigWindow()
    win.connect("destroy", Gtk.main_quit)
    win.show_all()
    Gtk.main()


if __name__ == "__main__":
    main()
