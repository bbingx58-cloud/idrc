#!/usr/bin/env python3
"""voice_prep.py --episode E --voice-dir D --out-wav W --out-words J [--model small.en] [--ffmpeg F]
Joins voice parts (0.12 s gap, trims silence), aligns every script word to the audio -> words.json."""
import argparse, difflib, glob, json, os, re, subprocess, sys, wave
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from timegrammar import Script, words_of


def natkey(p):
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", os.path.basename(p).lower())]


def join_parts(files, out, ff):
    cmd = [ff, "-y", "-loglevel", "error"]
    for f in files:
        cmd += ["-i", f]
    chain, n = [], len(files)
    for i in range(n):
        chain.append(f"[{i}:a]aresample=48000,aformat=channel_layouts=mono,silenceremove=start_periods=1:start_threshold=-50dB:start_silence=0.05,"
                     f"areverse,silenceremove=start_periods=1:start_threshold=-50dB:start_silence=0.05,areverse,apad=pad_dur=0.12[a{i}]")
    chain.append("".join(f"[a{i}]" for i in range(n)) + f"concat=n={n}:v=0:a=1[o]")
    subprocess.run(cmd + ["-filter_complex", ";".join(chain), "-map", "[o]", "-ar", "48000", "-ac", "1", "-c:a", "pcm_s16le", out], check=True)
    with wave.open(out) as w:
        return w.getnframes() / w.getframerate()


def load_audio_16k(wav, ff):
    """Decode with ffmpeg to 16 kHz mono float32 so faster-whisper never needs PyAV to open files."""
    import numpy as np
    r = subprocess.run([ff, "-nostdin", "-loglevel", "error", "-i", wav, "-f", "f32le", "-ac", "1", "-ar", "16000", "-"],
                       check=True, stdout=subprocess.PIPE)
    return np.frombuffer(r.stdout, dtype=np.float32)


def asr_words(wav, model, ff="ffmpeg"):
    from faster_whisper import WhisperModel
    root = os.environ.get("SHORTS_MODELS")
    m = WhisperModel(model, device="cpu", compute_type="int8", download_root=root)
    segs, _ = m.transcribe(load_audio_16k(wav, ff), word_timestamps=True, language="en", vad_filter=False, beam_size=5)
    out = []
    for s in segs:
        for w in s.words or []:
            for tok in words_of(w.word):
                out.append((tok, float(w.start), float(w.end)))
    return out


def align(script_words, asr, dur):
    n = len(script_words)
    t = [None] * n
    sm = difflib.SequenceMatcher(None, script_words, [a[0] for a in asr], autojunk=False)
    matched = 0
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            for k in range(i2 - i1):
                t[i1 + k] = (asr[j1 + k][1], asr[j1 + k][2]); matched += 1
        elif tag == "replace" and (i2 - i1) == (j2 - j1):
            for k in range(i2 - i1):
                t[i1 + k] = (asr[j1 + k][1], asr[j1 + k][2]); matched += 1
    # fill gaps by interpolation weighted by word length
    i = 0
    while i < n:
        if t[i] is None:
            j = i
            while j < n and t[j] is None:
                j += 1
            a = t[i - 1][1] if i else 0.0
            b = t[j][0] if j < n else dur
            wts = [max(1, len(script_words[k])) for k in range(i, j)]
            tot, c = float(sum(wts)), a
            for k, w in zip(range(i, j), wts):
                d = (b - a) * w / tot
                t[k] = (c, c + d * 0.85); c += d
            i = j
        else:
            i += 1
    for k in range(n):  # monotonic
        s, e = t[k]
        if k and s < t[k - 1][1] - 1e-3:
            s = t[k - 1][1]
        t[k] = (round(s, 3), round(max(e, s + 0.05), 3))
    return t, matched / max(1, n)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--episode", required=True); ap.add_argument("--voice-dir", required=True)
    ap.add_argument("--out-wav", required=True); ap.add_argument("--out-words", required=True)
    ap.add_argument("--model", default="small.en"); ap.add_argument("--ffmpeg", default="ffmpeg")
    ap.add_argument("--no-asr", action="store_true")
    a = ap.parse_args()
    ep = json.load(open(a.episode, encoding="utf-8"))
    files = sorted([f for f in glob.glob(os.path.join(a.voice_dir, "*")) if f.lower().endswith((".mp3", ".wav", ".m4a", ".ogg", ".flac", ".opus", ".aac"))], key=natkey)
    if not files:
        raise SystemExit("no voice files found in " + a.voice_dir)
    print("INFO voice parts:", ", ".join(os.path.basename(f) for f in files), flush=True)
    dur = join_parts(files, a.out_wav, a.ffmpeg)
    sc = Script(ep["voice"]["script"])
    asr = [] if a.no_asr else asr_words(a.out_wav, a.model, a.ffmpeg)
    if asr:
        t, ratio = align(sc.words, asr, dur)
    else:
        t, ratio = align(sc.words, [], dur)
        ratio = 0.0
    print(f"INFO aligned {ratio*100:.0f}% of {len(sc.words)} words directly (rest interpolated)", flush=True)
    sent_of = {}
    for si, (a_, b_) in enumerate(sc.sent_range, 1):
        for k in range(a_, b_):
            sent_of[k] = si
    words = [{"i": k, "w": w, "s": t[k][0], "e": t[k][1], "sent": sent_of[k]} for k, w in enumerate(sc.words)]
    sents = [{"n": si, "text": sc.sents[si - 1], "s": t[a_][0], "e": t[b_ - 1][1]} for si, (a_, b_) in enumerate(sc.sent_range, 1)]
    json.dump({"duration": round(dur, 3), "match_ratio": round(ratio, 3), "words": words, "sentences": sents}, open(a.out_words, "w"), indent=1)
    if ratio < 0.6 and asr:
        print("WARN script and audio differ a lot - timings are estimates", flush=True)


if __name__ == "__main__":
    main()
