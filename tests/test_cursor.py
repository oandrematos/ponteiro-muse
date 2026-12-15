"""Run with python3 tests/test_cursor.py. All pointer input stays inside Xvfb."""
import math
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
        w.anger = 3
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
        w.anger = 4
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
        w.anger = 3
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
