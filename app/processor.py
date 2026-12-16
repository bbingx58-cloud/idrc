#!/usr/bin/env python3
"""Shorts Processor - main program. Run through START_HERE.bat / start.sh (they prepare Python first)."""
import argparse, os, shutil, sys, traceback
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "audio"))
import common as C
from common import FriendlyError, Log


def clean_path(s):
    s = s.strip().strip('"').strip("'")
    return os.path.expanduser(s)


def ask_zip(log):
    C.INPUT.mkdir(exist_ok=True)
    zips = sorted(C.INPUT.glob("*.zip"), key=lambda p: p.stat().st_mtime, reverse=True)
    log.say("")
    log.say("Give me the INFO ZIP (the one Claude made for you).")
    log.say("  - drag the zip file into this window and press Enter, or paste its path")
    if zips:
        log.say(f"  - or just press Enter to use the newest one in the input folder: {zips[0].name}")
    else:
        log.say("  - tip: you can also drop zips into the 'input' folder")
    log.say("  - type q to quit")
    while True:
        a = input("> ").strip()
        if a.lower() in ("q", "quit", "exit"):
            return None
        if not a and zips:
            return zips[0]
        p = Path(clean_path(a))
        if p.is_file() and p.suffix.lower() == ".zip":
            return p
        log.say("I cannot find a .zip at that path. Try dragging the file in again.")


def ask_quality(log, cfg):
    q = cfg.get("quality", "ask")
    if q in ("final", "preview", "1080"):
        return q
    log.say("")
    log.say("Quality?  [1] 1080p HD (recommended: sharp, plays everywhere)   [2] Extra sharp 1440p (heavy; some older players struggle)   [3] Quick preview (tiny, to check timing)")
    a = input("> ").strip()
    return {"2": "final", "3": "preview"}.get(a, "1080")


def error_report(log, ex):
    C.OUTPUT.mkdir(exist_ok=True)
    p = C.OUTPUT / "LAST_ERROR_REPORT.txt"
    lines = ["SHORTS PROCESSOR ERROR REPORT - send this file to Claude", ""]
    lines += [f"Error: {ex}"]
    if isinstance(ex, FriendlyError) and getattr(ex, "hint", None):
        lines += [f"Hint: {ex.hint}"]
    lines += ["", "--- system ---"] + C.system_info_lines() + ["", "--- last log lines ---"] + list(log.recent)[-150:]
    if not isinstance(ex, FriendlyError):
        lines += ["", "--- traceback ---", traceback.format_exc()]
    p.write_text("\n".join(lines), encoding="utf-8")
    return p


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("zip", nargs="?")
    ap.add_argument("--check", action="store_true", help="only verify the installation")
    ap.add_argument("--setup-only", action="store_true")
    ap.add_argument("--reinstall", nargs="*", help="force re-install of components (all if none given)")
    ap.add_argument("--info", action="store_true")
    ap.add_argument("--quality", choices=["final", "1080", "preview"])
    ap.add_argument("--cleanup-gpu-pref", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    C.setup_console()
    log = Log("processor")
    C.apply_env()
    try:
        from gpu_tools import detect_gpus, summary_lines, cleanup_gpu_pref, resolve_concurrency
        if a.cleanup_gpu_pref:
            cleanup_gpu_pref(C.load_config().get("gpu_pref_paths", []))
            log.say("GPU preference entries removed.")
            return 0
        import setup_runtime as S
        log.say("=== Shorts Processor ===")
        if a.info:
            for l in C.system_info_lines():
                log.say(l)
            for l in summary_lines(detect_gpus(), resolve_concurrency(C.load_config(), detect_gpus())):
                log.say(l)
            return 0
        force = S.COMPONENTS if a.reinstall == [] else (a.reinstall or [])
        S.ensure_all(log, force=force, check_only=a.check)
        if a.check:
            return 0
        gpus = detect_gpus()
        cfg = C.load_config()
        for l in summary_lines(gpus, resolve_concurrency(cfg, gpus)):
            log.say(l)
        if C.IS_WIN and not cfg.get("gpu_pref_asked"):
            from gpu_tools import ask_gpu_pref
            hs = C.find_headless_shell()
            if hs:
                ask_gpu_pref(gpus, hs, ask_fn=input, say=log.say)
        if a.setup_only:
            log.ok("Everything is installed. Next time this starts in seconds.")
            return 0
        if a.selftest:
            rc = C.run_streaming([C.node_exe(), "scripts/render_episode.mjs", "--selftest"], cwd=C.ENGINE, env=C.build_env(), log=log, console=True)
            return rc
        import pipeline
        while True:
            z = Path(clean_path(a.zip)) if a.zip else ask_zip(log)
            a.zip = None
            if not z:
                break
            q = a.quality or ask_quality(log, C.load_config())
            try:
                out = pipeline.run(z, q, log)
                log.ok(f"Your video zip is ready:\n   {out}")
                try:
                    if C.IS_WIN:
                        os.startfile(str(C.OUTPUT))
                except Exception:
                    pass
            except FriendlyError as ex:
                log.fail(str(ex))
                if ex.hint:
                    log.say("   " + ex.hint)
                log.say(f"   Report saved: {error_report(log, ex)}")
            log.say("")
            if input("Make another video? (y/n) > ").strip().lower() not in ("y", "yes"):
                break
        return 0
    except FriendlyError as ex:
        log.fail(str(ex))
        if ex.hint:
            log.say("   " + ex.hint)
        log.say(f"   Report saved: {error_report(log, ex)}")
        return 1
    except KeyboardInterrupt:
        log.say("Stopped.")
        return 1
    except Exception as ex:
        log.fail(f"Unexpected error: {ex}")
        log.say(f"   Report saved: {error_report(log, ex)}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
