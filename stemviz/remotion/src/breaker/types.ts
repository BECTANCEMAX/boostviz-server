export type Stroke = {t0: number; t1: number; D0: number; seed: number; pts: number[][]}; // [t, theta, A, width]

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
    gap: number;
    ringWidth: number;
    maxRadius: number;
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
  strokes: Stroke[];
  dv: number[];
  counter: number[];
  breaks: {t0: number; t1: number; n: number; D0: number; energy: number; big: boolean; final?: boolean}[];
  totalRings: number;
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
