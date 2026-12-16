"""Script tokenising + the `at` time grammar (SPEC section 1). Pure stdlib."""
import re


def words_of(text):
    return re.findall(r"[a-z0-9]+(?:[-'][a-z0-9]+)*", text.lower().replace("’", "'"))


def sentences_of(text):
    parts = re.split(r"(?<=[.!?…])(?<!\bMr\.)(?<!\bMrs\.)(?<!\bDr\.)\s+|\n+", text.strip())
    return [p for p in (s.strip() for s in parts) if words_of(p)]


class Script:
    def __init__(self, text):
        self.sents = sentences_of(text)
        self.words, self.sent_range = [], []
        for s in self.sents:
            ws = words_of(s)
            self.sent_range.append((len(self.words), len(self.words) + len(ws)))
            self.words += ws

    def find(self, phrase, k=1):
        pw = words_of(phrase)
        hits = [i for i in range(len(self.words) - len(pw) + 1) if self.words[i:i + len(pw)] == pw] if pw else []
        return (hits[k - 1], len(pw)) if len(hits) >= k else None


def resolve_at(at, sc, wt, duration):
    """wt = list of (start, end) seconds per script word. Returns seconds."""
    if isinstance(at, (int, float)) and not isinstance(at, bool):
        return float(at)
    s, off = str(at).strip(), 0.0
    m = re.search(r"\s([+-])\s*(\d+(?:\.\d+)?)\s*$", s)
    if m:
        off = float(m.group(2)) * (1 if m.group(1) == "+" else -1)
        s = s[:m.start()].strip()
    if s == "start":
        return wt[0][0] + off if False else off
    if s == "end":
        return duration + off
    m = re.fullmatch(r"@(\d+)(?:\.(end)|\.w(\d+))?", s)
    if m:
        si = int(m.group(1))
        a, b = sc.sent_range[si - 1]
        if m.group(2):
            return wt[b - 1][1] + off
        if m.group(3):
            return wt[a + int(m.group(3)) - 1][0] + off
        return wt[a][0] + off
    if s.startswith("~"):
        body, end, k = s[1:].strip(), False, 1
        if body.endswith(".end"):
            body, end = body[:-4], True
        m2 = re.search(r"#(\d+)$", body)
        if m2:
            k, body = int(m2.group(1)), body[:m2.start()]
        f = sc.find(body, k)
        if not f:
            raise ValueError(f"phrase '{body}' (occurrence {k}) not found in voice.script")
        i, ln = f
        return (wt[i + ln - 1][1] if end else wt[i][0]) + off
    raise ValueError(f"cannot parse time '{at}'")
