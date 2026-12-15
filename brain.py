#!/usr/bin/env python3
"""
Contextual Utility-AI Brain for Ponteiro (Muse) — v1.9.0
Observes the desktop asynchronously (active window, window geometry/edges,
app category, user cursor speed/proximity, user idle time) and chooses
natural, non-repetitive, context-aware actions without ever blocking 60fps.
"""

import math
import random
import subprocess
import threading
import time
from collections import deque


def _classify_window(title: str) -> str:
    t = title.lower()
    if any(k in t for k in ("code", "cursor", "antigravity", "vim", "nvim", "terminal", "bash", "zsh", "pycharm", "intellij")):
        return "work_code"
    if any(k in t for k in ("youtube", "netflix", "twitch", "prime video", "vlc", "mpv", "spotify")):
        return "media"
    if any(k in t for k in ("whatsapp", "telegram", "discord", "slack", "nexuschat", "chat", "mail", "gmail")):
        return "chat"
    if any(k in t for k in ("chrome", "firefox", "brave", "edge", "zen")):
        return "browser"
    return "general"


class DesktopBrain:
    """Async desktop observer + Utility AI decision maker."""

    def __init__(self):
        self._lock = threading.Lock()
        self._inflight = False
        self._last_poll = 0.0
        self.windows: list[dict] = []  # {id, x, y, w, h, title, kind, active}
        self.active_wid: str | None = None
        self.active_kind: str = "general"

        # Internal character mood / utility state
        self.energy: float = 0.85       # 0.0 (sleepy) .. 1.0 (energetic)
        self.curiosity: float = 0.65    # rises when user moves mouse or switches window
        self.recent_actions: deque[str] = deque(maxlen=5)
        self.last_active_wid: str | None = None
        self.user_idle_since: float = time.time()

    def refresh_async(self, scale_factor: int = 1, min_interval: float = 0.75):
        now = time.time()
        with self._lock:
            if self._inflight or (now - self._last_poll) < min_interval:
                return
            self._inflight = True
            self._last_poll = now

        def _worker():
            active_wid = None
            try:
                out_a = subprocess.check_output(
                    ["xprop", "-root", "_NET_ACTIVE_WINDOW"],
                    stderr=subprocess.DEVNULL, text=True, timeout=0.35,
                )
                for tok in out_a.split():
                    if tok.startswith("0x"):
                        active_wid = f"0x{int(tok.rstrip(','), 16):08x}"
                        break
            except Exception:
                pass

            wins = []
            try:
                out = subprocess.check_output(["wmctrl", "-lG"], stderr=subprocess.DEVNULL, text=True, timeout=0.4)
                sf = max(1, int(scale_factor))
                for line in out.splitlines():
                    parts = line.split(None, 7)
                    if len(parts) < 7:
                        continue
                    raw_id = parts[0]
                    try:
                        norm_id = f"0x{int(raw_id, 16):08x}"
                    except ValueError:
                        norm_id = raw_id
                    x = int(parts[2]) // sf
                    y = int(parts[3]) // sf
                    w = int(parts[4]) // sf
                    h = int(parts[5]) // sf
                    title = parts[7] if len(parts) > 7 else ""
                    if w > 180 and h > 120:
                        wins.append({
                            "id": norm_id,
                            "x": x, "y": y, "w": w, "h": h,
                            "title": title,
                            "kind": _classify_window(title),
                            "active": (norm_id == active_wid),
                        })
            except Exception:
                pass

            with self._lock:
                if wins:
                    self.windows = wins
                self.active_wid = active_wid
                act = next((w for w in self.windows if w["active"]), None)
                self.active_kind = act["kind"] if act else "general"
                if active_wid and active_wid != self.last_active_wid:
                    self.last_active_wid = active_wid
                    self.curiosity = min(1.0, self.curiosity + 0.30)
                    self.energy = min(1.0, self.energy + 0.12)
                self._inflight = False

        threading.Thread(target=_worker, daemon=True).start()

    def get_window_rect(self, wid: str | None) -> tuple[int, int, int, int] | None:
        if not wid or wid == "dock":
            return None
        with self._lock:
            for w in self.windows:
                if w["id"] == wid:
                    return w["x"], w["y"], w["w"], w["h"]
        return None

    def get_platforms(self, sw: int, sh: int, margin: int) -> list[dict]:
        """Return safe, clamped physical platforms (active window prioritized + dock)."""
        plats = [{
            "id": "dock",
            "x1": margin,
            "x2": max(margin + 40, sw - margin),
            "y": sh - margin,
            "h": 44,
            "kind": "dock",
            "active": False,
        }]
        with self._lock:
            wins = list(self.windows)
        for w in wins:
            x1 = max(margin, w["x"] + 36)
            x2 = min(sw - margin, w["x"] + w["w"] - 36)
            py = max(margin, min(sh - margin - 20, w["y"]))
            if x2 > x1 + 50:
                plats.append({
                    "id": w["id"],
                    "x1": x1,
                    "x2": x2,
                    "y": py,
                    "h": max(60, min(w["h"], sh - py - margin)),
                    "kind": w["kind"],
                    "active": w["active"],
                })
        return plats

    def note_user_mouse_activity(self, speed: float):
        now = time.time()
        if speed > 4.0:
            self.user_idle_since = now
            self.energy = min(1.0, self.energy + 0.015)
            self.curiosity = min(1.0, self.curiosity + 0.01)

    def decide_next_action(
        self,
        cx: float,
        cy: float,
        sw: int,
        sh: int,
        margin: int,
        user_mx: float,
        user_my: float,
    ) -> dict:
        """
        Utility-AI decision: returns a rich plan dict:
          {action, target_x, target_y, platform, travel_mode, duration}
        """
        now = time.time()
        user_idle = now - self.user_idle_since
        # Gently decay energy over time, recover when resting
        if self.recent_actions and self.recent_actions[-1] in ("sleep", "sit", "hero_pose"):
            self.energy = min(1.0, self.energy + 0.18)
        else:
            self.energy = max(0.08, self.energy - 0.07)

        plats = self.get_platforms(sw, sh, margin)
        active_plats = [p for p in plats if p["active"]]
        win_plats = [p for p in plats if p["id"] != "dock"]
        dock_plat = plats[0]

        # Pick a smart target platform: 65% active window (watching what user is doing), 25% other window, 10% dock
        if active_plats and random.random() < 0.65:
            plat = active_plats[0]
        elif win_plats and random.random() < 0.78:
            plat = random.choice(win_plats)
        else:
            plat = dock_plat

        mdist = math.hypot(user_mx - cx, user_my - cy) if user_mx >= 0 else 9999.0

        # Score candidate actions by utility
        scores: dict[str, float] = {
            "walk":      0.62 * self.energy + (0.20 if plat["id"] != "dock" else 0.05),
            "sit":       0.55 + (0.28 if self.active_kind in ("work_code", "chat", "browser") else 0.05),
            "hang":      0.42 * self.energy + (0.22 if plat["id"] != "dock" else -0.20),
            "climb":     0.45 * self.energy + (0.25 if plat["id"] != "dock" and plat["h"] > 140 else -0.40),
            "fly":       0.52 * self.energy,
            "dash":      0.44 * self.energy + (0.18 if self.energy > 0.6 else -0.30),
            "jump":      0.50 * self.energy,
            "wave":      0.30 + (0.55 if mdist < 380 else 0.0) + (0.15 if self.active_kind == "chat" else 0.0),
            "hero_pose": 0.42 + (0.20 if self.active_kind in ("work_code", "media") else 0.0),
            "sleep":     (0.85 if (user_idle > 20.0 or self.energy < 0.30) else 0.14),
            "flip":      0.35 * self.energy,
        }

        # Strong anti-repetition penalty for recent actions
        for idx, act in enumerate(reversed(self.recent_actions)):
            if act in scores:
                scores[act] -= (0.55 / (idx + 1))

        # Add gentle organic noise so he feels alive, not deterministic
        weighted = [(k, max(0.02, v + random.uniform(-0.12, 0.12))) for k, v in scores.items()]
        weighted.sort(key=lambda kv: kv[1], reverse=True)
        top_k = weighted[:3]
        total_w = sum(w for _, w in top_k)
        r = random.uniform(0.0, total_w)
        chosen = top_k[0][0]
        acc = 0.0
        for k, w in top_k:
            acc += w
            if r <= acc:
                chosen = k
                break

        self.recent_actions.append(chosen)

        # Compute smart target coordinates strictly inside [margin, sw-margin] x [margin, sh-margin]
        def _clamp(x, y):
            return max(margin, min(sw - margin, int(x))), max(margin, min(sh - margin, int(y)))

        if chosen in ("wave", "hero_pose", "flip"):
            # Keep a respectful distance from user's text/cursor if in code/chat
            tx, ty = _clamp(cx, cy)
            return {
                "action": chosen,
                "tx": tx, "ty": ty,
                "platform": None,
                "travel": "none",
                "dur": 0.72 if chosen == "flip" else random.uniform(2.0, 3.2),
            }

        if chosen in ("fly", "dash"):
            # Patrol near the edges/upper zone so he doesn't block active reading area
            if self.active_kind in ("work_code", "chat", "media") and random.random() < 0.65:
                tx = random.choice([random.randint(margin, margin + 220), random.randint(max(margin + 20, sw - margin - 220), sw - margin)])
                ty = random.randint(margin, max(margin + 40, sh // 2))
            else:
                tx = random.randint(margin, max(margin + 20, sw - margin))
                ty = random.randint(margin, max(margin + 20, sh - margin))
            tx, ty = _clamp(tx, ty)
            return {
                "action": chosen,
                "tx": tx, "ty": ty,
                "platform": None,
                "travel": chosen,
                "dur": random.uniform(1.0, 2.2),
            }

        if chosen == "climb":
            side_x = plat["x1"] if random.random() < 0.5 else plat["x2"]
            start_y = min(sh - margin, plat["y"] + min(180, plat["h"]))
            tx, ty = _clamp(side_x, start_y)
            return {
                "action": "climb",
                "tx": tx, "ty": ty,
                "platform": plat,
                "travel": "fly",
                "dur": random.uniform(1.4, 2.5),
            }

        # Platform actions: walk, sit, hang, sleep, jump
        # If sitting/observing while user works, pick a spot near the top corner away from cursor
        if chosen in ("sit", "sleep") and plat["active"] and user_mx >= 0:
            if user_mx > (plat["x1"] + plat["x2"]) / 2:
                tx = random.randint(plat["x1"], max(plat["x1"] + 20, int((plat["x1"] + plat["x2"]) * 0.42)))
            else:
                tx = random.randint(min(plat["x2"] - 20, int((plat["x1"] + plat["x2"]) * 0.58)), plat["x2"])
        else:
            tx = random.randint(plat["x1"], max(plat["x1"] + 20, plat["x2"]))
        tx, ty = _clamp(tx, plat["y"])

        # Decide whether to jump parabolically (if close enough!) or fly smoothly to platform
        dist = math.hypot(tx - cx, ty - cy)
        travel = "jump" if (chosen == "jump" or (dist < 460 and dist > 90 and random.random() < 0.45)) else "fly"
        return {
            "action": "walk" if chosen == "jump" else chosen,
            "tx": tx, "ty": ty,
            "platform": plat,
            "travel": travel,
            "dur": random.uniform(2.6, 5.2) if chosen in ("sit", "hang", "sleep") else random.uniform(1.4, 2.8),
        }
