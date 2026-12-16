// Light presets per time of day. The sun is CAMERA-RELATIVE and frozen per shot (world.ts update()):
// az = degrees from the shot camera's forward axis (0 = sun straight ahead = backlight, +90 = screen right,
// 180 = behind camera), el = elevation. lit/shade/lift are LINEAR RGB multipliers for shade.ts (may exceed 1).
// Field names follow lighting.md 9.1 exactly (the CHAR and POST agents read them); values are tuned on renders.
type C3 = [number, number, number];
export type LightPreset = {
  az: number; el: number;
  lit: C3; shade: C3; lift: C3; lambert: number; sideK: number; term: number;      // world two-tone (shade.ts)
  charTint: C3; charShade: number; charGrad: number; bodyGrad: number; sideTint: C3; // character cards (cast.ts)
  blob: C3; actorShadow: boolean;                                                    // contact blobs / card shadows
  top: string; hor: string; skyCurve: C3; fog: string; fogNear: number; fogFar: number; sunDisc: string; // depth.md 6.5
  sunCol: string; sunI: number; sky: string; ground: string; hemiI: number;         // three lights (unpatched mats only)
  bias: number; normalBias: number;
};
import type { LightName } from "./logic";
const BASE_LIGHTS: Record<"day" | "golden", LightPreset> = {
  day: {
    az: 75, el: 48,
    lit: [1.58, 1.5, 1.33], shade: [0.3, 0.29, 0.36], lift: [0.05, 0.06, 0.11], lambert: 0.35, sideK: 0.84, term: 0.2,
    charTint: [1.0, 0.94, 0.92], charShade: 0.86, charGrad: 0.07, bodyGrad: 0.2, sideTint: [0.92, 0.90, 0.96],
    blob: [0.62, 0.58, 0.58], actorShadow: false,
    top: "#3e7fd2", hor: "#b8d0ec", skyCurve: [0.0, 0.5, 0.6], fog: "#b8d0ec", fogNear: 25, fogFar: 300, sunDisc: "#000000",
    sunCol: "#fff3e0", sunI: 2.8, sky: "#dcecff", ground: "#b49a78", hemiI: 0.55,
    bias: -0.00025, normalBias: 0.015,
  },
  golden: {
    az: 6, el: 7,
    lit: [1.5, 0.68, 0.24], shade: [0.15, 0.15, 0.3], lift: [0.04, 0.06, 0.17], lambert: 0.35, sideK: 0.82, term: 0.07,
    charTint: [1.0, 0.78, 0.56], charShade: 0.88, charGrad: 0.1, bodyGrad: 0.25, sideTint: [0.85, 0.80, 0.95],
    blob: [0.75, 0.74, 0.9], actorShadow: true,
    top: "#6a4f8c", hor: "#ffd08a", skyCurve: [0.05, 0.6, 1.0], fog: "#efb489", fogNear: 50, fogFar: 380, sunDisc: "#ffcf9e",
    sunCol: "#ffab5e", sunI: 5.5, sky: "#d8b0b8", ground: "#8a6a60", hemiI: 0.5,
    bias: -0.0006, normalBias: 0.03,
  },
};

const day0 = BASE_LIGHTS.day, gold0 = BASE_LIGHTS.golden;
// approximations of the three extra presets (derived from the two fully tuned ones)
export const LIGHTS: Record<LightName, LightPreset> = {
  ...BASE_LIGHTS,
  dusk: { ...gold0, az: 10, el: 4, lit: [1.25, 0.62, 0.62], shade: [0.14, 0.13, 0.32], lift: [0.05, 0.05, 0.17], charTint: [1.0, 0.82, 0.78],
    top: "#4c3f7a", hor: "#f2a2a0", fog: "#d8a0b0", sunDisc: "#ff9fa0", sunCol: "#ff8f8a", sunI: 4.2, sky: "#c8a0c0", ground: "#7a5a70" },
  night: { ...day0, az: 40, el: 38, lit: [0.42, 0.56, 1.0], shade: [0.1, 0.12, 0.3], lift: [0.03, 0.05, 0.14], lambert: 0.3, charTint: [0.62, 0.72, 1.0], charShade: 0.8,
    top: "#101a3c", hor: "#2a3a70", fog: "#1c2652", fogNear: 20, fogFar: 240, sunDisc: "#000000", sunCol: "#8fb0ff", sunI: 1.5, sky: "#3a4a88", ground: "#2a2a48", hemiI: 0.4 },
  overcast: { ...day0, az: 90, el: 60, lit: [1.05, 1.05, 1.08], shade: [0.5, 0.5, 0.58], lift: [0.08, 0.08, 0.12], lambert: 0.2, charTint: [0.98, 0.98, 1.0], charShade: 0.92,
    top: "#9aa6b8", hor: "#cfd6e0", fog: "#c4ccd8", fogNear: 20, fogFar: 260, sunDisc: "#000000", sunCol: "#e8ecf4", sunI: 1.3, sky: "#d0d8e6", ground: "#9a9a96", hemiI: 0.9, actorShadow: false },
};

/** world-only look per light (sky stops by elevation in degrees, river colours, cloud palette). All colours are
 *  ON-SCREEN targets under the current PBR-Neutral tone map; world.ts pre-inverts the tone map (shade.ts untone). */
export type WorldLook = {
  sky: { c: string[]; e: number[] };                         // 5 stops: c[i] at elevation e[i] (deg), smoothstep between
  water: { near: string; mid: string; far: string; crest: string; trough: string; glint: string; shade: C3 };
  bounce: C3;                                                 // shade.ts uBounce: albedo x bounce on shaded faces turned to the lens
  sat: number;                                                // shade.ts uSat: world albedo saturation (1 = as painted)
  cloud: { lit: string; mid: string; shade: string };
};
const LOOK0: Record<"day" | "golden", WorldLook> = {
  day: {
    // depth.md 2.2: horizon #9fb6e6 just above the skyline, upper sky #5e93d9 at ~20 deg (grade: frame top #5997e2)
    sky: { c: ["#b8d0ec", "#9cbfea", "#6a9fe0", "#4f8cdb", "#3373cc"], e: [0, 3, 8, 16, 40] },
    water: { near: "#22a7b6", mid: "#167fb2", far: "#1a5596", crest: "#7ddfe8", trough: "#0e4a80", glint: "#ffffff", shade: [0.5, 0.56, 0.72] },
    cloud: { lit: "#fbf8f1", mid: "#e1e5f3", shade: "#c3cbe9" },
    bounce: [0, 0, 0],
    sat: 1.08,
  },
  golden: {
    // sunset, not dusk: #ffd08a horizon, peach/orange through ~10 deg, warm rose at 20, muted warm mauve only near the top
    // (the golden grade adds ~+11/255 blue to shadows/mids, so these lean warm)
    sky: { c: ["#ffc47c", "#f7ae78", "#e8967c", "#c4848e", "#8a6f8a"], e: [0, 4, 10, 20, 40] },
    water: { near: "#1e3a6e", mid: "#355f96", far: "#d4a48e", crest: "#d9a088", trough: "#16294f", glint: "#ffe2b0", shade: [0.42, 0.46, 0.72] },
    cloud: { lit: "#ffd2a8", mid: "#f2a08f", shade: "#a98fc4" },
    bounce: [0.04, 0.02, 0.0],
    sat: 1.1,
  },
};

export const LOOK: Record<LightName, WorldLook> = {
  ...LOOK0,
  dusk: {
    sky: { c: ["#f4aaa6", "#e096a8", "#b684ae", "#8670a8", "#4c4a88"], e: [0, 4, 10, 20, 40] },
    water: { near: "#2c3a72", mid: "#3c5a92", far: "#d49aa4", crest: "#e0a6b0", trough: "#1c2a58", glint: "#ffd0d0", shade: [0.42, 0.44, 0.7] },
    cloud: { lit: "#ffc8c0", mid: "#e090a8", shade: "#8a78b4" }, bounce: [0.03, 0.01, 0.02], sat: 1.05,
  },
  night: {
    sky: { c: ["#26346c", "#1e2b5c", "#16224a", "#101a3c", "#0a1230"], e: [0, 4, 10, 20, 40] },
    water: { near: "#10244a", mid: "#16305e", far: "#2a4478", crest: "#5a78b0", trough: "#0a1838", glint: "#c8dcff", shade: [0.4, 0.46, 0.74] },
    cloud: { lit: "#6a7cb4", mid: "#4a5c94", shade: "#2c3a70" }, bounce: [0, 0.01, 0.04], sat: 0.95,
  },
  overcast: {
    sky: { c: ["#d4dae4", "#c6cedc", "#b4becf", "#a2aec2", "#90a0b8"], e: [0, 3, 8, 16, 40] },
    water: { near: "#3e7c88", mid: "#34667e", far: "#4a6a8a", crest: "#9ac4cc", trough: "#244a62", glint: "#e8eef4", shade: [0.55, 0.6, 0.74] },
    cloud: { lit: "#e4e8ee", mid: "#c8d0dc", shade: "#a6b2c6" }, bounce: [0, 0, 0], sat: 0.85,
  },
};
