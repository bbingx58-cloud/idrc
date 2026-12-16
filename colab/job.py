#!/usr/bin/env python3
"""Runs ONE video job (called by server.py with the venv python). Prints @@DONE / @@ERROR lines for the web UI."""
import sys, os
from pathlib import Path
APP = Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP)); sys.path.insert(0, str(APP / "audio"))
import common as C
from common import FriendlyError, Log


def main():
    zip_path, quality = sys.argv[1], (sys.argv[2] if len(sys.argv) > 2 else "1080")
    C.setup_console(); C.apply_env()
    if len(sys.argv) > 3 and sys.argv[3].isdigit():
        C.save_config({"concurrency": sys.argv[3]})
    log = Log("job")
    try:
        import pipeline
        out = pipeline.run(Path(zip_path), quality, log)
        print(f"@@DONE {out}", flush=True)
        return 0
    except FriendlyError as ex:
        msg = str(ex) + ((" - " + ex.hint) if ex.hint else "")
        err = ex
    except Exception as ex:
        msg, err = f"Unexpected error: {ex}", ex
    try:
        import processor as P
        P.error_report(log, err)
    except Exception:
        pass
    print(f"@@ERROR {msg}", flush=True)
    return 1


if __name__ == "__main__":
    sys.exit(main())
