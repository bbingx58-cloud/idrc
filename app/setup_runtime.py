"""setup_runtime.py - installs / verifies every component INSIDE the folder. Idempotent: a verified component is skipped.

Components (in order): python_deps, node, ffmpeg, npm_deps, browser, kenney (optional), whisper
"""
import json, os, re, shutil, sys, time
from pathlib import Path

from common import (APP, ENGINE, RUNTIME, MODELS, DOWNLOADS, FriendlyError, build_env, download, extract_archive, exe, ffmpeg_dir, ffmpeg_exe,
                    find_headless_shell, http_get_text, load_config, load_state, node_dir, node_exe, npm_cli, os_key, cpu_arch, run_streaming,
                    save_state, sha256_file, spec_hash, tool_version, uv_exe, venv_python, now_iso, IS_WIN, IS_MAC, parse_checksums)

COMPONENTS = ["python_deps", "node", "ffmpeg", "npm_deps", "browser", "kenney", "whisper"]
NODE_MAJOR = "22"
REMOTION = "4.0.290"
KENNEY_PAGES = ["nature-kit", "fantasy-town-kit"]
KENNEY_WANT = ("tree_oak tree_default tree_detailed tree_fat tree-high-round tree tree_cone plant_bushLarge plant_bushDetailed plant_bush hedge flower_redA "
               "flower_yellowA flower_purpleA grass_large grass lily_large lantern cart stall-red stall-green stall-bench banner-red banner-green windmill canoe").split()


def _hash(name):
    if name == "python_deps":
        return spec_hash((APP / "requirements.txt").read_text())
    if name == "npm_deps":
        return spec_hash((ENGINE / "package.json").read_text())
    if name == "whisper":
        return spec_hash(load_config().get("whisper_model", "small.en"))
    return spec_hash(name + NODE_MAJOR + REMOTION)


# ------------------------------------------------------------------ verify (cheap)
def verify(name, env):
    if name == "python_deps":
        py = venv_python()
        if not py.exists():
            return False, "venv missing"
        out = tool_version([py, "-c", "import numpy,scipy,PIL,faster_whisper;print('ok')"], env)
        return out == "ok", out or "imports failed"
    if name == "node":
        v = tool_version([node_exe(), "--version"], env) if node_exe().exists() else ""
        return v.startswith("v" + NODE_MAJOR), v or "missing"
    if name == "ffmpeg":
        if not Path(ffmpeg_exe()).exists():
            return False, "missing"
        v = tool_version([ffmpeg_exe(), "-version"], env)
        return v.startswith("ffmpeg"), v[:40] or "broken"
    if name == "npm_deps":
        ok = (ENGINE / "node_modules" / "remotion" / "package.json").exists() and (ENGINE / "node_modules" / "three" / "package.json").exists()
        if ok:
            v = json.loads((ENGINE / "node_modules" / "remotion" / "package.json").read_text()).get("version")
            return v == REMOTION, f"remotion {v}"
        return False, "node_modules missing"
    if name == "browser":
        p = find_headless_shell()
        return bool(p and p.exists()), str(p.name if p else "missing")
    if name == "kenney":
        n = len(list((ENGINE / "public" / "kenney").glob("*.glb")))
        return n > 0, f"{n} models"
    if name == "whisper":
        m = load_config().get("whisper_model", "small.en")
        found = any(MODELS.rglob("model.bin")) or any((RUNTIME / "hf").rglob("model.bin"))
        return found, m
    return False, "?"


# ------------------------------------------------------------------ install
def install(name, env, log):
    cfg = load_config()
    if name == "python_deps":
        if not uv_exe().exists():
            raise FriendlyError("uv is missing - run START_HERE.bat again (it downloads uv first).")
        if not venv_python().exists():
            rc = run_streaming([uv_exe(), "venv", str(RUNTIME / "venv"), "--python", "3.12"], env=env, log=log, console=True)
            if rc:
                raise FriendlyError("Could not create the Python environment.")
        rc = run_streaming([uv_exe(), "pip", "install", "--python", str(venv_python()), "-r", str(APP / "requirements.txt")], env=env, log=log, console=True)
        if rc:
            raise FriendlyError("Python packages failed to install.", "Check your internet connection / antivirus and run START_HERE again.")
    elif name == "node":
        txt = http_get_text(f"https://nodejs.org/dist/latest-v{NODE_MAJOR}.x/SHASUMS256.txt")
        sums = parse_checksums(txt)
        plat = {"win": "win", "mac": "darwin", "linux": "linux"}[os_key()]
        arch = cpu_arch()
        ext = "zip" if IS_WIN else "tar.xz"
        cand = [n for n in sums if re.fullmatch(rf"node-v{NODE_MAJOR}\.[\d.]+-{plat}-{arch}\.{ext}", n)]
        if not cand:
            raise FriendlyError(f"No Node {NODE_MAJOR} build for {plat}-{arch}.")
        fn = cand[0]
        arc = download(f"https://nodejs.org/dist/latest-v{NODE_MAJOR}.x/{fn}", DOWNLOADS / fn, sha256=sums[fn], label=fn, log=log)
        if node_dir().exists():
            shutil.rmtree(node_dir(), ignore_errors=True)
        extract_archive(arc, node_dir(), strip_top=True)
    elif name == "ffmpeg":
        if IS_WIN:
            urls = ["https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip",
                    "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip"]
        elif IS_MAC:
            raise FriendlyError("On macOS please install ffmpeg with Homebrew (brew install ffmpeg); I will use the system one.")
        else:
            urls = ["https://johnvansickle.com/ffmpeg/releases/ffmpeg-release-amd64-static.tar.xz"]
        last = None
        for u in urls:
            try:
                arc = download(u, DOWNLOADS / u.split("/")[-1], label="ffmpeg", log=log)
                tmp = RUNTIME / "ffmpeg_extract"
                if tmp.exists():
                    shutil.rmtree(tmp, ignore_errors=True)
                extract_archive(arc, tmp)
                ffdir = ffmpeg_dir()
                ffdir.mkdir(parents=True, exist_ok=True)
                for f in tmp.rglob("*"):
                    if f.is_file() and f.name in (exe("ffmpeg"), exe("ffprobe")):
                        shutil.copy2(f, ffdir / f.name)
                shutil.rmtree(tmp, ignore_errors=True)
                if (ffdir / exe("ffmpeg")).exists():
                    return
            except Exception as ex:  # try the next mirror
                last = ex
                log.warn(f"ffmpeg mirror failed: {ex}")
        raise FriendlyError(f"Could not download ffmpeg ({last}).")
    elif name == "npm_deps":
        for attempt in (1, 2):
            rc = run_streaming([node_exe(), npm_cli(), "install", "--no-audit", "--no-fund", "--loglevel=error"], cwd=ENGINE, env=env, log=log, console=True)
            if rc == 0:
                break
            log.warn("npm install failed, retrying once ...")
        else:
            raise FriendlyError("npm install failed.", "Internet / antivirus / disk space problem. Run START_HERE again to retry.")
    elif name == "browser":
        js = "import('@remotion/renderer').then(m=>m.ensureBrowser()).then(()=>console.log('browser ok')).catch(e=>{console.error(e);process.exit(1)})"
        rc = run_streaming([node_exe(), "-e", js], cwd=ENGINE, env=env, log=log, console=True)
        if rc:
            raise FriendlyError("Could not download the render browser (Chrome Headless Shell).")
    elif name == "kenney":
        if not cfg.get("kenney", True):
            return
        out = ENGINE / "public" / "kenney"
        out.mkdir(parents=True, exist_ok=True)
        got = 0
        for slug in KENNEY_PAGES:
            try:
                html = http_get_text(f"https://kenney.nl/assets/{slug}")
                links = re.findall(r'https://kenney\.nl/media/pages/assets/[^"\']+?\.zip', html)
                if not links:
                    raise RuntimeError("no zip link found")
                arc = download(links[0], DOWNLOADS / f"kenney_{slug}.zip", label=slug, log=log)
                tmp = RUNTIME / "kenney_extract"
                if tmp.exists():
                    shutil.rmtree(tmp, ignore_errors=True)
                extract_archive(arc, tmp)
                for f in tmp.rglob("*.glb"):
                    if f.stem in KENNEY_WANT:
                        shutil.copy2(f, out / f.name)
                        got += 1
                shutil.rmtree(tmp, ignore_errors=True)
            except Exception as ex:
                log.warn(f"Kenney kit '{slug}' skipped ({ex}). Optional props will be missing; everything else works.")
        if not got:
            (out / ".none").write_text("no kenney models available")
    elif name == "whisper":
        model = cfg.get("whisper_model", "small.en")
        code = f"from faster_whisper import WhisperModel;WhisperModel('{model}',device='cpu',compute_type='int8',download_root=r'{MODELS}');print('whisper ok')"
        rc = run_streaming([venv_python(), "-c", code], env=env, log=log, console=True)
        if rc:
            raise FriendlyError("Could not download the speech model.")


# ------------------------------------------------------------------ driver
def ensure_all(log, only=None, force=(), check_only=False):
    """Verify every component; install the missing ones. Returns True when everything needed is ready."""
    env = build_env()
    state = load_state()
    comps = state.setdefault("components", {})
    ok_all = True
    log.say("Checking installed components ...")
    for name in (only or COMPONENTS):
        t0 = time.time()
        good, detail = verify(name, env)
        stamp = comps.get(name, {})
        stale = good and stamp.get("hash") not in (None, _hash(name))
        if name == "kenney" and not good and (ENGINE / "public" / "kenney" / ".none").exists():
            good, detail = True, "none available (optional)"
        if good and not stale and name not in force:
            log.say(f"[OK] {name:<12} {detail}")
            comps[name] = {**stamp, "hash": _hash(name), "verified_at": now_iso()}
            continue
        if check_only:
            log.say(f"[--] {name:<12} needs install ({detail})")
            ok_all = False
            continue
        log.say(f"[..] {name:<12} installing ({'stale' if stale else 'forced' if name in force else detail}) ...")
        try:
            install(name, env, log)
            good, detail = verify(name, env)
        except FriendlyError as ex:
            if name == "kenney":
                log.warn(str(ex))
                continue
            raise
        if not good and name != "kenney":
            raise FriendlyError(f"{name} installed but failed its check ({detail}).", "Run START_HERE again; if it repeats, send output/LAST_ERROR_REPORT.txt to Claude.")
        comps[name] = {"hash": _hash(name), "verified_at": now_iso(), "detail": detail}
        log.say(f"[OK] {name:<12} {detail}  ({time.time() - t0:.0f}s)")
        save_state(state)
    save_state(state)
    return ok_all
