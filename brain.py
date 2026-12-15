#!/usr/bin/env python3
"""
Contextual Utility-AI + Vision-LLM Brain for Ponteiro (Muse) — v2.0.0
- Observes active window, window geometry/edges, user mouse speed & idle time asynchronously.
- Periodically captures a tiny downscaled silent screenshot (640x360 JPEG) and queries
  local freellmapi-v2 (127.0.0.1:4100) with vision so Invincible genuinely SEES what is on
  screen and reacts with matching animations + short comic-book speech bubbles in PT-BR!
- Falls back gracefully to local Utility-AI if freellmapi is unavailable or vision is off.
"""

import base64
import io
import json
import math
import os
import random
import subprocess
import tempfile
import threading
import time
import urllib.request
from collections import deque
from pathlib import Path

try:
    from PIL import Image
except Exception:
    Image = None

FREELMAPI_URL = "http://127.0.0.1:4100/v1/chat/completions"
FREELMAPI_ENV = Path("/media/andre/Projects/Projetos/freellmapi/v2_router/.env")
VISION_MODELS = ("google/gemma-4-31b-it", "gemini-3.6-flash", "qwen/qwen3.7-flash:free")

VALID_AI_ACTIONS = {
    "touch", "walk", "sit", "hang", "climb", "fly", "dash", "jump",
    "wave", "hero_pose", "sleep", "flip", "peek", "lean",
    "read", "curious", "cheer", "laugh", "shrug", "salute", "happy",
}


def visual_target(data):
    coords = data.get("x_pct"), data.get("y_pct")
    if all(type(v) in (int, float) and 0 <= v <= 1 for v in coords):
        return coords
    return None


def _load_gateway_token() -> str:
    env_tok = os.environ.get("NEXUS_GATEWAY_TOKEN", "").strip()
    if env_tok:
        return env_tok
    try:
        for line in FREELMAPI_ENV.read_text(encoding="utf-8").splitlines():
            if line.startswith("NEXUS_GATEWAY_TOKEN="):
                return line.split("=", 1)[1].strip().strip("\"'")
    except Exception:
        pass
    return ""


def _classify_window(title: str) -> str:
    t = title.lower()
    if any(k in t for k in ("google meet", "meet -", "zoom meeting", "zoom workplace",
                             "microsoft teams", "reunião", "jitsi", "webex", "videoconferência")):
        return "media"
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
    """Async desktop observer + Vision-LLM (freellmapi) + Utility AI decision maker."""

    def __init__(self):
        self._lock = threading.Lock()
        self._inflight = False
        self._last_poll = 0.0
        self.windows: list[dict] = []
        self.active_wid: str | None = None
        self.active_title: str = ""
        self.active_kind: str = "general"
        self.focus_until = 0.0

        # Internal character mood / utility state
        self.next_attack = time.monotonic() + 20.0
        self.energy: float = 0.85
        self.boredom = 0.0
        self.curiosity: float = 0.65
        self.mood: str = "playful"
        self.recent_actions: deque[str] = deque(maxlen=6)
        self.last_active_wid: str | None = None
        self.user_idle_since: float = time.time()

        # Vision-LLM async state
        self._ai_lock = threading.Lock()
        self._ai_inflight = False
        self._last_ai_ts = 0.0
        self._ai_pending_plan: dict | None = None
        self._gateway_token = _load_gateway_token()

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
                self.active_title = act["title"] if act else ""
                if active_wid and active_wid != self.last_active_wid:
                    self.last_active_wid = active_wid
                    self.curiosity = min(1.0, self.curiosity + 0.30)
                    self.energy = min(1.0, self.energy + 0.12)
                self._inflight = False

        threading.Thread(target=_worker, daemon=True).start()

    def trigger_vision_think_async(self, anger: float = 0.0, event_hint: str = "", min_interval: float = 24.0, notes=False):
        """Capture tiny silent JPEG of screen and ask local freellmapi-v2 what Invincible should do/say."""
        now = time.time()
        with self._ai_lock:
            if self._ai_inflight or (now - self._last_ai_ts) < min_interval:
                return
            if not self._gateway_token:
                self._gateway_token = _load_gateway_token()
            if not self._gateway_token:
                return
            self._ai_inflight = True
            self._last_ai_ts = now

        with self._lock:
            window_id = self.active_wid
            title = self.active_title[:80]
            kind = self.active_kind
            energy = round(self.energy, 2)
            recent = list(self.recent_actions)[-3:]

        def _worker():
            b64_img = None
            tmp_path = None
            try:
                if Image is not None:
                    fd, tmp_path = tempfile.mkstemp(prefix="inv_eye_", suffix=".png")
                    os.close(fd)
                    subprocess.run(["scrot", "-o", tmp_path], stderr=subprocess.DEVNULL, stdout=subprocess.DEVNULL, timeout=1.5)
                    if os.path.exists(tmp_path) and os.path.getsize(tmp_path) > 0:
                        im = Image.open(tmp_path).convert("RGB")
                        im.thumbnail((768, 432))
                        buf = io.BytesIO()
                        im.save(buf, format="JPEG", quality=50)
                        b64_img = base64.b64encode(buf.getvalue()).decode("ascii")
            except Exception:
                b64_img = None
            finally:
                if tmp_path and os.path.exists(tmp_path):
                    try:
                        os.unlink(tmp_path)
                    except OSError:
                        pass

            note_field = ('"note":"null ou um resumo útil de até 96 caracteres, apenas se houver algo especial, sem dados pessoais",'
                          if notes else "")
            prompt = (
                "Você é o Invincible (Mark Grayson) vivendo como um personagem animado na tela do computador do André. "
                f"Janela ativa: '{title}' (tipo={kind}). Energia={energy}, Raiva={anger:.0f}/100, Recentes={recent}. "
                f"{('Evento agora: ' + event_hint + '. ') if event_hint else ''}"
                "Escolha um elemento visível (ícone, botão, texto ou vídeo). Para sentar indique a borda superior, "
                "para ler, espiar ou cutucar indique o centro. Use x_pct e y_pct entre 0 e 1, "
                "origem no canto superior esquerdo da imagem inteira. Sem alvo use null nos dois campos. "
                "Olhe a tela (se houver imagem) e responda APENAS um JSON válido com:\n"
                '{"action":"uma de [touch,walk,sit,hang,climb,peek,lean,read,curious,wave,hero_pose,cheer,laugh,shrug,salute,happy,sleep,fly,dash]",'
                f"{note_field}"
                '"x_pct":0.5,"y_pct":0.5,'
                '"mood":"playful|curious|chill|excited|annoyed",'
                '"speech":"fala curtíssima (máx 44 caracteres) em PT-BR natural e divertida reagindo ao que está na tela"}'
            )

            content = [{"type": "text", "text": prompt}]
            if b64_img:
                content.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64_img}"}})

            result = None
            for model in VISION_MODELS:
                try:
                    payload = json.dumps({
                        "model": model,
                        "messages": [{"role": "user", "content": content}],
                        "max_tokens": 900,
                        "temperature": 0.85,
                    }).encode("utf-8")
                    req = urllib.request.Request(
                        FREELMAPI_URL,
                        data=payload,
                        headers={
                            "Authorization": f"Bearer {self._gateway_token}",
                            "Content-Type": "application/json",
                        },
                        method="POST",
                    )
                    with urllib.request.urlopen(req, timeout=22.0) as resp:
                        data = json.loads(resp.read().decode("utf-8"))
                    msg = data.get("choices", [{}])[0].get("message", {})
                    txt = (msg.get("content") or msg.get("reasoning_content") or "").strip()
                    # Extract JSON object cleanly
                    s_idx = txt.find("{")
                    e_idx = txt.rfind("}")
                    if s_idx >= 0 and e_idx > s_idx:
                        parsed = json.loads(txt[s_idx:e_idx + 1])
                        act = str(parsed.get("action", "")).strip().lower()
                        speech = str(parsed.get("speech", "")).strip()[:54]
                        mood = str(parsed.get("mood", "playful")).strip().lower()
                        if act in VALID_AI_ACTIONS:
                            result = {"action": act, "mood": mood, "speech": speech, "ts": now, "window": window_id}
                            if b64_img:
                                result["target"] = visual_target(parsed)
                                note = parsed.get("note")
                                if notes and isinstance(note, str) and note.strip().lower() not in ("", "null", "none"):
                                    result["note"] = " ".join(note.split())[:96]
                            break
                except Exception:
                    continue

            with self._ai_lock:
                if result is not None:
                    self._ai_pending_plan = result
                    self.mood = result["mood"]
                self._ai_inflight = False

        threading.Thread(target=_worker, daemon=True).start()

    def pop_ai_plan(self) -> dict | None:
        with self._ai_lock:
            p = self._ai_pending_plan
            self._ai_pending_plan = None
            return p

    def get_window_rect(self, wid: str | None) -> tuple[int, int, int, int] | None:
        if not wid or wid == "dock":
            return None
        with self._lock:
            for w in self.windows:
                if w["id"] == wid:
                    return w["x"], w["y"], w["w"], w["h"]
        return None

    def get_platforms(self, sw: int, sh: int, margin: int, origin=(0, 0)) -> list[dict]:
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
        for window in wins:
            w = dict(window, x=window["x"] - origin[0], y=window["y"] - origin[1])
            if w["y"] >= sh or w["y"] + w["h"] <= 0:
                continue
            x1 = max(margin, w["x"] + 36)
            x2 = min(sw - margin, w["x"] + w["w"] - 36)
            py = max(margin, min(sh - margin - 20, w["y"]))
            if x2 > x1 + 50:
                plats.append({
                    "id": w["id"],
                    "x1": x1, "x2": x2, "y": py,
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

    def in_focus(self, typing_until):
        now = time.monotonic()
        if self.active_kind == "media":
            self.focus_until = now + 12
        return now < max(typing_until, self.focus_until)

    def update_mood(self, anger, distance, speed, dt):
        close = distance < 165
        petting = close and 0.8 < speed < 5.5
        teasing = close and speed > 7
        rate = 16 if teasing else -26 if petting else -4 if not close else -1
        self.boredom = min(100, max(0, self.boredom + dt * (-12 if close else 2.5)))
        return min(100.0, max(0.0, anger + rate * dt))

    def pace(self, chaos):
        return 1 + self.energy * (0.45 + chaos / 150) + self.boredom / 250

    def attack_randomly(self, chaos: float) -> bool:
        """Roll once per free action, with a separate cooldown after success."""
        now = time.monotonic()
        if chaos <= 0 or now < self.next_attack or random.random() >= 0.003 * chaos * (1 + self.boredom / 200):
            return False
        self.next_attack = now + 65.0 - 0.5 * chaos
        return True

    def decide_next_action(
        self,
        cx: float,
        cy: float,
        sw: int,
        sh: int,
        margin: int,
        user_mx: float,
        user_my: float,
        ai_vision: bool = True,
        anger: float = 0.0,
        origin=(0, 0), desktop=None, chaos=50, focused=False, notes=False,
    ) -> dict:
        now = time.time()
        user_idle = now - self.user_idle_since
        if chaos == 0:
            return dict(action="wave" if user_idle < 4 else "idle", tx=cx, ty=cy,
                        platform=None, travel="none", dur=3.0)
        if focused:
            self.pop_ai_plan()
            edge = margin if cx < sw / 2 else sw - margin
            return dict(action=random.choice(("read", "sit", "peek")), tx=edge,
                        ty=sh - margin, travel="fly", platform=None, dur=6, quiet=True)
        if ai_vision:
            self.trigger_vision_think_async(anger=anger, notes=notes)

        if self.recent_actions and self.recent_actions[-1] in ("sleep", "sit", "hero_pose", "lean"):
            self.energy = min(1.0, self.energy + 0.18)
        else:
            self.energy = max(0.08, self.energy - 0.06)

        plats = self.get_platforms(sw, sh, margin, origin)
        active_plats = [p for p in plats if p["active"]]
        win_plats = [p for p in plats if p["id"] != "dock"]
        dock_plat = plats[0]

        if active_plats and random.random() < 0.68:
            plat = active_plats[0]
        elif win_plats and random.random() < 0.78:
            plat = random.choice(win_plats)
        else:
            plat = dock_plat

        mdist = math.hypot(user_mx - cx, user_my - cy) if user_mx >= 0 else 9999.0

        # Check if Vision-LLM returned a fresh contextual plan!
        ai_plan = self.pop_ai_plan()
        speech = None
        if (ai_vision and ai_plan and now - ai_plan["ts"] < 20
                and ai_plan.get("window") == self.active_wid):
            if notes and ai_plan.get("note") and self.active_wid:
                return dict(action="read", tx=cx, ty=cy, platform=None, travel="none",
                            dur=2, note=ai_plan["note"], window=self.active_wid)
            chosen = ai_plan["action"]
            speech = ai_plan.get("speech") or None
            if ai_plan.get("target") and desktop:
                px, py = ai_plan["target"]
                tx = round(px * (desktop[0] - 1)) - origin[0]
                ty = round(py * (desktop[1] - 1)) - origin[1]
                if 0 <= tx < sw and 0 <= ty < sh:
                    pose = chosen if chosen in ("sit", "peek", "read", "touch", "curious", "lean") else "curious"
                    self.recent_actions.append(pose)
                    return dict(action=pose, tx=tx, ty=ty, platform=None, travel="fly",
                                dur=2.4, speech=speech, visual=True)
            if chosen == "touch":
                chosen = "curious"
        else:
            scores: dict[str, float] = {
                "walk":      0.58 * self.energy + (0.18 if plat["id"] != "dock" else 0.05),
                "sit":       0.54 + (0.25 if self.active_kind in ("work_code", "chat", "browser") else 0.05),
                "hang":      0.40 * self.energy + (0.20 if plat["id"] != "dock" else -0.20),
                "climb":     0.42 * self.energy + (0.22 if plat["id"] != "dock" and plat["h"] > 140 else -0.40),
                "peek":      0.44 + (0.22 if self.active_kind in ("work_code", "chat") else 0.0),
                "lean":      0.44 + (0.20 if plat["id"] != "dock" else -0.15),
                "read":      0.40 + (0.35 if self.active_kind in ("work_code", "browser", "chat") else 0.0),
                "curious":   0.40 + (0.25 if mdist < 420 else 0.05),
                "fly":       0.48 * self.energy,
                "dash":      0.42 * self.energy + (0.15 if self.energy > 0.6 else -0.25),
                "jump":      0.46 * self.energy,
                "wave":      0.28 + (0.50 if mdist < 380 else 0.0),
                "hero_pose": 0.42 + (0.15 if self.active_kind in ("work_code", "media") else 0.0),
                "cheer":     0.32 * self.energy,
                "salute":    0.30,
                "shrug":     0.26,
                "sleep":     (0.88 if (user_idle > 22.0 or self.energy < 0.28) else 0.12),
                "flip":      0.34 * self.energy,
            }
            for action in ("dash", "fly", "jump", "walk"):
                scores[action] += self.energy * chaos / 250 + self.boredom / 240
            for idx, act in enumerate(reversed(self.recent_actions)):
                if act in scores:
                    scores[act] -= (0.55 / (idx + 1))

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

        def _clamp(x, y):
            return max(margin, min(sw - margin, int(x))), max(margin, min(sh - margin, int(y)))

        if chosen in ("wave", "hero_pose", "flip", "curious", "read", "cheer", "laugh", "shrug", "salute", "happy"):
            tx, ty = _clamp(cx, cy)
            return {
                "action": chosen, "tx": tx, "ty": ty,
                "platform": None, "travel": "none",
                "dur": 0.72 if chosen == "flip" else random.uniform(2.2, 3.6),
                "speech": speech,
            }

        if chosen in ("peek", "lean"):
            side_x = margin if random.random() < 0.5 else sw - margin
            ty = random.randint(margin + 40, max(margin + 80, sh - margin - 80))
            tx, ty = _clamp(side_x, ty)
            return {
                "action": chosen, "tx": tx, "ty": ty,
                "platform": None, "travel": "fly",
                "dur": random.uniform(2.6, 4.2),
                "speech": speech,
            }

        if chosen in ("fly", "dash"):
            if self.active_kind in ("work_code", "chat", "media") and random.random() < 0.65:
                tx = random.choice([random.randint(margin, margin + 220), random.randint(max(margin + 20, sw - margin - 220), sw - margin)])
                ty = random.randint(margin, max(margin + 40, sh // 2))
            else:
                tx = random.randint(margin, max(margin + 20, sw - margin))
                ty = random.randint(margin, max(margin + 20, sh - margin))
            tx, ty = _clamp(tx, ty)
            return {
                "action": chosen, "tx": tx, "ty": ty,
                "platform": None, "travel": chosen,
                "dur": random.uniform(1.0, 2.2),
                "speech": speech,
            }

        if chosen == "climb":
            side_x = plat["x1"] if random.random() < 0.5 else plat["x2"]
            start_y = min(sh - margin, plat["y"] + min(180, plat["h"]))
            tx, ty = _clamp(side_x, start_y)
            return {
                "action": "climb", "tx": tx, "ty": ty,
                "platform": plat, "travel": "fly",
                "dur": random.uniform(1.4, 2.5),
                "speech": speech,
            }

        if chosen in ("sit", "sleep") and plat["active"] and user_mx >= 0:
            if user_mx > (plat["x1"] + plat["x2"]) / 2:
                tx = random.randint(plat["x1"], max(plat["x1"] + 20, int((plat["x1"] + plat["x2"]) * 0.42)))
            else:
                tx = random.randint(min(plat["x2"] - 20, int((plat["x1"] + plat["x2"]) * 0.58)), plat["x2"])
        else:
            tx = random.randint(plat["x1"], max(plat["x1"] + 20, plat["x2"]))
        tx, ty = _clamp(tx, plat["y"])

        dist = math.hypot(tx - cx, ty - cy)
        travel = "jump" if (chosen == "jump" or (dist < 460 and dist > 90 and random.random() < 0.45)) else "fly"
        return {
            "action": "walk" if chosen == "jump" else chosen,
            "tx": tx, "ty": ty,
            "platform": plat, "travel": travel,
            "dur": random.uniform(2.8, 5.2) if chosen in ("sit", "hang", "sleep") else random.uniform(1.4, 2.8),
            "speech": speech,
        }
