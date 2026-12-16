"""captions.py - compile the episode.json `captions` and `overlays` sections into resolved form (SPEC sections 12-13).

Captions follow the REAL word timings of the voice (words.json, from speech recognition), so they are word-accurate.
Chunks are phrase-aware: they break at punctuation, never in the middle of a number or a protected phrase, and never
end on a dangling little word ("the", "of", "to"...). Numbers and chosen keywords are highlighted. Pure stdlib."""
import re

DEFAULT_CAPTIONS = {
    "enabled": True, "style": "viral", "words_per_chunk": [2, 4], "max_chars": 24, "pos": 0.64, "size": 112, "stroke": 16, "uppercase": True,
    "color": "#ffffff", "highlight": "#ffd400", "alt_highlight": "#ff4d3d", "highlight_numbers": True, "auto_highlight": True,
    "keywords": [], "alt_keywords": [], "no_split": [], "hold": 0.12, "first_frame": True, "hide": [],
}
OV_DEFAULT_LEN = {"number": 1.9, "counter": 3.0, "label": 3.0, "card": 1.6}
OV_DEFAULT_POS = {"number": 0.17, "counter": 0.17, "label": 0.12, "card": 0.30}
OV_DEFAULT_COLOR = {"number": "#ffd400", "counter": "#ff4d3d", "label": "#ffffff", "card": "#ffd400"}
POS_NAMES = {"top": 0.14, "upper": 0.28, "center": 0.5, "lower": 0.72}

TOKEN = re.compile(r"[A-Za-z0-9]+(?:[-'’][A-Za-z0-9]+)*")
SMALL = {"zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"}
BIG = {"ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen", "twenty", "thirty", "forty", "fifty",
       "sixty", "seventy", "eighty", "ninety", "hundred", "thousand", "million", "billion", "trillion", "dozen"}
UNITS = {"day", "days", "week", "weeks", "month", "months", "year", "years", "hour", "hours", "minute", "minutes", "second", "seconds", "mile", "miles",
         "feet", "foot", "meter", "meters", "metre", "metres", "brick", "bricks", "people", "men", "women", "percent", "dollars", "pounds", "times", "tons", "kilos"}
ORPHAN = {"a", "an", "the", "of", "to", "in", "on", "at", "by", "for", "and", "but", "or", "with", "from", "up", "as", "into", "than", "that", "its", "her", "his",
          "their", "our", "your", "my", "is", "was", "are", "were", "be", "been", "not", "if", "so", "then", "who", "which", "while", "out", "off", "over", "under"}
ORPHAN_OK_END = {"so", "then", "out", "off", "over", "under", "up"}      # these can end a chunk when followed by a sentence break only (handled by must-break)
STOP = ORPHAN | {"it", "he", "she", "they", "we", "you", "i", "this", "there", "here", "just", "very", "also", "some", "any", "all", "too", "no", "yes", "do", "did", "does", "can", "could", "would", "will", "have", "has", "had"}
GLUE_PAIRS = {("up", "to"), ("more", "than"), ("as", "well"), ("a", "lot"), ("kind", "of"), ("out", "of"), ("one", "of"), ("right", "under"), ("each", "other")}


def _numword(w):
    k = w.lower()
    return k in BIG or k in SMALL or bool(re.search(r"\d", k))


def display_tokens(script, n_expected):
    toks, spans = [], []
    for m in TOKEN.finditer(script):
        toks.append(m.group(0).replace("’", "'")); spans.append((m.start(), m.end()))
    if len(toks) != n_expected:
        return None
    after = []
    for i, (a, b) in enumerate(spans):
        nxt = spans[i + 1][0] if i + 1 < len(spans) else len(script)
        after.append(script[b:nxt])
    return toks, after


def _phrase_hits(wlow, phrase):
    pw = [p for p in re.findall(r"[a-z0-9]+(?:[-'][a-z0-9]+)*", str(phrase).lstrip("~").lower().replace("’", "'"))]
    if not pw:
        return []
    return [(i, len(pw)) for i in range(len(wlow) - len(pw) + 1) if wlow[i:i + len(pw)] == pw]


def build_captions(ep, sc, ww, dur, T):
    cfg = dict(DEFAULT_CAPTIONS)
    user = ep.get("captions") or {}
    if user is False:
        user = {"enabled": False}
    cfg.update({k: v for k, v in user.items() if v is not None})
    if cfg["enabled"] is False:
        return {"enabled": False, "chunks": []}
    n = len(sc.words)
    dt = display_tokens(ep["voice"]["script"], n)
    if dt is None:
        disp, after = list(sc.words), [" "] * n
    else:
        disp, after = dt
    wlow = [w.lower() for w in sc.words]
    lo_w, hi_w = (cfg["words_per_chunk"] + [4])[:2] if isinstance(cfg["words_per_chunk"], list) else (2, int(cfg["words_per_chunk"]))
    lo_w, hi_w = max(1, int(lo_w)), max(1, int(hi_w))
    max_chars = int(cfg["max_chars"])
    sent_of = [0] * n
    for si, (a, b) in enumerate(sc.sent_range):
        for i in range(a, b):
            sent_of[i] = si

    # ---- highlights: 1 = main colour, 2 = second colour
    hl = [0] * n
    if cfg["highlight_numbers"]:
        i = 0
        while i < n:
            if _numword(disp[i]) or any(_numword(p) for p in disp[i].split("-")):
                j = i
                while j + 1 < n and (_numword(disp[j + 1]) or any(_numword(p) for p in disp[j + 1].split("-"))) and not re.search(r"[.!?…]", after[j]):
                    j += 1
                run = disp[i:j + 1]
                single_small = (j == i) and all(p.lower() in SMALL for p in disp[i].split("-")) and not re.search(r"\d", disp[i])
                unit_next = j + 1 < n and wlow[j + 1] in UNITS
                if (not single_small) or unit_next or any(re.search(r"\d", r) for r in run):
                    for k in range(i, j + 1):
                        hl[k] = 1
                i = j + 1
            else:
                i += 1
    for lst, level in ((cfg["keywords"], 1), (cfg["alt_keywords"], 2)):
        for ph in lst:
            for (i, ln) in _phrase_hits(wlow, ph):
                for k in range(i, i + ln):
                    hl[k] = level
    if cfg["auto_highlight"] and not cfg["keywords"] and not cfg["alt_keywords"]:
        for (a, b) in sc.sent_range:
            for k in range(b - 1, a - 1, -1):
                if wlow[k] not in STOP and not hl[k]:
                    hl[k] = 1
                    break
                if hl[k]:
                    break

    # ---- glue: words that must stay in the same chunk as the next word
    glue = [False] * n
    must = [False] * n
    for i in range(n):
        a = after[i]
        if re.search(r"[.!?…:;—–]", a) or "..." in a or i == n - 1 or sent_of[i + 1 if i + 1 < n else i] != sent_of[i]:
            must[i] = True
    for i in range(n - 1):
        if must[i]:
            continue
        if wlow[i] in ORPHAN and not (wlow[i] in ORPHAN_OK_END and False):
            glue[i] = True
        if (wlow[i], wlow[i + 1]) in GLUE_PAIRS:
            glue[i] = True
        if hl[i] == 1 and hl[i + 1] == 1 and (_numword(disp[i]) and _numword(disp[i + 1])):
            glue[i] = True
    for ph in list(cfg["no_split"]) + list(cfg["keywords"]) + list(cfg["alt_keywords"]):
        for (i, ln) in _phrase_hits(wlow, ph):
            if ln <= hi_w + 1:                      # a highlighted phrase stays together (unless it is too long for one chunk)
                for k in range(i, i + ln - 1):
                    glue[k] = True

    def chars(s, e):
        return sum(len(disp[k]) for k in range(s, e + 1)) + (e - s)

    # ---- greedy chunking with look-back so no chunk ends on a glued word
    chunks, s = [], 0
    while s < n:
        e = s
        while True:
            if must[e] or e + 1 >= n:
                break
            nxt = e + 1
            too_long = (nxt - s + 1 > hi_w) or chars(s, nxt) > max_chars
            if too_long:
                if not glue[e]:
                    break
                # glued: try to move the break backwards to the last free boundary, else extend (up to a hard cap)
                back = e
                while back > s and glue[back]:
                    back -= 1
                if not glue[back] and back >= s and back - s + 1 >= 1 and (back > s or not glue[s]):
                    e = back
                    break
                if nxt - s + 1 > hi_w + 3:
                    break
            elif (e - s + 1) >= lo_w and re.search(r",", after[e]) and not glue[e]:
                break
            e += 1
        chunks.append([s, e])
        s = e + 1

    # ---- merge lonely one-word chunks into a neighbour of the same sentence
    i = 0
    while i < len(chunks):
        a, b = chunks[i]
        if b == a and hl[a] == 0 and wlow[a] not in {"no", "why", "yes"}:
            if i + 1 < len(chunks) and sent_of[chunks[i + 1][0]] == sent_of[a] and chars(a, chunks[i + 1][1]) <= max_chars + 6 and chunks[i + 1][1] - a + 1 <= hi_w + 1:
                chunks[i + 1][0] = a; del chunks[i]; continue
            if i > 0 and sent_of[chunks[i - 1][0]] == sent_of[a] and chars(chunks[i - 1][0], b) <= max_chars + 6 and b - chunks[i - 1][0] + 1 <= hi_w + 1:
                chunks[i - 1][1] = b; del chunks[i]; continue
        i += 1

    # ---- timing
    hold, lead = float(cfg["hold"]), 0.03
    out = []
    for ci, (a, b) in enumerate(chunks):
        t0 = max(0.0, ww[a]["s"] - lead)
        last = ww[b]["e"]
        nxt0 = (ww[chunks[ci + 1][0]]["s"] - lead) if ci + 1 < len(chunks) else None
        t1 = last + hold
        if nxt0 is not None and nxt0 - last < 0.45:
            t1 = max(t1, nxt0)
        if nxt0 is None:
            t1 = min(dur, last + 0.6)
        if t1 - t0 < 0.28:
            t1 = t0 + 0.28 if nxt0 is None else min(t0 + 0.28, nxt0)
        words = []
        for k in range(a, b + 1):
            txt = disp[k]
            if re.search(r"[?!]", after[k]) and k == b:
                txt += re.search(r"[?!]+", after[k]).group(0)[:1]
            words.append({"w": txt, "hl": hl[k]})
        out.append({"t0": round(t0, 3), "t1": round(min(t1, dur), 3), "words": words})
    # ---- never let two chunks overlap
    for i in range(len(out) - 1):
        if out[i]["t1"] > out[i + 1]["t0"]:
            out[i]["t1"] = out[i + 1]["t0"]
    # ---- caption on frame 1
    if cfg["first_frame"] and out and out[0]["t0"] < 0.8:
        out[0]["t0"] = 0.0
    # ---- hide ranges
    for hr in cfg["hide"]:
        h0, h1 = T(hr["from"]), T(hr["to"])
        keep = []
        for c in out:
            if c["t1"] <= h0 or c["t0"] >= h1:
                keep.append(c)
            elif c["t0"] < h0 < c["t1"]:
                c["t1"] = h0; keep.append(c)
            elif c["t0"] < h1 < c["t1"]:
                c["t0"] = h1; keep.append(c)
        out = keep
    res = {k: cfg[k] for k in ("enabled", "style", "pos", "size", "stroke", "uppercase", "color", "highlight", "alt_highlight")}
    res["chunks"] = out
    return res


def build_overlays(ep, T, dur):
    out = []
    for o in ep.get("overlays") or []:
        kind = o["kind"]
        t0 = T(o["at"])
        t1 = T(o["until"]) if "until" in o else t0 + float(o.get("len", OV_DEFAULT_LEN[kind]))
        t1 = min(t1, dur)
        pos = o.get("pos", OV_DEFAULT_POS[kind])
        pos = POS_NAMES.get(pos, pos) if isinstance(pos, str) else float(pos)
        e = {"kind": kind, "t0": round(t0, 3), "t1": round(t1, 3), "color": o.get("color", OV_DEFAULT_COLOR[kind]), "pos": pos}
        if kind == "counter":
            e["from"], e["to"] = o["from"], o["to"]
            e["text"] = str(o["to"])
            if "count_to" in o:
                e["count_len"] = round(max(0.3, T(o["count_to"]) - t0), 3)
        else:
            e["text"] = o["text"]
        for k in ("size", "stroke"):
            if k in o:
                e[k] = o[k]
        out.append(e)
    return sorted(out, key=lambda e: e["t0"])
