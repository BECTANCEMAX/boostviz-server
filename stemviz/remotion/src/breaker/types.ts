export type BreakerData = {
  template: 'breaker';
  job: string;
  fps: number;
  width: number;
  height: number;
  durationInFrames: number;
  accent: string;
  beatFx?: number;
  layout: {
    cx: number;
    cy: number;
    innerRadius: number;
    spacing: number;
    rings: number;
    ringWidth: number;
    gapHalfPx: number;
    ballRadius: number;
    ballSpeed: number;
  };
  ringColors: string[];
  ballColor: string;
  song?: {artist: string; title: string} | null;
  cover?: string | null;
  timeline: {
    tempo: number;
    bar: number;
    start: number;
    drop: number;
    transitions: number[];
    transitionFrames: number[];
    fadeOutFrame: number;
  };
  ball: number[];
  sub: number;
  radii: number[];
  ringBase: [number, number][]; // [phase, vitesse rad/s]
  ringKeys: [number, number][][];
  ringGaps: number[][]; // par anneau : positions des espaces (rad) // par anneau : [t, delta]
  doors: [number, number, string][]; // [t, angle, 'out'|'in']
  crossings: [number, number, number][]; // [t, anneau, angle]
  outside: [number, number][];
  counter: number[];
  totalCross: number;
  exits: {t_out: number; t_in: number | null; depth: number; final: boolean; drop: boolean}[];
  features: {
    level: number[];
    low: number[];
    mid: number[];
    high: number[];
    stems: Record<string, number[]>;
    kicks?: [number, number][];
    snares?: [number, number][];
    beats: number[];
    downbeats: number[];
  };
};
