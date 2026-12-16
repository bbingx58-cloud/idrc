import React from "react";
import { Composition } from "remotion";
import { Episode } from "./episode/Episode";
import type { Resolved } from "./episode/logic";

const placeholder = { fps: 30, duration: 1, frames: 30, scene: {}, cast: { actors: [], crowds: [] }, fx: [], audio: {},
  shots: [{ id: "x", t: 0, a: 0, b: 30, light: "day", enter: "cut", cams: [{ t: 0, f: 0, move: "cut", dur: 24, rig: "abs", angle: "front", dist: 5, height: 1.7, look_height: 1.5, fov: 40, roll: 0, push: 0, pos: [0, 8, -10], look: [0, 7, 0] }] }] } as unknown as Resolved;

export const Root: React.FC = () => (
  <Composition
    id="episode" component={Episode as unknown as React.FC<Record<string, unknown>>} width={1080} height={1920} fps={30} durationInFrames={30}
    defaultProps={{ resolved: placeholder }}
    calculateMetadata={({ props }) => ({ durationInFrames: Math.max(1, (props as unknown as { resolved: Resolved }).resolved.frames) })}
  />
);
