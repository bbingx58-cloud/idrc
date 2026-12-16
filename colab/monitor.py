#!/usr/bin/env python3
"""Terminal-style live readout: GPU %, VRAM, CPU %, frames and speed. Prints one line every 4 s while rendering."""
import json, subprocess, sys, time, urllib.request
from pathlib import Path


def sh(cmd):
    try:
        return subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=8).stdout.strip()
    except Exception:
        return ""


def cpu_pct(prev=[None]):
    f = list(map(int, open("/proc/stat").readline().split()[1:]))
    tot, idle = sum(f), f[3] + f[4]
    if prev[0] is None:
        prev[0] = (tot, idle); return 0
    pt, pi = prev[0]; prev[0] = (tot, idle)
    return round(100 * (1 - (idle - pi) / max(1, tot - pt)))


def status():
    try:
        key = Path("/tmp/shorts_key").read_text().strip()
        with urllib.request.urlopen(f"http://127.0.0.1:8000/status?key={key}", timeout=4) as r:
            return json.load(r)
    except Exception:
        return None


print("Live monitor running. Start a render on the website; numbers appear here. (Stop button is safe.)\n", flush=True)
last_state = None
cpu_pct()
while True:
    time.sleep(4)
    s = status()
    state = s["state"] if s else "no-server"
    if state != "running":
        if state != last_state:
            print(f"[{time.strftime('%H:%M:%S')}] {state}" + (f" - {s['out']}" if s and s.get('out') else "") + (f" - {s['error']}" if s and s.get('error') else ""), flush=True)
        last_state = state
        continue
    last_state = state
    g = sh("nvidia-smi --query-gpu=utilization.gpu,memory.used,memory.total --format=csv,noheader,nounits").split(",")
    gpu = f"GPU {g[0].strip()}% VRAM {int(g[1])/1024:.1f}/{int(g[2])/1024:.0f}GB" if len(g) == 3 else "GPU n/a"
    load = sh("cat /proc/loadavg").split()[0]
    prog = f"frames {s['frames']}/{s['total']} {s['fps'] or '-'} fps eta {int(s['eta'])//60}m{int(s['eta'])%60:02d}s" if s["stage"] == 5 and s["total"] and s.get("eta") else f"step {s['stage']}/6 ({s['pct']}%)"
    print(f"[{time.strftime('%H:%M:%S')}] {gpu} | CPU {cpu_pct()}% (load {load}, {s['hw']['cores']} cores) | {prog}", flush=True)
