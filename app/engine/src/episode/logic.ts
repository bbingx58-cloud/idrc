// Pure episode logic (no three.js, no DOM): everything is a function of the resolved episode + time/frame.
// resolved.json is produced by app/resolve_episode.py (SPEC section 11). All times are seconds (t) or frames (f).
export const FPS = 30;
export const D0 = 6.0; // bank top height (m); the river surface is at y = 0
export const HALF = 27; // bridge towers at z = +-27
export const DROP_H = 6.6;
export type V3 = [number, number, number];
export type LightName = "day" | "golden" | "dusk" | "night" | "overcast";

export const clamp01 = (x: number) => Math.max(0, Math.min(1, x));
export const smooth = (x: number) => { const u = clamp01(x); return u * u * (3 - 2 * u); };
export const easeOut = (u: number) => 1 - (1 - clamp01(u)) ** 4;
export const glide = (u: number) => { const x = clamp01(u); return x * x * x * (x * (6 * x - 15) + 10); };
export const hh = (i: number, s = 0) => { const v = Math.sin(i * 127.1 + s * 311.7) * 43758.5453; return v - Math.floor(v); };
export const frac = (x: number) => x - Math.floor(x);

// ------------------------------------------------------------------ types (loose on purpose: the JSON is validated upstream)
/* eslint-disable @typescript-eslint/no-explicit-any */
export type Ev = { t: number; do: string; [k: string]: any };
export type ActorDef = { id: string; outfit: any; scale: number; start: { pos: V3; face: [number, number] }; events: Ev[] };
export type CrowdDef = {
  id: string; kind: "column" | "group" | "stroll" | "sitters"; count: number; outfits?: any[]; from: V3; to: V3; center: V3; size: [number, number];
  speed: number; files: number; row_gap: number; t0: number; t1: number; gait: string; dir: [number, number]; expr?: string | string[]; events: Ev[]; mode?: string;
};
export type CamKey = {
  t: number; f: number; move: "cut" | "glide"; dur: number; rig: string; subject?: any; angle: string | number; dist: number; height: number; look_height: number;
  fov: number; roll: number; push: number; punch?: number; punch_frames?: number; pos?: V3; look?: V3;
};
export type DofKey = { t: number; f: number; blur: number; focus: any };
export type ShotDef = {
  id: string; t: number; a: number; b: number; light: LightName; enter: "cut" | "fade" | "flash"; cams: CamKey[]; dof?: DofKey[];
  kicks?: { t: number; gain: number }[]; foreground?: { kit: string; pos: V3; h?: number; yaw?: number }[]; sun?: { az?: number; el?: number };
};
export type Resolved = {
  fps: number; duration: number; frames: number; scene: any; cast: { actors: ActorDef[]; crowds: CrowdDef[] }; fx: any[]; shots: ShotDef[]; audio: any;
};

let EP: Resolved | null = null;
const ACTORS = new Map<string, ActorDef>();
const CROWDS = new Map<string, CrowdDef>();
export const episode = () => EP as Resolved;
export const setEpisode = (r: Resolved) => {
  if (EP === r) return;
  EP = r; ACTORS.clear(); CROWDS.clear();
  for (const a of r.cast?.actors ?? []) { a.events = [...(a.events ?? [])].sort((x, y) => x.t - y.t); ACTORS.set(a.id, a); }
  for (const c of r.cast?.crowds ?? []) { c.events = [...(c.events ?? [])].sort((x, y) => x.t - y.t); CROWDS.set(c.id, c); }
  r.shots.forEach((s) => s.cams.sort((x, y) => x.t - y.t));
};

// ------------------------------------------------------------------ bridge
export type BridgeState = { bounce: number; drop: number; snap: number; collapsed: boolean };
export const NO_BRIDGE: BridgeState = { bounce: 0, drop: 0, snap: 0, collapsed: false };
export const ANCHOR: V3 = [-2.7, D0 + 0.62, -37];
export const shapeZ = (z: number) => (Math.abs(z) < HALF ? Math.cos((Math.PI * z) / (2 * HALF)) : 0);
export const dropW = (z: number) => smooth((20 - z) / 26);
export const deckY = (z: number, b: BridgeState) => D0 + b.bounce * shapeZ(z) - b.drop * DROP_H * dropW(z);
export const snapEnd = (snap: number): V3 => {
  const u = easeOut(snap);
  return [ANCHOR[0] - 0.6 * u, ANCHOR[1] + 5.5 * u - 2.0 * u * u, ANCHOR[2] + 4.5 * u];
};
const lin = (pts: [number, number][], x: number) => {
  if (!pts.length) return 0;
  if (x <= pts[0][0]) return pts[0][1];
  for (let i = 1; i < pts.length; i++) if (x <= pts[i][0]) {
    const [x0, y0] = pts[i - 1], [x1, y1] = pts[i];
    return x1 === x0 ? y1 : y0 + ((y1 - y0) * (x - x0)) / (x1 - x0);
  }
  return pts[pts.length - 1][1];
};
export const bridgeState = (t: number): BridgeState => {
  const B = EP?.scene?.bridge;
  if (!B) return NO_BRIDGE;
  if (B.rebuilt_t !== undefined && t >= B.rebuilt_t) return { bounce: 0, drop: 0, snap: 0, collapsed: false };
  const hz = B.bounce_hz ?? 2.0, amp = lin(B.bounce_amp ?? [], t);
  const bounce = -amp * Math.cos(2 * Math.PI * hz * t);
  const snap = B.snap_t !== undefined ? clamp01((t - B.snap_t) / 0.7) : 0;
  const dd = B.drop_dur ?? 0.6;
  const drop = B.drop_t !== undefined && t >= B.drop_t ? Math.min(1, ((t - B.drop_t) / dd) ** 2) : 0;
  return { bounce: drop > 0 ? 0 : bounce, drop, snap, collapsed: B.drop_t !== undefined && t >= B.drop_t + dd };
};
/** height of the standing surface for something at (x, z): the deck when on the bridge, else `base` */
export const standY = (x: number, z: number, base: number, t: number) => {
  if (!EP?.scene?.bridge || base < D0 - 0.5 || Math.abs(x) > 2.8 || Math.abs(z) > 30) return base;
  const lag = bridgeState(t - 0.13), now = bridgeState(t);
  const lagY = deckY(z, lag), nowY = deckY(z, now);
  return Math.max(nowY, lagY); // a falling deck leaves people in the air for a moment (cartoon hang time)
};

// ------------------------------------------------------------------ actors
export type Mode = "march" | "stroll" | "stand" | "sit" | "fall" | "dance";
const q8 = (v: number) => Math.round(frac(v) * 8) / 8;
/** dance phase: one cycle per second (2 steps/s = 120 bpm, the music grid), quantised to 8 poses; most dancers are in step, some half a beat off */
export const dancePhase = (t: number, i: number) => { const h = hh(i, 3); return q8(frac(t) + (h < 0.28 ? 0.25 : h < 0.42 ? 0.5 : 0)); };
export type Member = {
  i: number; x: number; y: number; z: number; dx: number; dz: number; mode: Mode; phase: number; expr: string; look: number; hidden: boolean;
  hop: number; wave: number | undefined; tilt: number; prop: any; scale: number; moving: boolean; speed: number;
};
const norm2 = (x: number, z: number): [number, number] => { const l = Math.hypot(x, z) || 1; return [x / l, z / l]; };

export const actorAt = (a: ActorDef, t: number): Member => {
  let pos: V3 = [...a.start.pos] as V3, dir = norm2(a.start.face?.[0] ?? 0, a.start.face?.[1] ?? -1);
  let mode: Mode = "stand", gait: Mode = "stroll", expr = "neutral", look = 0, hidden = false, prop: any = null, wave = false, hopH = 0, hopping = false;
  let seg: null | { from: V3; to: V3; t0: number; t1: number; gait: Mode } = null;
  const settle = (tt: number) => {
    if (!seg) return;
    const u = clamp01((tt - seg.t0) / Math.max(1e-6, seg.t1 - seg.t0));
    pos = [seg.from[0] + (seg.to[0] - seg.from[0]) * u, seg.from[1] + (seg.to[1] - seg.from[1]) * u, seg.from[2] + (seg.to[2] - seg.from[2]) * u];
    if (u >= 1) { seg = null; mode = "stand"; }
  };
  for (const e of a.events) {
    if (e.t > t) break;
    settle(e.t);
    switch (e.do) {
      case "walk": {
        const to = e.to as V3, d = Math.hypot(to[0] - pos[0], to[2] - pos[2]), sp = Math.max(0.2, e.speed ?? 1.4);
        if (d > 1e-3) { dir = norm2(to[0] - pos[0], to[2] - pos[2]); seg = { from: [...pos] as V3, to, t0: e.t, t1: e.t + d / sp, gait: (e.gait === "march" ? "march" : "stroll") }; mode = seg.gait; }
        break;
      }
      case "teleport": seg = null; pos = [...e.to] as V3; mode = "stand"; break;
      case "stand": seg = null; mode = "stand"; hopping = false; break;
      case "sit": seg = null; mode = "sit"; break;
      case "fall": seg = null; mode = "fall"; break;
      case "dance": seg = null; mode = "dance"; hopping = false; break;
      case "expr": expr = e.expr; break;
      case "look": look = e.look ?? 0; break;
      case "prop": prop = e.prop ?? null; break;
      case "wave": wave = e.on !== false; break;
      case "hop": hopping = true; hopH = e.height ?? 0.18; break;
      case "face": dir = norm2(e.face[0], e.face[1]); break;
      case "hide": hidden = true; break;
      case "show": hidden = false; break;
    }
  }
  settle(t);
  if (seg) { const s = seg as { gait: Mode }; mode = s.gait; }
  const movingNow = !!seg;
  const speedOf = 1.4;
  let travelled = 0;
  void travelled;
  const phaseLen = mode === "march" ? 1.6 : 1.4;
  const hop = hopping ? Math.max(0, Math.sin(t * 7)) * hopH : 0;
  return {
    i: 0, x: pos[0], y: standY(pos[0], pos[2], pos[1], t) + hop, z: pos[2], dx: dir[0], dz: dir[1], mode, phase: movingNow ? frac((t * speedOf) / phaseLen) : mode === "dance" ? dancePhase(t, 0) : 0, expr, look, hidden,
    hop, wave: wave ? Math.round(Math.sin(t * 9) * 30) / 30 : undefined, tilt: 0, prop, scale: a.scale ?? 1, moving: movingNow, speed: speedOf,
  };
};

// ------------------------------------------------------------------ crowds
const whoMatch = (who: string | undefined, i: number) => !who || who === "all" || (who === "odd" && i % 2 === 1) || (who === "even" && i % 2 === 0) || (who === "third" && i % 3 === 0);
export const crowdLen = (c: CrowdDef) => (c.from && c.to ? Math.hypot(c.to[0] - c.from[0], c.to[2] - c.from[2]) : 0);
export const crowdDir = (c: CrowdDef): [number, number] => (c.kind === "column" && c.from && c.to ? norm2(c.to[0] - c.from[0], c.to[2] - c.from[2]) : norm2(c.dir?.[0] ?? 0, c.dir?.[1] ?? -1));

type CState = { ov: { who?: string; expr: string }[]; mode: string | null; modeT: number; cheer: boolean; look: number | null; hidden: boolean };
const crowdScan = (c: CrowdDef, t: number): CState => {
  const s: CState = { ov: [], mode: null, modeT: 0, cheer: false, look: null, hidden: false };
  for (const e of c.events ?? []) {
    if (e.t > t) break;
    if (e.do === "expr") s.ov.push({ who: e.who, expr: e.expr });
    else if (e.do === "stand" || e.do === "sit" || e.do === "fall" || e.do === "march" || e.do === "dance") { s.mode = e.do; s.modeT = e.t; }
    else if (e.do === "cheer") s.cheer = e.on !== false;
    else if (e.do === "look") s.look = e.look ?? 0;
    else if (e.do === "hide") s.hidden = true;
    else if (e.do === "show") s.hidden = false;
  }
  return s;
};
const exprOf = (c: CrowdDef, i: number, s: CState) => {
  let e = Array.isArray(c.expr) ? c.expr[i % c.expr.length] : c.expr ?? "neutral";
  for (const o of s.ov) if (whoMatch(o.who, i)) e = o.expr;
  return e;
};
export const columnProgress = (c: CrowdDef, t: number) => {
  const s = crowdScan(c, t);
  let tt = Math.min(t, c.t1);
  if (s.mode && s.mode !== "march") tt = Math.min(tt, s.modeT);
  return clamp01((tt - c.t0) <= 0 ? 0 : (c.speed * (tt - c.t0)) / Math.max(0.01, crowdLen(c))) * crowdLen(c);
};
export const crowdMembers = (c: CrowdDef, t: number): Member[] => {
  const s = crowdScan(c, t), out: Member[] = [], n = Math.min(80, c.count), [dx, dz] = crowdDir(c), rx = -dz, rz = dx;
  const files = Math.max(1, c.files ?? 4), len = crowdLen(c);
  const dist = c.kind === "column" ? columnProgress(c, t) : 0;
  const frozen = !!s.mode && s.mode !== "march";
  for (let i = 0; i < n; i++) {
    let x = 0, y = 0, z = 0, mode: Mode = "stand", phase = 0, moving = false, hop = 0, tilt = 0, speed = c.speed;
    if (c.kind === "column") {
      const row = Math.floor(i / files), file = i % files, across = (file - (files - 1) / 2) * 1.1 + (hh(i) - 0.5) * 0.08, back = row * (c.row_gap ?? 1.3) + (hh(i, 2) - 0.5) * 0.1;
      x = c.from[0] + dx * (dist - back) + rx * across; z = c.from[2] + dz * (dist - back) + rz * across; y = c.from[1];
      moving = !frozen && t > c.t0 && t < c.t1 && dist < len - 1e-3;
      mode = moving ? (c.gait === "stroll" ? "stroll" : "march") : "stand";
      phase = moving ? frac(dist / (mode === "march" ? 1.6 : 1.4)) : 0;
    } else if (c.kind === "group" || c.kind === "sitters") {
      const [w, d] = c.size ?? [8, 6], cols = Math.max(1, Math.ceil(Math.sqrt((n * w) / Math.max(0.5, d)))), rows = Math.ceil(n / cols);
      const gx = (i % cols + 0.5) / cols - 0.5, gz = (Math.floor(i / cols) + 0.5) / rows - 0.5;
      x = c.center[0] + (gx + (hh(i, 3) - 0.5) * 0.5 / cols) * w; z = c.center[2] + (gz + (hh(i, 4) - 0.5) * 0.5 / rows) * d; y = c.center[1];
      mode = c.kind === "sitters" ? "sit" : "stand";
    } else { // stroll
      const [w, d] = c.size ?? [8, 6], sp = 0.55 + hh(i) * 0.5, L = Math.abs(dx) * w + Math.abs(dz) * d || 8;
      const lat = (hh(i, 3) - 0.5) * (Math.abs(dx) * d + Math.abs(dz) * w), base = (hh(i, 2) - 0.5) * L;
      const sNow = ((((base + sp * Math.max(0, t - c.t0)) % L) + L) % L) - L / 2;
      x = c.center[0] + dx * sNow + rx * lat; z = c.center[2] + dz * sNow + rz * lat; y = c.center[1];
      moving = true; mode = "stroll"; speed = sp; phase = frac((sp * Math.max(0, t - c.t0)) / 1.4 + hh(i, 5));
    }
    if (s.mode === "sit") mode = "sit";
    else if (s.mode === "stand") { mode = "stand"; phase = 0; moving = false; }
    else if (s.mode === "fall") {
      const u = (t - s.modeT) / 0.6;
      if (u < 1) { mode = "fall"; tilt = (hh(i, 4) - 0.5) * 50 * clamp01(u); y += 0.35 * Math.sin(Math.PI * clamp01(u)); } else mode = "sit";
      moving = false; phase = 0;
    }
    if (s.mode === "dance" || (c.mode === "dance" && !s.mode)) { mode = "dance"; moving = false; phase = dancePhase(t, i); }
    if (c.kind === "sitters" && y < 1) y += 0.03 * Math.sin(t * 2.2 + i);
    y = standY(x, z, y, t);
    if (s.cheer && (mode === "stand")) { hop = Math.max(0, Math.sin(t * 7 + i)) * 0.18; y += hop; }
    out.push({ i, x, y, z, dx, dz, mode, phase, expr: exprOf(c, i, s), look: s.look ?? 0, hidden: s.hidden, hop, wave: s.cheer && mode === "stand" ? Math.round(Math.sin(t * 9 + i * 1.3) * 30) / 30 : undefined, tilt, prop: null, scale: 1, moving, speed });
  }
  return out;
};

// ------------------------------------------------------------------ subjects + camera rigs
export type Pose = { pos: V3; dir: [number, number]; ok: boolean };
export const subjectAt = (sub: any, t: number): Pose => {
  if (Array.isArray(sub)) return { pos: [sub[0], sub[1], sub[2]], dir: [0, -1], ok: true };
  if (typeof sub !== "string") return { pos: [0, D0, 0], dir: [0, -1], ok: false };
  const [id, part] = sub.split(".");
  const a = ACTORS.get(id);
  if (a) { const m = actorAt(a, t); return { pos: [m.x, m.y - m.hop, m.z], dir: [m.dx, m.dz], ok: true }; }
  const c = CROWDS.get(id);
  if (c) {
    const ms = crowdMembers(c, t), dir = crowdDir(c);
    if (c.kind === "column") {
      const files = Math.max(1, c.files ?? 4), rows = Math.ceil(ms.length / files);
      const row = part === "back" ? rows - 1 : part === "center" ? Math.floor((rows - 1) / 2) : 0;
      const sel = ms.filter((m) => Math.floor(m.i / files) === row);
      const x = sel.reduce((s, m) => s + m.x, 0) / (sel.length || 1), z = sel.reduce((s, m) => s + m.z, 0) / (sel.length || 1), y = sel[0]?.y ?? c.from[1];
      return { pos: [x, y, z], dir, ok: true };
    }
    const x = ms.reduce((s, m) => s + m.x, 0) / (ms.length || 1), z = ms.reduce((s, m) => s + m.z, 0) / (ms.length || 1);
    return { pos: [x, c.center[1], z], dir, ok: true };
  }
  return { pos: [0, D0, 0], dir: [0, -1], ok: false };
};

export type Cam = { pos: V3; look: V3; fov: number; roll: number };
const ANGLES: Record<string, number> = { front: 0, front_right: 45, right: 90, back_right: 135, back: 180, back_left: -135, left: -90, front_left: -45 };
const rigCam = (k: CamKey, t: number): Cam => {
  if (k.rig === "abs" && k.pos && k.look) return { pos: k.pos, look: k.look, fov: k.fov, roll: k.roll };
  const sp = subjectAt(k.subject, t), a = ((typeof k.angle === "number" ? k.angle : ANGLES[k.angle] ?? 0) * Math.PI) / 180;
  const [hx, hz] = sp.dir, rx = -hz, rz = hx;
  const ox = hx * Math.cos(a) + rx * Math.sin(a), oz = hz * Math.cos(a) + rz * Math.sin(a), g = sp.pos[1];
  return { pos: [sp.pos[0] + ox * k.dist, g + k.height, sp.pos[2] + oz * k.dist], look: [sp.pos[0], g + k.look_height, sp.pos[2]], fov: k.fov, roll: k.roll };
};
const pushK = (f: number, f0: number, rate: number, punch = 0, n = 35) => {
  const x = Math.max(0, f - f0);
  let s = rate * x;
  if (punch > rate) for (let i = 0; i < Math.min(x, n); i++) s += (punch - rate) * Math.max(0, Math.min(1, (i + 0.5) / 8, (n - i - 0.5) / 8));
  return Math.exp(-s);
};
const keyCam = (k: CamKey, f: number): Cam => {
  const c = rigCam(k, f / FPS);
  if (k.rig === "abs") return c;
  const kk = pushK(f, k.f, k.push ?? 0, k.punch ?? 0, k.punch_frames ?? 35);
  return { ...c, pos: [c.look[0] + (c.pos[0] - c.look[0]) * kk, c.look[1] + (c.pos[1] - c.look[1]) * kk, c.look[2] + (c.pos[2] - c.look[2]) * kk] };
};
const mixCam = (a: Cam, b: Cam, k: number): Cam => ({
  pos: a.pos.map((v, i) => v + (b.pos[i] - v) * k) as V3, look: a.look.map((v, i) => v + (b.look[i] - v) * k) as V3,
  fov: a.fov + (b.fov - a.fov) * k, roll: a.roll + (b.roll - a.roll) * k,
});
export const activeKey = (s: ShotDef, f: number) => { let k = s.cams[0]; for (const c of s.cams) if (f >= c.f) k = c; return k; };
export const kickAt = (s: ShotDef, t: number) => {
  let a = 0;
  for (const kk of s.kicks ?? []) {
    const n = Math.floor((t - kk.t) * FPS + 1e-6);
    if (n >= 0 && n < 7) a += (kk.gain ?? 1) * (n % 2 ? -1 : 1) * (1 - n / 7) ** 1.5;
  }
  return a;
};
export const camAt = (s: ShotDef, f: number): Cam => {
  let cur = keyCam(s.cams[0], f);
  for (let i = 1; i < s.cams.length; i++) {
    const k = s.cams[i];
    if (f < k.f) break;
    const nxt = keyCam(k, f);
    cur = k.move === "cut" ? nxt : mixCam(cur, nxt, glide((f - k.f) / Math.max(1, k.dur ?? 24)));
  }
  const a = kickAt(s, f / FPS);
  if (!a) return cur;
  const d: V3 = [cur.look[0] - cur.pos[0], cur.look[1] - cur.pos[1], cur.look[2] - cur.pos[2]];
  const L = Math.hypot(...d), h = Math.hypot(d[0], d[2]) || 1;
  const m = (3 / 640) * Math.tan((cur.fov * Math.PI) / 360) * L * a;
  return { ...cur, look: [cur.look[0] - (d[2] / h) * m, cur.look[1] + 0.6 * m, cur.look[2] + (d[0] / h) * m], roll: cur.roll + a * 0.004 };
};

// ------------------------------------------------------------------ depth of field
export const dofAt = (s: ShotDef, f: number, cam: Cam): { cInf: number; focus: V3 | null } => {
  const keys = s.dof ?? [];
  if (!keys.length) return { cInf: 0, focus: null };
  let i = 0; while (i + 1 < keys.length && f >= keys[i + 1].f) i++;
  const k = keys[i], p = i > 0 ? keys[i - 1].blur : k.blur;
  const u = i > 0 ? clamp01((f - k.f) / 12) : 1;
  let focus: V3 | null = null;
  if (Array.isArray(k.focus)) focus = k.focus as V3;
  else if (k.focus === "subject") {
    const ck = activeKey(s, f);
    if (ck.rig !== "abs") { const sp = subjectAt(ck.subject, f / FPS); focus = [sp.pos[0], sp.pos[1] + ck.look_height, sp.pos[2]]; }
  }
  void cam;
  return { cInf: p + (k.blur - p) * u, focus };
};

// ------------------------------------------------------------------ shot layers
export const shotIndexAt = (f: number) => {
  const S = EP!.shots;
  for (let i = 0; i < S.length; i++) if (f >= S[i].a && f < S[i].b) return i;
  return S.length - 1;
};
/** layers to draw at frame f: the base shot, plus the next one fading in over an 8 f crossfade (enter = "fade") */
export const layersAt = (f: number): { idx: number; alpha: number }[] => {
  const S = EP!.shots;
  for (let i = 1; i < S.length; i++) {
    if (S[i].enter === "fade" && f >= S[i].a - 4 && f < S[i].a + 4) return [{ idx: i - 1, alpha: 1 }, { idx: i, alpha: (f - (S[i].a - 4) + 1) / 9 }];
  }
  return [{ idx: shotIndexAt(f), alpha: 1 }];
};
export const flashAt = (f: number) => {
  for (const s of EP!.shots) if (s.enter === "flash" && f >= s.a && f < s.a + 4) return [1, 0.75, 0.45, 0.2][f - s.a];
  return 0;
};
