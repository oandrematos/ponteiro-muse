#!/usr/bin/env python3
"""
Ponteiro (Muse) — Independent Virtual Pointer & Humanized Control CLI
Moves and clicks Muse's own virtual arrow without displacing the user's cursor.
"""

import argparse
import json
import math
import os
import random
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

CONFIG_DIR = Path.home() / ".config" / "ponteiro-muse"
CONFIG_FILE = CONFIG_DIR / "config.json"
PID_FILE = CONFIG_DIR / "overlay.pid"
SOCK_FILE = CONFIG_DIR / "ponteiro.sock"
LOCK_FILE = CONFIG_DIR / "locked"
OVERRIDE_FILE = CONFIG_DIR / "override.json"
RATE_FILE = CONFIG_DIR / "rate.json"
LOG_FILE = CONFIG_DIR / "actions.jsonl"
OVERLAY_SCRIPT = Path(__file__).resolve().parent / "overlay.py"
VERSION_FILE = Path(__file__).resolve().parent / "VERSION"

SENSITIVE_KEYS = {
    "ctrl+alt+del",
    "ctrl+alt+delete",
    "alt+f4",
    "super+l",
    "ctrl+alt+backspace",
    "win+r",
}
OVERRIDE_COOLDOWN_SEC = 10.0
RATE_LIMIT_MAX_PER_SEC = 20
DEFAULT_BLOCKED_TITLES = ["1password", "bitwarden", "keepass", "lastpass", "uac"]

NAMED_COLORS = {
    "cyan": "#00E5FF",
    "purple": "#A855F7",
    "magenta": "#EC4899",
    "pink": "#F472B6",
    "gold": "#FACC15",
    "yellow": "#EAB308",
    "green": "#22C55E",
    "red": "#EF4444",
    "blue": "#3B82F6",
    "orange": "#F97316",
    "white": "#FFFFFF",
}

DEFAULT_CONFIG = {
    "color": "#00E5FF",
    "alpha": 0.45,
}


def ensure_display():
    if not os.environ.get("DISPLAY"):
        os.environ["DISPLAY"] = ":0"


def run_xdotool(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    ensure_display()
    return subprocess.run(
        ["xdotool", *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=check,
    )


def get_system_cursor() -> tuple[int, int]:
    res = run_xdotool("getmouselocation", "--shell")
    x = y = 0
    for line in res.stdout.splitlines():
        if line.startswith("X="):
            x = int(line.split("=", 1)[1])
        elif line.startswith("Y="):
            y = int(line.split("=", 1)[1])
    return x, y


def ipc_call(payload: dict) -> dict:
    if not SOCK_FILE.exists():
        raise RuntimeError("Overlay is not running. Run 'ponteiro start' first.")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.connect(str(SOCK_FILE))
        s.sendall((json.dumps(payload) + "\n").encode("utf-8"))
        resp = s.recv(4096).decode("utf-8").strip()
        return json.loads(resp) if resp else {}


def get_muse_pos() -> tuple[int, int]:
    res = ipc_call({"cmd": "pos"})
    return int(res["x"]), int(res["y"])


def set_muse_pos(x: int, y: int):
    ipc_call({"cmd": "move", "x": int(x), "y": int(y)})


def load_config() -> dict:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    if not CONFIG_FILE.exists():
        CONFIG_FILE.write_text(json.dumps(DEFAULT_CONFIG, indent=2) + "\n")
        return dict(DEFAULT_CONFIG)
    try:
        data = json.loads(CONFIG_FILE.read_text())
        cfg = dict(DEFAULT_CONFIG)
        cfg.update(data)
        return cfg
    except Exception:
        return dict(DEFAULT_CONFIG)


def save_config(cfg: dict):
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_FILE.write_text(json.dumps(cfg, indent=2) + "\n")


def get_overlay_pid() -> int | None:
    if not PID_FILE.exists():
        return None
    try:
        pid = int(PID_FILE.read_text().strip())
        os.kill(pid, 0)
        return pid
    except (ValueError, ProcessLookupError, PermissionError):
        return None


def is_locked() -> bool:
    return LOCK_FILE.exists()


def get_override_remaining() -> float:
    if not OVERRIDE_FILE.exists():
        return 0.0
    try:
        data = json.loads(OVERRIDE_FILE.read_text())
        rem = float(data.get("until", 0.0)) - time.time()
        return max(0.0, rem)
    except Exception:
        return 0.0


def set_override_cooldown(seconds: float = OVERRIDE_COOLDOWN_SEC):
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    OVERRIDE_FILE.write_text(json.dumps({"until": time.time() + seconds}) + "\n")


def check_rate_limit():
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    now = time.time()
    stamps = []
    if RATE_FILE.exists():
        try:
            stamps = [float(t) for t in json.loads(RATE_FILE.read_text()) if now - float(t) < 1.0]
        except Exception:
            stamps = []
    if len(stamps) >= RATE_LIMIT_MAX_PER_SEC:
        print("guardrail_blocked: rate_limit", file=sys.stderr)
        sys.exit(4)
    stamps.append(now)
    RATE_FILE.write_text(json.dumps(stamps))


def get_window_title_at(mx: int | None = None, my: int | None = None) -> str:
    if mx is not None and my is not None:
        try:
            import ctypes
            ensure_display()
            x11 = ctypes.CDLL("libX11.so.6")
            x11.XOpenDisplay.restype = ctypes.c_void_p
            x11.XDefaultRootWindow.restype = ctypes.c_ulong
            dpy = x11.XOpenDisplay(None)
            if dpy:
                try:
                    root = x11.XDefaultRootWindow(dpy)
                    cur, wx, wy = root, mx, my
                    dx, dy = ctypes.c_int(), ctypes.c_int()
                    child = ctypes.c_ulong()
                    chain = [root]
                    for _ in range(32):
                        x11.XTranslateCoordinates(dpy, cur, cur, wx, wy, ctypes.byref(dx), ctypes.byref(dy), ctypes.byref(child))
                        if not child.value:
                            break
                        next_win = child.value
                        chain.append(next_win)
                        x11.XTranslateCoordinates(dpy, cur, next_win, wx, wy, ctypes.byref(dx), ctypes.byref(dy), ctypes.byref(child))
                        cur, wx, wy = next_win, dx.value, dy.value
                    name_ptr = ctypes.c_char_p()
                    for w in reversed(chain):
                        if x11.XFetchName(dpy, w, ctypes.byref(name_ptr)) and name_ptr.value:
                            val = name_ptr.value.decode("utf-8", errors="replace")
                            x11.XFree(name_ptr)
                            if val.strip():
                                return val.strip()
                finally:
                    x11.XCloseDisplay(dpy)
        except Exception:
            pass
    try:
        res = run_xdotool("getactivewindow", "getwindowname", check=False)
        return res.stdout.strip()
    except Exception:
        return ""


def enforce_scope(tx: int | None = None, ty: int | None = None, check_window: bool = True, readonly_flag: bool = False):
    cfg = load_config()
    if readonly_flag or bool(cfg.get("read_only", False)):
        print("scope_denied: read_only mode", file=sys.stderr)
        sys.exit(5)
    bounds = cfg.get("allowed_bounds")
    if bounds and tx is not None and ty is not None:
        bx = int(bounds.get("x", 0))
        by = int(bounds.get("y", 0))
        bw = int(bounds.get("w", 999999))
        bh = int(bounds.get("h", 999999))
        if not (bx <= tx < bx + bw and by <= ty < by + bh):
            print(f"scope_denied: ({tx}, {ty}) outside allowed_bounds", file=sys.stderr)
            sys.exit(5)
    if check_window:
        blocked = cfg.get("blocked_titles", DEFAULT_BLOCKED_TITLES)
        if blocked:
            title = get_window_title_at(tx, ty).lower()
            for pat in blocked:
                if pat and str(pat).lower() in title:
                    print(f"scope_denied: blocked window '{title}'", file=sys.stderr)
                    sys.exit(5)


def enforce_guardrails(check_rate: bool = True):
    if is_locked():
        print("blocked: locked", file=sys.stderr)
        sys.exit(3)
    rem = get_override_remaining()
    if rem > 0:
        print(f"override_active: {rem:.1f}s remaining", file=sys.stderr)
        sys.exit(2)
    if check_rate:
        check_rate_limit()


def human_move(tx: int, ty: int, duration: float | None = None):
    """Move Muse's virtual pointer along a humanized Bezier curve (system cursor untouched)."""
    sx, sy = get_muse_pos()
    ax0, ay0 = get_system_cursor()
    dx = tx - sx
    dy = ty - sy
    dist = math.hypot(dx, dy)

    if dist < 2:
        set_muse_pos(tx, ty)
        return

    if duration is None:
        base = 0.10 + 0.00032 * dist
        duration = max(0.10, min(0.65, base * random.uniform(0.9, 1.1)))

    px = -dy / dist
    py = dx / dist
    arc_mag = min(65.0, dist * random.uniform(0.05, 0.13)) * random.choice([-1, 1])

    c1x = sx + dx * random.uniform(0.22, 0.38) + px * arc_mag * random.uniform(0.6, 1.1)
    c1y = sy + dy * random.uniform(0.22, 0.38) + py * arc_mag * random.uniform(0.6, 1.1)
    c2x = sx + dx * random.uniform(0.62, 0.80) + px * arc_mag * random.uniform(0.2, 0.7)
    c2y = sy + dy * random.uniform(0.62, 0.80) + py * arc_mag * random.uniform(0.2, 0.7)

    steps = max(10, int(duration / 0.01))
    dt = duration / steps

    for i in range(1, steps):
        ax, ay = get_system_cursor()
        if math.hypot(ax - ax0, ay - ay0) > 8.0:
            set_override_cooldown()
            print("override_active: human mouse movement detected", file=sys.stderr)
            sys.exit(2)

        t = i / steps
        u = 10 * (t**3) - 15 * (t**4) + 6 * (t**5)
        omt = 1.0 - u

        bx = (omt**3) * sx + 3 * (omt**2) * u * c1x + 3 * omt * (u**2) * c2x + (u**3) * tx
        by = (omt**3) * sy + 3 * (omt**2) * u * c1y + 3 * omt * (u**2) * c2y + (u**3) * ty

        envelope = math.sin(math.pi * t)
        jx = random.uniform(-1.0, 1.0) * envelope
        jy = random.uniform(-1.0, 1.0) * envelope

        set_muse_pos(int(round(bx + jx)), int(round(by + jy)))
        time.sleep(dt)

    set_muse_pos(tx, ty)


def x11_send_click(mx: int, my: int, button: int = 1, repeat: int = 1, delay_ms: int = 70):
    """Send X11 ButtonPress/ButtonRelease directly to the window under (mx, my) without moving the system cursor."""
    import ctypes
    ensure_display()
    x11 = ctypes.CDLL("libX11.so.6")

    class XButtonEvent(ctypes.Structure):
        _fields_ = [
            ("type", ctypes.c_int),
            ("serial", ctypes.c_ulong),
            ("send_event", ctypes.c_int),
            ("display", ctypes.c_void_p),
            ("window", ctypes.c_ulong),
            ("root", ctypes.c_ulong),
            ("subwindow", ctypes.c_ulong),
            ("time", ctypes.c_ulong),
            ("x", ctypes.c_int),
            ("y", ctypes.c_int),
            ("x_root", ctypes.c_int),
            ("y_root", ctypes.c_int),
            ("state", ctypes.c_uint),
            ("button", ctypes.c_uint),
            ("same_screen", ctypes.c_int),
        ]

    x11.XOpenDisplay.restype = ctypes.c_void_p
    x11.XDefaultRootWindow.restype = ctypes.c_ulong
    dpy = x11.XOpenDisplay(None)
    if not dpy:
        raise RuntimeError("Cannot open X11 display")
    try:
        root = x11.XDefaultRootWindow(dpy)
        cur = root
        wx, wy = mx, my
        dx, dy = ctypes.c_int(), ctypes.c_int()
        child = ctypes.c_ulong()
        for _ in range(32):
            x11.XTranslateCoordinates(dpy, cur, cur, wx, wy, ctypes.byref(dx), ctypes.byref(dy), ctypes.byref(child))
            if not child.value:
                break
            next_win = child.value
            x11.XTranslateCoordinates(dpy, cur, next_win, wx, wy, ctypes.byref(dx), ctypes.byref(dy), ctypes.byref(child))
            cur = next_win
            wx, wy = dx.value, dy.value

        for i in range(repeat):
            for ev_type, mask in ((4, 1 << 2), (5, 1 << 3)):
                ev = XButtonEvent()
                ev.type = ev_type
                ev.send_event = 1
                ev.display = dpy
                ev.window = cur
                ev.root = root
                ev.subwindow = 0
                ev.time = 0
                ev.x = wx
                ev.y = wy
                ev.x_root = mx
                ev.y_root = my
                ev.state = (1 << (7 + button)) if ev_type == 5 else 0
                ev.button = button
                ev.same_screen = 1
                x11.XSendEvent(dpy, cur, 1, mask, ctypes.byref(ev))
                x11.XFlush(dpy)
            if i + 1 < repeat:
                time.sleep(delay_ms / 1000.0)
    finally:
        x11.XCloseDisplay(dpy)


def with_system_cursor_preserved(fn):
    """Save user's system cursor, run action at Muse's position, and restore user's cursor."""
    ax, ay = get_system_cursor()
    try:
        fn()
    finally:
        time.sleep(0.015)
        run_xdotool("mousemove", str(ax), str(ay))


def cmd_start(_args):
    pid = get_overlay_pid()
    if pid is not None:
        print(f"Overlay already running (PID {pid}).")
        return

    ensure_display()
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    log_file = open(CONFIG_DIR / "overlay.log", "a")
    proc = subprocess.Popen(
        [sys.executable, str(OVERLAY_SCRIPT)],
        stdout=log_file,
        stderr=log_file,
        stdin=subprocess.DEVNULL,
        start_new_session=True,
        env=os.environ.copy(),
    )
    for _ in range(20):
        time.sleep(0.05)
        if SOCK_FILE.exists():
            break
    if proc.poll() is not None:
        print("Failed to start overlay. Check ~/.config/ponteiro-muse/overlay.log", file=sys.stderr)
        sys.exit(1)
    print(f"Overlay started (PID {proc.pid}).")


def cmd_stop(_args):
    pid = get_overlay_pid()
    if pid is None:
        print("Overlay is not running.")
        return
    os.kill(pid, signal.SIGTERM)
    for _ in range(20):
        time.sleep(0.05)
        if get_overlay_pid() is None:
            break
    print(f"Overlay stopped (PID {pid}).")


def cmd_status(args):
    pid = get_overlay_pid()
    cfg = load_config()
    mx, my = get_muse_pos() if pid else (None, None)
    ax, ay = get_system_cursor()
    if args.json:
        print(json.dumps({
            "running": pid is not None,
            "pid": pid,
            "color": cfg["color"],
            "alpha": cfg.get("alpha", 0.45),
            "locked": is_locked(),
            "override_remaining": round(get_override_remaining(), 2),
            "read_only": bool(cfg.get("read_only", False)),
            "muse_position": {"x": mx, "y": my} if pid else None,
            "system_cursor": {"x": ax, "y": ay},
        }))
    else:
        state = f"running (PID {pid})" if pid else "stopped"
        print(f"Overlay:       {state}")
        print(f"Glow:          color={cfg['color']} alpha={cfg.get('alpha', 0.45)}")
        if pid:
            print(f"Muse Pointer:  ({mx}, {my})")
        print(f"System Cursor: ({ax}, {ay})")


def cmd_color(args):
    raw = args.color.strip().lower()
    hex_val = NAMED_COLORS.get(raw, args.color.strip())
    if not hex_val.startswith("#"):
        hex_val = "#" + hex_val
    if len(hex_val) not in (4, 7):
        print(f"Invalid color: {args.color}. Use #RRGGBB or a name ({', '.join(NAMED_COLORS)}).", file=sys.stderr)
        sys.exit(1)

    cfg = load_config()
    cfg["color"] = hex_val.upper()
    save_config(cfg)

    if get_overlay_pid() is not None:
        ipc_call({"cmd": "reload"})
    print(f"Glow color set to {cfg['color']}.")


def cmd_pos(args):
    x, y = get_muse_pos()
    if args.json:
        print(json.dumps({"x": x, "y": y}))
    else:
        print(f"{x} {y}")


def cmd_move(args):
    enforce_guardrails()
    enforce_scope(args.x, args.y, check_window=False, readonly_flag=args.readonly)
    human_move(args.x, args.y, args.duration)


def maybe_move_at(args):
    if args.at is not None:
        enforce_scope(args.at[0], args.at[1], check_window=False, readonly_flag=args.readonly)
        human_move(args.at[0], args.at[1])
        time.sleep(random.uniform(0.03, 0.06))


def cmd_click(args):
    enforce_guardrails()
    maybe_move_at(args)
    mx, my = get_muse_pos()
    enforce_scope(mx, my, check_window=True, readonly_flag=args.readonly)
    btn = {"left": 1, "middle": 2, "right": 3}[args.button]
    try:
        ipc_call({"cmd": "click", "kind": "right" if btn == 3 else "left"})
    except Exception:
        pass
    x11_send_click(mx, my, button=btn)


def cmd_dblclick(args):
    enforce_guardrails()
    maybe_move_at(args)
    mx, my = get_muse_pos()
    enforce_scope(mx, my, check_window=True, readonly_flag=args.readonly)
    try:
        ipc_call({"cmd": "click", "kind": "double"})
    except Exception:
        pass
    x11_send_click(mx, my, button=1, repeat=2, delay_ms=70)


def cmd_rclick(args):
    enforce_guardrails()
    maybe_move_at(args)
    mx, my = get_muse_pos()
    enforce_scope(mx, my, check_window=True, readonly_flag=args.readonly)
    try:
        ipc_call({"cmd": "click", "kind": "right"})
    except Exception:
        pass
    x11_send_click(mx, my, button=3)


def cmd_scroll(args):
    enforce_guardrails()
    mx, my = get_muse_pos()
    enforce_scope(mx, my, check_window=True, readonly_flag=args.readonly)
    btn = {"up": 4, "down": 5, "left": 6, "right": 7}[args.direction]
    try:
        ipc_call({"cmd": "scroll", "direction": args.direction})
    except Exception:
        pass
    for _ in range(args.amount):
        x11_send_click(mx, my, button=btn)
        time.sleep(random.uniform(0.025, 0.05))


def cmd_drag(args):
    enforce_guardrails()
    enforce_scope(args.x1, args.y1, check_window=True, readonly_flag=args.readonly)
    enforce_scope(args.x2, args.y2, check_window=False, readonly_flag=args.readonly)
    human_move(args.x1, args.y1)
    time.sleep(0.04)

    def do_drag():
        run_xdotool("mousemove", "--sync", str(args.x1), str(args.y1), "mousedown", "1")
        try:
            time.sleep(0.05)
            human_move(args.x2, args.y2, args.duration)
            run_xdotool("mousemove", "--sync", str(args.x2), str(args.y2))
        finally:
            run_xdotool("mouseup", "1")

    with_system_cursor_preserved(do_drag)


def cmd_type(args):
    enforce_guardrails()
    enforce_scope(check_window=True, readonly_flag=args.readonly)
    try:
        ipc_call({"cmd": "aside"})
    except Exception:
        pass
    run_xdotool("type", "--delay", str(args.delay), "--", args.text)


def cmd_key(args):
    enforce_guardrails()
    enforce_scope(check_window=True, readonly_flag=args.readonly)
    if args.combo.strip().lower() in SENSITIVE_KEYS and not args.confirm:
        print(f"guardrail_blocked: sensitive key '{args.combo}' requires --confirm", file=sys.stderr)
        sys.exit(4)
    try:
        ipc_call({"cmd": "aside"})
    except Exception:
        pass
    run_xdotool("key", args.combo)


def cmd_lock(_args):
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    LOCK_FILE.write_text(str(time.time()) + "\n")
    try:
        ipc_call({"cmd": "hide"})
    except Exception:
        pass
    print("Locked (kill-switch active).")


def cmd_unlock(_args):
    if LOCK_FILE.exists():
        LOCK_FILE.unlink()
    if OVERRIDE_FILE.exists():
        OVERRIDE_FILE.unlink()
    print("Unlocked.")


def cmd_see(args):
    """Silent, zero-flash X11 screen capture (full screen or cropped region)."""
    ensure_display()
    import gi
    gi.require_version("Gdk", "3.0")
    from gi.repository import Gdk

    root = Gdk.get_default_root_window()
    if root is None:
        print("Failed to access X11 root window.", file=sys.stderr)
        sys.exit(1)

    if args.region is not None:
        x, y, w, h = args.region
    else:
        x, y = 0, 0
        w, h = root.get_width(), root.get_height()

    pb = Gdk.pixbuf_get_from_window(root, x, y, w, h)
    if pb is None:
        print("Failed to capture screen region.", file=sys.stderr)
        sys.exit(1)

    out_path = args.output or f"/tmp/muse-screen.{ 'jpg' if args.format == 'jpeg' else 'png' }"
    if args.format == "jpeg":
        pb.savev(out_path, "jpeg", ["quality"], [str(args.quality)])
    else:
        pb.savev(out_path, "png", [], [])

    if args.json:
        print(json.dumps({"path": out_path, "width": pb.get_width(), "height": pb.get_height()}))
    else:
        print(out_path)


def cmd_config(_args):
    """Launch the GTK3 configuration GUI."""
    ensure_display()
    gui_script = Path(__file__).resolve().parent / "gui.py"
    subprocess.Popen(
        [sys.executable, str(gui_script)],
        stdin=subprocess.DEVNULL,
        start_new_session=True,
        env=os.environ.copy(),
    )


def cmd_style(args):
    """Set pointer style/theme (codex-black, codex-white, or system Xcursor theme)."""
    cfg = load_config()
    cfg["style"] = args.style.strip()
    save_config(cfg)
    if get_overlay_pid() is not None:
        ipc_call({"cmd": "reload"})
    print(f"Style set to {cfg['style']}.")


def log_action(cmd: str, args_dict: dict, outcome: str, reason: str, duration_ms: int):
    if cmd == "logs":
        return
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        if LOG_FILE.exists() and LOG_FILE.stat().st_size > 5 * 1024 * 1024:
            rot = LOG_FILE.with_suffix(".jsonl.1")
            if rot.exists():
                rot.unlink()
            LOG_FILE.rename(rot)
        safe_args = dict(args_dict)
        if cmd == "type" and "text" in safe_args and safe_args["text"] is not None:
            safe_args["text"] = f"***(len={len(str(safe_args['text']))})"
        try:
            mx, my = get_muse_pos()
            mpos = {"x": mx, "y": my}
        except Exception:
            mpos = None
        try:
            ax, ay = get_system_cursor()
            spos = {"x": ax, "y": ay}
        except Exception:
            spos = None
        ver = VERSION_FILE.read_text().strip() if VERSION_FILE.exists() else "1.1.0"
        entry = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "host": os.uname().nodename,
            "os": "linux",
            "version": ver,
            "cmd": cmd,
            "args": safe_args,
            "muse_pos": mpos,
            "system_cursor": spos,
            "outcome": outcome,
            "reason": reason,
            "duration_ms": duration_ms,
        }
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:
        pass


def cmd_logs(args):
    if not LOG_FILE.exists():
        print("[]" if args.json else "No logs yet.")
        return
    lines = LOG_FILE.read_text(encoding="utf-8").splitlines()[-args.tail :]
    if args.json:
        print("\n".join(lines))
    else:
        for l in lines:
            try:
                d = json.loads(l)
                print(f"[{d.get('ts')}] {d.get('cmd')} -> {d.get('outcome')} ({d.get('duration_ms')}ms) {d.get('reason','')}")
            except Exception:
                print(l)


def cmd_update(args):
    """Silent OTA update from GitHub Releases API (oandrematos/ponteiro-muse)."""
    import io
    import tarfile
    import urllib.request

    repo_dir = Path(__file__).resolve().parent
    ver_file = repo_dir / "VERSION"
    local_ver = ver_file.read_text().strip().lstrip("v") if ver_file.exists() else "0.0.0"
    api_url = "https://api.github.com/repos/oandrematos/ponteiro-muse/releases/latest"
    try:
        req = urllib.request.Request(api_url, headers={"User-Agent": "ponteiro-muse-ota"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            release = json.loads(resp.read().decode("utf-8"))
        remote_ver = release.get("tag_name", "").strip().lstrip("v")
    except Exception as e:
        if not args.silent:
            print(f"OTA check failed: {e}", file=sys.stderr)
        return

    if not remote_ver or remote_ver == local_ver:
        if not args.silent:
            print(f"Up to date ({local_ver}).")
        return

    asset_url = None
    for asset in release.get("assets", []):
        if asset.get("name") == "ponteiro-muse-linux.tar.gz":
            asset_url = asset.get("browser_download_url")
            break
    if not asset_url:
        if not args.silent:
            print("Linux release asset not found.", file=sys.stderr)
        return

    was_running = get_overlay_pid() is not None
    with urllib.request.urlopen(urllib.request.Request(asset_url, headers={"User-Agent": "ponteiro-muse-ota"}), timeout=20) as resp:
        tar_bytes = resp.read()
    with tarfile.open(fileobj=io.BytesIO(tar_bytes), mode="r:gz") as tf:
        tf.extractall(path=repo_dir)

    if was_running:
        cmd_stop(args)
        cmd_start(args)
    if not args.silent:
        print(f"Updated {local_ver} -> {remote_ver}.")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="ponteiro", description="Ponteiro (Muse) — Independent Virtual Pointer CLI")
    p.add_argument("--readonly", action="store_true", help="Run in read-only mode (blocks all input actions)")
    sub = p.add_subparsers(dest="command", required=True)

    sub.add_parser("start", help="Start the Muse virtual pointer overlay")
    sub.add_parser("stop", help="Stop the Muse virtual pointer overlay")

    st = sub.add_parser("status", help="Show overlay status, glow config, and positions")
    st.add_argument("--json", action="store_true", help="Output as JSON")

    col = sub.add_parser("color", help="Set glow color (hex #RRGGBB or name)")
    col.add_argument("color", help="Color hex or name")

    pos = sub.add_parser("pos", help="Get Muse virtual pointer position (x y)")
    pos.add_argument("--json", action="store_true", help="Output as JSON")

    mv = sub.add_parser("move", help="Move Muse pointer to (x, y) with humanized trajectory")
    mv.add_argument("x", type=int)
    mv.add_argument("y", type=int)
    mv.add_argument("--duration", type=float, default=None, help="Optional duration in seconds")

    ck = sub.add_parser("click", help="Click at Muse pointer position")
    ck.add_argument("button", nargs="?", default="left", choices=["left", "right", "middle"])
    ck.add_argument("--at", nargs=2, type=int, metavar=("X", "Y"), help="Move Muse pointer to (X, Y) first")

    dck = sub.add_parser("double-click", aliases=["dblclick"], help="Double-click at Muse pointer position")
    dck.add_argument("--at", nargs=2, type=int, metavar=("X", "Y"), help="Move Muse pointer to (X, Y) first")

    rck = sub.add_parser("right-click", aliases=["rclick"], help="Right-click at Muse pointer position")
    rck.add_argument("--at", nargs=2, type=int, metavar=("X", "Y"), help="Move Muse pointer to (X, Y) first")

    sc = sub.add_parser("scroll", help="Scroll at Muse pointer position")
    sc.add_argument("direction", choices=["up", "down", "left", "right"])
    sc.add_argument("amount", nargs="?", type=int, default=3)

    dr = sub.add_parser("drag", help="Drag from (x1, y1) to (x2, y2)")
    dr.add_argument("x1", type=int)
    dr.add_argument("y1", type=int)
    dr.add_argument("x2", type=int)
    dr.add_argument("y2", type=int)
    dr.add_argument("--duration", type=float, default=None)

    tp = sub.add_parser("type", help="Type text naturally")
    tp.add_argument("text", help="Text to type")
    tp.add_argument("--delay", type=int, default=35, help="Delay between keystrokes in ms (default: 35)")

    ky = sub.add_parser("key", help="Press a key or key combination (e.g. Return, ctrl+c)")
    ky.add_argument("combo", help="Key or combo name")
    ky.add_argument("--confirm", action="store_true", help="Confirm sensitive key combination")

    sub.add_parser("lock", help="Activate instant kill-switch lock")
    sub.add_parser("unlock", help="Release kill-switch lock and override cooldown")

    lg = sub.add_parser("logs", help="Show structured action logs (actions.jsonl)")
    lg.add_argument("--tail", type=int, default=20, help="Number of recent entries (default: 20)")
    lg.add_argument("--json", action="store_true", help="Output raw JSONL")

    se = sub.add_parser("shot", aliases=["see", "capture", "screenshot"], help="Silent screen capture (full or cropped region)")
    se.add_argument("output", nargs="?", default=None, help="Output file path (default: /tmp/muse-screen.png)")
    se.add_argument("--region", nargs=4, type=int, metavar=("X", "Y", "W", "H"), help="Crop region X Y W H")
    se.add_argument("--format", choices=["png", "jpeg"], default="png", help="Image format (default: png)")
    se.add_argument("--quality", type=int, default=85, help="JPEG quality 1-100 (default: 85)")
    se.add_argument("--json", action="store_true", help="Output JSON with path and dimensions")

    up = sub.add_parser("update", help="Silent OTA update from GitHub")
    up.add_argument("--silent", action="store_true", help="Suppress output")

    sub.add_parser("config", help="Open the configuration GUI")
    stl = sub.add_parser("style", help="Set pointer style/theme")
    stl.add_argument("style", help="codex-black, codex-white, or system cursor theme name")

    return p


def main():
    parser = build_parser()
    args = parser.parse_args()
    dispatch = {
        "start": cmd_start,
        "stop": cmd_stop,
        "status": cmd_status,
        "color": cmd_color,
        "pos": cmd_pos,
        "move": cmd_move,
        "click": cmd_click,
        "double-click": cmd_dblclick,
        "dblclick": cmd_dblclick,
        "right-click": cmd_rclick,
        "rclick": cmd_rclick,
        "scroll": cmd_scroll,
        "drag": cmd_drag,
        "type": cmd_type,
        "key": cmd_key,
        "lock": cmd_lock,
        "unlock": cmd_unlock,
        "shot": cmd_see,
        "see": cmd_see,
        "capture": cmd_see,
        "screenshot": cmd_see,
        "update": cmd_update,
        "config": cmd_config,
        "style": cmd_style,
        "logs": cmd_logs,
    }
    t0 = time.time()
    args_dict = {k: v for k, v in vars(args).items() if k != "command"}
    outcome, reason = "ok", ""
    try:
        dispatch[args.command](args)
    except SystemExit as e:
        code = int(e.code) if isinstance(e.code, int) else 1
        outcome = "override" if code == 2 else ("blocked" if code in (3, 4, 5) else ("ok" if code == 0 else "error"))
        reason = f"exit_{code}"
        raise
    except Exception as e:
        outcome, reason = "error", str(e)
        raise
    finally:
        dur = int((time.time() - t0) * 1000)
        log_action(args.command, args_dict, outcome, reason, dur)


if __name__ == "__main__":
    main()
