// render_episode.mjs - renders resolved.json to a silent mp4 with Remotion (GPU via Chrome ANGLE).
//   node scripts/render_episode.mjs --resolved R.json --out silent.mp4 [--quality 2k|1080|preview] [--concurrency N] [--gl angle]
//        [--range a-b] [--stills 10,200,400] [--bundle-dir DIR] [--selftest]
// Prints machine-readable lines:  INFO ..., PROGRESS done/total, ERROR ..., DONE
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { bundle } from "@remotion/bundler";
import { renderMedia, renderFrames, renderStill, selectComposition } from "@remotion/renderer";
import { spawnSync } from "node:child_process";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, "..");
const args = {};
for (let i = 2; i < process.argv.length; i++) {
  const a = process.argv[i];
  if (a.startsWith("--")) { const k = a.slice(2); const v = process.argv[i + 1] && !process.argv[i + 1].startsWith("--") ? process.argv[++i] : true; args[k] = v; }
}
const SCALE = { "2k": 4 / 3, "1080": 1, preview: 0.5 };
const q = args.quality || "2k";
const scale = SCALE[q] ?? 1;
const gl = !args.gl || args.gl === "auto" ? "angle" : String(args.gl);
const concurrency = args.concurrency ? Math.max(1, parseInt(args.concurrency, 10)) : 2;
const chromiumOptions = { gl, enableMultiProcessOnLinux: true };
const info = (m) => console.log("INFO " + m);
import os from "node:os";
import { syncBuiltinESMExports } from "node:module";
// Remotion refuses more tabs than CPU cores. When the CPU is not the limit (GPU machines with few cores) allow more (Linux only).
if (process.platform === "linux" && concurrency > os.cpus().length) {
  const n = concurrency, real = os.cpus();
  os.cpus = () => Array.from({ length: n }, (_, i) => real[i % real.length]);
  syncBuiltinESMExports(); // Remotion imports { cpus } by name: make the patched version visible to it
  fs.mkdirSync("/tmp/fakebin", { recursive: true });
  fs.writeFileSync("/tmp/fakebin/nproc", `#!/bin/sh\necho ${n}\n`, { mode: 0o755 });
  process.env.PATH = "/tmp/fakebin:" + process.env.PATH;
  console.log(`INFO allowing ${n} browser tabs on ${real.length} cores`);
}

const main = async () => {
  const bundleDir = path.resolve(args["bundle-dir"] || path.join(ROOT, "..", "..", "runtime", "bundle"));
  fs.mkdirSync(bundleDir, { recursive: true });
  info(`bundling (gl=${gl}, scale=${scale.toFixed(3)}, concurrency=${concurrency})`);
  const serveUrl = await bundle({ entryPoint: path.join(ROOT, "src", "index.ts"), outDir: bundleDir, publicDir: path.join(ROOT, "public"), onProgress: () => {} });
  info("bundle ready");

  if (args.selftest) {
    const comp = await selectComposition({ serveUrl, id: "episode", chromiumOptions, timeoutInMilliseconds: 120000 });
    const out = path.join(bundleDir, "selftest.png");
    await renderStill({ composition: comp, serveUrl, output: out, frame: 0, chromiumOptions, scale: 0.5, timeoutInMilliseconds: 180000 });
    const size = fs.statSync(out).size;
    if (size < 8000) throw new Error(`selftest picture looks empty (${size} bytes). The GPU / browser may not work.`);
    console.log(`SELFTEST OK (${size} bytes) -> ${out}`);
    return;
  }

  if (!args.resolved) throw new Error("--resolved is required");
  const resolved = JSON.parse(fs.readFileSync(args.resolved, "utf8"));
  const kdir = path.join(ROOT, "public", "kenney");
  const kenney = fs.existsSync(kdir) ? fs.readdirSync(kdir).filter((f) => f.endsWith(".glb")).map((f) => f.slice(0, -4)) : [];
  info(`kenney models available: ${kenney.length}`);
  const inputProps = { resolved, kenney };
  const comp = await selectComposition({ serveUrl, id: "episode", inputProps, chromiumOptions, timeoutInMilliseconds: 180000 });
  info(`composition ${comp.width}x${comp.height} ${comp.durationInFrames} frames`);

  if (args.stills) {
    const dir = path.resolve(args.out || "stills");
    fs.mkdirSync(dir, { recursive: true });
    for (const f of String(args.stills).split(",").map((x) => parseInt(x, 10))) {
      await renderStill({ composition: comp, serveUrl, inputProps, output: path.join(dir, `frame_${String(f).padStart(5, "0")}.png`), frame: f, chromiumOptions, scale, timeoutInMilliseconds: 180000 });
      info(`still ${f}`);
    }
    console.log("DONE");
    return;
  }

  let frameRange = null;
  if (args.range) { const [a, b] = String(args.range).split("-").map((x) => parseInt(x, 10)); frameRange = [a, b]; }
  const total = frameRange ? frameRange[1] - frameRange[0] + 1 : comp.durationInFrames;
  let last = -1;
  const crf = q === "preview" ? 28 : q === "1080" ? 16 : 15;
  // ---- optional NVENC mode: Chrome saves JPEG frames, the system ffmpeg encodes on the GPU (turn on with: touch /content/shorts/NVENC_ON)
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
  const attempts = concurrency > 1 ? [concurrency, 1] : [1];
  for (let i = 0; i < attempts.length; i++) {
    last = -1;
    try {
      await renderMedia({
        composition: comp, serveUrl, inputProps, codec: "h264", outputLocation: path.resolve(args.out || "out.mp4"), concurrency: attempts[i], scale, crf, pixelFormat: "yuv420p",
        imageFormat: "jpeg", jpegQuality: 96, x264Preset: q === "2k" ? "medium" : "veryfast", muted: true, chromiumOptions, timeoutInMilliseconds: 240000, ...(frameRange ? { frameRange } : {}),
        onProgress: ({ renderedFrames }) => { if (renderedFrames - last >= 10 || renderedFrames === total) { last = renderedFrames; console.log(`PROGRESS ${renderedFrames}/${total}`); } },
      });
      break;
    } catch (e) {
      if (i === attempts.length - 1) throw e;
      info(`render with ${attempts[i]} browser tabs failed (${String(e && e.message ? e.message : e).split("\n")[0].slice(0, 160)}); retrying with ${attempts[i + 1]} tab`);
    }
  }
  console.log("PROGRESS " + total + "/" + total);
  console.log("DONE");
};

main().catch((e) => { console.log("ERROR " + (e && e.stack ? e.stack : e)); process.exit(1); });
