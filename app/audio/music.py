# Procedural score generator (numpy/scipy only). Five styles with real structure: chord progression, bass line, motif,
# drum pattern, pad. Layers fade in/out with the section intensity (0 = silence).
import numpy as np
from dsp import SR, TAU, ns, rng, lp, hp, bp, add_at, fades, st

NOTE = {"C": 0, "C#": 1, "Db": 1, "D": 2, "D#": 3, "Eb": 3, "E": 4, "F": 5, "F#": 6, "Gb": 6, "G": 7, "G#": 8, "Ab": 8, "A": 9, "A#": 10, "Bb": 10, "B": 11}
MAJOR = [0, 2, 4, 5, 7, 9, 11]
MINOR = [0, 2, 3, 5, 7, 8, 10]
PENTA_MAJ = [0, 2, 4, 7, 9]
PENTA_MIN = [0, 3, 5, 7, 10]

# style: bpm default, mode default, bar progression (scale degree 0-based, + 'm' flag unused), drum/bass/motif flavours
STYLES = {
    "march":   dict(bpm=120, mode="major", prog=[0, 3, 0, 4], swing=0.0, drums="march", bass="oompah", mel="fife", pad="brass", oct=0),
    "playful": dict(bpm=118, mode="major", prog=[0, 5, 3, 4], swing=0.12, drums="light", bass="pizz", mel="marimba", pad="soft", oct=0),
    "tense":   dict(bpm=100, mode="minor", prog=[0, 5, 3, 4], swing=0.0, drums="heart", bass="drone", mel="sparse", pad="dark", oct=-1),
    "bright":  dict(bpm=126, mode="major", prog=[0, 4, 5, 3], swing=0.0, drums="four", bass="eighth", mel="arp", pad="soft", oct=0),
    "mystery": dict(bpm=90, mode="minor", prog=[0, 6, 5, 4], swing=0.0, drums="none", bass="long", mel="celesta", pad="dark", oct=-1),
}
STYLE_INFO = {
    "march": "Brass-band march: oom-pah bass, snare on 2 and 4, fife melody. Heroic, military, historical, parade energy.",
    "playful": "Bouncy pizzicato + marimba with offbeat plucks and light percussion. Funny facts, cartoon mischief.",
    "tense": "Low drone, heartbeat pulse, ticking hats, sparse notes. Suspense, danger, countdowns, things going wrong.",
    "bright": "Four-on-the-floor soft kick, arpeggios, sunny chords. Discovery, upbeat explainers, happy endings.",
    "mystery": "Slow minor pads with sparse celesta plucks. Unsolved puzzles, secrets, night, wonder.",
}


def _midi(m):
    return 440.0 * 2 ** ((m - 69) / 12)


def _scale_note(root, scale, degree, octave=0):
    o, d = divmod(degree, 7)
    return root + scale[d] + 12 * (o + octave)


def _tone(f, dur, harm, decay, r, att=0.004):
    n = ns(dur)
    t = np.arange(n) / SR
    y = np.zeros(n)
    for k, a in enumerate(harm, 1):
        y += a * np.sin(TAU * f * k * t + r.uniform(0, 6.28))
    y *= np.exp(-t / decay) * np.minimum(1, t / att)
    return fades(y, 0, min(0.02, dur / 2))


def pluck(f, dur, r, bright=1.0):
    return _tone(f, dur, [1, 0.5 * bright, 0.25 * bright, 0.1 * bright], 0.22 + dur * 0.15, r)


def marimba(f, dur, r):
    y = _tone(f, dur, [1, 0.0, 0.3], 0.18, r, 0.002)
    ping = 0.35 * _tone(f * 4, min(0.08, dur), [1], 0.025, r, 0.001)
    y[: len(ping)] += ping[: len(y)]
    return y


def celesta(f, dur, r):
    return _tone(f * 2, dur, [1, 0.0, 0.2, 0.0, 0.08], 0.5, r, 0.002) * 0.7


def bassnote(f, dur, r):
    return _tone(f, dur, [1, 0.35, 0.12], 0.25 + dur * 0.35, r, 0.006)


def brass(f, dur, r):
    n = ns(dur)
    t = np.arange(n) / SR
    y = sum((1 / k) * np.sin(TAU * f * k * t * (1 + 0.0015 * np.sin(5 * t + k))) for k in range(1, 9))
    env = np.minimum(1, t / 0.03) * np.exp(-t / (0.4 + dur * 0.8))
    return lp(y * env, 2400, 1) * 0.5


def padnote(f, dur, r, dark=False):
    n = ns(dur + 0.4)
    t = np.arange(n) / SR
    y = np.zeros(n)
    for det in (-0.004, 0.0, 0.004):
        ph = TAU * f * (1 + det) * t
        y += sum(np.sin(k * ph) / k for k in (1, 2, 3, 4, 5))
    env = np.minimum(1, t / 0.35) * np.minimum(1, np.maximum(0, (dur + 0.4 - t) / 0.4))
    return lp(y * env, 700 if dark else 1500, 2) * 0.25


def kick(r):
    t = np.arange(ns(0.25)) / SR
    return np.sin(TAU * np.cumsum(50 + 110 * np.exp(-t / 0.03)) / SR) * np.exp(-t / 0.09) * 1.2


def snare(r):
    t = np.arange(ns(0.2)) / SR
    return (bp(r.standard_normal(len(t)), 1500, 7000, 1) * np.exp(-t / 0.055) + np.sin(TAU * 190 * t) * np.exp(-t / 0.05) * 0.5) * 0.7


def hat(r, open_=False):
    t = np.arange(ns(0.12 if open_ else 0.05)) / SR
    return hp(r.standard_normal(len(t)), 7000, 2) * np.exp(-t / (0.05 if open_ else 0.012)) * 0.35


def render(style, dur, bpm=None, key="C", mode=None, seed=7):
    """returns dict layer -> stereo-less mono arrays (pad, bass, drums, mel), all full-length, plus bpm"""
    S = STYLES[style]
    bpm = float(bpm or S["bpm"])
    mode = mode or S["mode"]
    root = 48 + NOTE.get(key, 0) + 12 * S["oct"]
    scale = MAJOR if mode == "major" else MINOR
    pent = PENTA_MAJ if mode == "major" else PENTA_MIN
    r = rng(seed)
    n = ns(dur)
    L = {k: np.zeros(n) for k in ("pad", "bass", "drums", "mel")}
    beat = 60.0 / bpm
    bars = int(dur / (4 * beat)) + 2
    prog = S["prog"]
    for bar in range(bars):
        t0 = bar * 4 * beat
        deg = prog[bar % len(prog)]
        ch = [_scale_note(root, scale, deg + o) for o in (0, 2, 4)]
        for m in ch:
            add_at(L["pad"], (brass if S["pad"] == "brass" else lambda f, d, rr: padnote(f, d, rr, S["pad"] == "dark"))(_midi(m + 12), 4 * beat, r), t0)
        b0 = _midi(ch[0] - 12)
        b5 = _midi(ch[0] - 5)
        for q in range(4):
            tq = t0 + q * beat
            sw = S["swing"] * beat * 0.5
            if S["bass"] == "oompah":
                add_at(L["bass"], bassnote(b0 if q % 2 == 0 else b5, beat * 0.8, r), tq)
            elif S["bass"] == "pizz":
                add_at(L["bass"], bassnote(b0 if q in (0, 2) else b5, beat * 0.45, r), tq + (sw if q % 2 else 0))
                if q == 3:
                    add_at(L["bass"], bassnote(b0 * 2, beat * 0.3, r), tq + beat * 0.5)
            elif S["bass"] == "eighth":
                for e in range(2):
                    add_at(L["bass"], bassnote(b0, beat * 0.4, r), tq + e * beat * 0.5)
            elif S["bass"] == "drone":
                if q == 0:
                    add_at(L["bass"], bassnote(b0, 4 * beat, r) * 0.9, tq)
            else:
                if q in (0, 2):
                    add_at(L["bass"], bassnote(b0, 2 * beat, r), tq)
            d = S["drums"]
            if d == "march":
                add_at(L["drums"], kick(r) * (1 if q in (0, 2) else 0), tq)
                if q in (1, 3):
                    add_at(L["drums"], snare(r), tq)
                    add_at(L["drums"], snare(r) * 0.4, tq + beat * 0.5)
            elif d == "light":
                if q in (0, 2):
                    add_at(L["drums"], kick(r) * 0.8, tq)
                add_at(L["drums"], hat(r), tq + beat * 0.5 + (sw if q % 2 else 0))
                if q in (1, 3):
                    add_at(L["drums"], snare(r) * 0.5, tq)
            elif d == "four":
                add_at(L["drums"], kick(r) * 0.9, tq)
                add_at(L["drums"], hat(r, True), tq + beat * 0.5)
                if q in (1, 3):
                    add_at(L["drums"], snare(r) * 0.6, tq)
            elif d == "heart":
                if q in (0, 2):
                    add_at(L["drums"], kick(r) * 0.9, tq)
                    add_at(L["drums"], kick(r) * 0.6, tq + beat * 0.28)
                add_at(L["drums"], hat(r) * 0.7, tq + beat * 0.5)
        # melody: motif of 8 eighth-note slots drawn from the pentatonic scale around the chord, repeated with variation
        mel = S["mel"]
        slots = [0, 0.5, 1, 1.5, 2, 2.5, 3, 3.5]
        motif_r = rng(seed * 31 + (bar % 2))
        for si, s in enumerate(slots):
            if mel in ("sparse", "celesta") and si % 3:
                continue
            if mel == "fife" and si in (3, 7):
                continue
            if mel == "marimba" and si % 2 == 1 and motif_r.random() < 0.5:
                continue
            step = pent[int(motif_r.integers(0, len(pent)))]
            m = root + 12 + step + (12 if mel in ("celesta", "arp") else 0) + (scale[deg % 7] if mel != "arp" else scale[deg % 7])
            f = _midi(m)
            tn = t0 + s * beat + (sw if (si % 2 and mel == "marimba") else 0)
            fn = {"fife": lambda f, d, rr: pluck(f, d, rr, 1.6), "marimba": lambda f, d, rr: marimba(f, d, rr), "celesta": lambda f, d, rr: celesta(f, d, rr),
                  "sparse": lambda f, d, rr: celesta(f, d, rr), "arp": lambda f, d, rr: pluck(f, d, rr, 1.0)}[mel]
            add_at(L["mel"], fn(f, beat * 0.45, r), tn)
    return {k: v[:n] for k, v in L.items()}, bpm


LAYER_AT = {"pad": 0.02, "bass": 0.12, "drums": 0.32, "mel": 0.5}


def mix_layers(layers, sections, dur, smooth=0.35):
    """sections: [(t, intensity)] sorted; returns mono music with per-layer gating by intensity (0 = silent)"""
    n = len(layers["pad"])
    tt = np.arange(n) / SR
    ts = [0.0] + [s[0] for s in sections]
    iv = [sections[0][1] if sections else 0.8] + [s[1] for s in sections]
    inten = np.zeros(n)
    for i, t in enumerate(ts):
        inten[tt >= t] = iv[i]
    k = max(1, int(smooth * SR))
    from scipy.ndimage import uniform_filter1d
    inten = uniform_filter1d(inten, k)
    out = np.zeros(n)
    gains = {"pad": 0.9, "bass": 1.0, "drums": 0.9, "mel": 0.8}
    for name, thr in LAYER_AT.items():
        g = np.clip((inten - thr) / 0.18, 0, 1)
        out += layers[name] * g * gains[name]
    return out * np.clip(inten / 0.04, 0, 1)
