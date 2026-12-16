#!/usr/bin/env python3
"""make_audio.py - build the final mix of an episode (voice + procedural music + SFX + ambience), -14 LUFS, limiter ceiling -1.8 dBFS (final true peak <= -1.0 dBTP after AAC).

python make_audio.py --resolved R.json --voice voice.wav --words words.json --out mix.wav [--stems DIR] [--cache DIR] [--report J] [--quick]
All event times are seconds (`t`) in resolved.json. numpy + scipy only.
"""
import argparse, hashlib, json, os, sys, time
import numpy as np
from scipy import ndimage, signal

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dsp import SR, ns, dbg, rng, lp, st, place, read_wav, write_wav, integrated, true_peak, lra, level_db_max
import sfx_lib as L
import music as M

TARGET_LUFS, CEIL = -14.0, -1.8   # the ceiling leaves room for the ~0.6 dB overshoot the AAC encode adds: final true peak stays under -1.0 dBTP
FX_SFX = {"burst": "impact", "splash": "splash_small", "puff": "thud_soft", "stars": "ding", "creak": "creak", "ring": "drip", "note": "chime", "cloud": "whoosh"}


def log(*a):
    print(f"[audio {time.strftime('%H:%M:%S')}]", *a, flush=True)


def spans_of(words, merge=0.3):
    sp = []
    for w in words:
        s, e = float(w["s"]), float(w["e"])
        if sp and s - sp[-1][1] < merge:
            sp[-1][1] = max(sp[-1][1], e)
        else:
            sp.append([s, e])
    return sp


def duck_curve(spans, n, depth=-3.5, pre=0.08, post=0.15, att=0.07, rel=0.45):
    ctrl = 500
    nc = int(n / SR * ctrl) + 2
    va = np.zeros(nc)
    for s, e in spans:
        va[max(0, int((s - pre) * ctrl)): int((e + post) * ctrl)] = 1.0
    ka, kr = 1 - np.exp(-1 / (att * ctrl)), 1 - np.exp(-1 / (rel * ctrl))
    env, e = np.zeros(nc), 0.0
    for i in range(nc):
        e += (va[i] - e) * (ka if va[i] > e else kr)
        env[i] = e
    return np.interp(np.arange(n) / SR, np.arange(nc) / ctrl, depth * env)


_cache_sfx = {}


def render_sfx(kind, seed, params):
    key = (kind, seed, json.dumps(params, sort_keys=True))
    if key not in _cache_sfx:
        y, anchor = L.REG[kind].fn(rng(seed), params)
        _cache_sfx[key] = (st(y), float(anchor))
    return _cache_sfx[key]


def dist_fx(x, d):
    d = max(float(d or 0), 3.5)
    if d <= 3.5:
        return x
    g = -14.0 * np.log10(d / 3.5)
    f = float(np.clip(17000 * (3.5 / d) ** 0.55, 1800, 17000))
    return lp(x, f, 2) * dbg(g)


def put_sfx(buf, kind, t, gain_db, pan_=0.0, dist=0, seed=1, params=None, ref=-20.0):
    if kind not in L.REG:
        log("WARN unknown sfx kind", kind)
        return
    x, anchor = render_sfx(kind, int(seed), params or {})
    lvl = getattr(L.REG[kind].fn, "lvl", -8.0)
    cur = level_db_max(x)
    x = x * dbg(ref + lvl + gain_db - cur)
    if pan_:
        th = (float(np.clip(pan_, -1, 1)) + 1) * np.pi / 4
        x = x * np.array([[np.cos(th) * 1.414], [np.sin(th) * 1.414]])
    x = dist_fx(x, dist)
    place(buf, x, t - anchor)


def limiter(x, ceil_db, look=0.004, rel=0.08):
    up = signal.resample_poly(x, 4, 1, axis=-1)
    peak = np.abs(up).max(0)
    c = dbg(ceil_db)
    need = np.minimum(1.0, c / np.maximum(peak, 1e-9))
    w = int(look * SR * 4)
    need = ndimage.minimum_filter1d(need, 2 * w + 1)
    need = ndimage.uniform_filter1d(need, w + 1)
    g = need[::4][: x.shape[1]]
    # slow release: gain can only rise slowly
    out = g.copy()
    a = 1 - np.exp(-1 / (rel * SR))
    for i in range(1, len(out)):
        if out[i] > out[i - 1]:
            out[i] = out[i - 1] + (out[i] - out[i - 1]) * a
    out = np.minimum(out, g)
    return x * out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--resolved", required=True)
    ap.add_argument("--voice", required=True)
    ap.add_argument("--words", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--stems")
    ap.add_argument("--cache")
    ap.add_argument("--report")
    ap.add_argument("--quick", action="store_true")
    a = ap.parse_args()
    t0 = time.time()
    R = json.load(open(a.resolved, encoding="utf-8"))
    W = json.load(open(a.words, encoding="utf-8"))
    words = W["words"] if isinstance(W, dict) else W
    dur = float(R["duration"])
    N = ns(dur)
    au = R.get("audio", {}) or {}
    auto = au.get("auto", {}) or {}
    ev = au.get("auto_events", {}) or {}

    # ---- voice: gain only, to -16 LUFS integrated
    v, sr = read_wav(a.voice)
    assert sr == SR, f"voice must be {SR} Hz, got {sr}"
    v = v.mean(0) if v.shape[0] > 1 else v[0]
    vb = np.zeros(N)
    vb[: min(N, len(v))] = v[:N]
    vb = st(vb)
    lv = integrated(vb)
    vgain = dbg(-16.0 - lv) if np.isfinite(lv) else 1.0
    vb = vb * vgain
    ref = level_db_max(vb)  # loudest 100 ms of the voice, dBFS: SFX levels are relative to it
    log(f"voice {lv:.1f} LUFS -> -16, ref {ref:.1f} dB")

    # ---- music
    mus = np.zeros((2, N))
    m = au.get("music")
    if m and m.get("style") in M.STYLES:
        ck = None
        if a.cache:
            os.makedirs(a.cache, exist_ok=True)
            ck = os.path.join(a.cache, "music_" + hashlib.md5(json.dumps([m.get("style"), m.get("bpm"), m.get("key"), m.get("mode"), dur], sort_keys=True).encode()).hexdigest() + ".npz")
        if ck and os.path.exists(ck):
            z = np.load(ck)
            layers = {k: z[k] for k in z.files}
        else:
            layers, bpm = M.render(m["style"], dur, m.get("bpm"), m.get("key", "C"), m.get("mode"))
            if ck:
                np.savez(ck, **layers)
        secs = sorted((float(s["t"]), float(s.get("intensity", 0.8))) for s in m.get("sections", [])) or [(0.0, 0.8)]
        if secs[0][0] > 0.01:
            secs.insert(0, (0.0, secs[0][1]))
        mm = M.mix_layers(layers, secs, dur)
        act = np.abs(mm) > 1e-4
        lm = integrated(st(mm[act][: SR * 600])) if act.sum() > SR else -30.0
        mm = mm * dbg(-16.0 + float(m.get("level_db", -10)) - lm) * dbg(-3.0) if np.isfinite(lm) else mm * 0
        mm = mm * dbg(duck_curve(spans_of(words), N))
        mus = st(mm)
    # ---- sfx stem
    fxb = np.zeros((2, N))
    for e in au.get("sfx", []):
        put_sfx(fxb, e["kind"], float(e["t"]), float(e.get("gain_db", 0)), e.get("pan", 0), e.get("dist_m", 0), e.get("seed", 1), {"len": e["len"]} if e.get("len") else {}, ref)
    n_auto = 0
    if auto.get("footsteps", True):
        for run in ev.get("footsteps", []):
            sur, rate = run.get("surface", "grass"), float(run.get("rate_hz", 2.0))
            t = float(run["t0"])
            k = 0
            while t < float(run["t1"]) and t < dur:
                layers_n = int(min(6, max(1, run.get("count", 1))))
                for j in range(layers_n):
                    jit = (rng(k * 13 + j).random() - 0.5) * 0.08 if j else 0.0
                    put_sfx(fxb, "footstep_" + sur, t + jit, float(run.get("gain_db", -18)) - 2.5 * j, run.get("pan", 0), 0, 3 + (k * 7 + j) % 6, None, ref)
                    n_auto += 1
                k += 1
                t += 1.0 / rate
    if auto.get("whoosh_on_cuts", True):
        for c in ev.get("cuts", []):
            put_sfx(fxb, c.get("kind", "whoosh"), float(c["t"]), float(c.get("gain_db", -8)), 0, 0, 5, None, ref)
            n_auto += 1
    if auto.get("impacts_on_fx", True):
        for f in R.get("fx", []):
            k = FX_SFX.get(f.get("kind"))
            if k:
                put_sfx(fxb, k, float(f["t"]), -8.0, 0, 8, 9, None, ref)
                n_auto += 1
    # ---- ambience
    amb = np.zeros((2, N))
    for e in au.get("ambience", []):
        if e["kind"] not in L.AMB:
            log("WARN unknown ambience", e["kind"])
            continue
        t0_, t1_ = float(e.get("t0", e.get("from_t", 0))), float(e.get("t1", e.get("to_t", dur)))
        d = max(0.5, min(dur, t1_) - t0_)
        y = L.render_amb(e["kind"], d, 11)
        y = y * dbg(float(e.get("gain_db", -30)) - level_db_max(y) + 3)  # gain_db = approx dBFS level of the bed
        fi = int(0.5 * SR)
        env = np.ones(y.shape[1])
        env[:fi] = np.linspace(0, 1, min(fi, len(env)))
        env[-fi:] = np.minimum(env[-fi:], np.linspace(1, 0, min(fi, len(env))))
        place(amb, y * env, t0_)
    # ---- master
    pre = vb + mus + fxb + amb
    li = integrated(pre)
    g = dbg(TARGET_LUFS - li) if np.isfinite(li) else 1.0
    vb, mus, fxb, amb = vb * g, mus * g, fxb * g, amb * g
    out = limiter(vb + mus + fxb + amb, CEIL)
    li2 = integrated(out)
    if np.isfinite(li2) and abs(li2 - TARGET_LUFS) > 0.3:
        out = limiter(out * dbg(TARGET_LUFS - li2), CEIL)
    tp = true_peak(out)
    if tp > -1.0:
        out = out * dbg(-1.0 - tp)
    write_wav(a.out, out, 24)
    if a.stems:
        os.makedirs(a.stems, exist_ok=True)
        for nme, x in (("voice", vb), ("music", mus), ("sfx", fxb), ("ambience", amb)):
            write_wav(os.path.join(a.stems, f"stem_{nme}.wav"), x, 24)
    rep = {"integrated_lufs": round(float(integrated(out)), 2), "true_peak_dbtp": round(float(true_peak(out)), 2), "lra": round(float(lra(out)), 2),
           "duration_s": out.shape[1] / SR, "sfx_events": len(au.get("sfx", [])), "auto_events": n_auto, "seconds": round(time.time() - t0, 1)}
    if a.report:
        json.dump(rep, open(a.report, "w"), indent=1)
    log("done", rep)


if __name__ == "__main__":
    main()
