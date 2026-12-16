export type Ring = {
  radius: number;
  omega: number;
  phase: number;
  k: number;
  escape: number;
  bounces: number[];
  angles?: number[];
};

export type VizData = {
  version: number;
  job: string;
  title: string;
  fps: number;
  width: number;
  height: number;
  durationInFrames: number;
  accent: string;
  titles: string[];
  labels: string[];
  beatFx?: number;
  song?: {artist: string; title: string} | null;
  cover?: string | null;
  coverShape?: 'square' | 'circle';
  palette?: string[] | null;
  ballColor?: string;
  cta: {text: string; sub: string; delay?: number | null; pulse?: boolean};
  badge?: string | null;
  bg?: {src: string; opacity: number} | null;
  layout: {
    cx: number;
    cy: number;
    radii: number[];
    ringWidth: number;
    ballRadius: number;
    gapHalf: number;
    ballSpeed: number;
  };
  timeline: {
    tempo: number;
    bar: number;
    start: number;
    drop: number;
    transitions: number[];
    transitionFrames: number[];
    fadeOutFrame: number;
  };
  rings: Ring[];
  ball: number[];
  ballSub: number;
  // [t0, x, y, vx, vy, life, size, kind]
  particles: number[][];
  features: {
    level: number[];
    low: number[];
    mid: number[];
    high: number[];
    spectrum: number[][];
    stems: Record<string, number[]>;
    onsets: Record<string, [number, number][]>;
    kicks?: [number, number][];
    snares?: [number, number][];
    beats: number[];
    downbeats: number[];
  };
};

export type Props = {job: string};
