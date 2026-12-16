"""Shared helpers for the ShortsProcessor installer + pipeline (stdlib only).

Everything lives inside the ShortsProcessor folder.  Paths, env redirection, config/state files,
resumable downloads, archive extraction, streaming subprocess runner, formatting helpers.
"""
import datetime
import hashlib
import json
import os
import platform
import re
import shutil
import socket
import ssl
import subprocess
import sys
import tarfile
import time
import urllib.error
import urllib.request
import zipfile
from collections import deque
from pathlib import Path

IS_WIN = os.name == "nt"
IS_MAC = sys.platform == "darwin"
IS_LINUX = sys.platform.startswith("linux")

APP = Path(__file__).resolve().parent
ROOT = APP.parent
RUNTIME = ROOT / "runtime"
WORK = ROOT / "work"
INPUT = ROOT / "input"
OUTPUT = ROOT / "output"
LOGS = RUNTIME / "logs"
TMP = RUNTIME / "tmp"
MODELS = RUNTIME / "models"
BUNDLE = RUNTIME / "bundle"
DOWNLOADS = RUNTIME / "downloads"
STATE_FILE = RUNTIME / "state.json"
CONFIG_FILE = ROOT / "config.json"
ENGINE = APP / "engine"

DEFAULT_CONFIG = {
    "quality": "ask",            # ask | final | preview | 1080
    "concurrency": "auto",       # auto | integer
    "gl": "auto",                # auto | angle | angle-egl | vulkan | swangle | egl
    "whisper_model": "small.en",
    "kenney": True,              # try to download the optional CC0 Kenney 3D kits
    "gpu_pref_asked": False,     # Windows only: asked about the high-performance GPU preference
    "gpu_pref_enabled": False,
    "gpu_pref_paths": [],        # exe paths we registered (so UNINSTALL can remove them)
    "gl_detected": "",           # filled by the render self-test when gl = auto
}


class FriendlyError(Exception):
    """An error whose message is safe/useful to show to a non-technical user."""

    def __init__(self, message, hint=""):
        super().__init__(message)
        self.hint = hint


# ----------------------------------------------------------------------------- console
def setup_console():
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


class Log:
    """Prints to the console and appends to a log file under runtime/logs/."""

    def __init__(self, name="processor"):
        LOGS.mkdir(parents=True, exist_ok=True)
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        self.path = LOGS / f"{name}_{ts}.log"
        self._fh = open(self.path, "a", encoding="utf-8", errors="replace")
        self._line_open = False
        self.recent = deque(maxlen=400)

    def _file(self, text):
        for ln in str(text).splitlines() or [""]:
            self.recent.append(ln)
            try:
                self._fh.write(ln + "\n")
                self._fh.flush()
            except Exception:
                pass

    def say(self, text="", to_console=True):
        self.end_inline()
        if to_console:
            print(text, flush=True)
        self._file(text)

    def file_only(self, text):
        self._file(text)

    def info(self, t):
        self.say(t)

    def ok(self, t):
        self.say("[OK] " + t)

    def warn(self, t):
        self.say("[!!] " + t)

    def fail(self, t):
        self.say("[XX] " + t)

    def inline(self, text):
        """Overwrite the current console line (progress bars)."""
        try:
            width = shutil.get_terminal_size((100, 20)).columns - 1
        except Exception:
            width = 99
        text = text[:max(20, width)]
        if sys.stdout.isatty():
            sys.stdout.write("\r" + text.ljust(min(width, 110)))
            sys.stdout.flush()
            self._line_open = True

    def end_inline(self):
        if self._line_open:
            sys.stdout.write("\n")
            sys.stdout.flush()
            self._line_open = False

    def close(self):
        self.end_inline()
        try:
            self._fh.close()
        except Exception:
            pass


def progress_bar(frac, width=24):
    frac = max(0.0, min(1.0, frac))
    n = int(round(frac * width))
    return "[" + "#" * n + "-" * (width - n) + "]"


def fmt_bytes(n):
    n = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024


def fmt_eta(seconds):
    """Seconds -> '45s', '3m 05s', '1h 02m'.  None/negative/inf -> '--'."""
    if seconds is None or seconds != seconds or seconds in (float("inf"), float("-inf")) or seconds < 0:
        return "--"
    s = int(round(seconds))
    if s < 60:
        return f"{s}s"
    if s < 3600:
        return f"{s // 60}m {s % 60:02d}s"
    return f"{s // 3600}h {(s % 3600) // 60:02d}m"


def slugify(text, default="episode"):
    s = re.sub(r"[^a-z0-9]+", "_", str(text).lower()).strip("_")
    return s[:60] or default


# ----------------------------------------------------------------------------- json files
def read_json(path, default=None):
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_json_atomic(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, path)


def load_config():
    cfg = dict(DEFAULT_CONFIG)
    user = read_json(CONFIG_FILE, {})
    if isinstance(user, dict):
        cfg.update(user)
    return cfg


def save_config(cfg):
    existing = read_json(CONFIG_FILE, {})
    if not isinstance(existing, dict):
        existing = {}
    existing.update(cfg)
    write_json_atomic(CONFIG_FILE, existing)


def load_state():
    st = read_json(STATE_FILE, {})
    return st if isinstance(st, dict) else {}


def save_state(state):
    write_json_atomic(STATE_FILE, state)


def now_iso():
    return datetime.datetime.now().replace(microsecond=0).isoformat()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def spec_hash(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()[:16]


def file_hash_or_empty(path):
    try:
        return sha256_file(path)[:16]
    except OSError:
        return ""


# ----------------------------------------------------------------------------- platform / paths
def os_key():
    return "win" if IS_WIN else ("mac" if IS_MAC else "linux")


def cpu_arch():
    """'x64' or 'arm64' (of the OS, not of a possibly emulated python)."""
    m = (os.environ.get("PROCESSOR_ARCHITEW6432") or os.environ.get("PROCESSOR_ARCHITECTURE") or platform.machine() or "").lower()
    if m in ("arm64", "aarch64"):
        return "arm64"
    return "x64"


def exe(name):
    return name + (".exe" if IS_WIN else "")


def uv_exe():
    return RUNTIME / "uv" / exe("uv")


def venv_dir():
    return RUNTIME / "venv"


def venv_python():
    return venv_dir() / ("Scripts/python.exe" if IS_WIN else "bin/python")


def node_dir():
    return RUNTIME / "node"


def node_exe():
    return node_dir() / ("node.exe" if IS_WIN else "bin/node")


def npm_cli():
    if IS_WIN:
        return node_dir() / "node_modules" / "npm" / "bin" / "npm-cli.js"
    return node_dir() / "lib" / "node_modules" / "npm" / "bin" / "npm-cli.js"


def ffmpeg_dir():
    return RUNTIME / "ffmpeg"


def ffmpeg_exe():
    p = ffmpeg_dir() / exe("ffmpeg")
    return str(p) if p.exists() else (shutil.which("ffmpeg") or str(p))


def ffprobe_exe():
    p = ffmpeg_dir() / exe("ffprobe")
    return str(p) if p.exists() else (shutil.which("ffprobe") or str(p))


def find_headless_shell():
    """Remotion's Chrome Headless Shell lives under app/engine/node_modules/.remotion/."""
    base = ENGINE / "node_modules" / ".remotion"
    names = {"chrome-headless-shell.exe", "chrome-headless-shell", "headless_shell"}
    if base.is_dir():
        for dirpath, _dirs, files in os.walk(base):
            for f in files:
                if f in names:
                    return Path(dirpath) / f
    return None


def build_env(extra=None):
    """Environment with every cache/temp location redirected into runtime/ and tools on PATH."""
    env = dict(os.environ)
    for d in (TMP, RUNTIME / "npm-cache", RUNTIME / "npm-prefix", RUNTIME / "uv-cache", RUNTIME / "python",
              RUNTIME / "pip-cache", RUNTIME / "hf", MODELS, RUNTIME / "xdg" / "cache", RUNTIME / "xdg" / "data",
              RUNTIME / "xdg" / "config", RUNTIME / "xdg" / "state"):
        try:
            d.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
    env.update({
        "TEMP": str(TMP), "TMP": str(TMP), "TMPDIR": str(TMP),
        "npm_config_cache": str(RUNTIME / "npm-cache"),
        "npm_config_prefix": str(RUNTIME / "npm-prefix"),
        "npm_config_userconfig": str(RUNTIME / "npm-prefix" / "user.npmrc"),
        "npm_config_globalconfig": str(RUNTIME / "npm-prefix" / "global.npmrc"),
        "npm_config_update_notifier": "false", "npm_config_fund": "false", "npm_config_audit": "false",
        "UV_CACHE_DIR": str(RUNTIME / "uv-cache"),
        "UV_PYTHON_INSTALL_DIR": str(RUNTIME / "python"),
        "UV_PYTHON_PREFERENCE": "only-managed",
        "UV_NO_PROGRESS": "1",
        "PIP_CACHE_DIR": str(RUNTIME / "pip-cache"),
        "PIP_DISABLE_PIP_VERSION_CHECK": "1",
        "HF_HOME": str(RUNTIME / "hf"),
        "HF_HUB_DISABLE_TELEMETRY": "1",
        "HF_HUB_DISABLE_SYMLINKS_WARNING": "1",
        "XDG_CACHE_HOME": str(RUNTIME / "xdg" / "cache"),
        "XDG_DATA_HOME": str(RUNTIME / "xdg" / "data"),
        "XDG_CONFIG_HOME": str(RUNTIME / "xdg" / "config"),
        "XDG_STATE_HOME": str(RUNTIME / "xdg" / "state"),
        "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "PYTHONNOUSERSITE": "1",
        "SHORTS_ROOT": str(ROOT), "SHORTS_RUNTIME": str(RUNTIME), "SHORTS_MODELS": str(MODELS),
        "SHORTS_FFMPEG": str(ffmpeg_exe()), "SHORTS_FFPROBE": str(ffprobe_exe()),
        "REMOTION_DISABLE_TELEMETRY": "1",
    })
    if IS_WIN:
        env["USERPROFILE_REAL"] = os.environ.get("USERPROFILE", "")
    extra_path = [str(ffmpeg_dir()), str(node_dir()) if IS_WIN else str(node_dir() / "bin"),
                  str(venv_dir() / ("Scripts" if IS_WIN else "bin")), str(uv_exe().parent)]
    env["PATH"] = os.pathsep.join(extra_path + [env.get("PATH", "")])
    if extra:
        env.update(extra)
    return env


def apply_env():
    os.environ.update(build_env())


def free_disk_gb(path=None):
    try:
        return shutil.disk_usage(str(path or ROOT)).free / 1e9
    except OSError:
        return -1.0


def system_info_lines():
    lines = [f"platform: {platform.platform()}", f"machine: {platform.machine()}",
             f"python: {sys.version.split()[0]} ({sys.executable})", f"cpu_count: {os.cpu_count()}",
             f"root: {ROOT}", f"free_disk_gb: {free_disk_gb():.1f}"]
    try:
        if IS_WIN:
            import ctypes

            class MS(ctypes.Structure):
                _fields_ = [("l", ctypes.c_ulong), ("m", ctypes.c_ulong), ("tp", ctypes.c_ulonglong),
                            ("ap", ctypes.c_ulonglong), ("tpf", ctypes.c_ulonglong), ("apf", ctypes.c_ulonglong),
                            ("tv", ctypes.c_ulonglong), ("av", ctypes.c_ulonglong), ("ae", ctypes.c_ulonglong)]
            ms = MS()
            ms.l = ctypes.sizeof(MS)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms))
            lines.append(f"ram_gb: {ms.tp / 1e9:.1f}")
        elif hasattr(os, "sysconf") and "SC_PHYS_PAGES" in os.sysconf_names:
            lines.append(f"ram_gb: {os.sysconf('SC_PAGE_SIZE') * os.sysconf('SC_PHYS_PAGES') / 1e9:.1f}")
    except Exception:
        pass
    return lines


# ----------------------------------------------------------------------------- network
UA = "ShortsProcessor/1.0 (+installer)"
NET_ERRORS = (urllib.error.URLError, socket.timeout, ConnectionError, ssl.SSLError, TimeoutError, OSError)


def _net_hint():
    return ("Check your internet connection. On a work/school network set the HTTPS_PROXY environment "
            "variable, or try a phone hotspot. Antivirus/firewalls can also block downloads.")


def http_get_text(url, timeout=30, retries=3):
    last = None
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode("utf-8", "replace")
        except NET_ERRORS as e:
            last = e
            time.sleep(1.5 * (i + 1))
    raise FriendlyError(f"Could not reach {url} ({last}).", _net_hint())


def parse_checksums(text):
    """'<sha256>  <name>' lines -> {name: sha}"""
    out = {}
    for ln in text.splitlines():
        m = re.match(r"^([0-9a-fA-F]{64})\s+\*?(.+?)\s*$", ln)
        if m:
            out[m.group(2).strip().split("/")[-1]] = m.group(1).lower()
    return out


def download(url, dest, sha256=None, label=None, retries=4, log=None, timeout=30):
    """Resumable download to `dest` through dest.part.  Verifies sha256 if given.  Returns Path."""
    dest = Path(dest)
    part = dest.with_name(dest.name + ".part")
    dest.parent.mkdir(parents=True, exist_ok=True)
    label = label or dest.name
    if dest.exists() and dest.stat().st_size > 0 and (not sha256 or sha256_file(dest) == sha256.lower()):
        return dest
    last = None
    for attempt in range(1, retries + 1):
        try:
            _fetch_into(url, part, label, log, timeout)
            if sha256:
                got = sha256_file(part)
                if got != sha256.lower():
                    try:
                        part.unlink()
                    except OSError:
                        pass
                    raise FriendlyError(f"Checksum mismatch for {label} (expected {sha256[:12]}.., got {got[:12]}..).",
                                        "The download was corrupted; it will be retried.")
            os.replace(part, dest)
            return dest
        except FriendlyError as e:
            last = e
        except NET_ERRORS + (EOFError,) as e:
            last = e
        except Exception as e:  # http.client.IncompleteRead etc.
            last = e
        if log:
            log.warn(f"Download of {label} failed (attempt {attempt}/{retries}): {last}")
        time.sleep(min(20, 2 * attempt))
    raise FriendlyError(f"Could not download {label} after {retries} tries: {last}", _net_hint())


def _fetch_into(url, part, label, log, timeout):
    existing = part.stat().st_size if part.exists() else 0
    headers = {"User-Agent": UA}
    if existing:
        headers["Range"] = f"bytes={existing}-"
    req = urllib.request.Request(url, headers=headers)
    try:
        resp = urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        if e.code == 416 and existing:  # nothing more to fetch; .part is complete (sha check decides)
            return
        raise
    with resp:
        code = getattr(resp, "status", 200)
        total = None
        cr = resp.headers.get("Content-Range")
        if code == 206 and cr and "/" in cr and cr.split("/")[-1].isdigit():
            total = int(cr.split("/")[-1])
            mode = "ab"
        else:
            cl = resp.headers.get("Content-Length")
            total = int(cl) if cl and cl.isdigit() else None
            mode, existing = "wb", 0
        done = existing
        t0 = time.time()
        last_draw = 0.0
        last_pct_print = -1
        with open(part, mode) as f:
            while True:
                chunk = resp.read(256 * 1024)
                if not chunk:
                    break
                f.write(chunk)
                done += len(chunk)
                now = time.time()
                if now - last_draw > 0.25:
                    last_draw = now
                    speed = (done - existing) / max(now - t0, 0.001)
                    if total:
                        frac = done / total
                        line = f"  {label[:28]:<28} {progress_bar(frac)} {frac * 100:3.0f}% {fmt_bytes(done)}/{fmt_bytes(total)} {fmt_bytes(speed)}/s"
                        pct10 = int(frac * 10)
                    else:
                        line = f"  {label[:28]:<28} {fmt_bytes(done)} {fmt_bytes(speed)}/s"
                        pct10 = int(done / (20 << 20))
                    if log:
                        if sys.stdout.isatty():
                            log.inline(line)
                        elif pct10 != last_pct_print:
                            last_pct_print = pct10
                            log.say(line)
        if total and done < total:
            raise EOFError(f"connection closed early ({done}/{total} bytes)")
    if log:
        log.end_inline()


# ----------------------------------------------------------------------------- archives
def extract_archive(archive, dest, strip_top=False):
    """Extract zip/tar(.xz/.gz) into a temp sibling folder, then rename to `dest` (atomic-ish)."""
    archive, dest = Path(archive), Path(dest)
    tmp = dest.with_name(dest.name + ".extracting")
    if tmp.exists():
        shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    try:
        if archive.suffix.lower() == ".zip":
            with zipfile.ZipFile(archive) as z:
                _check_members([i.filename for i in z.infolist()])
                z.extractall(tmp)
        else:
            with tarfile.open(archive) as t:
                _check_members([m.name for m in t.getmembers()])
                try:
                    t.extractall(tmp, filter="data")
                except TypeError:
                    t.extractall(tmp)
        src = tmp
        if strip_top:
            kids = [k for k in tmp.iterdir()]
            if len(kids) == 1 and kids[0].is_dir():
                src = kids[0]
        if dest.exists():
            shutil.rmtree(dest, ignore_errors=True)
        dest.parent.mkdir(parents=True, exist_ok=True)
        os.replace(src, dest)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return dest


def _check_members(names):
    for n in names:
        p = n.replace("\\", "/")
        if p.startswith("/") or re.match(r"^[A-Za-z]:", p) or ".." in p.split("/"):
            raise FriendlyError(f"Unsafe path inside archive: {n}")


# ----------------------------------------------------------------------------- subprocess
def run_streaming(cmd, cwd=None, env=None, log=None, on_line=None, tail=None, console=False):
    """Run a command, merging stdout/stderr, feeding every line to log file / on_line / tail deque.
    Returns the exit code.  Never raises for non-zero exit; raises FriendlyError if it cannot start."""
    cmd = [str(c) for c in cmd]
    if log:
        log.file_only("$ " + " ".join(cmd))
    kw = {}
    if IS_WIN:
        kw["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    try:
        p = subprocess.Popen(cmd, cwd=str(cwd) if cwd else None, env=env or build_env(), stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **kw)
    except OSError as e:
        raise FriendlyError(f"Could not start {Path(cmd[0]).name}: {e}",
                            "Antivirus software may have quarantined it. Try the reinstall option or whitelist this folder.")
    buf = b""
    while True:
        chunk = p.stdout.read1(65536) if hasattr(p.stdout, "read1") else p.stdout.read(4096)
        if not chunk:
            break
        buf += chunk
        parts = re.split(rb"\r\n|\n|\r", buf)
        buf = parts.pop()
        for raw in parts:
            _emit(raw, log, on_line, tail, console)
    if buf:
        _emit(buf, log, on_line, tail, console)
    return p.wait()


def _emit(raw, log, on_line, tail, console):
    line = raw.decode("utf-8", "replace").rstrip()
    if not line:
        return
    if log:
        log.file_only(line)
    if tail is not None:
        tail.append(line)
    if console:
        print("    " + line, flush=True)
    if on_line:
        on_line(line)


def tail_lines(path, n=150):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return [ln.rstrip("\n") for ln in deque(f, maxlen=n)]
    except OSError:
        return []


def tool_version(cmd, env=None):
    try:
        kw = {"creationflags": 0x08000000} if IS_WIN else {}
        r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True, timeout=30, env=env or build_env(), **kw)
        return (r.stdout or r.stderr).strip().splitlines()[0] if (r.stdout or r.stderr).strip() else ""
    except Exception:
        return ""
