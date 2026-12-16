#!/usr/bin/env python3
"""Starts the web UI + a free Cloudflare tunnel and prints the public link. Keep this cell running."""
import os, re, secrets, stat, subprocess, sys, threading, time, urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PORT = 8000
KEY = secrets.token_urlsafe(9)
os.environ["SHORTS_KEY"] = KEY
Path("/tmp/shorts_key").write_text(KEY)
CF = Path("/tmp/cloudflared")


def get_cloudflared():
    if CF.exists():
        return
    print("downloading cloudflared ...", flush=True)
    urllib.request.urlretrieve("https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64", CF)
    CF.chmod(CF.stat().st_mode | stat.S_IEXEC)


def start_tunnel():
    p = subprocess.Popen([str(CF), "tunnel", "--url", f"http://127.0.0.1:{PORT}", "--no-autoupdate", "--protocol", "http2"],
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    url, t0 = None, time.time()
    for line in p.stdout:
        m = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", line)
        if m:
            url = m.group(0)
            break
        if time.time() - t0 > 60:
            break
    threading.Thread(target=lambda: [None for _ in p.stdout], daemon=True).start()   # keep draining its output
    return p, url


def banner(url):
    link = f"{url}/?key={KEY}"
    print("\n" + "=" * 64)
    print("  OPEN THIS LINK IN YOUR BROWSER:\n")
    print("  " + link)
    print("\n  (keep this cell running; the link only works while it runs)")
    print("=" * 64 + "\n", flush=True)


def main():
    sys.path.insert(0, str(HERE))
    import server
    threading.Thread(target=server.run, args=(PORT,), daemon=True).start()
    time.sleep(1.5)
    get_cloudflared()
    p, url = None, None
    for _ in range(4):
        p, url = start_tunnel()
        if url:
            break
        p.kill()
        print("tunnel did not start, retrying ...", flush=True)
    if not url:
        print("Could not open a public link. Run this cell again.")
        return 1
    banner(url)
    while True:
        time.sleep(15)
        if p.poll() is not None:
            print("tunnel dropped, reconnecting ...", flush=True)
            p, url = start_tunnel()
            if url:
                banner(url)


if __name__ == "__main__":
    sys.exit(main() or 0)
