SHORTS PROCESSOR
================
Turns an "info zip" (made by Claude with the Shorts Info Toolkit) into a finished vertical video with voice, music, sound effects AND CAPTIONS.

FIRST TIME
1. Extract this whole zip to a normal folder (not inside another zip, not a read-only place). ~5 GB free disk space is needed.
2. Double-click  START_HERE.bat
   It downloads and installs everything INTO THIS FOLDER (Python, Node, ffmpeg, the render browser, the speech model). The first run takes a while (10-25 min, depends on internet). Nothing is installed anywhere else on your PC.
3. When it asks, drag your info zip into the window (or drop it in the 'input' folder and press Enter), choose a quality.
4. The finished zip appears in 'output' (video .mp4, thumbnail, post text, QA report).

NEXT TIMES
Double-click START_HERE.bat again. It only checks that everything is there and skips installs (takes seconds).

OPTIONS (type after START_HERE.bat in a cmd window)
  --check          only verify the installation
  --info           show your PC / GPU and the render settings
  --reinstall X    force re-install (X = node, ffmpeg, npm_deps, browser, whisper ... or nothing for all)
  --quality preview|1080|final     (1080 = the default: sharp, plays everywhere. final = 1440p: heavy, some older players struggle)
Settings: config.json  (concurrency = number of parallel render tabs, "auto" uses your GPU; gl = auto)

IF SOMETHING FAILS
Open  output\LAST_ERROR_REPORT.txt  and send it to Claude. Logs are in runtime\logs.

UNINSTALL
Run UNINSTALL.bat, then delete the folder.

WHAT'S NEW IN v2
  * Captions are drawn on every video (big word-timed groups, yellow keywords, a caption on the very first frame). The info zip can choose keywords or turn them off.
  * Number pops, count-up counters, place/year labels and banner cards (the info zip's "overlays").
  * Dancing crowds / characters ("dance").
  * Default output 1080x1920, 30 fps, high bitrate, H.264 level 4.2 (plays on old laptops and phones).
  * Audio peak ceiling lowered so the final true peak stays under -1.0 dBTP.
  * The QA report now also checks: caption on the first frame, caption coverage, black or frozen frames, H.264 level, true peak, bitrate.
  See CHANGELOG_V2.txt.

HONEST NOTE
The sound system and the setup were tested only partly outside a real Windows + GPU PC. If the picture render fails the first time, the error report tells Claude exactly what to fix. Use "--selftest" to test the renderer alone.
