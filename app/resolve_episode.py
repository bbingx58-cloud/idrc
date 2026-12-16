#!/usr/bin/env python3
"""resolve_episode.py --episode E --words W --duration SEC --out R : turn the Info episode.json into resolved.json (all times in seconds)."""
import argparse, copy, json, math, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from timegrammar import Script, resolve_at

FPS = 30
PLACES = {k: v for k, v in json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "shared", "places.json"))).items() if not k.startswith("_")}
RIGS = {"close": (3.2, 1.5, 1.5, 36), "medium": (5, 1.7, 1.5, 38), "wide": (11, 2.6, 1.6, 44), "low": (4, 0.45, 1.0, 38),
        "boots": (3.5, 0.4, 0.35, 36), "high": (9, 5.5, 0.8, 44), "aerial": (40, 22, 0, 42), "abs": (10, 3, 1.5, 40)}
BLUR = {"none": 0, "soft": 6, "medium": 11, "strong": 15}
GROUND, WATER = 6.0, -0.6


def pos3(p, river=True, bridge=False):
    """name | [x,z] | [x,y,z] -> [x,y,z]"""
    if isinstance(p, str):
        q = PLACES[p]
        return [q["x"], q["y"], q["z"]]
    if len(p) == 3:
        return [float(p[0]), float(p[1]), float(p[2])]
    x, z = float(p[0]), float(p[1])
    y = WATER if (river and abs(z) < 30 and not (bridge and abs(x) < 2.7)) else GROUND
    return [x, y, z]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--episode", required=True)
    ap.add_argument("--words", required=True)
    ap.add_argument("--duration", type=float, required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    ep = json.load(open(a.episode, encoding="utf-8"))
    W = json.load(open(a.words, encoding="utf-8"))
    sc = Script(ep["voice"]["script"])
    ww = W["words"]
    if len(ww) != len(sc.words):
        raise SystemExit(f"words.json has {len(ww)} words but the script has {len(sc.words)}")
    wt = [(w["s"], w["e"]) for w in ww]
    dur = a.duration
    R = copy.deepcopy(ep)
    scene = R["scene"]
    scene.setdefault("ground", "grass"); scene.setdefault("river", True); scene.setdefault("town", True); scene.setdefault("park", False); scene.setdefault("hills", True)
    river, bridge = scene["river"], bool(scene.get("bridge"))
    T = lambda at: round(resolve_at(at, sc, wt, dur), 4)

    def fix_at(o):
        if isinstance(o, dict):
            if "at" in o:
                o["t"] = T(o.pop("at"))
            for v in o.values():
                fix_at(v)
        elif isinstance(o, list):
            for v in o:
                fix_at(v)

    # scene
    for p in scene.get("props", []):
        p["pos"] = pos3(p["pos"], river, bridge)
    b = scene.get("bridge")
    if b:
        b["bounce_amp"] = [[T(t), v] for t, v in b.get("bounce_amp", [])]
        for k in ("snap_at", "drop_at", "rebuilt_at"):
            if k in b:
                b[k.replace("_at", "_t")] = T(b.pop(k))
        b.setdefault("bounce_hz", 2.0); b.setdefault("drop_dur", 0.6)
    # cast
    cast = R["cast"]
    for ac in cast.get("actors", []):
        ac.setdefault("scale", 1.0)
        st = ac.setdefault("start", {"pos": [0, 0]})
        st["pos"] = pos3(st["pos"], river, bridge); st.setdefault("face", [0, -1])
        for ev in ac.get("events", []):
            ev["t"] = T(ev.pop("at"))
            if "to" in ev:
                ev["to"] = pos3(ev["to"], river, bridge)
        ac["events"].sort(key=lambda e: e["t"])
    for c in cast.get("crowds", []):
        for k in ("from", "to", "center"):
            if k in c:
                c[k] = pos3(c[k], river, bridge)
        c["t0"] = T(c["t0"]) if "t0" in c else 0.0
        c["t1"] = T(c["t1"]) if "t1" in c else dur
        c.setdefault("size", [8, 6]); c.setdefault("speed", 1.6); c.setdefault("files", 4); c.setdefault("row_gap", 1.3)
        c.setdefault("gait", "march" if c.get("kind") == "column" else "stroll"); c.setdefault("dir", [0, -1])
        for ev in c.get("events", []):
            ev["t"] = T(ev.pop("at"))
        c.get("events", []).sort(key=lambda e: e["t"])
    # fx (expand repeat)
    fxs = []
    for f in R.get("fx", []):
        t = T(f["at"]); rep = f.get("repeat")
        base = {k: v for k, v in f.items() if k not in ("at", "repeat")}
        fxs.append({**base, "t": t})
        if rep:
            until = T(rep["until"]); tt = t + float(rep["every"])
            while tt < until and len(fxs) < 400:
                fxs.append({**base, "t": round(tt, 4)}); tt += float(rep["every"])
    R["fx"] = sorted(fxs, key=lambda e: e["t"])
    # shots
    shots = R["shots"]
    for s in shots:
        s["t"] = T(s.pop("at"))
    shots.sort(key=lambda s: s["t"])
    for i, s in enumerate(shots):
        s["a"] = int(round(s["t"] * FPS)) if i else 0
        s["b"] = int(round(shots[i + 1]["t"] * FPS)) if i + 1 < len(shots) else int(math.ceil(dur * FPS))
        s.setdefault("enter", "cut" if i == 0 else "cut")
        for c in s["cams"]:
            c["t"] = T(c.pop("at")); c["f"] = int(round(c["t"] * FPS))
            rig = c.setdefault("rig", "medium")
            d, h, lh, fov = RIGS[rig]
            c.setdefault("dist", d); c.setdefault("height", h); c.setdefault("look_height", lh); c.setdefault("fov", fov)
            c.setdefault("roll", 0.0); c.setdefault("push", 0.0); c.setdefault("angle", "front"); c.setdefault("dur", 24)
            c.setdefault("move", "cut" if c is s["cams"][0] else "glide")
            if rig == "abs":
                c["pos"] = [float(v) for v in c["pos"]]; c["look"] = [float(v) for v in c["look"]]
            sub = c.get("subject")
            if isinstance(sub, str) and sub in PLACES:
                c["subject"] = pos3(sub, river, bridge)
        s["cams"].sort(key=lambda c: c["t"])
        for d in s.get("dof", []):
            d["t"] = T(d.pop("at")); d["f"] = int(round(d["t"] * FPS))
            bl = d.get("blur", "none"); d["blur"] = BLUR[bl] if isinstance(bl, str) else float(bl)
            d.setdefault("focus", "subject")
        for k in s.get("kicks", []):
            k["t"] = T(k.pop("at")); k.setdefault("gain", 1.0)
        for fg in s.get("foreground", []):
            fg["pos"] = pos3(fg["pos"], river, bridge)
    # audio
    au = R["audio"]
    fix_at({k: v for k, v in au.items() if k != "ambience"})
    for e in au.get("ambience", []):
        e["t0"] = T(e.pop("from", "start")); e["t1"] = T(e.pop("to", "end"))
    for s_ in au.get("music", {}).get("sections", []):
        pass
    au.setdefault("auto", {"whoosh_on_cuts": True, "footsteps": True, "impacts_on_fx": True})
    ground = scene["ground"]
    surface = {"grass": "grass", "sand": "sand", "snow": "snow", "dirt": "grass"}[ground]
    dist_gain = lambda s: -14 if s["cams"][0]["dist"] < 4.5 else (-20 if s["cams"][0]["dist"] < 8 else -28)
    runs = []
    segs = [(s["t"], shots[i + 1]["t"] if i + 1 < len(shots) else dur, dist_gain(s)) for i, s in enumerate(shots)]

    def add_run(t0, t1, rate, count, gain_off=0.0):
        for a_, b_, g in segs:
            lo, hi = max(a_, t0), min(b_, t1)
            if hi - lo > 0.3:
                runs.append({"t0": round(lo, 3), "t1": round(hi, 3), "rate_hz": rate, "surface": surface, "gain_db": g + gain_off, "count": count, "pan": 0})
    for c in cast.get("crowds", []):
        if c["kind"] == "column":
            add_run(c["t0"], min(c["t1"], c["t0"] + math.dist(c["from"][::2], c["to"][::2]) / max(c["speed"], 0.1)), c["speed"] / 0.8, min(6, c["count"] // 4 + 1))
        elif c["kind"] == "stroll":
            add_run(c["t0"], c["t1"], 1.4, 3, -4)
    for ac in cast.get("actors", []):
        cur = ac["start"]["pos"]
        for ev in ac["events"]:
            if ev["do"] == "walk":
                d = math.dist(cur[::2], ev["to"][::2]); sp = ev.get("speed", 1.4)
                add_run(ev["t"], ev["t"] + d / sp, sp / (0.8 if ev.get("gait") == "march" else 0.7), 1)
                cur = ev["to"]
    cuts = [{"t": s["t"], "kind": "whoosh_fast" if s["enter"] == "cut" else "swoosh_up", "gain_db": -11} for s in shots[1:] if s["enter"] in ("cut", "flash")]
    au["auto_events"] = {"footsteps": runs, "cuts": cuts}
    R.update({"fps": FPS, "duration": dur, "frames": int(math.ceil(dur * FPS)), "version": 1})
    R["voice"] = {"script": ep["voice"]["script"], "words": ww, "sentences": W.get("sentences", [])}
    import captions as CAP
    R["captions"] = CAP.build_captions(ep, sc, ww, dur, T)
    R["overlays"] = CAP.build_overlays(ep, T, dur)
    json.dump(R, open(a.out, "w", encoding="utf-8"), indent=1)
    print(f"resolved: {len(shots)} shots, {R['frames']} frames, {len(runs)} footstep runs")


if __name__ == "__main__":
    main()
