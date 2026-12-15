"""Run with python3 tests/test_cursor.py. All pointer input stays inside Xvfb."""
import json
import math
import tempfile
import os
from pathlib import Path
import subprocess
import sys
import time
import unittest
from unittest.mock import patch

if __name__ == "__main__" and "--virtual-display" not in sys.argv:
    for scale, resolution in [("1", "1280x1024"), ("2", "6144x3456")]:
        subprocess.run(["xvfb-run", "-a", "-s", f"-screen 0 {resolution}x24",
                        sys.executable, __file__, "--virtual-display"], check=True,
                       env={**os.environ, "GDK_BACKEND": "x11", "GDK_SCALE": scale})
    sys.exit(0)

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import overlay


class Direction(unittest.TestCase):
    def test_dot(self):
        for dx, dy, expected in [(0, 0, False), (0, 9, False), (-15, 0, False),
                                 (10, 10, False), (12, 9, True), (15, 0, True)]:
            self.assertEqual(overlay.aimed_at_character(dx, dy, 50, 0), expected)


@unittest.skipUnless(__name__ == "__main__" and "--virtual-display" in sys.argv, "requires private Xvfb")
class Cursor(unittest.TestCase):
    def setUp(self):
        cfg = dict(overlay.DEFAULT_CONFIG, style="invincible-2d", ai_vision=False, speech_bubbles=False)
        with patch.object(overlay, "load_config", return_value=cfg):
            self.w = w = overlay.MusePointerOverlay()
        self.addCleanup(w.destroy)
        w.show_all()
        w.auto_active = True
        w.gdk_pointer.warp(w.get_screen(), 620, 400)
        w.last_user_mx, w.last_user_my = 620, 400
        time.sleep(.06)
        self.assertTrue(w._physics_allowed(time.time()))

    def pos(self):
        return self.w.gdk_pointer.get_position()[1:]

    def grab(self):
        with patch("random.random", return_value=.9):
            self.w._catch_cursor(time.time(), 20, 0)
        self.assertEqual(self.w.auto_pose, "grab_cursor")

    def test_reactions(self):
        w = self.w
        for x, y, dx, dy, expected in [(640, 400, 20, 0, "idle"), (640, 400, 0, 20, "idle"),
                                      (640, 400, -10, 0, "dodge"), (640, 400, -20, 0, "hit")]:
            w.auto_pose, w.auto_start = "idle", time.time()
            w.fx, w.fy = 600, 400
            w.last_user_mx, w.last_user_my = x - dx, y - dy
            w.gdk_pointer.warp(w.get_screen(), x, y)
            w.last_mouse_poll = time.time() - 1/30
            w.on_anim_tick()
            self.assertEqual(w.auto_pose, expected)

    def test_mood(self):
        b = self.w.brain
        anger = b.update_mood(10, 100, 12, .5)
        self.assertGreater(anger, 10)
        self.assertLess(b.update_mood(anger, 90, 3, .5), anger)
        self.assertEqual(b.update_mood(99, 60, 15, 1), 100)
        self.assertEqual(b.update_mood(1, 500, 0, 1), 0)
        self.assertGreater(b.boredom, 0)
        self.assertGreater(b.pace(100), b.pace(50))

    def test_slider(self):
        import gui
        w = self.w
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
            config = Path(tmp) / "config.json"
            with patch.object(gui, "CONFIG_FILE", config), patch.object(gui, "send_reload") as reload_ipc:
                win = gui.ConfigWindow()
                self.addCleanup(win.destroy)
                for switch in win.extra_switches.values():
                    self.assertFalse(switch.get_active())
                    switch.set_active(True)
                win.chaos_scale.set_value(0)
                reload_ipc.assert_called()
                cfg = json.loads(config.read_text())
                self.assertEqual(cfg["chaos_level"], 0)
                self.assertTrue(cfg["notes_enabled"] and cfg["sound_enabled"])
                with patch.object(overlay, "load_config", return_value=cfg):
                    w.reload_config()
                self.assertFalse(w._physics_allowed(time.time()))
                w.pick_next_auto_action()
                self.assertIn(w.auto_pose, ("wave", "idle"))

    def test_workarea(self):
        w = self.w
        w.area = (1280, 32, 1024, 700)
        self.assertFalse(w._physics_allowed(time.time()))
        x, y = w.clamp_to_screen(100, 900)
        self.assertTrue(1280 < x < 2304 and 32 < y < 732)
        w.fx, w.fy = x, y
        w.vx, w.vy = -500, 0
        self.assertGreater(w._steer(0, 0, .5)[0], 0)
        w.fx, w.fy, w.vx = 1700, 350, 0
        self.assertNotEqual(w._steer(300, 0, .5)[1], 0)

    def test_target(self):
        b = self.w.brain
        target = overlay.brain.visual_target
        for bad in (None, True, -1, 1.1, float("nan"), "0.4"):
            self.assertIsNone(target(dict(x_pct=bad, y_pct=.3)))
        b._ai_pending_plan = dict(ts=time.time(), action="touch", window=b.active_wid,
                                  target=target(dict(x_pct=.75, y_pct=.5)))
        with patch.object(b, "trigger_vision_think_async"):
            plan = b.decide_next_action(300, 300, 1200, 800, 90, 400, 500,
                                        desktop=(2401, 901), origin=(1200, 50))
        self.assertEqual((plan["tx"], plan["ty"], plan["action"]), (600, 400, "touch"))
        w = self.w
        w.ai_vision = True
        with patch.object(b, "decide_next_action", return_value=plan):
            w.pick_next_auto_action()
        self.assertEqual(w.auto_pose, "fly")
        w.fx, w.fy = 180, 170
        w.auto_dur = 2
        start = w.auto_start
        with patch.object(w.brain, "trigger_vision_think_async"), patch("time.time") as clock:
            for frame in range(1, 200):
                clock.return_value = start + frame / 60
                w.on_anim_tick()
                if w.auto_pose != "fly":
                    break
        self.assertEqual(w.auto_pose, "touch")
        self.assertLess(math.hypot(w.fx - 600, w.fy - 400), 12)

    def test_focus_interrupts_grab(self):
        w = self.w
        self.grab()
        prev = self.pos()
        w.brain.active_kind = overlay.brain._classify_window("Reunião | Microsoft Teams")
        w.on_anim_tick()
        self.assertTrue(w.focused)
        self.assertFalse(w._physics_allowed(time.time()))
        self.assertEqual(self.pos(), prev)
        self.assertEqual(w.auto_pose, "sit")
        w.brain.active_kind = "general"
        self.assertTrue(w.brain.in_focus(0))
        w.pick_next_auto_action()
        self.assertTrue(w.visual_plan["quiet"])
        self.assertIn(w.auto_next_pose, ("peek", "read", "sit"))
        with patch("time.monotonic", return_value=w.brain.focus_until + .1):
            self.assertFalse(w.brain.in_focus(0))

    def test_typing(self):
        w = self.w
        for key in "abcdef":
            subprocess.run(["xdotool", "keydown", key], check=True)
            time.sleep(.055)
            subprocess.run(["xdotool", "keyup", key], check=True)
        w.on_anim_tick()
        self.assertTrue(w.focused)
        self.assertGreater(w.escape.typing_until, time.monotonic() + 10)

    def test_note(self):
        w = self.w
        w.brain.active_wid = "demo"
        w.brain.windows = [dict(id="demo", x=50, y=40, w=1000, h=680,
                                kind="general", active=True)]
        w.brain._ai_pending_plan = dict(ts=time.time(), window="demo", action="read",
                                        note="A tarefa terminou.")
        with patch.object(w.brain, "trigger_vision_think_async"):
            plan = w.brain.decide_next_action(600, 400, 1280, 900, 80, 620, 400, notes=True)
        self.assertTrue(w._start_delivery(plan, time.time()))
        for _ in range(2):
            w.fx, w.fy = w.auto_tx, w.auto_ty
            self.assertTrue(w._advance_delivery(time.time()))
        self.assertEqual(w.note.label.get_text(), plan["note"])
        self.assertIsNone(w.delivery)
        w.note.pin.set_active(True)
        w.note.deadline = 0
        w.note.expire()
        self.assertTrue(w.note.get_visible())
        w.note.close_button.clicked()
        self.assertFalse(w.note.get_visible())

    def test_mark(self):
        mark = overlay.effects.GroundMark(100, 100, True, 1)
        self.addCleanup(mark.destroy)
        mark.birth -= 1.5
        self.assertTrue(mark.fade())
        self.assertTrue(0 < overlay.Gtk.Widget.get_opacity(mark) < 1)
        overlay.GLib.source_remove(mark.timer)
        mark.birth -= 2
        self.assertFalse(mark.fade())
        self.assertFalse(mark.get_visible())

    def test_sound(self):
        w = self.w
        with patch.object(overlay.effects, "play") as play:
            w.auto_pose = "dash"
            w._effects()
            play.assert_not_called()
            w.cfg["sound_enabled"] = True
            w.auto_pose = "punch"
            w._effects()
            w._effects()
            play.assert_called_once_with("punch")
            w.focused = True
            w._cue("note")
            play.assert_called_once()
        sounds = {overlay.effects.synthesize(k) for k in ("dash", "note", "land", "punch")}
        self.assertEqual(len(sounds), 4)
        self.assertTrue(all(any(buf) for buf in sounds))

    def test_grab_release(self):
        w = self.w
        self.grab()
        self.assertTrue(1.2 <= w.auto_dur <= 2.2)
        start = self.pos()
        for i in range(30):
            prev = self.pos()
            w._move_cursor(w.auto_start + i / 60, 1/60)
            self.assertLessEqual(math.dist(self.pos(), prev), 7)
        self.assertNotEqual(self.pos(), start)
        w._move_cursor(w.auto_start + 2.3, 1/60)
        self.assertEqual(w.auto_pose, "laugh")

    def test_throw(self):
        w = self.w
        w.anger = 90
        now = time.time()
        with patch("random.uniform", return_value=0):
            w._catch_cursor(now, 20, 0)
        bounces = 0
        for i in range(72):
            vx = w.flung_vx
            w._move_cursor(now + i/60, 1/60)
            bounces += vx * w.flung_vx < 0
            x, y = self.pos()
            self.assertTrue(12 <= x <= w.get_screen().get_width()-12)
            self.assertTrue(12 <= y <= w.get_screen().get_height()-12)
            if not w.flung_active:
                break
        self.assertGreaterEqual(bounces, 2)
        self.assertFalse(w.flung_active)

    def test_disabled(self):
        w = self.w
        w.anger = 100
        w._catch_cursor(time.time(), 20, 0)
        w.cursor_physics = False
        prev = self.pos()
        w.on_anim_tick()
        self.assertEqual(self.pos(), prev)
        self.assertFalse(w.flung_active)

    def test_manual_override(self):
        w = self.w
        self.grab()
        w.gdk_pointer.warp(w.get_screen(), 700, 400)
        w.on_anim_tick()
        self.assertEqual(self.pos(), (700, 400))
        self.assertEqual(w.auto_pose, "sit")

    def test_escape(self):
        w = self.w
        self.grab()
        w.anger = 90
        subprocess.run(["xdotool", "keydown", "Escape"], check=True)
        self.addCleanup(subprocess.run, ["xdotool", "keyup", "Escape"])
        time.sleep(.3)
        self.assertFalse(w.escape.sample[1])
        time.sleep(1.05)
        prev = self.pos()
        w.on_anim_tick()
        self.assertEqual(self.pos(), prev)
        self.assertEqual((w.anger, w.auto_pose), (0, "sit"))

    def test_attack(self):
        w = self.w
        w.brain.next_attack = 0
        with patch("random.random", return_value=.1):
            self.assertFalse(w.brain.attack_randomly(0))
            w.pick_next_auto_action()
            self.assertEqual(w.auto_pose, "chase")
            self.assertFalse(w.brain.attack_randomly(100))


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]], verbosity=2)
