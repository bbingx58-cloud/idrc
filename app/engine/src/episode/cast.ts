// Our cast as lit flat sprites in the 3D world. Each frame every character asks for a drawing (a key + a draw call);
// the pool keeps one canvas per distinct drawing, so soldiers marching in step share canvases (7 head shapes x 4
// outfits). Characters are yaw-only billboards shaded by cardShade() (scene tint, bright floor, side gradient toward
// the sun, painted crescent in the drawing); standing ones get a soft multiply contact blob. Effects are unlit cards.
// Cards, effects and blobs live on the NOINK layer so the world ink pass never outlines their quads.
import * as THREE from "three";
import {
  Pen, bodyFront, bodySide, soldier, townsfolk, OFFICER, KID, PARENT, fxNote, fxBurst, fxSplash, fxStars, fxCreak, fxRing, fxPuff, fxCloud, fxShadow, fxContact,
  Outfit, Expr, FrontOpts, SideOpts, SKINS, INK,
} from "./toon";
import { FPS, D0, V3, clamp01, hh, LightName, episode, actorAt, crowdMembers, Member } from "./logic";
import { NOINK } from "./ink";
import { cardShade, blobMaterial, CARD_K } from "./cardshade";

// ---------------- canvas pool ----------------
type Entry = { cv: HTMLCanvasElement; tex: THREE.CanvasTexture; w: number; h: number };
export type Req = { key: string; w: number; h: number; k: number; draw: (p: Pen) => void; tex?: THREE.CanvasTexture };
const makeEntry = (w: number, h: number): Entry => {
  const cv = document.createElement("canvas");
  cv.width = w; cv.height = h;
  const tex = new THREE.CanvasTexture(cv);
  tex.colorSpace = THREE.SRGBColorSpace; tex.anisotropy = 8;
  return { cv, tex, w, h };
};
export class Pool {
  private live = new Map<string, Entry>();
  private free: Entry[] = [];
  private reqs: Req[] = [];
  req(key: string, w: number, h: number, k: number, draw: (p: Pen) => void) {
    const r: Req = { key: `${w}x${h}|${key}`, w, h, k, draw };
    this.reqs.push(r);
    return r;
  }
  flush() {
    const want = new Map<string, Req[]>();
    for (const r of this.reqs) { const l = want.get(r.key); if (l) l.push(r); else want.set(r.key, [r]); }
    for (const [key, e] of this.live) if (!want.has(key)) { this.live.delete(key); this.free.push(e); }
    for (const [key, rs] of want) {
      let e = this.live.get(key);
      if (!e) {
        const r = rs[0], i = this.free.findIndex((x) => x.w === r.w && x.h === r.h);
        e = i >= 0 ? this.free.splice(i, 1)[0] : makeEntry(r.w, r.h);
        const g = e.cv.getContext("2d")!;
        g.setTransform(1, 0, 0, 1, 0, 0); g.clearRect(0, 0, e.w, e.h); g.setTransform(r.k, 0, 0, r.k, 0, 0);
        r.draw(new Pen(g));
        e.tex.needsUpdate = true;
        this.live.set(key, e);
      }
      for (const r of rs) r.tex = e.tex;
    }
    this.reqs = [];
  }
}

// ---------------- sprite meshes ----------------
const blank = (() => { const c = document.createElement("canvas"); c.width = c.height = 2; return new THREE.CanvasTexture(c); })();
export const SU = 0.00216; // metres per design unit: 1000 units = 2.16 m
const BODY = (() => { const g = new THREE.PlaneGeometry(600 * SU, 1000 * SU); g.translate(0, (975 - 500) * SU, 0); return g; })();
const CARD = new THREE.PlaneGeometry(1, 1);
/** world roots that hold actors (to find the scene's sun when world.ts does not pass it) */
const ROOTS = new Set<THREE.Object3D>();

/** lit flat character: cardShade() material, receives shadows (dims to the bright floor only), casts its silhouette
 *  when world.ts says so (golden). Drawn after the contact blobs (renderOrder 1). */
export class Actor {
  mesh: THREE.Mesh; mat: THREE.MeshLambertMaterial; dmat: THREE.MeshDepthMaterial; r: Req | null = null;
  constructor(parent: THREE.Object3D, geo: THREE.BufferGeometry = BODY) {
    this.mat = cardShade(new THREE.MeshLambertMaterial({ map: blank, alphaTest: 0.5, side: THREE.DoubleSide }));
    this.mat.alphaToCoverage = false; // A2C + MSAA left 1 px sky-depth seams on blurred far cards (POST)
    this.dmat = new THREE.MeshDepthMaterial({ depthPacking: THREE.RGBADepthPacking, map: blank, alphaTest: 0.5, side: THREE.DoubleSide });
    this.mesh = new THREE.Mesh(geo, this.mat);
    this.mesh.customDepthMaterial = this.dmat;
    // rim width is in output pixels: tell the card shader the render height (1920 = 1080 x 1920 frame)
    this.mesh.onBeforeRender = (r) => { const rt = r.getRenderTarget(); CARD_K.uPx.value = (rt ? rt.height : r.domElement.height) / 1920; };
    this.mesh.castShadow = false; this.mesh.receiveShadow = true; this.mesh.visible = false;
    this.mesh.rotation.order = "YXZ"; this.mesh.renderOrder = 1; this.mesh.layers.set(NOINK);
    parent.add(this.mesh);
    ROOTS.add(parent);
  }
  bind() { const t = this.r?.tex; if (t) { this.mat.map = t; this.dmat.map = t; } }
}
/** unlit effect card: hard cut-out (ink drawings), soft see-through (dust, mist) or a multiply ground blob */
export class Fx {
  mesh: THREE.Mesh; mat: THREE.MeshBasicMaterial; soft: THREE.MeshBasicMaterial; blob: THREE.MeshBasicMaterial; r: Req | null = null;
  constructor(parent: THREE.Object3D) {
    this.mat = new THREE.MeshBasicMaterial({ map: blank, alphaTest: 0.5, side: THREE.DoubleSide });
    this.mat.alphaToCoverage = false; // A2C + MSAA left 1 px sky-depth seams on blurred far cards (POST)
    this.soft = new THREE.MeshBasicMaterial({ map: blank, transparent: true, depthWrite: false, side: THREE.DoubleSide });
    this.blob = blobMaterial(blank);
    this.mesh = new THREE.Mesh(CARD, this.mat);
    this.mesh.visible = false; this.mesh.layers.set(NOINK);
    parent.add(this.mesh);
  }
  use(soft: boolean) { this.mesh.material = soft ? this.soft : this.mat; }
  bind() {
    const t = this.r?.tex;
    if (!t) return;
    if (this.r!.key.includes("|blob|")) {
      // no mipmaps: at grazing views the mip chain averages the blob with its white surround and it fades out
      if (t.generateMipmaps) { t.generateMipmaps = false; t.minFilter = THREE.LinearFilter; t.needsUpdate = true; }
      this.blob.map = t; this.mesh.material = this.blob; this.mesh.renderOrder = 0.5;
    }
    else { this.mat.map = t; this.soft.map = t; this.mesh.renderOrder = 0; }
  }
}

// ---------------- placements ----------------
export type Place = {
  key: string; draw: (p: Pen) => void; x: number; y: number; z: number;
  scale?: number; mirror?: boolean; yaw?: number; geo?: "body"; roll?: number; size?: [number, number, number];
};
export type FxPlace = { key: string; cw: number; ch: number; draw: (p: Pen) => void; x: number; y: number; z: number; w: number; h: number; flat?: boolean; rot?: number; soft?: boolean };
/** sun = world direction TOWARD the sun (optional: when absent the scene's shadow-casting light is used) */
export type CamInfo = { pos: THREE.Vector3; right: THREE.Vector3; sun?: THREE.Vector3 };

const q = (v: number, n = 120) => Math.round(v * n) / n;
const SOLDIER = [0, 1, 2, 3].map((v) => soldier(v));
const BARE = [0, 1, 2, 3].map((v) => soldier(v, { hat: null }));
const FOLK = [0, 1, 2, 3, 4, 5].map((v) => townsfolk(v));
const vOf = (i: number) => (i * 7 + (i >> 2)) % 4;
/** head-shape seed: 7 shapes, so marching soldiers in step still share canvases */
const seedOf = (i: number) => ((i * 5 + 3) % 7) + 1;
/** drawing resolution by distance: [canvas w, h, scale from the 600 x 1000 design]; sized for the 1440 x 2560 final */
const tier = (d: number): [number, number, number] =>
  d < 3.2 ? [1800, 3000, 3.0] : d < 6.5 ? [1080, 1800, 1.8] : d < 16 ? [480, 800, 0.8] : [240, 400, 0.4];

// ---------------- light ----------------
const SUN = new THREE.Vector3(0.5, 0.75, -0.4).normalize();
const tmp = new THREE.Vector3();
let LNAME: LightName = "day";
const sunOf = (root: THREE.Object3D) => {
  let s: THREE.DirectionalLight | null = null;
  root.traverse((o) => { if (!s && o instanceof THREE.DirectionalLight && o.castShadow) s = o; });
  return s as THREE.DirectionalLight | null;
};
/** the sun of the world that is calling: the attached root whose sun target sits on this camera's view axis */
const findSun = (cam: CamInfo, out: THREE.Vector3) => {
  if (cam.sun) return out.copy(cam.sun).normalize();
  let best: THREE.DirectionalLight | null = null, err = Infinity;
  for (const r of ROOTS) {
    if (!r.parent) continue;
    const s = sunOf(r);
    if (!s) continue;
    const d = tmp.copy(s.target.position).sub(cam.pos), e = Math.abs(d.dot(cam.right)) / (d.length() || 1);
    if (e < err) { err = e; best = s; }
  }
  return best ? out.copy(best.position).sub(best.target.position).normalize() : out;
};
/** canvas angle the sun comes FROM on an upright card facing the camera, in 45-degree steps (small texture cache) */
const light2D = (cam: CamInfo, mirror: boolean) => {
  const sx = SUN.dot(cam.right) * (mirror ? -1 : 1), sy = -SUN.y;
  return Math.round(Math.atan2(sy, sx) / (Math.PI / 4)) * (Math.PI / 4);
};

/** front / side view and mirroring for someone at (x, z) walking along (dx, dz); fs = foreshortening of the walk */
const viewOf = (cam: CamInfo, x: number, z: number, dx: number, dz: number) => {
  const tx = cam.pos.x - x, tz = cam.pos.z - z, tl = Math.hypot(tx, tz) || 1;
  const c = (tx * dx + tz * dz) / tl;
  return { side: c < 0.57, mirror: dx * cam.right.x + dz * cam.right.z < 0, fs: Math.round(Math.sqrt(Math.max(0, 1 - c * c)) * 20) / 20 };
};

// ---------------- life: blinks and reaction timing ----------------
/** reference expression and action changes land 0-3 f before the word onset */
const LEAD = 2 / FPS;
/** eyelid 0 open .. 1 shut. Reference: gaps 0.5-2.3 s, 4-frame blink half / shut / shut / half, plus a blink across
 *  every expression swap (the shut frames hide the swap) */
const LID = [0.5, 1, 1, 0.5];
const lidAt = (t: number, i: number, swaps: number[] = []) => {
  const f = Math.round(t * FPS);
  for (const ts of swaps) { const k = f - Math.round((ts - LEAD) * FPS) + 1; if (k >= 0 && k < 4) return LID[k]; }
  let s = Math.round(-60 * hh(i, 9));
  for (let n = 0; s <= f && n < 400; n++) {
    const k = f - s;
    if (k >= 0 && k < 4) return LID[k];
    s += Math.round(15 + 54 * hh(i * 31 + n, 13)); // next blink 0.5-2.3 s later
  }
  return 0;
};
const fkey = (o: object) => JSON.stringify(o, (_k, v) => (typeof v === "number" ? q(v) : v));

export type Who = { i: number; o: Outfit; okey: string };
/** one character drawing in the 600 x 1000 design space, sized by distance, lit from the scene's sun */
const person = (cam: CamInfo, who: Who, x: number, y: number, z: number, view: { side: boolean; mirror: boolean }, fo: FrontOpts, so: SideOpts, scale = 1): Place & { tierKey: string } => {
  const d = cam.pos.distanceTo(tmp.set(x, y + 1.2, z)) / scale;
  const [w, h, k] = tier(d);
  const mirror = view.side && view.mirror, light = light2D(cam, mirror), seed = seedOf(who.i);
  const f2: FrontOpts = { ...fo, light, seed }, s2: SideOpts = { ...so, light, seed };
  const key = view.side ? `S|${who.okey}|${fkey(s2)}` : `F|${who.okey}|${fkey(f2)}`;
  return {
    key, x, y, z, scale, mirror, tierKey: `${w}`,
    draw: (p) => (view.side ? bodySide(p, who.o, s2) : bodyFront(p, who.o, f2)),
    size: [w, h, k],
  };
};

/** ground shadow under a standing / sitting card (review rounds 2-4), multiply, blue-violet: a TIGHT contact pool right under
 *  the feet (~.5 on screen at the core) so nobody floats, plus by day (cards cast no real shadow) a lighter soft tail
 *  stretched AWAY from the sun, length ~1.6 m / tan(sun elevation), capped. Golden: world.ts casts real card shadows. */
const CONTACT: Record<string, [number, number, number]> = { day: [0.2, 0.21, 0.33], golden: [0.24, 0.2, 0.33], dusk: [0.24, 0.2, 0.33], night: [0.14, 0.15, 0.3], overcast: [0.3, 0.3, 0.4] };
const TAIL: [number, number, number] = [0.42, 0.44, 0.62];
const toSrgb = (v: number) => { const c = clamp01(v); return c <= 0.0031308 ? 12.92 * c : 1.055 * c ** (1 / 2.4) - 0.055; };
const hexOf = (c: [number, number, number], k: number) => "#" + c.map((v) => Math.round(255 * toSrgb(1 - (1 - v) * k)).toString(16).padStart(2, "0")).join("");
const blob = (out: Stage, x: number, y: number, z: number, sc = 1, k = 1) => {
  const hl = Math.hypot(SUN.x, SUN.z) || 1, ox = -SUN.x / hl, oz = -SUN.z / hl, rot = Math.atan2(-ox, -oz);
  if (LNAME === "day") {
    const el = Math.asin(Math.min(0.99, Math.max(0.1, SUN.y)));
    const len = Math.min(2.4, Math.max(0.5, 1.6 / Math.tan(el))) * sc, h = len + 0.55 * sc, c = 0.3 * h; // feet at v = .2 of the card
    const tc = hexOf(TAIL, k);
    out.fx.push({ key: `blob|shadow|${tc}`, cw: 128, ch: 256, draw: (p) => fxShadow(p, tc), x: x + ox * c, y: y + 0.018, z: z + oz * c,
      w: 0.72 * sc, h, flat: true, rot });
  }
  const cc = hexOf(CONTACT[LNAME] ?? CONTACT.day, k);
  out.fx.push({ key: `blob|contact|${cc}`, cw: 128, ch: 128, draw: (p) => fxContact(p, cc), x: x + ox * 0.03 * sc, y: y + 0.022, z: z + oz * 0.03 * sc,
    w: 0.52 * sc, h: 0.4 * sc, flat: true, rot });
};


// ================================================================== generic stage (driven by the resolved episode)
export type Stage = { places: Place[]; fx: FxPlace[] };

const COATS = ["#3f6fb5", "#8c3b4a", "#5d7a3a", "#b5653f", "#2f5f6a", "#7b5ac9"];
const HAIRS = ["#5a3b2a", "#2a201a", "#a8672a", "#caa24a"];
/** outfit preset name / object -> drawable outfit; v varies skin and coat colour between crowd members */
export const outfitFor = (spec: unknown, v: number): { o: Outfit; okey: string } => {
  const k = typeof spec === "string" ? spec : JSON.stringify(spec);
  let o: Outfit;
  if (typeof spec === "string" || spec == null) {
    switch (spec ?? "plain") {
      case "soldier": o = soldier(v); break;
      case "soldier_bare": o = soldier(v, { hat: null }); break;
      case "officer": o = OFFICER; break;
      case "kid": o = { ...KID, skin: SKINS[v % 4] }; break;
      case "parent": o = { ...PARENT, skin: SKINS[v % 4] }; break;
      case "townsman": o = townsfolk((v % 3) * 2); break;
      case "townswoman": o = townsfolk((v % 3) * 2 + 1); break;
      case "worker": o = { jacket: "#6a7a4a", pants: "#3b3f52", boots: "#4a3426", hat: "cap", cap: ["#caa24a", "#c2453c", "#3f6fb5"][v % 3], skin: SKINS[v % 4] }; break;
      default: o = { jacket: COATS[v % 6], pants: "#3b3f52", boots: "#4a3426", hat: "hair", hair: HAIRS[v % 4], skin: SKINS[v % 4] };
    }
  } else {
    const s = spec as Partial<Outfit>;
    o = { jacket: "#888888", pants: "#444444", boots: INK, ...s, skin: s.skin ?? SKINS[v % 4] };
  }
  return { o, okey: `${k}|${v % 4}` };
};

const EXPRS = new Set(["neutral", "stern", "grin", "laugh", "whistle", "nervous", "shock", "relief", "relief_open", "dazed", "pained", "smile", "smile_closed", "lick"]);
const exprOk = (e: string): Expr => (EXPRS.has(e) ? (e as Expr) : "neutral");

/** one character (actor or crowd member) -> sprite placement (+ contact shadow, whistle notes, water rings) */
const placeMember = (cam: CamInfo, t: number, m: Member, who: Who, out: Stage, gaitLift = 60) => {
  if (m.hidden) return;
  const expr = exprOk(m.expr), blink = expr !== "whistle" ? lidAt(t, who.i) : 0, sc = m.scale;
  const walking = m.mode === "march" || m.mode === "stroll";
  const view = walking ? viewOf(cam, m.x, m.z, m.dx, m.dz) : { side: false, mirror: false, fs: 1 };
  const prop = m.prop === "icecream" || m.prop === "shako" ? m.prop : null;
  const dancing = m.mode === "dance";
  const fo: FrontOpts = { phase: walking || dancing ? m.phase : 0, expr, mode: m.mode, look: m.look, blink, lift: m.mode === "march" || dancing ? gaitLift : 0, tilt: dancing ? 7 * Math.sin(2 * Math.PI * m.phase) : m.tilt, prop, wave: m.wave };
  const so: SideOpts = { phase: walking ? m.phase : 0, expr, mode: walking ? "march" : "stand", blink, stomp: m.mode === "march" ? 1.1 : 0.55, stride: (m.mode === "march" ? 1 : 0.875) * (view as { fs?: number }).fs! };
  out.places.push(person(cam, who, m.x, m.y, m.z, view, fo, so, sc));
  const water = m.y < 1.0;
  if (m.mode === "sit" && water) {
    const u = ((t + hh(who.i, 7) * 2) % 2.2) / 2.2;
    out.fx.push({ key: `ring${q(u, 30)}`, cw: 600, ch: 600, draw: (p) => fxRing(p, q(u, 30)), x: m.x, y: 0.03, z: m.z, w: 2.0, h: 2.0, flat: true });
    out.fx.push({ key: `blob|contact|${WATERLINE}`, cw: 128, ch: 128, draw: (p) => fxContact(p, WATERLINE), x: m.x, y: 0.034, z: m.z, w: 0.7, h: 0.5, flat: true });
  } else if (m.mode !== "fall" && !water) blob(out, m.x, m.y - m.hop, m.z, sc * (m.mode === "sit" ? 1.05 : 1), m.hop > 0 ? 0.6 : m.mode === "sit" ? 0.8 : 1);
  if (expr === "whistle" && cam.pos.distanceTo(tmp.set(m.x, m.y, m.z)) < 16) {
    for (let n = 0; n < 3; n++) {
      const age = ((t + n * 0.42 + hh(who.i, 5)) % 1.68) / 1.68, pop = Math.min(1, age * 7) * (age > 0.82 ? (1 - age) / 0.18 : 1);
      if (pop <= 0.02) continue;
      const kind = (n + who.i) % 2, side = 0.16 + 0.32 * age + 0.05 * Math.sin(age * 9 + n);
      out.fx.push({ key: `note${kind}`, cw: 220, ch: 260, draw: (p) => fxNote(p, kind), x: m.x + cam.right.x * side, y: m.y + 1.5 * sc + 0.85 * age, z: m.z + cam.right.z * side - 0.1,
        w: 0.17 * pop, h: 0.2 * pop, rot: 0.3 * Math.sin(age * 6 + n) });
    }
  }
};
const WATERLINE = hexOf([0.3, 0.36, 0.52], 1);

const fxCard = (kind: string, u: number, size: number, pos: V3): FxPlace | null => {
  const [x, y, z] = pos, uu = q(Math.max(0, Math.min(0.999, u)), 30);
  switch (kind) {
    case "burst": return { key: `burst${uu}`, cw: 500, ch: 500, draw: (p) => fxBurst(p, uu), x, y, z, w: size, h: size };
    case "splash": return { key: `splash${uu}`, cw: 800, ch: 800, draw: (p) => fxSplash(p, uu), x, y: y + size * 0.4, z, w: size, h: size };
    case "puff": return { key: `puff${uu}`, cw: 300, ch: 300, draw: (p) => fxPuff(p, uu), x, y, z, w: size, h: size, soft: true };
    case "stars": return { key: `stars${uu}`, cw: 420, ch: 210, draw: (p) => fxStars(p, uu), x, y, z, w: size, h: size / 2 };
    case "ring": return { key: `ring${uu}`, cw: 600, ch: 600, draw: (p) => fxRing(p, uu), x, y, z, w: size, h: size, flat: true };
    case "creak": return { key: `creak${uu}`, cw: 300, ch: 300, draw: (p) => fxCreak(p, uu), x, y, z, w: size, h: size };
    case "note": { const k = Math.floor(uu * 7) % 2; return { key: `note${k}`, cw: 220, ch: 260, draw: (p) => fxNote(p, k), x, y: y + 0.8 * u, z, w: size * 0.8, h: size * 0.94, rot: 0.3 * Math.sin(u * 6) }; }
    case "cloud": return { key: "cloud0", cw: 600, ch: 300, draw: (p) => fxCloud(p, 1), x, y, z, w: size, h: size / 2, soft: true };
  }
  return null;
};

/** everything with a face (and every timed effect card) at time t */
export const stage = (t: number, light: LightName, cam: CamInfo): Stage => {
  const out: Stage = { places: [], fx: [] }, R = episode();
  LNAME = light;
  findSun(cam, SUN);
  let total = 0;
  for (const a of R.cast?.actors ?? []) {
    const m = actorAt(a, t), { o, okey } = outfitFor(a.outfit, 0);
    placeMember(cam, t, m, { i: 300 + total++, o, okey }, out);
  }
  for (const c of R.cast?.crowds ?? []) {
    const ms = crowdMembers(c, t), outs = c.outfits && c.outfits.length ? c.outfits : ["soldier"];
    for (const m of ms) {
      if (total++ > 220) break;
      const v = vOf(m.i), { o, okey } = outfitFor(outs[m.i % outs.length], v + (c.id.length % 3));
      const kid = typeof outs[m.i % outs.length] === "string" && outs[m.i % outs.length] === "kid";
      if (kid) m.scale = 0.72;
      placeMember(cam, t, m, { i: m.i + 40 * (1 + (c.id.charCodeAt(0) % 5)), o, okey }, out, 60);
    }
  }
  for (const f of R.fx ?? []) {
    const dur = f.dur ?? 0.6;
    if (t >= f.t && t < f.t + dur) {
      const c = fxCard(f.kind, (t - f.t) / dur, f.size ?? 1, f.pos as V3);
      if (c) out.fx.push(c);
    }
  }
  return out;
};
export { FPS, D0 };
