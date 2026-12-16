"""pipeline.py - info zip -> finished video zip."""
import json, os, re, shutil, subprocess, sys, time, zipfile
from pathlib import Path
from common import (APP, ENGINE, OUTPUT, WORK, FriendlyError, build_env, ffmpeg_exe, node_exe, run_streaming, venv_python, slugify,
                    load_config, write_json_atomic, progress_bar, fmt_eta, LOGS)
import qa as QA

QUAL = {"final": ("2k", 1440, 2560), "1080": ("1080", 1080, 1920), "preview": ("preview", 540, 960)}


def _py(script, args, env, log, label):
    rc = run_streaming([venv_python(), str(APP / script)] + [str(a) for a in args], env=env, log=log, console=True)
    if rc:
        raise FriendlyError(f"Step '{label}' failed.", "Details are in runtime/logs. Send output/LAST_ERROR_REPORT.txt to Claude.")


def unpack(zip_path, log):
    d = WORK / "info"
    if d.exists():
        shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True)
    with zipfile.ZipFile(zip_path) as z:
        for n in z.namelist():
            if n.startswith("/") or ".." in Path(n).parts:
                raise FriendlyError("The zip has unsafe paths.")
        z.extractall(d)
    if not (d / "episode.json").exists():
        subs = [p for p in d.iterdir() if p.is_dir() and (p / "episode.json").exists()]
        if not subs:
            raise FriendlyError("This zip has no episode.json - it is not an info zip.", "Ask Claude to build the pack with shorts_tool.py pack.")
        d = subs[0]
    return d


def run(zip_path, quality="1080", log=None, stills_only=False):
    cfg = load_config()
    env = build_env()
    t0 = time.time()
    WORK.mkdir(exist_ok=True); OUTPUT.mkdir(exist_ok=True)
    q, W, H = QUAL.get(quality, QUAL["1080"])
    log.say(f"[1/6] Unpacking {Path(zip_path).name}")
    info = unpack(zip_path, log)
    ep = json.load(open(info / "episode.json", encoding="utf-8"))
    slug = slugify(ep.get("meta", {}).get("slug") or ep.get("meta", {}).get("title") or "episode")
    log.say("[2/6] Checking the pack")
    rc = run_streaming([venv_python(), str(APP / "shorts_tool.py"), "validate", str(info)], env=env, log=log, console=True)
    if rc:
        raise FriendlyError("The info pack has errors (listed above).", "Give those lines to the Claude that made the pack and ask for a fixed zip.")
    log.say("[3/6] Preparing the voice (joining parts, timing every word)")
    vd = info / "voice"
    wav, words = WORK / "voice.wav", WORK / "words.json"
    _py("voice_prep.py", ["--episode", info / "episode.json", "--voice-dir", vd, "--out-wav", wav, "--out-words", words,
                         "--model", cfg.get("whisper_model", "small.en"), "--ffmpeg", ffmpeg_exe()], env, log, "voice")
    dur = json.load(open(words))["duration"] + 0.6
    log.say("[4/6] Building the schedule and the sound mix")
    res = WORK / "resolved.json"
    _py("resolve_episode.py", ["--episode", info / "episode.json", "--words", words, "--duration", f"{dur:.3f}", "--out", res], env, log, "resolve")
    mix = WORK / "mix.wav"
    _py("audio/make_audio.py", ["--resolved", res, "--voice", wav, "--words", words, "--out", mix, "--cache", WORK / "cache", "--report", WORK / "audio_report.json"], env, log, "audio")
    log.say(f"[5/6] Rendering the picture ({q}, {W}x{H}) - this is the long step")
    silent = WORK / "silent.mp4"
    conc = cfg.get("concurrency", "auto")
    cmd = [node_exe(), "scripts/render_episode.mjs", "--resolved", res, "--out", silent, "--quality", q, "--gl", cfg.get("gl_detected") or cfg.get("gl", "auto")]
    if conc != "auto":
        cmd += ["--concurrency", conc]
    else:
        from gpu_tools import detect_gpus, resolve_concurrency
        cmd += ["--concurrency", resolve_concurrency(cfg, detect_gpus())]
    state = {"t": time.time()}

    def on_line(l):
        m = re.match(r"PROGRESS (\d+)/(\d+)", l)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            el = time.time() - state["t"]
            eta = el / max(a, 1) * (b - a)
            log.inline(f"  {progress_bar(a / b)} {a}/{b} frames  ETA {fmt_eta(eta)}   ")
            if os.environ.get("SHORTS_WEB"):
                print(f"@@RENDER {a} {b}", flush=True)
    rc = run_streaming(cmd, cwd=ENGINE, env=env, log=log, on_line=on_line, console=False)
    log.say("")
    if rc or not silent.exists():
        raise FriendlyError("The picture render failed.", "Send output/LAST_ERROR_REPORT.txt to Claude; it names the exact error.")
    log.say("[6/6] Adding sound, checking, packing")
    final = WORK / f"{slug}.mp4"
    base = [str(ffmpeg_exe()), "-y", "-loglevel", "error", "-i", str(silent), "-i", str(mix), "-map", "0:v", "-map", "1:a", "-c:v", "copy",
            "-c:a", "aac", "-b:a", "256k", "-ar", "48000", "-movflags", "+faststart", "-shortest"]
    # 1080x1920 @ 30 fps fits H.264 level 4.2 (older laptops / TVs / phones refuse level 5.x): relabel the stream without re-encoding.
    r = None
    if q in ("1080", "preview"):
        r = subprocess.run(base + ["-bsf:v", "h264_metadata=level=4.2", str(final)], capture_output=True, text=True)
        if r.returncode:
            log.say("  (could not set H.264 level 4.2, keeping the encoder's own level)")
            r = None
    if r is None:
        r = subprocess.run(base + [str(final)], capture_output=True, text=True)
    if r.returncode:
        raise FriendlyError("Muxing audio failed: " + r.stderr[-300:])
    thumb = WORK / f"{slug}_thumbnail.jpg"
    cap_cfg = ep.get("captions")
    caps_on = not (cap_cfg is False or (isinstance(cap_cfg, dict) and cap_cfg.get("enabled") is False))
    ok, rep = QA.run_qa(final, dur, (W, H), thumb, min(dur - 1, dur * 0.35), captions=caps_on)
    notes = info / "NOTES.md"
    post = notes.read_text(encoding="utf-8") if notes.exists() else ep.get("meta", {}).get("title", "")
    (WORK / "post.txt").write_text(post, encoding="utf-8")
    (WORK / "qa_report.txt").write_text("\n".join(rep), encoding="utf-8")
    for l in rep:
        log.say("  " + l)
    out = OUTPUT / f"{slug}_final.zip"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as z:
        z.write(final, f"{slug}.mp4"); z.write(thumb, thumb.name) if thumb.exists() else None
        z.write(WORK / "post.txt", "post.txt"); z.write(WORK / "qa_report.txt", "qa_report.txt")
    log.say(f"DONE in {fmt_eta(time.time() - t0)} -> {out}")
    if not ok:
        log.warn("QA flagged a problem (see above) - check the video before posting.")
    return out
