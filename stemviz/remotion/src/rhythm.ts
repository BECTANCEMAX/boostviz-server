// Effets calés sur le rythme : enveloppes de temps, mesures, grosse caisse, caisse claire, montée.
import {interpolate} from 'remotion';
import {EASE} from './theme';
import type {VizData} from './types';

export type Rhythm = {
  beat: number; // impulsion sur chaque temps (0..1)
  down: number; // impulsion sur chaque 1er temps de mesure
  kick: number; // grosse caisse (seulement quand la batterie est audible)
  snare: number; // caisse claire
  build: number; // montée sur la dernière mesure avant une transition (0→1)
  shakeX: number;
  shakeY: number;
  fx: number; // intensité globale (config beat_effects)
};

// dernier événement <= frame (listes triées)
const lastBefore = (arr: number[], frame: number) => {
  let lo = 0;
  let hi = arr.length;
  while (lo < hi) {
    const m = (lo + hi) >> 1;
    if (arr[m] <= frame) lo = m + 1;
    else hi = m;
  }
  return lo - 1;
};

const cache = new WeakMap<VizData, {kf: number[]; sf: number[]}>();

const hitEnv = (list: [number, number][], frames: number[], frame: number, tau: number, minFrame: number) => {
  const i = lastBefore(frames, frame);
  let v = 0;
  for (let j = i; j >= 0 && j > i - 3; j--) {
    const [f, s] = list[j];
    if (f < minFrame) break;
    v = Math.max(v, Math.min(1, s) * Math.exp(-(frame - f) / tau));
  }
  return v;
};

export const rhythmAt = (d: VizData, frame: number): Rhythm => {
  const fx = d.beatFx ?? 1;
  const {fps, timeline: TL, features: F} = d;
  const t = frame / fps;
  let c = cache.get(d);
  if (!c) {
    c = {kf: (F.kicks ?? []).map((k) => k[0]), sf: (F.snares ?? []).map((k) => k[0])};
    cache.set(d, c);
  }
  const bi = lastBefore(F.beats, frame);
  const beat = bi >= 0 ? Math.exp(-(frame - F.beats[bi]) / (0.11 * fps)) : 0;
  const di = lastBefore(F.downbeats, frame);
  const down = di >= 0 ? Math.exp(-(frame - F.downbeats[di]) / (0.2 * fps)) : 0;

  const drumsIn = TL.transitionFrames[3]; // la batterie devient audible au 4/5
  const kick = hitEnv(F.kicks ?? [], c.kf, frame, 0.085 * fps, drumsIn);
  const snare = hitEnv(F.snares ?? [], c.sf, frame, 0.07 * fps, drumsIn);

  const next = TL.transitions.find((x) => x > t);
  const build =
    next === undefined
      ? 0
      : interpolate(t, [next - TL.bar, next], [0, 1], {
          easing: EASE.in,
          extrapolateLeft: 'clamp',
          extrapolateRight: 'clamp',
        });

  // secousse de caméra déterministe, seulement au « SON COMPLET »
  const full = t >= TL.transitions[4];
  const ki = lastBefore(c.kf, frame);
  const seed = ki >= 0 ? c.kf[ki] : 0;
  const amp = full ? kick * 5 * fx : 0;
  return {
    beat: beat * fx,
    down: down * fx,
    kick: kick * fx,
    snare: snare * fx,
    build: build * fx,
    shakeX: amp * Math.sin(seed * 12.9898),
    shakeY: amp * Math.cos(seed * 78.233),
    fx,
  };
};
