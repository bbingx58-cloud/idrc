#!/usr/bin/env python3
"""shorts_tool.py - validate and pack an Info pack. PURE STANDARD LIBRARY (runs in any sandbox).

  python shorts_tool.py validate <info_dir | episode.json> [--show-sentences]
  python shorts_tool.py pack     <info_dir> [--out NAME_info.zip]

Info dir layout:  episode.json  voice/part1.mp3 [voice/part2.mp3 ...]  [NOTES.md]
Exit code 1 = errors (fix them), 0 = ok (warnings are advice).
"""
import json, os, re, subprocess, sys, zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
FPS = 30
LIGHTS = {"day", "golden", "dusk", "night", "overcast"}
GROUNDS = {"grass", "sand", "snow", "dirt"}
RIGS = {"close", "medium", "wide", "low", "boots", "high", "aerial", "abs"}
ANGLES = {"front", "front_left", "front_right", "left", "right", "back_left", "back_right", "back"}
EXPRS = set("neutral stern grin laugh whistle nervous shock relief relief_open dazed pained smile smile_closed lick".split())
OUTFITS = {"soldier", "soldier_bare", "officer", "kid", "parent", "townsman", "townswoman", "worker", "plain"}
FX = {"burst", "splash", "puff", "stars", "ring", "creak", "note", "cloud"}
CROWDS = {"column", "group", "stroll", "sitters"}
ACT_DO = {"walk", "teleport", "stand", "sit", "fall", "dance", "expr", "look", "prop", "wave", "hop", "face", "hide", "show"}
CROWD_DO = {"expr", "stand", "sit", "fall", "dance", "march", "cheer", "look", "hide", "show"}
BLUR = {"none", "soft", "medium", "strong"}
ENTER = {"cut", "fade", "flash"}
KITS = set("tree_oak tree_default tree_detailed tree_fat tree-high-round tree tree_cone plant_bushLarge plant_bushDetailed plant_bush hedge "
           "flower_redA flower_yellowA flower_purpleA grass_large grass lily_large lantern cart stall-red stall-green stall-bench windmill "
           "canoe banner-red banner-green house".split())
MUSIC = {"march", "playful", "tense", "bright", "mystery"}


def load_json(name):
    for d in (os.path.join(HERE, "catalogs"), os.path.join(HERE, "shared"), HERE):
        p = os.path.join(d, name)
        if os.path.exists(p):
            return json.load(open(p, encoding="utf-8"))
    return {}


PLACES = {k: v for k, v in load_json("places.json").items() if not k.startswith("_")}
CAT = load_json("catalog.json")
SFX = set()
for e in (load_json("audio_catalog.json").get("sfx", []) or CAT.get("sfx", []) or []):
    SFX.add(e["kind"] if isinstance(e, dict) else e)
AMB = set()
for e in (load_json("audio_catalog.json").get("ambience", []) or CAT.get("ambience", []) or []):
    AMB.add(e["kind"] if isinstance(e, dict) else e)
if MUSIC_CAT := load_json("audio_catalog.json").get("music_styles"):
    MUSIC = {e["style"] if isinstance(e, dict) else e for e in MUSIC_CAT}


# ---------------------------------------------------------------- script / time grammar
def words_of(text):
    return re.findall(r"[a-z0-9]+(?:[-'][a-z0-9]+)*", text.lower().replace("’", "'"))


def sentences_of(text):
    parts = re.split(r"(?<=[.!?…])(?<!\bMr\.)(?<!\bMrs\.)(?<!\bDr\.)\s+|\n+", text.strip())
    return [p for p in (s.strip() for s in parts) if words_of(p)]


class Script:
    def __init__(self, text):
        self.sents = sentences_of(text)
        self.words, self.sent_of, self.sent_words = [], [], []
        for si, s in enumerate(self.sents):
            ws = words_of(s)
            self.sent_words.append((len(self.words), len(self.words) + len(ws)))
            for w in ws:
                self.words.append(w)
                self.sent_of.append(si)

    def find(self, phrase, k=1):
        pw = words_of(phrase)
        hits = [i for i in range(len(self.words) - len(pw) + 1) if self.words[i:i + len(pw)] == pw] if pw else []
        return (hits[k - 1], len(pw)) if len(hits) >= k else None


AT_RE = re.compile(r"^\s*(?P<base>start|end|@\d+(?:\.end|\.w\d+)?|~[^+\-].*?|~.*?)\s*(?P<off>[+-]\s*\d+(?:\.\d+)?)?\s*$")


def at_position(at, sc, total):
    """returns approximate seconds (char/word proportional) or raises ValueError with a helpful message"""
    n = max(1, len(sc.words))
    wt = lambda i: total * i / n
    if isinstance(at, (int, float)) and not isinstance(at, bool):
        return float(at)
    if not isinstance(at, str):
        raise ValueError("must be a number or a string like \"@3\" / \"~phrase\"")
    s = at.strip()
    off = 0.0
    m = re.search(r"\s([+-])\s*(\d+(?:\.\d+)?)\s*$", s)
    if m:
        off = float(m.group(2)) * (1 if m.group(1) == "+" else -1)
        s = s[:m.start()].strip()
    if s == "start":
        return off
    if s == "end":
        return total + off
    m = re.fullmatch(r"@(\d+)(?:\.(end)|\.w(\d+))?", s)
    if m:
        si = int(m.group(1))
        if not 1 <= si <= len(sc.sents):
            raise ValueError(f"sentence {si} does not exist (script has {len(sc.sents)} sentences)")
        a, b = sc.sent_words[si - 1]
        if m.group(2):
            return wt(b) + off
        if m.group(3):
            k = int(m.group(3))
            if not 1 <= k <= b - a:
                raise ValueError(f"sentence {si} has only {b - a} words")
            return wt(a + k - 1) + off
        return wt(a) + off
    if s.startswith("~"):
        body, end = s[1:].strip(), False
        if body.endswith(".end"):
            body, end = body[:-4], True
        k = 1
        m2 = re.search(r"#(\d+)$", body)
        if m2:
            k, body = int(m2.group(1)), body[:m2.start()]
        f = sc.find(body, k)
        if not f:
            near = [w for w in set(words_of(body)) if w in sc.words]
            raise ValueError(f"phrase \"{body.strip()}\" (occurrence {k}) is not in voice.script; words of it that DO appear: {near or 'none'}. "
                             "Copy the phrase word-for-word from the script.")
        i, ln = f
        return wt(i + ln if end else i) + off
    raise ValueError(f"cannot parse time \"{at}\". Use seconds, \"start\", \"end\", \"@3\", \"@3.end\", \"@3.w2\", \"~phrase\", \"~phrase#2\", \"~phrase.end\", optionally + \" -0.07\"")


# ---------------------------------------------------------------- validation
class R:
    def __init__(self):
        self.err, self.warn = [], []

    def e(self, path, msg):
        self.err.append(f"ERROR   {path}: {msg}")

    def w(self, path, msg):
        self.warn.append(f"warning {path}: {msg}")


def is_pos(v):
    return isinstance(v, str) and v in PLACES or (isinstance(v, list) and len(v) in (2, 3) and all(isinstance(x, (int, float)) for x in v))


def probe_duration(path):
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path], capture_output=True, text=True, timeout=30).stdout
        return float(out.strip())
    except Exception:
        return None



# ---------------------------------------------------------------------------------------------- v2: captions, overlays, lint
CAP_STYLES = {"viral", "clean"}
OV_KINDS = {"number", "counter", "label", "card"}
POS_WORDS = {"top", "upper", "center", "lower"}
HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
ABSOLUTE = re.compile(r"\b(everyone|everybody|always|all of them|every single|the whole (?:city|town|village|country|world|nation)|a whole (?:city|town|village|country|nation))\b", re.I)
NUMBER_BIG = re.compile(r"\b(hundred|thousand|million|billion|\d{2,})\b", re.I)
CLOTHES_19C = {"soldier", "soldier_bare", "officer", "kid", "parent", "townsman", "townswoman", "worker"}


def validate_extras(r, ep, sc, chk_at, total, starts):
    meta, script = ep["meta"], ep["voice"].get("script", "")
    # ---- meta extras
    year = meta.get("year")
    if year is not None and not (isinstance(year, int) and not isinstance(year, bool) and -3000 <= year <= 2100):
        r.e("meta.year", "an integer year, e.g. 1518 (used for the period-accuracy checks)")
        year = None
    if not meta.get("sources"):
        r.w("meta.sources", "no sources: add [{\"claim\": ..., \"source\": ..., \"hedge\": \"how the script words it\"}] (the claims table)")
    elif not isinstance(meta["sources"], list) or not all(isinstance(x, dict) and x.get("claim") and x.get("source") for x in meta["sources"]):
        r.e("meta.sources", "must be a list of {claim, source[, hedge]}")
    # ---- captions
    cap = ep.get("captions")
    if cap is False or (isinstance(cap, dict) and cap.get("enabled") is False):
        r.w("captions", "captions are OFF: most viewers watch with the sound off, so a short without captions loses most of its audience")
    elif cap is not None:
        if not isinstance(cap, dict):
            r.e("captions", "must be an object (or false)")
        else:
            known = {"enabled", "style", "words_per_chunk", "max_chars", "pos", "size", "stroke", "uppercase", "color", "highlight", "alt_highlight",
                     "highlight_numbers", "auto_highlight", "keywords", "alt_keywords", "no_split", "hold", "first_frame", "hide"}
            for k in cap:
                if k not in known:
                    r.e(f"captions.{k}", f"unknown field; allowed: {sorted(known)}")
            if cap.get("style", "viral") not in CAP_STYLES:
                r.e("captions.style", f"one of {sorted(CAP_STYLES)}")
            w = cap.get("words_per_chunk", [2, 4])
            if isinstance(w, int) and not isinstance(w, bool):
                w = [1, w]
            if not (isinstance(w, list) and len(w) == 2 and all(isinstance(x, int) and 1 <= x <= 6 for x in w) and w[0] <= w[1]):
                r.e("captions.words_per_chunk", "[min, max] with 1..6, or one number")
            for k, lo, hi in (("max_chars", 12, 40), ("size", 60, 170), ("stroke", 0, 34), ("hold", 0.0, 1.0)):
                if k in cap and not (isinstance(cap[k], (int, float)) and lo <= cap[k] <= hi):
                    r.e(f"captions.{k}", f"a number between {lo} and {hi}")
            if "pos" in cap:
                if not (isinstance(cap["pos"], (int, float)) and 0.3 <= cap["pos"] <= 0.85):
                    r.e("captions.pos", "vertical centre as a fraction of the height, 0.3-0.85")
                elif not 0.52 <= cap["pos"] <= 0.70:
                    r.w("captions.pos", "keep captions at 0.55-0.68 of the height: lower hides them under the Shorts buttons, higher covers the action")
            for k in ("color", "highlight", "alt_highlight"):
                if k in cap and not (isinstance(cap[k], str) and HEX.match(cap[k])):
                    r.e(f"captions.{k}", "a #rrggbb colour")
            for k in ("keywords", "alt_keywords", "no_split"):
                lst = cap.get(k, [])
                if not (isinstance(lst, list) and all(isinstance(x, str) for x in lst)):
                    r.e(f"captions.{k}", "a list of words/phrases from the script")
                    continue
                for x in lst:
                    if not sc.find(x.lstrip("~")):
                        r.w(f"captions.{k}", f"\"{x}\" is not in voice.script (it will not match anything)")
            if len(cap.get("keywords", [])) + len(cap.get("alt_keywords", [])) > 16:
                r.w("captions.keywords", "more than 16 highlighted words: when everything is highlighted nothing stands out")
            for j, h in enumerate(cap.get("hide", [])):
                chk_at(f"captions.hide[{j}].from", h.get("from"))
                chk_at(f"captions.hide[{j}].to", h.get("to"))
    # ---- overlays
    ovs = ep.get("overlays", [])
    if not isinstance(ovs, list):
        r.e("overlays", "must be a list")
        ovs = []
    spans = []
    for j, o in enumerate(ovs):
        p = f"overlays[{j}]"
        if not isinstance(o, dict) or o.get("kind") not in OV_KINDS:
            r.e(p + ".kind", f"one of {sorted(OV_KINDS)}")
            continue
        k = o["kind"]
        t0 = chk_at(p + ".at", o.get("at"))
        t1 = chk_at(p + ".until", o["until"]) if "until" in o else (t0 + float(o.get("len", {"number": 1.9, "counter": 3.0, "label": 3.0, "card": 1.6}[k])) if t0 is not None else None)
        if "len" in o and not (isinstance(o["len"], (int, float)) and 0.4 <= o["len"] <= 8):
            r.e(p + ".len", "seconds, 0.4-8")
        if k in ("number", "label", "card") and not str(o.get("text", "")).strip():
            r.e(p + ".text", "required")
        if k == "counter":
            if not all(isinstance(o.get(x), (int, float)) and not isinstance(o.get(x), bool) for x in ("from", "to")):
                r.e(p, "a counter needs numeric \"from\" and \"to\"")
            if "count_to" in o:
                chk_at(p + ".count_to", o["count_to"])
        if "pos" in o and not (o["pos"] in POS_WORDS or (isinstance(o["pos"], (int, float)) and 0.05 <= o["pos"] <= 0.9)):
            r.e(p + ".pos", f"one of {sorted(POS_WORDS)} or a fraction 0.05-0.9")
        if "color" in o and not (isinstance(o["color"], str) and HEX.match(o["color"])):
            r.e(p + ".color", "a #rrggbb colour")
        if k == "label" and t0 is not None and t1 is not None and t1 - t0 < 2.5:
            r.w(p, f"a place/year label stays only {t1 - t0:.1f}s: hold it at least 2.5s so it can be read on a phone")
        if k in ("number", "counter") and len(str(o.get("text", o.get("to", "")))) > 9:
            r.w(p, "very long number text: big pops should be short (up to 9 characters)")
        pz = {"top": 0.14, "upper": 0.28, "center": 0.5, "lower": 0.72}.get(o.get("pos"), o.get("pos", {"number": 0.17, "counter": 0.17, "label": 0.12, "card": 0.30}[k]))
        if t0 is not None and t1 is not None:
            spans.append((t0, t1, pz, p))
    for a in range(len(spans)):
        for b in range(a + 1, len(spans)):
            A, B = spans[a], spans[b]
            if A[0] < B[1] and B[0] < A[1] and abs(A[2] - B[2]) < 0.08:
                r.w(A[3], f"overlaps {B[3]} at the same height: give one a different \"pos\"")
    if len(ovs) > 8:
        r.w("overlays", f"{len(ovs)} overlays: more than ~8 gets cluttered")
    if NUMBER_BIG.search(script) and not any(o.get("kind") in ("number", "counter") for o in ovs if isinstance(o, dict)):
        r.w("overlays", "the script has big numbers but no \"number\"/\"counter\" overlay: popping the number on screen is a strong retention beat")
    if year is not None and not any(o.get("kind") == "label" for o in ovs if isinstance(o, dict)):
        r.w("overlays", "meta.year is set: add a \"label\" overlay with the place and year in the first 5 seconds (viewers need to know when/where)")
    # ---- script lint (accuracy)
    for m in ABSOLUTE.finditer(script):
        r.w("voice.script", f"absolute wording \"{m.group(0)}\": make sure it is literally true, or hedge it (\"about\", \"up to\", \"reportedly\"). A hook that overstates gets contradicted by the facts later")
    if sc.sents:
        hw = len(words_of(sc.sents[0]))
        if hw > 14:
            r.w("voice.script", f"the hook (sentence 1) has {hw} words: make it 12 or fewer so it lands in 3 seconds")
    # ---- period accuracy (meta.year + meta.stylised)
    if year is not None and not meta.get("stylised"):
        bad = []
        used = {a.get("outfit", "plain") for a in ep["cast"].get("actors", [])}
        for c in ep["cast"].get("crowds", []):
            o = c.get("outfits") or c.get("outfit") or []
            used |= set(o if isinstance(o, list) else [o])
        used = {u for u in used if isinstance(u, str)}
        if year < 1800 and used & CLOTHES_19C:
            bad.append(f"outfits {sorted(used & CLOTHES_19C)} are 19th-century clothes (top hats, shakos, caps, frock coats)")
        if year < 1800 and ep["scene"].get("bridge"):
            bad.append("the valley bridge is a chain suspension bridge (first built around 1800-1820)")
        if year < 1650 and ep["scene"].get("town", True):
            bad.append("the town has brick houses with sash windows (about 1700 and later)")
        if year < 1840 and any(c.get("kind") == "column" and c.get("gait") == "march" for c in ep["cast"].get("crowds", [])) and used & {"soldier", "soldier_bare", "officer"}:
            bad.append("marching soldiers with shakos and rifles are early/mid 19th century")
        if bad:
            r.w("meta.year", f"{year}: the world draws things that did not exist then: " + "; ".join(bad) + ". Either choose a story from a matching era, or set \"meta.stylised\": true and add the line \"The animation is stylised, not period-accurate\" to the description")
    # ---- ending
    if starts and starts[-1] is not None and total and total - starts[-1] > 3.2:
        r.w(f"shots[{len(starts) - 1}]", f"the last shot lasts ~{total - starts[-1]:.1f}s: end the video within about 1.5s of the last word, or cut to a new picture")


def validate(info_dir, ep, show=False):
    r = R()
    need = ["meta", "voice", "scene", "cast", "shots", "audio"]
    for k in need:
        if k not in ep:
            r.e(k, f"missing top-level key \"{k}\"")
    if r.err:
        return r, None
    if ep.get("spec_version") != 1:
        r.e("spec_version", "must be 1")
    meta = ep["meta"]
    for k in ("title", "slug", "description"):
        if not meta.get(k):
            r.e(f"meta.{k}", "required")
    if meta.get("slug") and not re.fullmatch(r"[a-z0-9_]+", meta["slug"]):
        r.e("meta.slug", "only a-z 0-9 and _")
    v = ep["voice"]
    script = v.get("script", "")
    if not script.strip():
        r.e("voice.script", "required: the exact narration text, no [tags]")
    if re.search(r"\[[^\]]*\]|\([a-z ]{3,25}\)", script):
        r.w("voice.script", "contains [tags]/(tags): script must be the plain spoken words only (put tagged text in voice.tagged_parts)")
    sc = Script(script)
    nw = len(sc.words)
    if show:
        for i, s in enumerate(sc.sents, 1):
            print(f"  @{i}: {s}")
    if not 100 <= nw <= 200:
        r.w("voice.script", f"{nw} words; the target is 110-185 words (35-55 s)")
    parts = v.get("parts") or ([v["file"]] if v.get("file") else [])
    if not parts:
        r.e("voice", "give \"parts\": [\"voice/part1.mp3\", ...] or \"file\"")
    total = nw / 3.7
    dsum, known = 0.0, True
    for p in parts:
        fp = os.path.join(info_dir, p)
        if not os.path.exists(fp):
            r.e("voice.parts", f"file not found: {p}")
            known = False
        else:
            d = probe_duration(fp)
            if d is None:
                known = False
            else:
                dsum += d
    if known and dsum:
        total = dsum + 0.8
    for i, tp in enumerate(v.get("tagged_parts", [])):
        if len(tp) > 500:
            r.e(f"voice.tagged_parts[{i}]", f"{len(tp)} characters; Fish Audio part limit is 500 including tags")
    sc_ids = set()
    scene = ep["scene"]
    if scene.get("ground", "grass") not in GROUNDS:
        r.e("scene.ground", f"one of {sorted(GROUNDS)}")
    if scene.get("park") and not scene.get("town", True):
        r.e("scene.park", "park needs town: true")
    for i, p in enumerate(scene.get("props", [])):
        if p.get("kit") not in KITS:
            r.e(f"scene.props[{i}].kit", f"unknown kit \"{p.get('kit')}\"; allowed: {sorted(KITS)}")
        if not is_pos(p.get("pos")):
            r.e(f"scene.props[{i}].pos", "[x,z] or a place name")

    def chk_at(path, at):
        try:
            return at_position(at, sc, total)
        except ValueError as ex:
            r.e(path, str(ex))
            return None

    ids = {}
    cast = ep["cast"]
    for i, a in enumerate(cast.get("actors", [])):
        p = f"cast.actors[{i}]"
        if not a.get("id"):
            r.e(p + ".id", "required")
        ids[a.get("id")] = "actor"
        o = a.get("outfit", "plain")
        if isinstance(o, str) and o not in OUTFITS:
            r.e(p + ".outfit", f"unknown preset \"{o}\"; allowed {sorted(OUTFITS)}")
        if "start" in a and not is_pos((a["start"] or {}).get("pos")):
            r.e(p + ".start.pos", "[x,z] or a place name")
        for j, ev in enumerate(a.get("events", [])):
            q = f"{p}.events[{j}]"
            chk_at(q + ".at", ev.get("at"))
            if ev.get("do") not in ACT_DO:
                r.e(q + ".do", f"one of {sorted(ACT_DO)}")
            if ev.get("do") == "expr" and ev.get("expr") not in EXPRS:
                r.e(q + ".expr", f"one of {sorted(EXPRS)}")
            if ev.get("do") in ("walk", "teleport") and not is_pos(ev.get("to")):
                r.e(q + ".to", "[x,z] or a place name")
    for i, c in enumerate(cast.get("crowds", [])):
        p = f"cast.crowds[{i}]"
        ids[c.get("id")] = "crowd"
        if c.get("kind") not in CROWDS:
            r.e(p + ".kind", f"one of {sorted(CROWDS)}")
        if not 1 <= int(c.get("count", 0) or 0) <= 80:
            r.e(p + ".count", "1..80")
        for o in c.get("outfits", ["plain"]):
            if isinstance(o, str) and o not in OUTFITS:
                r.e(p + ".outfits", f"unknown preset \"{o}\"")
        for e_ in ([c["expr"]] if isinstance(c.get("expr"), str) else c.get("expr", [])):
            if e_ not in EXPRS:
                r.e(p + ".expr", f"unknown expression \"{e_}\"")
        if c.get("kind") == "column" and not (is_pos(c.get("from")) and is_pos(c.get("to"))):
            r.e(p, "column needs \"from\" and \"to\" ([x,z] or place)")
        if c.get("kind") != "column" and not is_pos(c.get("center")):
            r.e(p + ".center", "needs \"center\": [x,z] or place name")
        for k in ("t0", "t1"):
            if k in c:
                chk_at(f"{p}.{k}", c[k])
        for j, ev in enumerate(c.get("events", [])):
            chk_at(f"{p}.events[{j}].at", ev.get("at"))
            if ev.get("do") not in CROWD_DO:
                r.e(f"{p}.events[{j}].do", f"one of {sorted(CROWD_DO)}")
    for i, f in enumerate(ep.get("fx", [])):
        p = f"fx[{i}]"
        chk_at(p + ".at", f.get("at"))
        if f.get("kind") not in FX:
            r.e(p + ".kind", f"one of {sorted(FX)}")
        if not (isinstance(f.get("pos"), list) and len(f["pos"]) == 3):
            r.e(p + ".pos", "[x, y, z] in metres")

    shots = ep["shots"]
    if not shots:
        r.e("shots", "need at least one shot")
    last, starts = -1.0, []
    sids = set()
    for i, s in enumerate(shots):
        p = f"shots[{i}]"
        if s.get("id") in sids:
            r.e(p + ".id", "duplicate id")
        sids.add(s.get("id"))
        t = chk_at(p + ".at", s.get("at"))
        if i == 0 and s.get("at") not in ("start", 0):
            r.e(p + ".at", "first shot must start at \"start\"")
        if t is not None:
            if t <= last:
                r.e(p + ".at", "shots must be in increasing time order")
            last = t
        starts.append(t)
        if s.get("light") not in LIGHTS:
            r.e(p + ".light", f"one of {sorted(LIGHTS)}")
        if s.get("enter", "cut") not in ENTER:
            r.e(p + ".enter", f"one of {sorted(ENTER)}")
        cams = s.get("cams") or []
        if not cams:
            r.e(p + ".cams", "at least one camera key")
        ck = []
        for j, c in enumerate(cams):
            q = f"{p}.cams[{j}]"
            ct = chk_at(q + ".at", c.get("at"))
            ck.append(ct)
            rig = c.get("rig", "medium")
            if rig not in RIGS:
                r.e(q + ".rig", f"one of {sorted(RIGS)}")
            if rig == "abs":
                if not (isinstance(c.get("pos"), list) and isinstance(c.get("look"), list)):
                    r.e(q, "rig abs needs pos [x,y,z] and look [x,y,z]")
            else:
                sub = c.get("subject")
                if isinstance(sub, str):
                    base = sub.split(".")[0]
                    if base not in ids and sub not in PLACES:
                        r.e(q + ".subject", f"\"{sub}\" is not an actor/crowd id or place. ids: {sorted(x for x in ids if x)}")
                elif not (isinstance(sub, list) and len(sub) == 3):
                    r.e(q + ".subject", "actor/crowd id, place name or [x,y,z]")
            a = c.get("angle", "front")
            if isinstance(a, str) and a not in ANGLES:
                r.e(q + ".angle", f"one of {sorted(ANGLES)} or degrees")
            if c.get("move", "cut" if j == 0 else "glide") not in ("cut", "glide"):
                r.e(q + ".move", "cut | glide")
            if not 20 <= float(c.get("fov", 40)) <= 70:
                r.e(q + ".fov", "20..70")
            if j > 0 and ct is not None and ck[j - 1] is not None and ct <= ck[j - 1]:
                r.e(q + ".at", "camera keys must be in time order")
            if "push" not in c and rig != "abs":
                r.w(q, "no \"push\": holds without a slow push-in look frozen (use 0.002)")
        if cams and starts[-1] is not None and ck and ck[0] is not None and abs(ck[0] - starts[-1]) > 0.05:
            r.e(p + ".cams[0].at", "first camera key must have the same time as the shot's own \"at\"")
        for j, d in enumerate(s.get("dof", [])):
            chk_at(f"{p}.dof[{j}].at", d.get("at"))
            b = d.get("blur", "none")
            if not (isinstance(b, (int, float)) or b in BLUR):
                r.e(f"{p}.dof[{j}].blur", f"one of {sorted(BLUR)} or a number")
        for j, k in enumerate(s.get("kicks", [])):
            chk_at(f"{p}.kicks[{j}].at", k.get("at"))
    for i in range(1, len(starts)):
        if starts[i] is not None and starts[i - 1] is not None and starts[i] - starts[i - 1] < 0.8:
            r.w(f"shots[{i - 1}]", f"lasts only ~{starts[i] - starts[i - 1]:.1f}s (est.)")
    if starts and starts[-1] is not None:
        for i in range(len(starts) - 1):
            if starts[i + 1] and starts[i] is not None and starts[i + 1] - starts[i] > 6.5:
                r.w(f"shots[{i}]", f"lasts ~{starts[i + 1] - starts[i]:.1f}s: split it with extra cuts/cam keys")
    if total >= 30 and len(shots) < 10:
        r.w("shots", f"only {len(shots)} shots for ~{total:.0f}s; viral shorts use 12-18")
    au = ep["audio"]
    ms = au.get("music")
    if ms:
        if ms.get("style") not in MUSIC:
            r.e("audio.music.style", f"one of {sorted(MUSIC)}")
        for j, sct in enumerate(ms.get("sections", [])):
            chk_at(f"audio.music.sections[{j}].at", sct.get("at"))
        if len({s_.get("intensity") for s_ in ms.get("sections", [])}) < 2:
            r.w("audio.music.sections", "intensity never changes: vary it with the story (and use 0 for a silence beat)")
    for j, f in enumerate(au.get("sfx", [])):
        chk_at(f"audio.sfx[{j}].at", f.get("at"))
        if SFX and f.get("kind") not in SFX:
            r.e(f"audio.sfx[{j}].kind", f"unknown sound \"{f.get('kind')}\"; see catalogs/audio_catalog.md")
    for j, f in enumerate(au.get("ambience", [])):
        chk_at(f"audio.ambience[{j}].from", f.get("from", "start"))
        chk_at(f"audio.ambience[{j}].to", f.get("to", "end"))
    if SFX and not au.get("sfx"):
        r.w("audio.sfx", "no sound effects: add hits/whooshes/splashes on key beats")
    validate_extras(r, ep, sc, chk_at, total, starts)
    return r, total


def load_ep(arg):
    if os.path.isdir(arg):
        return arg, json.load(open(os.path.join(arg, "episode.json"), encoding="utf-8"))
    return os.path.dirname(os.path.abspath(arg)), json.load(open(arg, encoding="utf-8"))


def cmd_validate(arg, show=False):
    try:
        d, ep = load_ep(arg)
    except Exception as ex:
        print(f"ERROR cannot read episode.json: {ex}")
        return 1
    r, total = validate(d, ep, show)
    for m in r.err + r.warn:
        print(m)
    print(f"\n{len(r.err)} error(s), {len(r.warn)} warning(s); estimated length {total or 0:.0f}s")
    return 1 if r.err else 0


def cmd_pack(d, out=None):
    if cmd_validate(d):
        print("Fix the errors first; nothing packed.")
        return 1
    _, ep = load_ep(d)
    out = out or f"{ep['meta']['slug']}_info.zip"
    v = ep["voice"]
    files = ["episode.json"] + list(v.get("parts") or [v.get("file")])
    if os.path.exists(os.path.join(d, "NOTES.md")):
        files.append("NOTES.md")
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for f in files:
            z.write(os.path.join(d, f), f)
    print(f"\nPACKED -> {out} ({os.path.getsize(out) / 1e6:.1f} MB). Give this zip to the Processor.")
    return 0


if __name__ == "__main__":
    a = sys.argv[1:]
    if len(a) < 2 or a[0] not in ("validate", "pack"):
        print(__doc__)
        sys.exit(2)
    if a[0] == "validate":
        sys.exit(cmd_validate(a[1], "--show-sentences" in a))
    out = a[a.index("--out") + 1] if "--out" in a else None
    sys.exit(cmd_pack(a[1], out))
