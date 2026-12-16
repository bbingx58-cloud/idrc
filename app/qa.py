"""qa.py - checks the finished mp4 and makes a thumbnail. Returns (ok, report_lines)."""
import json, subprocess
from common import ffmpeg_exe, ffprobe_exe


def probe(path):
    r = subprocess.run([str(ffprobe_exe()), "-v", "error", "-print_format", "json", "-show_streams", "-show_format", str(path)], capture_output=True, text=True)
    return json.loads(r.stdout or "{}")


def loudness(path):
    r = subprocess.run([str(ffmpeg_exe()), "-nostats", "-i", str(path), "-af", "ebur128=peak=true", "-f", "null", "-"], capture_output=True, text=True)
    lines = r.stderr.splitlines()
    out = {}
    for i, l in enumerate(lines):
        if "Integrated loudness" in l:
            for m in lines[i + 1:i + 6]:
                if "I:" in m:
                    out["lufs"] = float(m.split("I:")[1].split("LUFS")[0])
        if "True peak" in l:
            for m in lines[i + 1:i + 3]:
                if "Peak:" in m:
                    out["tp"] = float(m.split("Peak:")[1].split("dBFS")[0])
    return out


def thumbnail(mp4, out, t):
    subprocess.run([str(ffmpeg_exe()), "-y", "-loglevel", "error", "-ss", f"{t:.2f}", "-i", str(mp4), "-frames:v", "1", "-q:v", "2", str(out)], check=False)


def _scan_filters(path):
    """black frames + frozen stretches, on a small copy of the picture (fast)."""
    r = subprocess.run([str(ffmpeg_exe()), "-nostats", "-i", str(path), "-an", "-vf", "scale=270:480,blackdetect=d=0.2:pix_th=0.12,freezedetect=n=0.003:d=1.0", "-f", "null", "-"],
                       capture_output=True, text=True)
    black, freeze = [], []
    for l in r.stderr.splitlines():
        if "black_start" in l:
            try:
                black.append((float(l.split("black_start:")[1].split()[0]), float(l.split("black_duration:")[1].split()[0])))
            except Exception:
                pass
        if "freeze_start" in l:
            try:
                freeze.append([float(l.split("freeze_start:")[1].strip()), 0.0])
            except Exception:
                pass
        if "freeze_duration" in l and freeze:
            try:
                freeze[-1][1] = float(l.split("freeze_duration:")[1].strip())
            except Exception:
                pass
    return black, freeze


def _caption_scan(path, fps=30):
    """share of frames that show caption text (big white / yellow letters in the caption band) and whether frame 1 has one. Needs numpy."""
    import numpy as np
    W, H = 90, 160
    r = subprocess.run([str(ffmpeg_exe()), "-v", "error", "-i", str(path), "-an", "-vf", f"scale={W}:{H}:flags=area", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"], capture_output=True)
    fr = np.frombuffer(r.stdout, dtype=np.uint8)
    n = len(fr) // (W * H * 3)
    if n < 5:
        return None
    fr = fr[: n * W * H * 3].reshape(n, H, W, 3).astype(np.int16)
    band = fr[:, int(H * 0.52):int(H * 0.80)]
    white = band.min(3) > 238
    yellow = (band[..., 0] > 225) & (band[..., 1] > 180) & (band[..., 2] < 90)
    share = (white | yellow).reshape(n, -1).mean(1)
    has = share >= 0.01
    return {"frames": n, "coverage": float(has.mean()), "first3": bool(has[:3].any()), "first_caption_t": (int(np.argmax(has)) / fps) if has.any() else None}


def run_qa(mp4, expect_dur, expect_wh, thumb_path, thumb_t, captions=True):
    rep, ok = [], True
    p = probe(mp4)
    v = next((s for s in p.get("streams", []) if s["codec_type"] == "video"), None)
    a = next((s for s in p.get("streams", []) if s["codec_type"] == "audio"), None)
    if not v:
        return False, ["FAIL no video stream"]
    rep.append(f"video {v['codec_name']} {v['width']}x{v['height']} {v.get('r_frame_rate')} level {v.get('level')}")
    if (v["width"], v["height"]) != tuple(expect_wh):
        ok = False; rep.append(f"FAIL size should be {expect_wh}")
    try:
        lvl = int(v.get("level", 0))
        if v["width"] * v["height"] <= 1080 * 1920 and lvl > 42:
            rep.append(f"WARN H.264 level {lvl / 10:.1f}: older laptops, TVs and some phones may glitch or refuse this file (1080p needs only 4.2)")
    except Exception:
        pass
    try:
        br = float(p["format"].get("bit_rate", 0)) / 1e6
        if br:
            rep.append(f"bitrate {br:.1f} Mbps total")
            if v["width"] >= 1080 and br < 6:
                rep.append("WARN low bitrate for 1080p: fine detail may look soft")
    except Exception:
        pass
    if not a:
        ok = False; rep.append("FAIL no audio stream")
    else:
        rep.append(f"audio {a['codec_name']} {a.get('sample_rate')} Hz")
    d = float(p["format"]["duration"])
    rep.append(f"duration {d:.2f}s (expected {expect_dur:.2f}s)")
    if abs(d - expect_dur) > 0.25:
        ok = False; rep.append("FAIL duration mismatch")
    ld = loudness(mp4)
    if ld:
        rep.append(f"loudness {ld.get('lufs')} LUFS, true peak {ld.get('tp')} dBFS")
        if ld.get("lufs", -14) < -20:
            ok = False; rep.append("FAIL audio too quiet / silent")
        elif not -16.5 <= ld.get("lufs", -14) <= -12:
            rep.append("WARN loudness is outside the -16..-12 LUFS comfort range (YouTube targets about -14)")
        if ld.get("tp", -3) > -1.0:
            rep.append("WARN true peak above -1.0 dBTP: YouTube's re-encode can clip. Lower the voice or music a little")
    try:
        black, freeze = _scan_filters(mp4)
        bad = [(s0, du) for s0, du in black if du > 0.5 and s0 < d - 0.5]
        if bad:
            ok = False; rep.append("FAIL black frames at " + ", ".join(f"{s0:.1f}s ({du:.1f}s)" for s0, du in bad))
        else:
            rep.append("no black frames")
        long_f = [(s0, du) for s0, du in freeze if du > 1.2]
        if long_f:
            rep.append("WARN frozen picture at " + ", ".join(f"{s0:.1f}s ({du:.1f}s)" for s0, du in long_f) + ": add a push-in or a cut")
        else:
            rep.append("no frozen stretches")
    except Exception as ex:
        rep.append(f"(black/freeze scan skipped: {ex})")
    if captions:
        try:
            cs = _caption_scan(mp4)
            if cs is None:
                rep.append("(caption scan skipped)")
            else:
                rep.append(f"captions visible on {cs['coverage'] * 100:.0f}% of frames; first caption at {cs['first_caption_t'] if cs['first_caption_t'] is not None else 'never'}s")
                if not cs["first3"]:
                    rep.append("WARN no caption on the first frames: viewers who watch muted see nothing for the first moments")
                if cs["coverage"] < 0.6:
                    rep.append("WARN captions cover under 60% of the video: check that captions are enabled and timed")
        except ImportError:
            rep.append("(caption scan skipped: numpy missing)")
        except Exception as ex:
            rep.append(f"(caption scan skipped: {ex})")
    thumbnail(mp4, thumb_path, thumb_t)
    rep.append("thumbnail made")
    return ok, rep
