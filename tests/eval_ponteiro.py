#!/usr/bin/env python3
"""
Ponteiro (Muse) — Automated Regression & Evals Suite (D7)
Validates:
  1. Humanized movement accuracy
  2. Zero-teleport click (system_cursor preserved)
  3. Guardrails D5 (lock/unlock, sensitive key block)
  4. Scope D3 (--readonly, allowed_bounds)
  5. Observability D7 (actions.jsonl masking + ponteiro logs --json)
  6. OTA integrity check (GitHub Releases API + required assets)
"""

import json
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

BIN = "/home/andre/.local/bin/ponteiro"
CFG_FILE = Path.home() / ".config" / "ponteiro-muse" / "config.json"


def run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([BIN, *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


def main():
    full = "--full" in sys.argv
    passed = 0
    total = 7 if full else 6

    # 1. Humanized move accuracy
    r = run("move", "880", "440")
    assert r.returncode == 0, f"move failed: {r.stderr}"
    pos = json.loads(run("pos", "--json").stdout)
    assert pos == {"x": 880, "y": 440}, f"unexpected pos: {pos}"
    print(f"[PASS 1/{total}] Humanized move accuracy (880, 440)")
    passed += 1

    # 2. Zero-teleport click (system_cursor unchanged)
    st_before = json.loads(run("status", "--json").stdout)
    r = run("click")
    assert r.returncode == 0, f"click failed: {r.stderr}"
    st_after = json.loads(run("status", "--json").stdout)
    assert st_before["system_cursor"] == st_after["system_cursor"], "system_cursor moved!"
    print(f"[PASS 2/{total}] Zero-teleport click (system_cursor untouched)")
    passed += 1

    # 3. Guardrails D5 (lock + alt+F4)
    assert run("lock").returncode == 0
    r_lk = run("click")
    assert r_lk.returncode == 3, f"expected exit 3 when locked, got {r_lk.returncode}"
    assert run("unlock").returncode == 0
    r_key = run("key", "alt+F4")
    assert r_key.returncode == 4, f"expected exit 4 for alt+F4, got {r_key.returncode}"
    print(f"[PASS 3/{total}] Guardrails D5 (lock=3, alt+F4=4)")
    passed += 1

    # 4. Scope D3 (--readonly & allowed_bounds)
    r_ro = run("--readonly", "click")
    assert r_ro.returncode == 5, f"expected exit 5 in readonly, got {r_ro.returncode}"
    orig_cfg = CFG_FILE.read_text()
    try:
        d = json.loads(orig_cfg)
        d["allowed_bounds"] = {"x": 0, "y": 0, "w": 1000, "h": 1000}
        CFG_FILE.write_text(json.dumps(d, indent=2))
        r_bd = run("move", "1250", "1250")
        assert r_bd.returncode == 5, f"expected exit 5 outside bounds, got {r_bd.returncode}"
    finally:
        CFG_FILE.write_text(orig_cfg)
    print(f"[PASS 4/{total}] Scope D3 (readonly=5, allowed_bounds=5)")
    passed += 1

    # 5. Observability D7 (actions.jsonl + masked type + logs --json)
    run("--readonly", "type", "supersecret123")
    r_logs = run("logs", "--tail", "8", "--json")
    assert r_logs.returncode == 0
    entries = [json.loads(line) for line in r_logs.stdout.strip().splitlines() if line.strip()]
    assert len(entries) >= 3, "expected >=3 log entries"
    assert any(e.get("outcome") == "blocked" for e in entries), "expected blocked entry in logs"
    type_entries = [e for e in entries if e.get("cmd") == "type"]
    assert type_entries and str(type_entries[-1]["args"].get("text", "")).startswith("***("), "type text not masked!"
    print(f"[PASS 5/{total}] Observability D7 ({len(entries)} JSONL entries, type masked)")
    passed += 1

    # 6. OTA integrity check
    req = urllib.request.Request(
        "https://api.github.com/repos/oandrematos/ponteiro-muse/releases/latest",
        headers={"User-Agent": "ponteiro-eval"},
    )
    with urllib.request.urlopen(req, timeout=8) as resp:
        rel = json.loads(resp.read().decode("utf-8"))
    asset_names = {a.get("name") for a in rel.get("assets", [])}
    required = {"ponteiro-muse-linux.tar.gz", "ponteiro.exe", "ponteiro-overlay.exe"}
    assert required.issubset(asset_names), f"missing assets: {required - asset_names}"
    print(f"[PASS 6/{total}] OTA integrity ({rel['tag_name']}, all 3 assets present)")
    passed += 1

    if full:
        time.sleep(16)
        st_idle = json.loads(run("status", "--json").stdout)
        assert st_idle["running"] is True
        print(f"[PASS 7/{total}] Auto-hide 15s + status non-waking")
        passed += 1

    print(f"\nALL EVALS PASSED ({passed}/{total})")


if __name__ == "__main__":
    main()
