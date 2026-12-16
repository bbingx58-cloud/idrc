#!/usr/bin/env python3
"""Finds the best WebGL mode for Remotion's Chrome on this machine and stores it in config.json (gl_detected).
Prefers a real GPU (T4); falls back to software (swangle)."""
import os, re, subprocess, sys, tempfile
N = os.cpu_count() or 2
TABS = str(min(8, N if N >= 4 else 2))   # 2 cores: 2 tabs (more tabs only share the same CPU); many cores: one tab per core
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
import common as C

MODES = [  # same chrome flags Remotion uses for each --gl value
    ("angle-egl", ["--use-gl=angle", "--use-angle=gl-egl"]),
    ("egl", ["--use-gl=egl"]),
    ("vulkan", ["--use-angle=vulkan", "--use-vulkan=native", "--disable-vulkan-fallback-to-gl-for-testing"]),
    ("angle", ["--use-gl=angle"]),
    ("swangle", ["--use-gl=angle", "--use-angle=swiftshader"]),
]
SOFT = re.compile(r"swiftshader|llvmpipe|softpipe|software|lavapipe", re.I)
HTML = """<body><script>
const c=document.createElement('canvas');const g=c.getContext('webgl2')||c.getContext('webgl');let r='NOGL';
if(g){const e=g.getExtension('WEBGL_debug_renderer_info');r=e?g.getParameter(e.UNMASKED_RENDERER_WEBGL):g.getParameter(g.RENDERER);}
document.body.innerText='GLRESULT['+r+']';</script></body>"""


def probe(hs, flags, page):
    cmd = [str(hs), "--no-sandbox", "--headless", "--disable-dev-shm-usage", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist",
           "--virtual-time-budget=4000", "--dump-dom"] + flags + [page.as_uri()]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=45, env=C.build_env())
    except Exception as e:
        return None, str(e)
    m = re.search(r"GLRESULT\[(.*?)\]", r.stdout or "")
    return (m.group(1) if m else None), (r.stderr or "")[-200:]


def main():
    hs = C.find_headless_shell()
    if not hs:
        print("[gl] render browser not found; keeping default")
        return 0
    page = Path(tempfile.mkdtemp()) / "gl.html"
    page.write_text(HTML)
    best_soft = None
    for name, flags in MODES:
        r, err = probe(hs, flags, page)
        print(f"[gl] {name:<10} -> {r or 'failed'}", flush=True)
        if not r or r == "NOGL":
            continue
        if not SOFT.search(r):
            cfg = {"gl_detected": name, "concurrency": TABS}
            C.save_config(cfg)
            print(f"[gl] USING GPU MODE '{name}' ({r})")
            return 0
        best_soft = best_soft or name
    C.save_config({"gl_detected": best_soft or "swangle", "concurrency": TABS})
    print(f"[gl] no GPU WebGL available in this runtime -> software mode '{best_soft or 'swangle'}' (renders on CPU, slower)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
