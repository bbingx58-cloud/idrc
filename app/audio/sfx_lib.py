# Procedural SFX library: every kind is synthesized from noise / modal / additive building blocks (numpy + scipy only).
# Registry: REG[kind] = Kind(fn, desc, use, params). fn(r, p) -> (audio mono|stereo, anchor_seconds)
#   anchor = moment of greatest emphasis inside the sound (the hit, the whoosh passing): the event time `t` is placed
#   ON the anchor; long evolving sounds (riser, roll, crowd, ...) have anchor 0 (t = start).
import numpy as np
from scipy import signal
from dsp import (SR, TAU, ns, tt, rng, lp, hp, bp, reson, resbank, peq, colored, smooth_noise, fades, shape, phase, modal,
                  pan, st, widen, add_at, stick_slip)

REG = {}
SURFACES = ["wood", "stone", "grass", "sand", "snow", "water"]


class Kind:
    def __init__(self, name, fn, desc, use, params, anchor_note):
        self.name, self.fn, self.desc, self.use, self.params, self.anchor_note = name, fn, desc, use, params, anchor_note


def sfx(name, desc, use, params=None, anchor="t = moment of the hit", lvl=-8.0):
    def deco(fn):
        REG[name] = Kind(name, fn, desc, use, dict(params or {}), anchor)
        fn.lvl = lvl            # loudness of a gain_db=0 event relative to the voice (LU, max 100 ms RMS)
        return fn
    return deco


def _len(p, d):
    v = p.get("len")
    return float(v) if v else d


def _t(n):
    return np.arange(n) / SR


def _exp_env(t, tau, att=0.0008):
    return np.exp(-t / tau) * (1 - np.exp(-t / att))


def _nz(r, n):
    return r.standard_normal(n)


def _bpshape(x, fc, width=0.8, nper=1024, hop=256):
    """band-pass whose centre follows fc(T) (Hz, array over STFT frames); width in octaves (sigma)"""
    return shape(x, lambda T, F: np.exp(-0.5 * (np.log2(np.maximum(F[:, None], 20) / np.maximum(fc(T), 30)[None, :]) / width) ** 2), nper, hop)


def bubbles(dur, r, rate, f_lo=300, f_hi=2500, tau=(0.008, 0.035), env=None, rise=(4, 12)):
    """cloud of rising-pitch bubble plinks; rate = bubbles per second (float or array over samples)"""
    n = ns(dur)
    y = np.zeros(n)
    rt = np.full(n, float(rate)) if np.isscalar(rate) else rate
    lam = rt.mean() * dur
    cnt = int(max(1, lam))
    cdf = np.cumsum(rt)
    cdf /= cdf[-1]
    times = np.sort(np.interp(r.uniform(0, 1, cnt), cdf, np.arange(n)) / SR)
    for tm in times:
        k = ns(tm)
        a = 1.0 if env is None else env[min(k, n - 1)]
        if a < 0.02:
            continue
        f = np.exp(r.uniform(np.log(f_lo), np.log(f_hi)))
        tau_b = r.uniform(*tau)
        m = ns(tau_b * 5)
        tb = np.arange(m) / SR
        fr = f * (1 + r.uniform(*rise) * tb)
        b = np.sin(phase(fr)) * np.exp(-tb / tau_b) * (1 - np.exp(-tb / 0.0008))
        add_at(y, b * a * r.uniform(0.3, 1.0), tm)
    return y


def clink(r, f0=None, dur=0.12, bright=1.0):
    f0 = f0 or np.exp(r.uniform(np.log(1800), np.log(5200)))
    modes = [(f0, 1.0, r.uniform(0.012, 0.03)), (f0 * r.uniform(2.3, 2.9), 0.5 * bright, 0.01), (f0 * r.uniform(3.9, 5.1), 0.25 * bright, 0.006)]
    y = modal(dur, modes, r)
    t = tt(dur)
    return y + hp(_nz(r, len(t)), 3000) * np.exp(-t / 0.0008) * 0.4


def rattle(dur, r, density=30.0, decay=2.5, lo=1600, hi=5500):
    n = ns(dur)
    y = np.zeros(n)
    times = np.sort(r.uniform(0, dur, int(density * dur) + 1))
    for tm in times:
        a = np.exp(-decay * tm / dur)
        add_at(y, clink(r, np.exp(r.uniform(np.log(lo), np.log(hi))), 0.1) * a * r.uniform(0.4, 1.0), tm)
    return y


WOOD = [(230, 9, 1.0), (520, 12, 0.8), (940, 14, 0.55), (1650, 16, 0.35), (2800, 18, 0.18)]
TIMBER = [(95, 7, 1.0), (180, 9, 0.9), (330, 11, 0.7), (560, 12, 0.5), (930, 14, 0.3), (1500, 15, 0.15)]


def _creak(dur, r, rate0, rate1, modes=WOOD, rough=0.12, noise=0.05, scale=1.0, env_pts=None):
    n = ns(dur)
    u = np.linspace(0, 1, 64)
    rate = rate0 + (rate1 - rate0) * u + 0.15 * (rate0 + rate1) / 2 * np.sin(np.pi * u) * r.uniform(-1, 1)
    ep = env_pts or [(0, 0), (0.15, 1), (0.7, 0.85), (1.0, 0)]
    env = np.interp(np.linspace(0, 1, n), [a for a, _ in ep], [b for _, b in ep])
    x = stick_slip(dur, rate, r, rough, env)
    y = resbank(x, [(f * scale * r.uniform(0.94, 1.06), q, g) for f, q, g in modes])
    y += noise * bp(_nz(r, n), 400, 4000, 1) * env
    return fades(y, 0.004, 0.03)


# ================================================================ WHOOSHES
def _sweep(r, dur, f0, f1, f2, peak, width=0.8, tail=0.25, air=0.15, stereo=0.0):
    n = ns(dur)
    t = _t(n)
    nz = colored(n, r, 0.6)
    env = np.where(t < peak, (t / max(peak, 1e-3)) ** 2.2, np.exp(-(t - peak) / tail))
    env = env * np.clip((dur - t) / 0.05, 0, 1)
    pos = np.where(t < peak, f0 * (f1 / f0) ** (t / max(peak, 1e-3)), f1 * (f2 / f1) ** np.clip((t - peak) / max(dur - peak, 1e-3), 0, 1))
    y = _bpshape(nz, lambda T: np.interp(T, t, pos), width)
    y = (y * env + air * hp(nz, 4000) * env ** 2)
    y = fades(y, 0.005, 0.04)
    if stereo:
        p = np.linspace(-stereo, stereo, n)
        th = (p + 1) * np.pi / 4
        return np.stack([y * np.cos(th), y * np.sin(th)]) * np.sqrt(2)
    return y


@sfx("whoosh", "Airy rush of wind: band-limited noise that swells up and fades out, a mid-frequency sweep, slightly left to right.",
     "Fast camera moves, a character or object zipping past, a cut transition between shots, a scene wipe.",
     {"len": "0.4-1.5 s (default 0.7)"}, "t = the moment it passes the viewer (the loudest point)", lvl=-10)
def whoosh(r, p):
    d = _len(p, 0.7)
    return _sweep(r, d, 350, 2400, 500, d * 0.38, 0.8, d * 0.3, stereo=0.5), d * 0.38


@sfx("whoosh_fast", "Short, bright and sharp 'fwip' of air with a quick peak and a tight tail.",
     "Hard cuts, snappy UI-style transitions, a punch or a tail whip, a blink-fast dash.", {"len": "0.15-0.6 s (default 0.3)"},
     "t = the peak", lvl=-9)
def whoosh_fast(r, p):
    d = _len(p, 0.3)
    return _sweep(r, d, 900, 5200, 1500, d * 0.3, 0.7, d * 0.2, air=0.3, stereo=0.4), d * 0.3


@sfx("swoosh_up", "A rising airy sweep (pitch and brightness climb) ending in a bright puff; like something launching upwards.",
     "Rocket or character launched into the sky, camera tilting up, an object lifted, cheerful 'up' transition.",
     {"len": "0.4-1.5 s (default 0.8)"}, "t = the top of the sweep (end)", lvl=-10)
def swoosh_up(r, p):
    d = _len(p, 0.8)
    return _sweep(r, d, 200, 6500, 6000, d * 0.92, 0.7, 0.05, air=0.25, stereo=0.0), d * 0.92


@sfx("swoosh_down", "A falling airy sweep: starts bright and loud, sinks to a low breath; like something plunging or being dropped.",
     "Character or object falling, camera dropping, deflating moment, a 'down' transition.", {"len": "0.4-1.5 s (default 0.8)"},
     "t = the start of the fall", lvl=-10)
def swoosh_down(r, p):
    d = _len(p, 0.8)
    return _sweep(r, d, 6000, 5500, 180, 0.04, 0.7, d * 0.45, air=0.25), 0.04


@sfx("swish", "Tiny soft cloth or limb swish, a quick light hiss of high-passed noise.",
     "Arm wave, cape flick, sword or stick swing, a hat tipping, quick small gestures.", {"len": "0.1-0.4 s (default 0.18)"},
     "t = the peak", lvl=-14)
def swish(r, p):
    d = _len(p, 0.18)
    n = ns(d)
    t = _t(n)
    env = np.sin(np.pi * np.clip(t / d, 0, 1)) ** 1.6
    y = bp(_nz(r, n), 1800, 9000, 1) * env
    return pan(y, r.uniform(-0.3, 0.3)), d * 0.5


# ================================================================ IMPACTS
@sfx("impact", "Heavy cinematic hit: a deep sub thump with a pitch drop, a crunch of noise on top and a short low ring.",
     "A big beat landing: something huge hits the ground, a title slam, a dramatic reveal, a heavy collision.",
     {"len": "0.5-2 s (default 1.2)"}, lvl=-3)
def impact(r, p):
    d = _len(p, 1.2)
    n = ns(d)
    t = _t(n)
    body = np.sin(phase(52 * (1 + 1.6 * np.exp(-t / 0.03)))) * np.exp(-t / (d * 0.22))
    crunch = lp(_nz(r, n), 2500, 2) * np.exp(-t / 0.05) * 1.1 + hp(_nz(r, n), 3000) * np.exp(-t / 0.012) * 0.6
    ring = modal(d, [(r.uniform(90, 110), 0.5, 0.25), (r.uniform(170, 210), 0.35, 0.15), (r.uniform(330, 400), 0.2, 0.08)], r)
    y = (1.6 * body + crunch + ring) * (1 - np.exp(-t / 0.0006))
    return fades(y, 0.0, 0.1), 0.0


@sfx("thud", "Solid low thump, like a sack or a body landing on the ground: round and short with a hint of dull slap.",
     "Something dropping, a character landing, a closed door bump, a fall that is not too hard.", {"len": "0.2-0.8 s (default 0.4)"},
     lvl=-5)
def thud(r, p):
    d = _len(p, 0.4)
    n = ns(d)
    t = _t(n)
    y = 1.5 * np.sin(phase(78 * (1 + 0.5 * np.exp(-t / 0.02)))) * np.exp(-t / 0.09)
    y += lp(_nz(r, n), 700, 2) * np.exp(-t / 0.02) * 0.9 + bp(_nz(r, n), 1200, 4000, 1) * np.exp(-t / 0.004) * 0.25
    return fades(y * (1 - np.exp(-t / 0.0007)), 0, 0.05), 0.0


@sfx("thud_soft", "Muffled soft bump, like something landing on carpet, grass or a pillow.",
     "Gentle landings, a hat dropping, a soft body bump, something placed down quietly.", {"len": "0.15-0.6 s (default 0.3)"}, lvl=-10)
def thud_soft(r, p):
    d = _len(p, 0.3)
    n = ns(d)
    t = _t(n)
    y = np.sin(phase(65 * (1 + 0.3 * np.exp(-t / 0.03)))) * np.exp(-t / 0.06) + lp(_nz(r, n), 300, 2) * np.exp(-t / 0.03) * 0.6
    return fades(y * (1 - np.exp(-t / 0.003)), 0, 0.05), 0.003


@sfx("stomp", "A heavy foot stamp: boom of floor, a dull ground knock and a puff of dust noise.",
     "A giant or an angry character stomping, a marching beat, a tantrum, a heavy footstep for emphasis.",
     {"len": "0.3-1 s (default 0.5)"}, lvl=-5)
def stomp(r, p):
    d = _len(p, 0.5)
    n = ns(d)
    t = _t(n)
    boom = np.sin(phase(r.uniform(48, 58) * (1 + 0.35 * np.exp(-t / 0.025)))) * np.exp(-t / 0.13) * 2.0
    ground = modal(d, [(r.uniform(140, 190), 0.6, 0.04), (r.uniform(300, 420), 0.4, 0.03), (r.uniform(700, 1000), 0.2, 0.02)], r)
    dust = bp(_nz(r, n), 400, 5000, 1) * np.exp(-t / 0.035) * 0.55
    y = (boom + ground + dust) * (1 - np.exp(-t / 0.0008))
    return fades(y, 0, 0.06), 0.0


# ================================================================ COMIC
@sfx("hit_comic", "Cartoon punch: a snappy slap of noise plus a falling 'bwap' tone and a short wooden knock.",
     "Slapstick punch or slap, a character getting bonked in a fight, a comedic collision, a hit that sends stars.",
     {"len": "0.2-0.6 s (default 0.35)"}, lvl=-4)
def hit_comic(r, p):
    d = _len(p, 0.35)
    n = ns(d)
    t = _t(n)
    tone = np.sin(phase(520 * np.exp(-t / 0.05) + 130)) * np.exp(-t / 0.09) * 1.2
    slap = bp(_nz(r, n), 700, 6000, 1) * np.exp(-t / 0.022) * 1.2
    knock = modal(d, [(310, 0.5, 0.03), (780, 0.3, 0.02)], r)
    return fades((tone + slap + knock) * (1 - np.exp(-t / 0.0005)), 0, 0.05), 0.0


@sfx("boing", "Springy cartoon 'boioioing': a tone that wobbles up and down in pitch like a bent spring, decaying.",
     "Bouncing, a trampoline, a spring, a character bouncing off something, a doorstop twang, wobbly landings.",
     {"len": "0.4-1.5 s (default 0.8)", "pitch": "semitones"}, lvl=-7)
def boing(r, p):
    d = _len(p, 0.8)
    n = ns(d)
    t = _t(n)
    f = 260 * (1 + 0.9 * np.exp(-t / 0.35) * np.sin(TAU * 9.5 * (t + 0.08 * t * t * 6) + 0.4)) * (1 + 0.3 * np.exp(-t / 0.2))
    ph = phase(f)
    y = (np.sin(ph) + 0.4 * np.sin(2 * ph) + 0.2 * np.sin(3 * ph)) * np.exp(-t / (d * 0.4))
    return fades(y * (1 - np.exp(-t / 0.003)), 0, 0.06), 0.0


@sfx("pop", "A short round 'bloop' pop: a bubble bursting, quick falling sine blip with a tiny click.",
     "Something appearing or disappearing, a bubble pop, a cork, a poke, a small comedic reveal.", {"len": "0.05-0.3 s (default 0.12)"},
     lvl=-8)
def pop(r, p):
    d = _len(p, 0.12)
    n = ns(d)
    t = _t(n)
    y = np.sin(phase(1100 * np.exp(-t / 0.018) + 250)) * np.exp(-t / 0.025) * 1.2
    y += hp(_nz(r, n), 3000) * np.exp(-t / 0.0015) * 0.3
    return fades(y * (1 - np.exp(-t / 0.0004)), 0, 0.02), 0.0


@sfx("bonk", "Hollow wooden 'bonk', like hitting a coconut or a log with a mallet; pitch falls slightly.",
     "A head bonk, a frying pan hit, a character walking into a pole, a wooden hammer tap.", {"len": "0.15-0.6 s (default 0.3)"},
     lvl=-6)
def bonk(r, p):
    d = _len(p, 0.3)
    t = tt(d)
    f = r.uniform(330, 390)
    y = modal(d, [(f, 1.0, 0.07), (f * 2.3, 0.45, 0.04), (f * 3.9, 0.2, 0.02)], r, glide=0.18, glide_tau=0.03)
    y += hp(_nz(r, len(t)), 2500) * np.exp(-t / 0.0015) * 0.35
    return fades(y, 0.0003, 0.05), 0.0


def _slide(r, d, f0, f1, wob):
    n = ns(d)
    t = _t(n)
    u = np.clip(t / d, 0, 1)
    f = f0 * (f1 / f0) ** (u ** 1.3) * (1 + wob * np.sin(TAU * 6.5 * t) * np.minimum(1, t / 0.2))
    ph = phase(f)
    y = np.sin(ph) + 0.12 * np.sin(2 * ph) + 0.05 * np.sin(3 * ph)
    y *= np.minimum(1, t / 0.01) * np.minimum(1, (d - t) / 0.04)
    return y * 0.8


@sfx("slide_whistle_up", "Slide whistle swooping upward, a pure wobbly tone that glides from low to high.",
     "Cartoon surprise, something rising or drifting up, a sly idea, a comedic 'ooh' moment.", {"len": "0.3-1.5 s (default 0.7)"},
     "t = start", lvl=-10)
def sw_up(r, p):
    return _slide(r, _len(p, 0.7), 400, 2000, 0.012), 0.0


@sfx("slide_whistle_down", "Slide whistle swooping downward from high to low; the classic cartoon fall or fail.",
     "Something falling off a cliff, a deflating plan, a character slipping, a comedic failure.", {"len": "0.3-1.5 s (default 0.8)"},
     "t = start", lvl=-10)
def sw_down(r, p):
    return _slide(r, _len(p, 0.8), 2100, 300, 0.012), 0.0


# ================================================================ BREAKING
@sfx("snap", "Sharp dry snap, like a twig or a thin chain link breaking: a bright click followed by a tiny ring.",
     "A rope or bolt giving way, a twig under foot, finger snap, something breaking in tension.", {"len": "0.1-0.6 s (default 0.3)"},
     lvl=-5)
def snap(r, p):
    d = _len(p, 0.3)
    n = ns(d)
    t = _t(n)
    y = bp(_nz(r, n), 1500, 12000, 2) * np.exp(-t / 0.002) * 2.0
    y += modal(d, [(r.uniform(2400, 3200), 0.5, 0.05), (r.uniform(5200, 6400), 0.3, 0.03)], r) * 0.5
    y += np.sin(phase(150 * np.exp(-t / 0.03) + 90)) * np.exp(-t / 0.03) * 0.5
    y[: ns(0.0004)] += 1.0
    return fades(y, 0, 0.04), 0.0


@sfx("crack", "A deeper wooden crack, like a branch or plank splitting, with a low thump and a splintering tail.",
     "A beam or board breaking, a tree limb, ice cracking, a wall splitting before collapse.", {"len": "0.3-1.2 s (default 0.6)"},
     lvl=-4)
def crack(r, p):
    d = _len(p, 0.6)
    n = ns(d)
    t = _t(n)
    y = bp(_nz(r, n), 600, 9000, 2) * np.exp(-t / 0.006) * 2.0
    y += modal(d, [(r.uniform(160, 220), 0.8, 0.08), (r.uniform(520, 700), 0.5, 0.05), (r.uniform(1200, 1700), 0.3, 0.03)], r)
    sp = np.zeros(n)
    for tm in np.sort(r.uniform(0.02, d * 0.8, 14)):
        add_at(sp, bp(_nz(r, ns(0.02)), 800, 6000, 1) * np.exp(-tt(0.02) / 0.004) * r.uniform(0.2, 0.7), tm)
    y += sp * 0.8 + np.sin(phase(85 * np.exp(-t / 0.05) + 60)) * np.exp(-t / 0.08) * 0.8
    return fades(y, 0, 0.1), 0.0


@sfx("creak", "A wooden creak, like an old door or a loaded plank: squeaky stick-slip friction with a pitch bend.",
     "Old bridges, doors, floorboards, ship decks, anything straining or opening slowly; builds suspense.",
     {"len": "0.3-2 s (default 0.8)", "pitch": "semitones"}, "t = start", lvl=-12)
def creak(r, p):
    d = _len(p, 0.8)
    return _creak(d, r, r.uniform(70, 110), r.uniform(150, 240), WOOD, 0.15), 0.0


@sfx("groan", "Long low groan of heavy timber or iron under strain: slow rubbing creak plus a deep wavering moan.",
     "Structure about to fail, giant creature stirring, ship hull, tense build before a collapse or fall.",
     {"len": "1-4 s (default 2.0)"}, "t = start", lvl=-9)
def groan(r, p):
    d = _len(p, 2.0)
    n = ns(d)
    t = _t(n)
    env = np.clip(np.sin(np.pi * t / d) ** 0.7, 0, 1)
    x = stick_slip(d, np.linspace(14, 34, 64), r, 0.2, env)
    y = resbank(x, [(f * r.uniform(0.96, 1.04), q, g) for f, q, g in TIMBER]) * 0.8
    mf = np.linspace(46, 68, n) * (1 + 0.04 * smooth_noise(n, r, 1.5))
    ph = phase(mf)
    moan = sum(np.sin(k * ph) / k for k in range(1, 10))
    y += bp(moan, 150, 800, 2) * env * 0.5
    return fades(y, 0.15, 0.2), 0.0


# ================================================================ WATER
@sfx("splash_small", "Small splash: a quick slap of water, a burst of bubbles and a few droplets. Something light dropped in water.",
     "A pebble, a foot, a fish or a hat falling into water, someone dipping a hand, a small plop.",
     {"len": "0.3-1.2 s (default 0.7)"}, lvl=-7)
def splash_small(r, p):
    d = _len(p, 0.7)
    n = ns(d)
    t = _t(n)
    y = bp(_nz(r, n), 500, 7000, 1) * np.exp(-t / 0.04) * (1 - np.exp(-t / 0.002)) * 1.2
    y += np.sin(phase(300 * np.exp(-t / 0.03) + 100)) * np.exp(-t / 0.06) * 0.6
    y += bubbles(d, r, 90 * np.exp(-t / 0.2) + 6, 400, 2800, (0.006, 0.025), np.exp(-t / 0.3)) * 0.9
    y += bubbles(d, r, 40 * np.exp(-t / 0.3) + 2, 1500, 5000, (0.003, 0.01), np.exp(-t / 0.35), (8, 25)) * 0.5
    return fades(y, 0, 0.1), 0.0


@sfx("splash_big", "Big splash: deep boom of water displaced, a wide wet slap, then a long cascade of bubbles and spray.",
     "Large things falling into a river or sea (a bridge, a person off a cliff, a cannonball), a belly flop.",
     {"len": "1-3.5 s (default 2.4)"}, lvl=-3)
def splash_big(r, p):
    d = _len(p, 2.4)
    n = ns(d)
    t = _t(n)
    nz = _nz(r, n)
    thump = np.exp(-t / 0.2) * np.sin(phase(58 * (1 + 0.5 * np.exp(-t / 0.025)))) * 2.0
    slap = bp(nz, 250, 7000, 1) * np.exp(-t / 0.035) * 1.6
    body_env = (1 - np.exp(-t / 0.02)) * (0.6 * np.exp(-t / 0.18) + 0.4 * np.exp(-t / 0.7))
    body = _bpshape(colored(n, r, 0.4), lambda T: 900 + 1800 * np.exp(-T / 0.4), 1.4) * body_env * 1.4
    bub = bubbles(d, r, 700 * np.exp(-t / 0.5) + 20, 250, 2600, (0.006, 0.03), np.exp(-t / 0.8)) * 1.1
    se = np.clip((t - 0.25) / 0.2, 0, 1) * np.exp(-np.maximum(t - 0.45, 0) / 0.55)
    spray = bubbles(d, r, 400 * se + 3, 1200, 5000, (0.003, 0.012), se, (8, 25)) * 0.6 + hp(nz, 3000) * se * 0.06
    return fades(thump + slap + body + bub + spray, 0, 0.3), 0.0


@sfx("drip", "A single water droplet 'plink': a tiny rising bubble tone with a soft echo.",
     "A leaky ceiling, a tap, cave or sewer ambience, a tense quiet beat, sweat; repeat with different seeds.",
     {"len": "0.15-0.6 s (default 0.3)", "pitch": "semitones"}, lvl=-14)
def drip(r, p):
    d = _len(p, 0.3)
    n = ns(d)
    t = _t(n)
    f0 = r.uniform(1100, 1700)
    y = np.sin(phase(f0 * (1 + 2.5 * t))) * np.exp(-t / 0.035) * (1 - np.exp(-t / 0.0008))
    y += 0.25 * hp(_nz(r, n), 4000) * np.exp(-t / 0.001)
    e = np.zeros(n)
    add_at(e, y * 0.3, 0.09)
    return fades(y + e, 0, 0.05), 0.0


# ================================================================ CRASH
@sfx("crash", "Chaotic crash of debris and metal or glass: a wide noise burst followed by a scatter of clinks and clatter.",
     "Things collapsing or falling over, a kitchen disaster, a cart overturned, a bridge falling apart.",
     {"len": "0.8-3 s (default 1.6)"}, lvl=-3)
def crash(r, p):
    d = _len(p, 1.6)
    n = ns(d)
    t = _t(n)
    y = bp(_nz(r, n), 200, 9000, 1) * np.exp(-t / 0.12) * 1.3 * (1 - np.exp(-t / 0.001))
    y += rattle(d, r, 45, 3.0, 700, 4800) * 0.7
    y += np.sin(phase(70 * np.exp(-t / 0.05) + 45)) * np.exp(-t / 0.15) * 1.0
    cl = np.zeros(n)
    for tm in np.sort(r.uniform(0.05, d * 0.8, 20)):
        add_at(cl, modal(0.25, [(r.uniform(150, 500), 0.8, 0.04), (r.uniform(700, 1600), 0.4, 0.025)], r) * r.uniform(0.2, 0.8), tm)
    return fades(y + cl * 0.6, 0, 0.3), 0.0


@sfx("rubble", "Rolling and tumbling stones: many dull knocks and gritty clatter that start dense and thin out.",
     "Collapse aftermath, rockfall, a wall coming down, avalanche of small stones, ruins settling.",
     {"len": "1-4 s (default 2.2)"}, lvl=-5)
def rubble(r, p):
    d = _len(p, 2.2)
    n = ns(d)
    t = _t(n)
    y = lp(_nz(r, n), 900, 2) * np.exp(-t / (d * 0.3)) * (1 - np.exp(-t / 0.01)) * 0.9
    cnt = int(60 + 40 * d)
    tm = d * (r.uniform(0, 1, cnt) ** 1.7)
    for ti in np.sort(tm):
        f = np.exp(r.uniform(np.log(120), np.log(1400)))
        a = np.exp(-ti / (d * 0.45)) * r.uniform(0.2, 1.0)
        add_at(y, modal(0.12, [(f, 1.0, 0.012), (f * 2.4, 0.4, 0.007)], r) * a * 0.7, ti)
    y += hp(_nz(r, n), 3000) * np.exp(-t / (d * 0.2)) * 0.05
    return fades(y, 0.0, 0.3), 0.0


@sfx("glass_break", "Shattering glass: a sharp burst then a shower of high tinkling shards.",
     "A window, bottle or mirror breaking, an ice sculpture dropping, a fragile thing ruined.", {"len": "0.6-2 s (default 1.2)"}, lvl=-5)
def glass_break(r, p):
    d = _len(p, 1.2)
    n = ns(d)
    t = _t(n)
    y = hp(_nz(r, n), 2500) * np.exp(-t / 0.03) * 1.3
    for tm in np.sort(r.uniform(0.0, d * 0.8, 60) ** 1.3 * 0.9):
        add_at(y, clink(r, np.exp(r.uniform(np.log(2500), np.log(9500))), 0.1, 1.2) * np.exp(-tm / (d * 0.4)) * r.uniform(0.2, 0.9), tm)
    return fades(y, 0, 0.2), 0.0


# ================================================================ BELLS
def _bell(r, f, d, bright=1.0, tau=1.0):
    t = tt(d)
    modes = [(f, 1.0, 1.4 * tau), (f * 2.0, 0.6, 0.9 * tau), (f * 2.4, 0.5, 0.7 * tau), (f * 3.0, 0.35, 0.5 * tau), (f * 4.2, 0.25 * bright, 0.3 * tau),
             (f * 5.4, 0.15 * bright, 0.2 * tau), (f * 6.8, 0.08 * bright, 0.12 * tau)]
    y = modal(d, modes, r)
    return y + hp(_nz(r, len(t)), 3000) * np.exp(-t / 0.001) * 0.2


@sfx("bell", "A church or hand bell strike: rich metallic tone with inharmonic overtones and a long ring-out.",
     "Church clock, school bell, ship bell, a solemn or funny 'dong', start of a round, a hotel counter.",
     {"len": "1-4 s (default 2.5)", "pitch": "semitones"}, lvl=-9)
def bell(r, p):
    d = _len(p, 2.5)
    return fades(_bell(r, 440 * r.uniform(0.95, 1.05), d, 1.0, d / 2.5) * 0.7, 0.0003, 0.3), 0.0


@sfx("ding", "A single bright small bell 'ding': clean high metallic ping with a short ring.",
     "Correct answer, a notification, an idea popping up, elevator arrival, a point scored, a counter bell.",
     {"len": "0.4-2 s (default 0.9)", "pitch": "semitones"}, lvl=-9)
def ding(r, p):
    d = _len(p, 0.9)
    return fades(_bell(r, 1568, d, 0.6, d / 0.9 * 0.5) * 0.7, 0.0003, 0.15), 0.0


@sfx("chime", "Soft wind-chime tinkle: a loose cascade of 4-6 gentle pentatonic bell notes.",
     "Dreamy transitions, a magical or peaceful moment, a flashback, morning, a soft scene opening.",
     {"len": "1-3 s (default 1.8)"}, "t = start", lvl=-11)
def chime(r, p):
    d = _len(p, 1.8)
    n = ns(d)
    y = np.zeros(n)
    sc = [79, 81, 84, 86, 88, 91]
    tm = 0.0
    for i in range(r.integers(4, 7)):
        m = sc[int(r.integers(len(sc)))]
        f = 440 * 2 ** ((m - 69) / 12)
        add_at(y, _bell(r, f, min(1.6, d), 0.4, 0.6) * r.uniform(0.4, 0.9) * 0.5, tm)
        tm += r.uniform(0.06, 0.3) * (d / 1.8)
    return fades(y, 0.0003, 0.3), 0.0


@sfx("sparkle", "Glittery rising twinkle: quick ascending high bell notes with a dusting of tiny glints.",
     "Magic dust, a shiny reveal, a star, a clean or fixed thing, a wish granted, a cute highlight.",
     {"len": "0.4-1.5 s (default 0.8)"}, "t = start", lvl=-11)
def sparkle(r, p):
    d = _len(p, 0.8)
    n = ns(d)
    y = np.zeros(n)
    steps = 12
    sc = [0, 2, 4, 7, 9, 12, 14, 16, 19, 21, 24, 26]
    for i in range(steps):
        f = 1046 * 2 ** (sc[i] / 12) * (1 if i < 11 else 1)
        if f > 12000:
            continue
        tm = i * d * 0.5 / steps
        add_at(y, modal(0.5, [(f, 1.0, 0.18), (f * 2.76, 0.25, 0.06)], r) * (0.5 + 0.5 * i / steps), tm)
    for tm in r.uniform(0, d, 25):
        add_at(y, modal(0.12, [(r.uniform(5000, 10000), 1.0, 0.03)], r) * r.uniform(0.1, 0.4), tm)
    return fades(y * 0.6, 0.0003, 0.2), 0.0


# ================================================================ BUILDS / BIG
@sfx("riser", "Tension riser: noise and a tone that climb in pitch and loudness with an accelerating shimmer, ending abruptly at the top.",
     "Build-up before a reveal, drop or punchline; a countdown feel; use ending exactly where the next big thing lands.",
     {"len": "1-8 s (default 3)"}, "t = START; the peak arrives at t+len", lvl=-9)
def riser(r, p):
    d = _len(p, 3.0)
    n = ns(d)
    t = _t(n)
    u = t / d
    nz = colored(n, r, 0.3)
    y = _bpshape(nz, lambda T: 300 * (14 ** np.clip(T / d, 0, 1)), 0.9, 2048, 512)
    f = 220 * (6 ** u ** 1.5)
    y = y * 1.2 + 0.35 * np.sin(phase(f)) + 0.2 * np.sin(phase(f * 1.5))
    am = 1 - 0.4 * (0.5 + 0.5 * np.sin(TAU * (3 + 14 * u ** 2) * t))
    y *= am * u ** 1.8
    return fades(y, 0.05, 0.004), 0.0


@sfx("downlifter", "Falling sweep: a loud bright noise-and-tone whoosh that sinks in pitch and fades to nothing.",
     "Release after a big moment, deflation, a scene winding down, a falling transition after an impact.",
     {"len": "0.8-5 s (default 2)"}, "t = start (the loudest point)", lvl=-10)
def downlifter(r, p):
    d = _len(p, 2.0)
    n = ns(d)
    t = _t(n)
    u = t / d
    y = _bpshape(colored(n, r, 0.3), lambda T: 5000 * (0.05 ** np.clip(T / d, 0, 1)), 0.9, 2048, 512)
    f = 1200 * (0.15 ** u)
    y = y + 0.3 * np.sin(phase(f))
    y *= (1 - u) ** 1.6 * (1 - np.exp(-t / 0.01))
    return fades(y, 0.0, 0.05), 0.0


@sfx("boom", "Deep rolling sub-bass boom with a rumble tail, like distant thunder or a cannon heard through the floor.",
     "Explosion, thunder, a big door or monster, a dramatic title hit, a bass drop.", {"len": "1-4 s (default 2.5)"}, lvl=-3)
def boom(r, p):
    d = _len(p, 2.5)
    n = ns(d)
    t = _t(n)
    y = 2.0 * np.sin(phase(42 * (1 + 1.2 * np.exp(-t / 0.08)))) * np.exp(-t / (d * 0.3))
    y += lp(_nz(r, n), 180, 2) * 1.5 * np.exp(-t / (d * 0.35)) * np.minimum(1, t / 0.03)
    y += lp(_nz(r, n), 2000, 1) * np.exp(-t / 0.04) * 0.5
    return fades(y * (1 - np.exp(-t / 0.002)), 0, 0.3), 0.0


def _snare_hit(r, vel):
    n = ns(0.2)
    t = _t(n)
    body = np.sin(phase(196 * (1 + 0.07 * vel * np.exp(-t / 0.01)))) * np.exp(-t / 0.045) * 0.5
    wires = bp(_nz(r, n), 1700, 10500, 2) * np.exp(-t / (0.04 + 0.04 * vel)) * (1 - np.exp(-t / 0.0012))
    return (body + 0.9 * wires) * vel


@sfx("drum_roll", "Military snare drum roll: a rapid buzz of strokes that grows from soft to loud.",
     "Suspense before a reveal, circus act, a countdown to results, a trial, a spotlight moment.",
     {"len": "0.8-5 s (default 2)"}, "t = START; add a cymbal or impact at t+len", lvl=-8)
def drum_roll(r, p):
    d = _len(p, 2.0)
    n = ns(d + 0.2)
    y = np.zeros(n)
    tm, i = 0.0, 0
    while tm < d:
        u = tm / d
        v = (0.25 + 0.75 * u ** 1.3) * (0.85 + 0.3 * (i % 2)) * r.uniform(0.9, 1.08)
        add_at(y, _snare_hit(r, v), tm + r.normal(0, 0.002) if tm > 0 else 0)
        tm += 1 / 28.0
        i += 1
    return fades(y, 0.0, 0.1), 0.0


def cymbal_core(r, d, partials=150):
    n = ns(d)
    t = _t(n)
    y = np.zeros(n)
    fs = np.exp(r.uniform(np.log(380), np.log(12500), partials))
    for f in fs:
        y += r.uniform(0.3, 1.0) * np.exp(-t / (1.6 * (900 / f) ** 0.45)) * np.sin(TAU * f * t + r.uniform(0, TAU)) / np.sqrt(partials)
    y += hp(_nz(r, n), 5200, 2) * np.exp(-t / 0.7) * 0.6
    y = y * (1 - np.exp(-t / 0.002)) + bp(_nz(r, n), 2000, 9000, 1) * np.exp(-t / 0.006) * 0.8
    return fades(y, 0.0005, 0.2)


@sfx("cymbal", "Crash cymbal: a splashy burst of shimmering metallic noise that decays over a couple of seconds.",
     "Punchline hit (ba-dum-tss), a big finish, a transition accent, a dramatic stab.", {"len": "0.8-4 s (default 2.4)"}, lvl=-8)
def cymbal(r, p):
    return cymbal_core(r, _len(p, 2.4)) * 0.8, 0.0


@sfx("record_scratch", "Record-scratch screech: a vinyl 'wiiiirk' - a grating tone that wobbles and slides to a stop.",
     "Freeze-frame 'wait, what?', an awkward interruption, music stopping abruptly, a sudden twist.", {"len": "0.4-1.5 s (default 0.8)"},
     "t = start", lvl=-7)
def record_scratch(r, p):
    d = _len(p, 0.8)
    n = ns(d)
    t = _t(n)
    u = t / d
    f = 1300 * (0.08 ** u ** 0.8) * (1 + 0.25 * np.sin(TAU * (8 + 6 * u) * t))
    ph = phase(f)
    y = sum(np.sin(k * ph) / k ** 0.8 for k in range(1, 8))
    y = y * 0.5 + _bpshape(colored(n, r, 0.2), lambda T: 2500 * (0.3 ** np.clip(T / d, 0, 1)), 1.0) * 0.8
    y *= np.minimum(1, t / 0.006) * (1 - u) ** 0.5 * np.minimum(1, (d - t) / 0.03) * (0.7 + 0.3 * np.sin(TAU * 31 * t))
    return fades(y, 0, 0.02), 0.0


# ================================================================ CROWDS
def _vowel_noise(r, n, f1, f2, q=6.0):
    x = _nz(r, n)
    return reson(x, f1, q) + 0.6 * reson(x, f2, q)


@sfx("crowd_murmur", "Indistinct chatter of a crowd: dozens of overlapping mumbling voices with no readable words.",
     "Town square, audience waiting, party, market, a hall full of people, background for a gathering.",
     {"len": "1-30 s (default 3)"}, "t = start", lvl=-14)
def crowd_murmur(r, p):
    d = _len(p, 3.0)
    n = ns(d)
    out = np.zeros((2, n))
    for ch in range(2):
        y = np.zeros(n)
        for v in range(10):
            f0 = r.uniform(110, 260)
            f1, f2 = r.uniform(400, 800), r.uniform(1100, 2400)
            nz = _vowel_noise(r, n, f1, f2, 5.0)
            syl = np.clip(smooth_noise(n, r, r.uniform(3, 6)) + 0.3, 0, 1) ** 1.5
            gate = np.clip(smooth_noise(n, r, 0.7) * 2 + 0.3, 0, 1)
            y += nz * syl * gate
        out[ch] = y
    out = lp(out, 5500, 2) + hp(out, 200, 1) * 0.3
    return fades(out * 0.3, 0.2, 0.3), 0.0


@sfx("applause", "Audience applause: a dense patter of clapping hands that swells, sustains and thins out.",
     "A performance finishes, a speech, success celebration, a crowd approving; also comedic 'slow clap' with short len.",
     {"len": "1-12 s (default 3.5)"}, "t = start", lvl=-9)
def applause(r, p):
    d = _len(p, 3.5)
    n = ns(d)
    t = _t(n)
    env = np.clip(t / 0.35, 0, 1) ** 1.5 * np.clip((d - t) / (d * 0.45), 0, 1) ** 0.8
    out = np.zeros((2, n))
    people = 55
    for ch in range(2):
        x = np.zeros(n)
        times = r.uniform(0, d, int(people * d * 5))
        keep = r.uniform(0, 1, len(times)) < env[np.minimum((times * SR).astype(int), n - 1)]
        idx = (times[keep] * SR).astype(int)
        np.add.at(x, idx, r.uniform(0.3, 1.0, len(idx)))
        c = ns(0.012)
        k = np.exp(-np.arange(c) / SR / 0.0025) * np.sin(TAU * 1500 * np.arange(c) / SR + 1)
        x = signal.fftconvolve(x, k)[:n]
        out[ch] = x
    return fades(bp(out, 600, 9000, 1) * 0.7, 0.1, 0.2), 0.0


@sfx("crowd_gasp", "A crowd's collective 'ooooh' gasp: a swell of breathy vowel noise that rises quickly then tails off.",
     "Shock reveal, near-miss, something terrible about to happen, 'ooh' at a bad joke or impressive feat.",
     {"len": "0.5-2 s (default 1.1)"}, "t = start", lvl=-9)
def crowd_gasp(r, p):
    d = _len(p, 1.1)
    n = ns(d)
    t = _t(n)
    out = np.zeros((2, n))
    for ch in range(2):
        x = _vowel_noise(r, n, 600 + 150 * r.uniform(-1, 1), 1000, 4.0) + 0.4 * _vowel_noise(r, n, 800, 2000, 4.0)
        env = np.minimum(1, t / (d * 0.3)) ** 1.5 * np.exp(-np.maximum(t - d * 0.4, 0) / (d * 0.25))
        out[ch] = x * env
    return fades(out * 0.8, 0.02, 0.1), 0.0


def _vox(r, f0, d, formants, sweep=0.0):
    n = ns(d)
    t = _t(n)
    f = f0 * (1 + sweep * t / d) * (1 + 0.012 * np.sin(TAU * 5.5 * t + r.uniform(0, TAU)))
    ph = phase(f)
    y = sum(np.sin(k * ph + r.uniform(0, TAU)) / k ** 1.1 for k in range(1, 25) if k * f0 < 5500)
    out = np.zeros(n)
    for fc, q, g in formants:
        out += g * reson(y, fc, q)
    env = np.clip(t / 0.06, 0, 1) * np.clip((d - t) / 0.12, 0, 1)
    return out * env


@sfx("cheer", "A crowd cheering 'yaaay!': a dozen voices on a bright open vowel, rising then fading, with hand-clap fizz.",
     "Victory, a goal, birthday party, rescue success, kids celebrating; combine with applause.",
     {"len": "0.8-3 s (default 1.6)"}, "t = start", lvl=-9)
def cheer(r, p):
    d = _len(p, 1.6)
    n = ns(d)
    out = np.zeros((2, n))
    for v in range(14):
        f0 = r.uniform(150, 420)
        dv = d * r.uniform(0.7, 1.0)
        form = [(r.uniform(650, 850), 7, 1.0), (r.uniform(1100, 1500), 8, 0.6), (r.uniform(2400, 2900), 10, 0.25)]
        y = _vox(r, f0, dv, form, sweep=r.uniform(-0.1, 0.15))
        y = np.pad(y, (0, max(0, n - len(y))))[:n]
        out += pan(np.roll(y, ns(r.uniform(0, 0.15))), r.uniform(-0.8, 0.8))
    return fades(out * 0.12, 0.02, 0.15), 0.0


# ================================================================ FOOTSTEPS (surfaces)
def _step(r, surface, hard=1.0):
    d = 0.3
    n = ns(d)
    t = _t(n)
    nz = _nz(r, n)
    if surface == "wood":
        f = r.uniform(78, 118)
        y = np.exp(-t / r.uniform(0.028, 0.045)) * np.sin(phase(f * (1 + 0.18 * np.exp(-t / 0.012))))
        y += modal(d, [(r.uniform(170, 260), 0.6, 0.03), (r.uniform(380, 620), 0.45, 0.02), (r.uniform(800, 1300), 0.25, 0.01)], r)
        y += bp(nz, 500, 3500, 1) * np.exp(-t / 0.006) * 0.5 + hp(nz, 3500) * np.exp(-t / 0.0012) * 0.22 * hard
    elif surface == "stone":
        y = np.exp(-t / 0.03) * np.sin(phase(r.uniform(95, 130) * (1 + 0.1 * np.exp(-t / 0.01)))) * 0.6
        y += hp(nz, 1800) * np.exp(-t / 0.004) * 0.9
        y += modal(d, [(r.uniform(900, 1300), 0.3, 0.025), (r.uniform(2200, 3200), 0.25, 0.015)], r) * 0.5
    elif surface == "grass":
        y = np.sin(phase(r.uniform(60, 80) * np.ones(n))) * np.exp(-t / 0.035) * 0.55
        y += bp(nz, 700, 4500, 1) * (np.exp(-t / 0.05) * (1 - np.exp(-t / 0.012))) * 0.8
    elif surface == "sand":
        env = np.exp(-t / 0.07) * (1 - np.exp(-t / 0.008))
        grains = (r.uniform(0, 1, n) < 0.25 * env + 0.01) * nz
        y = bp(grains * 4 + nz * 0.3, 1200, 7000, 1) * env * 0.9 + np.sin(phase(np.full(n, 70.0))) * np.exp(-t / 0.03) * 0.3
    elif surface == "snow":
        env = np.exp(-t / 0.1) * (1 - np.exp(-t / 0.01))
        grains = (r.uniform(0, 1, n) < 0.06 * env + 0.004) * nz
        y = bp(grains * 6, 900, 4200, 2) * 1.2 + reson(grains * 3, r.uniform(2200, 3200), 12) * 0.4
        y += np.sin(phase(np.full(n, 60.0))) * np.exp(-t / 0.04) * 0.25
    elif surface == "water":
        y = np.sin(phase(r.uniform(90, 130) * (1 + 0.3 * np.exp(-t / 0.02)))) * np.exp(-t / 0.05) * 0.5
        y += bp(nz, 400, 6000, 1) * np.exp(-t / 0.045) * 0.7
        y += bubbles(d, r, 80 * np.exp(-t / 0.1) + 5, 400, 2600, (0.006, 0.02), np.exp(-t / 0.15)) * 0.6
    else:
        raise KeyError(surface)
    return fades(y * (1 - np.exp(-t / 0.0006)), 0, 0.05)


_STEP_DESC = {
    "wood": ("a hollow 'tok' of a shoe on wooden planks, with a low thump and a plank resonance", "bridges, docks, cabins, stages, floors"),
    "stone": ("a hard clicking 'tick' of a shoe on stone or cobbles, bright with a short ring", "town squares, castles, quays, pavements"),
    "grass": ("a soft muffled 'fff-thup' of a foot on grass: low thump with a rustle", "meadows, parks, fields, forest floor"),
    "sand": ("a gritty hissing 'shh' crunch of sand grains under a foot", "beach, desert, a sandbox"),
    "snow": ("a squeaky crunch of compacting snow: dense small grains with a high squeak", "winter scenes, mountains, arctic"),
    "water": ("a wet 'splosh' of a foot wading in shallow water, with bubbles", "puddles, shallows, rivers, rainy streets"),
}
for _s in SURFACES:
    def _mk(s):
        @sfx("footstep_" + s, "One footstep: " + _STEP_DESC[s][0] + ".", "Walking / running / marching on " + _STEP_DESC[s][1] + ". Repeat the event per step "
             "(the Processor's auto footsteps already do this for walking actors).", {"len": "n/a", "pitch": "semitones"}, lvl=-14)
        def f(r, p):
            return pan(_step(r, s, float(p.get("hard", 1.0))), r.uniform(-0.1, 0.1)), 0.0
        return f
    _mk(_s)


# ================================================================ SIGNALS / FANTASY
@sfx("clock_tick", "A dry clock 'tick-tock' pair: two short wooden clicks, the second slightly lower.",
     "Waiting, time running out, suspense, a bored classroom, a deadline; repeat once per second.", {"len": "n/a"}, "t = first tick", lvl=-12)
def clock_tick(r, p):
    n = ns(0.6)
    y = np.zeros(n)
    for i, (tm, f) in enumerate([(0.0, 2600), (0.5, 2100)]):
        c = modal(0.1, [(f, 1.0, 0.012), (f * 1.7, 0.4, 0.008)], r) + hp(_nz(r, ns(0.1)), 3000) * np.exp(-tt(0.1) / 0.001) * 0.4
        add_at(y, c, tm)
    return fades(y, 0, 0.05), 0.0


@sfx("alarm", "Electronic alarm: a harsh two-tone beeping siren repeated several times.",
     "Alarm clock, fire or security alarm, an emergency, a wake-up, a danger warning.", {"len": "0.8-5 s (default 2)"}, "t = start", lvl=-9)
def alarm(r, p):
    d = _len(p, 2.0)
    n = ns(d)
    t = _t(n)
    per = 0.5
    ph_ = (t % per) / per
    f = np.where(ph_ < 0.5, 880.0, 660.0)
    ph = phase(f)
    y = np.sign(np.sin(ph)) * 0.35 + np.sin(ph) * 0.4
    y *= (ph_ % 0.5 < 0.42) * np.minimum(1, (ph_ % 0.5) / 0.005)
    y = bp(y, 500, 5000, 1)
    return fades(y, 0.002, 0.02), 0.0


@sfx("zap", "Electric zap: a fast buzzing sawtooth that dives in pitch with crackling noise.",
     "Electric shock, laser or ray gun, a spark, a robot glitch, lightning near-miss, a static jolt.", {"len": "0.2-1 s (default 0.45)"},
     lvl=-7)
def zap(r, p):
    d = _len(p, 0.45)
    n = ns(d)
    t = _t(n)
    f = 2400 * np.exp(-t / 0.12) + 120 + 300 * np.sin(TAU * 60 * t)
    ph = phase(f)
    y = sum(np.sin(k * ph) / k for k in range(1, 12)) * 0.5
    cr = hp(_nz(r, n), 2500) * (r.uniform(0, 1, n) < 0.15) * 1.5
    y = (y + cr) * np.exp(-t / (d * 0.4)) * np.minimum(1, t / 0.001)
    return fades(y, 0, 0.05), 0.0


@sfx("magic", "Magical shimmer: a rising glassy glissando under swirling high bell tones and a sparkle tail.",
     "Spell casting, transformation, a fairy appearing, a wish, something enchanted switching on.", {"len": "0.8-3 s (default 1.6)"},
     "t = start", lvl=-9)
def magic(r, p):
    d = _len(p, 1.6)
    n = ns(d)
    t = _t(n)
    u = t / d
    f = 300 * (8 ** u ** 1.2)
    y = np.zeros(n)
    for k, g in [(1, 1.0), (2.01, 0.5), (3.02, 0.3)]:
        y += g * np.sin(phase(f * k) + 0.7 * np.sin(TAU * 6 * t)) * (0.6 + 0.4 * np.sin(TAU * 9 * t + k))
    y *= np.minimum(1, t / 0.1) * np.exp(-np.maximum(t - d * 0.6, 0) / (d * 0.2)) * 0.5
    for tm in np.sort(r.uniform(0.1, d, 40)):
        add_at(y, modal(0.35, [(r.uniform(2500, 9000), 1.0, 0.12)], r) * r.uniform(0.1, 0.5) * (0.4 + u[min(n - 1, ns(tm))]), tm)
    return fades(y, 0.01, 0.2), 0.0


@sfx("sad_glide", "Sad trombone 'wah wah wah-wahhh': a muted brassy tone stepping down and sagging in pitch.",
     "Failure, disappointment, a bad joke, a sad letdown, losing; the classic comedic fail.", {"len": "1-3 s (default 2)"}, "t = start", lvl=-9)
def sad_glide(r, p):
    d = _len(p, 2.0)
    s = d / 2.0
    notes = [(0.0, 0.4, 233.1), (0.45, 0.4, 220.0), (0.9, 0.4, 207.7), (1.35, 0.65, 196.0)]
    y = np.zeros(ns(d + 0.3))
    for ts, dn, f in notes:
        dn *= s
        n = ns(dn)
        t = _t(n)
        last = f == 196.0
        fr = f * (1 + 0.02 * np.sin(TAU * 5 * t)) * (2 ** (-(np.clip(t / dn - 0.4, 0, 1) * 1.5 * last) / 12 * 3) if last else 1)
        ph = phase(fr)
        x = sum(np.sin(k * ph) / k ** 0.9 for k in range(1, 20))
        wah = 350 + 700 * np.sin(np.pi * np.clip(t / dn, 0, 1))
        xs = np.zeros(n)
        for seg in range(0, n, 480):
            e = min(n, seg + 480)
            xs[seg:e] = x[seg:e]
        x = lp(x, 1100) * 0.7 + reson(x, 700, 2) * 0.3
        x *= np.minimum(1, t / 0.03) * np.minimum(1, (dn - t) / 0.05)
        add_at(y, x * 0.6 * (wah / 700) ** 0.3, ts * s)
    return fades(y, 0, 0.2), 0.0


@sfx("success_jingle", "Short cheerful win jingle: a bright marimba-and-bell arpeggio of a major chord ending on a held sparkling chord.",
     "Puzzle solved, level complete, mission accomplished, a good-news reveal, a reward.", {"len": "1-3 s (default 1.6)"}, "t = start", lvl=-8)
def success_jingle(r, p):
    d = _len(p, 1.6)
    n = ns(d + 0.5)
    y = np.zeros(n)
    notes = [(0.0, 72), (0.1, 76), (0.2, 79), (0.3, 84)]
    for tm, m in notes:
        f = 440 * 2 ** ((m - 69) / 12)
        add_at(y, modal(0.9, [(f, 1.0, 0.35), (f * 4, 0.2, 0.08), (f * 2, 0.35, 0.2)], r) * 0.7 + _bell(r, f * 2, 0.9, 0.5, 0.4) * 0.15, tm)
    for m in (72, 76, 79, 84, 88):
        f = 440 * 2 ** ((m - 69) / 12)
        add_at(y, (modal(1.2, [(f, 1.0, 0.7), (f * 2, 0.3, 0.3)], r) + _bell(r, f * 2, 1.2, 0.6, 0.6) * 0.15) * 0.4, 0.45)
    return fades(y, 0.0003, 0.3), 0.0


@sfx("stinger", "Dramatic orchestral stab: a brassy minor cluster with timpani and cymbal swell, ringing for a second or two.",
     "A shocking reveal, villain appearance, 'dun dun dunnn', cliffhanger, a serious turn.", {"len": "0.8-3 s (default 1.6)"}, lvl=-4)
def stinger(r, p):
    d = _len(p, 1.6)
    n = ns(d)
    t = _t(n)
    y = np.zeros(n)
    for m in (43, 50, 55, 58, 62, 65):
        f = 440 * 2 ** ((m - 69) / 12)
        ph = phase(f * (1 + 0.004 * np.sin(TAU * 5 * t)))
        x = sum(np.sin(k * ph + r.uniform(0, TAU)) / k ** 0.8 for k in range(1, int(min(20, 5000 / f))))
        y += lp(x, 3500) * np.exp(-t / (d * 0.35)) * (1 - np.exp(-t / 0.006)) * 0.3
    y += modal(d, [(55, 1.5, 0.5), (82, 0.8, 0.3), (110, 0.5, 0.2)], r) * (1 + 0)
    y += cymbal_core(r, d, 60) * 0.35
    return fades(y, 0, 0.3), 0.0


# ================================================================ MISC
@sfx("knock", "Knuckles knocking on a wooden door: three hollow 'tok tok tok' raps.",
     "Someone arriving, a door, a tense pause, a polite request to enter, a wooden board tapped.", {"len": "n/a"}, "t = first knock", lvl=-8)
def knock(r, p):
    n = ns(0.8)
    y = np.zeros(n)
    for tm in (0.0, 0.22, 0.42):
        f = r.uniform(180, 230)
        k = modal(0.15, [(f, 1.0, 0.03), (f * 2.2, 0.6, 0.02), (f * 3.7, 0.3, 0.012)], r) + hp(_nz(r, ns(0.15)), 2000) * np.exp(-tt(0.15) / 0.002) * 0.4
        add_at(y, k * r.uniform(0.8, 1.0), tm)
    return fades(y, 0, 0.05), 0.0


@sfx("coin", "Coin pick-up 'ba-ding': two quick bright metallic notes, the second held.",
     "Collecting a coin or treasure, getting paid, a point, a lucky find, a shop.", {"len": "n/a"}, "t = start", lvl=-10)
def coin(r, p):
    n = ns(0.7)
    y = np.zeros(n)
    for tm, f, tau in [(0.0, 1318, 0.04), (0.07, 1760, 0.3)]:
        add_at(y, modal(0.6, [(f, 1.0, tau), (f * 2.01, 0.4, tau * 0.7), (f * 3.02, 0.2, tau * 0.4)], r) * 0.7, tm)
    return fades(y, 0.0004, 0.1), 0.0


@sfx("heartbeat", "A soft double 'lub-dub' heartbeat: two low thumps, the second a bit lighter.",
     "Fear, suspense, love, being caught, waiting; repeat each ~0.8 s and speed up for panic.", {"len": "n/a"}, "t = first beat", lvl=-8)
def heartbeat(r, p):
    n = ns(0.7)
    y = np.zeros(n)
    for tm, g in [(0.0, 1.0), (0.22, 0.65)]:
        t = tt(0.25)
        add_at(y, np.sin(phase(60 * (1 + 0.4 * np.exp(-t / 0.03)))) * np.exp(-t / 0.05) * (1 - np.exp(-t / 0.004)) * g * 1.5, tm)
    return fades(y, 0, 0.05), 0.0


@sfx("honk", "Cartoon horn 'hoo-onk': a nasal two-note clown or car horn.",
     "Clown, car or bicycle horn, a silly bump, a goose, a funny intrusion.", {"len": "0.2-1 s (default 0.5)"}, lvl=-7)
def honk(r, p):
    d = _len(p, 0.5)
    n = ns(d)
    t = _t(n)
    f = np.where(t < d * 0.4, 340.0, 420.0) * (1 + 0.01 * np.sin(TAU * 40 * t))
    ph = phase(f)
    y = sum(np.sin(k * ph) / k ** 0.5 for k in range(1, 14))
    y = reson(y, 900, 2) * 0.4 + y * 0.25
    y *= np.minimum(1, t / 0.008) * np.minimum(1, (d - t) / 0.04)
    return fades(y * 0.5, 0, 0.03), 0.0


@sfx("fanfare", "Short brassy fanfare: three trumpet-like notes rising to a bright held chord (da-da-DAAA).",
     "Arrival of a hero or a king, an announcement, a big reveal, a win, an official proclamation.", {"len": "1-3 s (default 1.8)"},
     "t = start", lvl=-7)
def fanfare(r, p):
    d = _len(p, 1.8)
    n = ns(d + 0.3)
    y = np.zeros(n)
    seq = [(0.0, 0.18, [67]), (0.2, 0.18, [67]), (0.4, d - 0.4, [67, 72, 76])]
    for ts, dn, ms in seq:
        for m in ms:
            f = 440 * 2 ** ((m - 69) / 12)
            nn = ns(dn + 0.05)
            t = _t(nn)
            ph = phase(f * (1 - 0.03 * np.exp(-t / 0.03)))
            x = sum(np.sin(k * ph) / k ** 0.7 for k in range(1, 18))
            x = x * np.minimum(1, t / 0.02) * np.minimum(1, (dn + 0.05 - t) / 0.08)
            add_at(y, x * 0.25, ts)
    return fades(lp(y, 6000), 0, 0.1), 0.0


@sfx("shutter", "Camera shutter click: a crisp mechanical 'k-chk' two-part click.",
     "Taking a photo, a flash moment, a freeze-frame, paparazzi, a snapshot of memory.", {"len": "n/a"}, "t = first click", lvl=-9)
def shutter(r, p):
    n = ns(0.2)
    y = np.zeros(n)
    for tm, f in [(0.0, 3200), (0.07, 2300)]:
        add_at(y, (modal(0.08, [(f, 1.0, 0.01), (f * 1.6, 0.5, 0.006)], r) + hp(_nz(r, ns(0.08)), 2500) * np.exp(-tt(0.08) / 0.002)) * 0.8, tm)
    return fades(y, 0, 0.03), 0.0


@sfx("wind_gust", "A single gust of wind: low-passed noise swelling and fading with a faint whistle.",
     "A strong breeze, a door opening on a stormy night, an eerie pause, a hat blown off, desolation.",
     {"len": "1-5 s (default 2.5)"}, "t = start", lvl=-12)
def wind_gust(r, p):
    d = _len(p, 2.5)
    n = ns(d)
    t = _t(n)
    env = np.sin(np.pi * np.clip(t / d, 0, 1)) ** 1.5
    y = bp(colored(n, r, 1.0), 250, 1400, 2) * env * 1.5
    y += reson(_nz(r, n), 900 + 200 * np.sin(TAU * 0.7 * t), 40) * env * 0.05
    return pan(y, r.uniform(-0.3, 0.3)), 0.0


# ================================================================ AMBIENCES (beds, rendered for `dur`)
AMB = {}


def amb(name, desc):
    def deco(fn):
        AMB[name] = (fn, desc)
        return fn
    return deco


def _stereo_noise(r, n, slope, lo_f, hi_f, order=1):
    return np.stack([bp(colored(n, r, slope), lo_f, hi_f, order) for _ in range(2)])


def _chirps(dur, r, density, kind=0):
    n = ns(dur)
    y = np.zeros(n)
    cnt = int(density * dur)
    for tm in np.sort(r.uniform(0, max(dur - 0.5, 0.1), cnt)):
        reps = int(r.integers(2, 6))
        f0 = r.uniform(2400, 5200)
        tp = tm
        for i in range(reps):
            dd = r.uniform(0.04, 0.11)
            m = ns(dd)
            t = _t(m)
            f = f0 * (1 + r.uniform(-0.3, 0.5) * t / dd) * (1 + 0.03 * np.sin(TAU * r.uniform(20, 40) * t))
            c = np.sin(phase(f)) * np.sin(np.pi * t / dd) ** 1.5
            add_at(y, c * r.uniform(0.3, 1.0), tp)
            tp += dd + r.uniform(0.02, 0.08)
    return y


@amb("wind", "Steady breeze with slow gusts: soft low-passed noise that swells and fades.")
def amb_wind(r, dur):
    n = ns(dur)
    g = 0.55 + 0.45 * smooth_noise(n, r, 0.25)
    y = _stereo_noise(r, n, 1.0, 80, 1400, 2) * g
    y += _stereo_noise(r, n, 0.2, 500, 3000, 1) * (g ** 2) * 0.12
    return y


@amb("birds", "Daytime birdsong: scattered sparrow-like chirps and trills from left and right over a faint breeze.")
def amb_birds(r, dur):
    n = ns(dur)
    y = np.stack([_chirps(dur, r, 0.9), _chirps(dur, r, 0.7)]) * 0.35
    return y + amb_wind(r, dur) * 0.15


@amb("crickets", "Night crickets: a pulsing high chirr from several insects, with a quiet breeze.")
def amb_crickets(r, dur):
    n = ns(dur)
    t = _t(n)
    out = np.zeros((2, n))
    for ch in range(2):
        for v in range(3):
            f = r.uniform(4200, 5200)
            rate = r.uniform(26, 34)
            pat = (np.sin(TAU * rate * t + r.uniform(0, TAU)) > 0.2) * 1.0
            burst = (np.sin(TAU * r.uniform(1.2, 2.2) * t + r.uniform(0, TAU)) > -0.1) * 1.0
            slow = np.clip(smooth_noise(n, r, 0.3) * 2 + 0.6, 0, 1)
            m = lp(pat * burst * slow, 400, 1)
            out[ch] += np.sin(TAU * f * t + r.uniform(0, TAU)) * m * 0.12
    return out + amb_wind(r, dur) * 0.12


@amb("water", "River or stream: continuous flowing babble with soft bubbling and a low rumble.")
def amb_water(r, dur):
    n = ns(dur)
    out = np.zeros((2, n))
    for ch in range(2):
        lap = 0.65 + 0.35 * smooth_noise(n, r, 0.5)
        flow = bp(colored(n, r, 0.8), 180, 2600, 1) * lap * 0.5
        bab = bubbles(dur, r, 70, 350, 2400, (0.006, 0.025)) * 0.5
        out[ch] = flow + bab + lp(colored(n, r, 2.0), 160, 2) * 0.3
    return out


@amb("city", "Distant city: low traffic rumble, occasional passing swells and far-off horns, faint hum.")
def amb_city(r, dur):
    n = ns(dur)
    y = np.stack([lp(colored(n, r, 1.6), 400, 2) * (0.7 + 0.3 * smooth_noise(n, r, 0.2)) for _ in range(2)]) * 0.8
    y += _stereo_noise(r, n, 0.8, 300, 2500, 1) * 0.12 * (0.5 + 0.5 * smooth_noise(n, r, 0.4))
    for tm in r.uniform(1, max(dur - 2, 1.5), max(1, int(dur / 9))):
        f = r.uniform(300, 420)
        hn = int(0.35 * SR)
        tt_ = _t(hn)
        h = (np.sin(TAU * f * tt_) + 0.5 * np.sin(TAU * f * 1.26 * tt_)) * np.sin(np.pi * tt_ / 0.35) ** 0.5 * 0.05
        add_at(y[0], h * r.uniform(0.3, 1), tm)
        add_at(y[1], h * r.uniform(0.3, 1), tm)
    return y


@amb("crowd", "Gathered crowd: continuous murmur of many voices, laughter-like bursts and shuffling.")
def amb_crowd(r, dur):
    x, _ = crowd_murmur(r, {"len": dur})
    return x * 1.2


def render_amb(kind, dur, seed):
    fn = AMB[kind][0]
    y = fn(rng(seed), dur)
    return st(y)
