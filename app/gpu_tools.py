"""GPU detection, Remotion concurrency recommendation and the opt-in Windows GPU preference (stdlib only)."""
import json
import os
import re
import subprocess

from common import IS_WIN, IS_MAC, ROOT, load_config, save_config

REG_KEY = r"Software\Microsoft\DirectX\UserGpuPreferences"
SOFTWARE_RE = re.compile(r"swiftshader|llvmpipe|softpipe|basic render|software|microsoft basic|lavapipe", re.I)


def _run(cmd, timeout=20):
    try:
        kw = {"creationflags": 0x08000000} if IS_WIN else {}
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, **kw)
        return r.stdout if r.returncode == 0 else ""
    except Exception:
        return ""


def classify(name, vram_mb=0):
    """-> 'discrete' | 'integrated' | 'software' | 'unknown'"""
    n = (name or "").lower()
    if not n:
        return "unknown"
    if "basic render" in n or "swiftshader" in n or "llvmpipe" in n or "microsoft basic" in n:
        return "software"
    if "nvidia" in n or "geforce" in n or "quadro" in n or "rtx" in n or "gtx" in n or "tesla" in n:
        return "discrete"
    if "amd" in n or "radeon" in n or "ati " in n:
        if re.search(r"radeon\s*(rx|pro|r9|r7 \d{3}\b|hd)|\brx\s?\d{3,4}|radeon vii|firepro|instinct", n):
            return "discrete"
        return "integrated"          # "AMD Radeon(TM) Graphics", "Radeon 780M", Vega, ...
    if "intel" in n:
        if re.search(r"arc\(tm\)\s*[ab]\d{3}|arc\s*[ab]\d{3}|arc pro", n):
            return "discrete"
        return "integrated"
    if "apple" in n:
        return "integrated"
    if vram_mb and vram_mb >= 3000:
        return "discrete"
    return "unknown"


def _parse_nvidia_smi():
    out = _run(["nvidia-smi", "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader,nounits"])
    gpus = []
    for ln in out.splitlines():
        p = [x.strip() for x in ln.split(",")]
        if len(p) >= 3 and p[0]:
            try:
                vram = int(float(p[1]))
            except ValueError:
                vram = 0
            gpus.append({"name": p[0], "vendor": "NVIDIA", "vram_mb": vram, "driver": p[2], "source": "nvidia-smi"})
    return gpus


def _parse_windows_wmi():
    ps = ("Get-CimInstance Win32_VideoController | Select-Object Name,AdapterRAM,DriverVersion | "
          "ConvertTo-Json -Compress")
    out = _run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", ps], 30)
    gpus = []
    try:
        data = json.loads(out) if out.strip() else []
    except ValueError:
        data = []
    if isinstance(data, dict):
        data = [data]
    for d in data:
        name = (d.get("Name") or "").strip()
        if not name:
            continue
        ram = d.get("AdapterRAM") or 0
        try:
            vram = int(ram / (1024 * 1024)) if ram and ram > 0 else 0
        except Exception:
            vram = 0
        gpus.append({"name": name, "vendor": _vendor(name), "vram_mb": vram, "driver": str(d.get("DriverVersion") or ""), "source": "wmi"})
    if not gpus:  # old systems without Get-CimInstance
        out = _run(["wmic", "path", "win32_VideoController", "get", "name"], 20)
        for ln in out.splitlines()[1:]:
            if ln.strip():
                gpus.append({"name": ln.strip(), "vendor": _vendor(ln), "vram_mb": 0, "driver": "", "source": "wmic"})
    return gpus


def _parse_lspci():
    out = _run(["lspci", "-mm"])
    gpus = []
    for ln in out.splitlines():
        if re.search(r"VGA|3D controller|Display controller", ln):
            q = re.findall(r'"([^"]*)"', ln)
            name = " ".join(q[1:3]) if len(q) >= 3 else ln
            gpus.append({"name": name.strip(), "vendor": _vendor(name), "vram_mb": 0, "driver": "", "source": "lspci"})
    return gpus


def _parse_mac():
    out = _run(["system_profiler", "SPDisplaysDataType"], 30)
    return [{"name": m.strip(), "vendor": _vendor(m), "vram_mb": 0, "driver": "", "source": "system_profiler"}
            for m in re.findall(r"Chipset Model:\s*(.+)", out)]


def _vendor(name):
    n = name.lower()
    for key, v in (("nvidia", "NVIDIA"), ("geforce", "NVIDIA"), ("amd", "AMD"), ("radeon", "AMD"), ("intel", "Intel"), ("apple", "Apple")):
        if key in n:
            return v
    return "Unknown"


def detect_gpus():
    """List of dicts {name, vendor, vram_mb, driver, kind, source}.  Never raises."""
    gpus = []
    try:
        nv = _parse_nvidia_smi()
        if IS_WIN:
            gpus = _parse_windows_wmi()
            # nvidia-smi has accurate VRAM (WMI AdapterRAM caps at 4 GB): merge
            for g in gpus:
                for n in nv:
                    if g["vendor"] == "NVIDIA" and (n["name"].lower() in g["name"].lower() or g["name"].lower() in n["name"].lower()):
                        g["vram_mb"], g["driver"], g["source"] = n["vram_mb"], n["driver"], "nvidia-smi+wmi"
            if not gpus:
                gpus = nv
        elif IS_MAC:
            gpus = _parse_mac()
        else:
            gpus = nv or _parse_lspci()
            if nv:
                gpus += [g for g in _parse_lspci() if g["vendor"] != "NVIDIA"]
    except Exception:
        gpus = []
    for g in gpus:
        g["kind"] = classify(g["name"], g.get("vram_mb", 0))
    return gpus


def recommend_concurrency(gpus, cpu_count=None):
    """GPU-bound: dGPU 3, iGPU 2, unknown/software 1; never more than cpu_count/2 (min 1)."""
    cpu_count = cpu_count or os.cpu_count() or 2
    kinds = [g.get("kind") for g in gpus]
    if "discrete" in kinds:
        n = 3
    elif "integrated" in kinds:
        n = 2
    else:
        n = 1
    return max(1, min(n, cpu_count // 2))


def resolve_concurrency(cfg, gpus, cpu_count=None):
    v = cfg.get("concurrency", "auto")
    if isinstance(v, int) and v >= 1:
        return v
    if isinstance(v, str) and v.strip().isdigit() and int(v) >= 1:
        return int(v)
    return recommend_concurrency(gpus, cpu_count)


def is_software_renderer(text):
    return bool(text and SOFTWARE_RE.search(text))


def summary_lines(gpus, concurrency):
    if not gpus:
        return ["GPU: none detected (rendering will be slow; see README, troubleshooting #2)",
                f"Render concurrency: {concurrency}"]
    lines = []
    for g in gpus:
        vram = f", {g['vram_mb'] / 1024:.0f} GB" if g.get("vram_mb") else ""
        lines.append(f"GPU: {g['name']} ({g.get('kind', 'unknown')}{vram})")
    lines.append(f"Render concurrency: {concurrency} (GPU-bound setting; change in config.json)")
    if len([g for g in gpus if g.get("kind") == "discrete"]) and len([g for g in gpus if g.get("kind") == "integrated"]):
        lines.append("Hybrid laptop detected: the high-performance GPU preference (asked once) makes rendering use the dedicated GPU.")
    return lines


# ----------------------------------------------------------------------------- Windows GPU preference (opt-in)
def _winreg():
    if not IS_WIN:
        return None
    import winreg
    return winreg


def set_gpu_pref(exe_path, level=2):
    """HKCU\\Software\\Microsoft\\DirectX\\UserGpuPreferences[exe] = 'GpuPreference=2;'  (2 = high performance)."""
    wr = _winreg()
    if not wr:
        return False
    with wr.CreateKey(wr.HKEY_CURRENT_USER, REG_KEY) as k:
        wr.SetValueEx(k, str(exe_path), 0, wr.REG_SZ, f"GpuPreference={level};")
    return True


def list_gpu_prefs():
    wr = _winreg()
    out = {}
    if not wr:
        return out
    try:
        with wr.OpenKey(wr.HKEY_CURRENT_USER, REG_KEY) as k:
            i = 0
            while True:
                try:
                    name, val, _t = wr.EnumValue(k, i)
                except OSError:
                    break
                out[name] = val
                i += 1
    except OSError:
        pass
    return out


def cleanup_gpu_pref(extra_paths=()):
    """Remove every UserGpuPreferences value we created (stored paths + any value inside this folder).
    Returns list of removed value names."""
    cfg = load_config()
    removed = []
    wr = _winreg()
    if wr:
        names = set(cfg.get("gpu_pref_paths") or []) | set(map(str, extra_paths))
        root = os.path.normcase(str(ROOT))
        for name in list(list_gpu_prefs()):
            if os.path.normcase(name).startswith(root) and name.lower().endswith("chrome-headless-shell.exe"):
                names.add(name)
        try:
            with wr.OpenKey(wr.HKEY_CURRENT_USER, REG_KEY, 0, wr.KEY_SET_VALUE) as k:
                for n in names:
                    try:
                        wr.DeleteValue(k, n)
                        removed.append(n)
                    except OSError:
                        pass
        except OSError:
            pass
    cfg["gpu_pref_paths"] = []
    cfg["gpu_pref_enabled"] = False
    save_config(cfg)
    return removed


def ask_gpu_pref(gpus, headless_exe, ask_fn=input, say=print):
    """Ask once (Windows + hybrid/dGPU machines).  Stores the answer in config.json."""
    cfg = load_config()
    if not IS_WIN or cfg.get("gpu_pref_asked") or not headless_exe:
        return cfg
    kinds = {g.get("kind") for g in gpus}
    if "discrete" not in kinds:
        return cfg                      # nothing to switch to; do not bother the user
    say("")
    say("Laptops with two graphics chips often render on the slow one. I can ask Windows to use the")
    say("high-performance GPU for the video renderer (a per-user setting for ONE program inside this")
    say("folder; UNINSTALL.bat removes it again). Same as Settings > Display > Graphics.")
    try:
        ans = ask_fn("Use the high-performance GPU? [Y/n]: ").strip().lower()
    except EOFError:
        ans = "n"
    enable = ans in ("", "y", "yes")
    cfg["gpu_pref_asked"] = True
    cfg["gpu_pref_enabled"] = enable
    if enable:
        try:
            set_gpu_pref(headless_exe)
            cfg["gpu_pref_paths"] = sorted(set(cfg.get("gpu_pref_paths") or []) | {str(headless_exe)})
            say("[OK] GPU preference set.")
        except Exception as e:  # registry blocked by policy etc.
            cfg["gpu_pref_enabled"] = False
            say(f"[!!] Could not set the preference ({e}). Rendering still works.")
    save_config(cfg)
    return cfg
