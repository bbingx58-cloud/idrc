// Captions + overlays layer (number pops, count-up counters, place/year labels, banner cards).
// Self-contained: it only reads `resolved.captions` and `resolved.overlays` (made by resolve_episode.py from the
// episode.json `captions` / `overlays` sections and the real word timings of the voice). Drawn as plain HTML on top
// of the 3D picture, so it is crisp at any output size. Everything is specified at 1080x1920.
import React from "react";
import { AbsoluteFill, useCurrentFrame } from "remotion";

const FPS = 30;
const FONT = "Impact, 'Anton', 'Arial Black', 'Helvetica Neue', 'DejaVu Sans', sans-serif";
const INKC = "#120a18";

type Word = { w: string; hl: number };
type Chunk = { t0: number; t1: number; words: Word[] };
type CapCfg = {
  enabled?: boolean; style?: string; pos: number; size: number; stroke: number; uppercase: boolean; color: string; highlight: string; alt_highlight: string; chunks: Chunk[];
};
type Ov = { kind: string; text?: string; t0: number; t1: number; color: string; pos: number; from?: number; to?: number; count_len?: number; size?: number; stroke?: number; anim?: string };

const clamp01 = (x: number) => Math.max(0, Math.min(1, x));
const easeOut = (u: number) => 1 - (1 - clamp01(u)) ** 3;

/** 0..1.2 envelope: pops in over 6 frames with a little overshoot, fades out over the last 6 frames */
const pop = (t: number, t0: number, t1: number) => {
  if (t < t0 || t > t1) return 0;
  const u = (t - t0) * FPS, inK = clamp01(u / 6), outK = clamp01(((t1 - t) * FPS) / 6);
  const over = 1 + 0.18 * Math.sin(clamp01(u / 9) * Math.PI);
  return Math.min(inK, outK) * over;
};

const bigText = (size: number, stroke: number, color: string): React.CSSProperties => ({
  fontFamily: FONT, fontWeight: 900, textTransform: "uppercase", fontSize: size, lineHeight: 1.04, letterSpacing: 1, color,
  WebkitTextStroke: `${stroke}px ${INKC}`, paintOrder: "stroke fill", textShadow: "0 8px 0 rgba(0,0,0,0.35)",
});

export const Captions: React.FC<{ resolved: unknown }> = ({ resolved }) => {
  const f = useCurrentFrame(), t = f / FPS;
  const cfg = (resolved as { captions?: CapCfg } | undefined)?.captions;
  if (!cfg || cfg.enabled === false || !cfg.chunks || !cfg.chunks.length) return null;
  const ch = cfg.chunks.find((c) => t >= c.t0 - 1e-6 && t < c.t1);
  if (!ch) return null;
  const clean = cfg.style === "clean";
  const k = clamp01(((t - ch.t0) * FPS) / 5), sc = clean ? 1 : 0.82 + 0.18 * easeOut(k);
  const stroke = clean ? Math.max(6, Math.round(cfg.stroke * 0.5)) : cfg.stroke;
  return (
    <AbsoluteFill>
      <div style={{ position: "absolute", left: "50%", top: Math.round(cfg.pos * 1920), width: 960, transform: `translate(-50%, -50%) scale(${sc})`, textAlign: "center" }}>
        {ch.words.map((w, i) => (
          <span key={i} style={{ ...bigText(cfg.size, stroke, w.hl === 2 ? cfg.alt_highlight : w.hl === 1 ? cfg.highlight : cfg.color), textTransform: cfg.uppercase ? "uppercase" : "none", display: "inline-block", marginRight: 22 }}>{w.w}</span>
        ))}
      </div>
    </AbsoluteFill>
  );
};

const fmtNum = (n: number) => String(Math.round(n)).replace(/\B(?=(\d{3})+(?!\d))/g, ",");

export const Overlays: React.FC<{ resolved: unknown }> = ({ resolved }) => {
  const f = useCurrentFrame(), t = f / FPS;
  const list = ((resolved as { overlays?: Ov[] } | undefined)?.overlays ?? []).filter((o) => t >= o.t0 && t <= o.t1);
  if (!list.length) return null;
  return (
    <AbsoluteFill>
      {list.map((o, idx) => {
        const p = pop(t, o.t0, o.t1);
        if (p <= 0.01) return null;
        const top = Math.round(o.pos * 1920);
        const base: React.CSSProperties = { position: "absolute", left: "50%", top, width: 1000, textAlign: "center", opacity: Math.min(1, p) };
        if (o.kind === "number" || o.kind === "counter") {
          let txt = o.text ?? "";
          if (o.kind === "counter") {
            const dur = Math.max(0.3, o.count_len ?? (o.t1 - o.t0) * 0.75);
            const v = (o.from ?? 0) + ((o.to ?? 0) - (o.from ?? 0)) * easeOut((t - o.t0) / dur);
            txt = fmtNum(v);
          }
          return <div key={idx} style={{ ...base, transform: `translate(-50%, -50%) scale(${p})`, ...bigText(o.size ?? 300, o.stroke ?? 18, o.color) }}>{txt}</div>;
        }
        if (o.kind === "label") {
          const slide = (1 - clamp01((t - o.t0) * FPS / 8)) * -40;
          return <div key={idx} style={{ ...base, transform: `translate(-50%, calc(-50% + ${slide}px))`, ...bigText(o.size ?? 84, o.stroke ?? 12, o.color) }}>{o.text}</div>;
        }
        // card: a dark banner across the picture with big text
        const k = clamp01((t - o.t0) * FPS / 6);
        return (
          <div key={idx} style={{ position: "absolute", left: 0, right: 0, top, transform: `translateY(-50%) scaleY(${easeOut(k)})`, background: "rgba(18,10,24,0.82)", padding: "34px 40px", textAlign: "center", opacity: Math.min(1, p) }}>
            <span style={{ ...bigText(o.size ?? 110, o.stroke ?? 0, o.color), textShadow: "none", WebkitTextStroke: "0px transparent" }}>{o.text}</span>
          </div>
        );
      })}
    </AbsoluteFill>
  );
};
