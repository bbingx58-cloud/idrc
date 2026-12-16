#!/usr/bin/env python3
"""Web UI: upload an info zip, watch live progress / ETA, download the finished video zip. Runs on Colab."""
import collections, os, re, shutil, secrets, signal, subprocess, sys, threading, time
from pathlib import Path
from flask import Flask, abort, jsonify, make_response, request, send_file, Response

ROOT = Path(__file__).resolve().parent.parent
HERE = Path(__file__).resolve().parent
INPUT, OUTPUT = ROOT / "input", ROOT / "output"
INPUT.mkdir(exist_ok=True); OUTPUT.mkdir(exist_ok=True)
KEY = os.environ.get("SHORTS_KEY", "")
JOB = os.environ.get("SHORTS_JOB") or str(HERE / "job.py")
PY = os.environ.get("SHORTS_PY") or str(ROOT / "runtime" / "venv" / "bin" / "python")

STAGES = ["Unpack zip", "Check pack", "Voice + word timing", "Sound mix", "Render picture", "Add sound + pack"]
WEIGHTS = [2, 3, 10, 10, 70, 5]          # share of the overall bar

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 1024 * 1024 * 1024
LOCK = threading.Lock()


HW = dict(gpu=None, vram=None, vram_total=None, cpu=None, cores=os.cpu_count() or 2)
HW_HIST = collections.deque(maxlen=20)


def _cpu_times():
    f = open("/proc/stat").readline().split()[1:]
    v = list(map(int, f))
    return sum(v), v[3] + v[4]


def hw_loop():
    t0, i0 = _cpu_times()
    while True:
        time.sleep(1.5)
        try:
            t1, i1 = _cpu_times()
            HW["cpu"] = round(100 * (1 - (i1 - i0) / max(1, t1 - t0)))
            t0, i0 = t1, i1
        except Exception:
            pass
        if shutil.which("nvidia-smi"):
            try:
                o = subprocess.run(["nvidia-smi", "--query-gpu=utilization.gpu,memory.used,memory.total", "--format=csv,noheader,nounits"],
                                   capture_output=True, text=True, timeout=5).stdout.strip().split(",")
                HW["gpu"], HW["vram"], HW["vram_total"] = int(o[0]), int(o[1]), int(o[2])
            except Exception:
                pass
        if S["state"] == "running" and S["stage"] == 5 and S["total"] and HW["gpu"] is not None:
            HW_HIST.append((HW["gpu"], HW["cpu"] or 0))
        elif S["state"] != "running":
            HW_HIST.clear()


def hint():
    if len(HW_HIST) < 8:
        return ""
    g = sum(x[0] for x in HW_HIST) / len(HW_HIST)
    c = sum(x[1] for x in HW_HIST) / len(HW_HIST)
    if c >= 85:
        return f"CPU is the bottleneck ({HW['cores']} cores at {c:.0f}%). More tabs or more VRAM will not make it faster on this machine."
    if g < 55 and c < 75:
        return f"Room to spare (GPU {g:.0f}%, CPU {c:.0f}%). Next render, try more browser tabs (3-4) for more speed."
    return f"Balanced (GPU {g:.0f}%, CPU {c:.0f}%)."


def fresh():
    return dict(state="idle", stage=0, filename="", quality="", frames=0, total=0, samples=collections.deque(maxlen=400),
                t_start=0.0, t_end=0.0, t_render=0.0, log=collections.deque(maxlen=400), out="", error="", proc=None)


S = fresh()


def guard():
    ok = (not KEY) or request.args.get("key") == KEY or request.cookies.get("k") == KEY
    if not ok:
        abort(403)


@app.before_request
def _auth():
    if request.path != "/ping":
        guard()


@app.after_request
def _cookie(r):
    if KEY and request.args.get("key") == KEY:
        r.set_cookie("k", KEY, max_age=86400 * 3, samesite="Lax")
    r.headers["Cache-Control"] = "no-store"
    return r


def reader(proc):
    for raw in iter(proc.stdout.readline, b""):
        line = raw.decode("utf-8", "replace").rstrip()
        if not line:
            continue
        with LOCK:
            m = re.match(r"^\[(\d)/6\]", line)
            if m:
                S["stage"] = int(m.group(1))
                if S["stage"] == 5:
                    S["t_render"] = time.time()
            m = re.match(r"^@@RENDER (\d+) (\d+)", line)
            if m:
                nf = int(m.group(1))
                if nf < S["frames"]:          # render restarted (retry): forget old speed samples
                    S["samples"].clear()
                S["frames"], S["total"] = nf, int(m.group(2))
                S["samples"].append((time.time(), S["frames"]))
                continue
            if line.startswith("@@DONE"):
                S["out"] = Path(line.split(" ", 1)[1].strip()).name
                continue
            if line.startswith("@@ERROR"):
                S["error"] = line[8:]
                continue
            S["log"].append(line)
    rc = proc.wait()
    with LOCK:
        S["t_end"] = time.time()
        if S["state"] == "cancelled":
            return
        if rc == 0 and S["out"]:
            S["state"], S["stage"] = "done", 7
        else:
            S["state"] = "error"
            S["error"] = S["error"] or f"The job stopped unexpectedly (exit code {rc})."


@app.route("/")
def index():
    return Response((HERE / "index.html").read_text(encoding="utf-8"), mimetype="text/html")


@app.route("/ping")
def ping():
    return "ok"


@app.route("/start", methods=["POST"])
def start():
    global S
    with LOCK:
        if S["state"] == "running":
            return jsonify(error="A video is already rendering. Wait for it or press Cancel."), 409
    f = request.files.get("zip")
    if not f or not f.filename.lower().endswith(".zip"):
        return jsonify(error="Please choose the info .zip file."), 400
    q = request.form.get("quality", "1080")
    q = q if q in ("1080", "preview", "final") else "1080"
    for old in INPUT.glob("*.zip"):
        old.unlink(missing_ok=True)
    dest = INPUT / re.sub(r"[^A-Za-z0-9._-]+", "_", f.filename)
    f.save(dest)
    env = dict(os.environ, SHORTS_WEB="1", PYTHONUNBUFFERED="1")
    tabs = request.form.get("tabs", "auto")
    tabs = tabs if tabs in ("auto", "1", "2", "3", "4", "6", "8", "10", "12") else "auto"
    proc = subprocess.Popen([PY, "-u", JOB, str(dest), q, tabs], cwd=str(ROOT), env=env, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
    with LOCK:
        S = fresh()
        S.update(state="running", stage=1, filename=f.filename, quality=q, t_start=time.time(), proc=proc)
    threading.Thread(target=reader, args=(proc,), daemon=True).start()
    return jsonify(ok=True)


@app.route("/cancel", methods=["POST"])
def cancel():
    with LOCK:
        p = S["proc"]
        if S["state"] != "running" or not p:
            return jsonify(ok=True)
        S["state"], S["t_end"] = "cancelled", time.time()
    try:
        os.killpg(os.getpgid(p.pid), signal.SIGTERM)
    except Exception:
        p.kill()
    return jsonify(ok=True)


def snapshot():
    with LOCK:
        s = S
        now = time.time()
        end = s["t_end"] or now
        elapsed = (end - s["t_start"]) if s["t_start"] else 0
        stage = s["stage"]
        done_w = sum(WEIGHTS[: max(0, min(stage - 1, 6))])
        frac_stage = 0.0
        fps = eta = None
        if stage == 5 and s["total"]:
            frac_stage = s["frames"] / s["total"]
            smp = [x for x in s["samples"] if now - x[0] <= 25] or list(s["samples"])[-2:]
            if len(smp) >= 2 and smp[-1][0] > smp[0][0]:
                fps = (smp[-1][1] - smp[0][1]) / (smp[-1][0] - smp[0][0])
            if fps and fps > 0.01:
                eta = (s["total"] - s["frames"]) / fps + 15      # +15 s for the final mux / QA step
        extra = frac_stage * WEIGHTS[4] if stage == 5 else 0
        pct = 100.0 if s["state"] == "done" else min(99.5, (done_w + extra) / sum(WEIGHTS) * 100)
        return dict(state=s["state"], stage=stage, stages=STAGES, pct=round(pct, 1), frames=s["frames"], total=s["total"],
                    fps=round(fps, 2) if fps else None, eta=eta, elapsed=elapsed, filename=s["filename"], quality=s["quality"],
                    rendering_started=bool(s["t_render"]), out=s["out"], error=s["error"], log=list(s["log"])[-60:],
                    hw=dict(HW), hint=hint(), has_report=(OUTPUT / "LAST_ERROR_REPORT.txt").exists() and s["state"] == "error")


@app.route("/status")
def status():
    return jsonify(snapshot())


@app.route("/download/<name>")
def download(name):
    p = OUTPUT / Path(name).name
    if not p.exists():
        abort(404)
    return send_file(p, as_attachment=True)


@app.route("/report")
def report():
    p = OUTPUT / "LAST_ERROR_REPORT.txt"
    if not p.exists():
        abort(404)
    return Response(p.read_text(encoding="utf-8", errors="replace"), mimetype="text/plain")


def run(port=8000):
    threading.Thread(target=hw_loop, daemon=True).start()
    app.run(host="127.0.0.1", port=port, threaded=True, debug=False)


if __name__ == "__main__":
    run(int(os.environ.get("PORT", "8000")))
