import re, sys
p = sys.argv[1] if len(sys.argv) > 1 else "app/engine/scripts/render_episode.mjs"
s = open(p, encoding="utf-8").read()
if "NVENC mode" in s:
    print("already patched"); sys.exit(0)
s = s.replace('import { renderMedia, renderStill, selectComposition } from "@remotion/renderer";',
              'import { renderMedia, renderFrames, renderStill, selectComposition } from "@remotion/renderer";\nimport { spawnSync } from "node:child_process";', 1)
block = r'''  // ---- optional NVENC mode: Chrome saves JPEG frames, the system ffmpeg encodes on the GPU (turn on with: touch /content/shorts/NVENC_ON)
  const nvOn = process.platform === "linux" && (process.env.SHORTS_NVENC === "1" || fs.existsSync(path.resolve(ROOT, "..", "..", "NVENC_ON")));
  if (nvOn) {
    const outFile = path.resolve(args.out || "out.mp4");
    const framesDir = path.join(path.dirname(outFile), "nvenc_frames");
    const nvArgs = ["-c:v", "h264_nvenc", "-preset", "p5", "-tune", "hq", "-rc", "vbr", "-cq", "19", "-b:v", "0", "-maxrate", "50M", "-bufsize", "100M"];
    try {
      const probe = spawnSync("ffmpeg", ["-hide_banner", "-f", "lavfi", "-i", "testsrc=size=1080x1920:rate=30", "-t", "0.5", ...nvArgs, "-pix_fmt", "yuv420p", "-f", "null", "-"], { encoding: "utf8" });
      if (probe.status !== 0) throw new Error("GPU encoder test failed: " + String(probe.stderr || "").trim().split("\n").pop());
      fs.rmSync(framesDir, { recursive: true, force: true });
      info("NVENC mode: saving frames, then encoding on the GPU");
      let nl = -1;
      await renderFrames({
        composition: comp, serveUrl, inputProps, outputDir: framesDir, imageFormat: "jpeg", jpegQuality: 96, concurrency, scale, chromiumOptions,
        timeoutInMilliseconds: 240000, muted: true, onStart: () => {}, ...(frameRange ? { frameRange } : {}),
        onFrameUpdate: (n) => { if (n - nl >= 10 || n === total) { nl = n; console.log(`PROGRESS ${n}/${total}`); } },
      });
      const files = fs.readdirSync(framesDir).filter((f) => /^element-\d+\.jpe?g$/.test(f)).sort();
      if (!files.length) throw new Error("no frames were written");
      const m = files[0].match(/^element-(\d+)\.(jpe?g)$/);
      info(`frames saved (${files.length}); encoding on the GPU`);
      const enc = spawnSync("ffmpeg", ["-y", "-hide_banner", "-loglevel", "error", "-framerate", String(comp.fps), "-start_number", String(parseInt(m[1], 10)),
        "-i", path.join(framesDir, `element-%0${m[1].length}d.${m[2]}`),
        "-vf", "scale=in_range=pc:out_range=tv:out_color_matrix=bt709,format=yuv420p", ...nvArgs,
        "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv", "-movflags", "+faststart", outFile], { encoding: "utf8" });
      if (enc.status !== 0) throw new Error("GPU encode failed: " + String(enc.stderr || "").trim().split("\n").pop());
      fs.rmSync(framesDir, { recursive: true, force: true });
      console.log("PROGRESS " + total + "/" + total);
      console.log("DONE");
      return;
    } catch (e) {
      info(`NVENC mode failed (${String(e && e.message ? e.message : e).split("\n")[0].slice(0, 200)}); using the normal encoder`);
      fs.rmSync(framesDir, { recursive: true, force: true });
    }
  }
'''
key = "  const attempts = concurrency > 1 ? [concurrency, 1] : [1];\n"
assert key in s, "anchor not found"
s = s.replace(key, block + key, 1)
open(p, "w", encoding="utf-8").write(s)
print("patched")
