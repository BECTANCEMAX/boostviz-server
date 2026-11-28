// Template 2 : la balle dans le rond (son étouffé) / dehors à travers les espaces des anneaux (son plein).
// Rendu canvas d'une image, fonction pure du numéro d'image.
import {interpolate} from 'remotion';
import {drawSky, mulberry32} from '../sky';
import {COLORS, EASE, hexToRgb, mix, rgba, type RGB} from '../theme';
import type {BreakerData} from './types';

const TAU = Math.PI * 2;
const ALIGN = 0.55; // s
const clamp01 = (x: number) => Math.max(0, Math.min(1, x));
const smooth = (x: number) => {
  const c = clamp01(x);
  return c * c * (3 - 2 * c);
};
const prog = (t: number, start: number, dur: number, ease = EASE.out) =>
  interpolate(t, [start, start + dur], [0, 1], {easing: ease, extrapolateLeft: 'clamp', extrapolateRight: 'clamp'});
const feat = (arr: number[], f: number) => (arr[Math.max(0, Math.min(arr.length - 1, f))] ?? 0) / 100;

const upperIndex = (arr: number[], v: number) => {
  let lo = 0;
  let hi = arr.length;
  while (lo < hi) {
    const m = (lo + hi) >> 1;
    if (arr[m] <= v) lo = m + 1;
    else hi = m;
  }
  return lo; // premier indice > v
};

type Cache = {
  pal: RGB[];
  ball: RGB;
  kickF: number[];
  keyT: number[][];
  crossT: number[][]; // par anneau : instants de passage
  allCrossT: number[];
};
const caches = new WeakMap<BreakerData, Cache>();
const getCache = (d: BreakerData): Cache => {
  let c = caches.get(d);
  if (!c) {
    const crossT: number[][] = d.radii.map(() => []);
    for (const [t, k] of d.crossings) crossT[k].push(t);
    crossT.forEach((a) => a.sort((x, y) => x - y));
    c = {
      pal: d.ringColors.map(hexToRgb),
      ball: hexToRgb(d.ballColor),
      kickF: (d.features.kicks ?? []).map((k) => k[0]),
      keyT: d.ringKeys.map((ks) => ks.map((k) => k[0])),
      crossT,
      allCrossT: d.crossings.map((c_) => c_[0]),
    };
    caches.set(d, c);
  }
  return c;
};

const palAt = (pal: RGB[], u: number): RGB => {
  const x = clamp01(u) * (pal.length - 1);
  const i = Math.min(pal.length - 2, Math.floor(x));
  return mix(pal[i], pal[i + 1], x - i);
};

// angle de l'anneau k : rotation de base + correction lissée passant par chaque clé
const ringAngle = (d: BreakerData, c: Cache, k: number, t: number) => {
  const [p, w] = d.ringBase[k];
  const keys = d.ringKeys[k];
  let delta = 0;
  if (keys.length) {
    const i = upperIndex(c.keyT[k], t);
    if (i >= keys.length) delta = keys[keys.length - 1][1];
    else {
      const [tb, db] = keys[i];
      const [ta, da] = i === 0 ? [0, 0] : keys[i - 1];
      // l'anneau ne tourne vers sa position qu'au dernier moment (fenêtre ≤ ALIGN s avant le passage)
      const win = Math.min(tb - ta, ALIGN);
      delta = da + (db - da) * smooth((t - (tb - win)) / Math.max(win, 1e-6));
    }
  }
  return p + w * t + delta;
};

let glow: HTMLCanvasElement | null = null;
const glowSprite = () => {
  if (glow) return glow;
  const cv = document.createElement('canvas');
  cv.width = cv.height = 128;
  const g = cv.getContext('2d')!;
  const grd = g.createRadialGradient(64, 64, 0, 64, 64, 64);
  grd.addColorStop(0, 'rgba(255,255,255,0.95)');
  grd.addColorStop(0.2, 'rgba(255,255,255,0.4)');
  grd.addColorStop(0.5, 'rgba(255,255,255,0.08)');
  grd.addColorStop(1, 'rgba(255,255,255,0)');
  g.fillStyle = grd;
  g.fillRect(0, 0, 128, 128);
  glow = cv;
  return cv;
};

/** État partagé avec les textes : dehors/dedans, rythme, final. */
export const breakerState = (d: BreakerData, frame: number) => {
  const t = frame / d.fps;
  const c = getCache(d);
  const fx = d.beatFx ?? 1;
  let kick = 0;
  const ki = upperIndex(c.kickF, frame) - 1;
  if (ki >= 0) {
    const [f, s] = d.features.kicks![ki];
    kick = Math.min(1, s) * Math.exp(-(frame - f) / (0.085 * d.fps)) * fx;
  }
  const bi = upperIndex(d.features.beats, frame) - 1;
  const beat = bi >= 0 ? Math.exp(-(frame - d.features.beats[bi]) / (0.11 * d.fps)) * fx : 0;
  let out = 0;
  let sinceExit = 99;
  for (const [a, b] of d.outside) {
    out = Math.max(out, prog(t, a - 0.02, 0.18) * (1 - prog(t, b - 0.12, 0.3)));
    if (t >= a) sinceExit = Math.min(sinceExit, t - a);
  }
  const fin = d.exits.find((e) => e.final);
  const lastCross = c.allCrossT.length ? c.allCrossT[c.allCrossT.length - 1] : 1e9;
  const finale = fin ? prog(t, lastCross + 0.2, 0.5) : 0;
  return {t, kick, beat, out, sinceExit, finale, lastCross};
};

export const drawBreaker = (ctx: CanvasRenderingContext2D, d: BreakerData, frame: number) => {
  const {layout: L} = d;
  const W = d.width;
  const H = d.height;
  const S = W / 1080;
  const c = getCache(d);
  const st = breakerState(d, frame);
  const t = st.t;
  const level = feat(d.features.level, frame);
  const low = feat(d.features.low, frame);
  const out = st.out;
  const punch = 1 + 0.025 * Math.exp(-st.sinceExit * 6) + 0.01 * st.kick * out;

  // ── ciel étoilé (dense) + lune
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.fillStyle = '#04030A';
  ctx.fillRect(0, 0, W, H);
  drawSky(ctx, W, H, t, c.pal[2], 4242, clamp01(0.3 * level + 0.6 * st.beat * out + 0.3 * out), 0, 2.4);

  const cx = L.cx * S;
  const cy = L.cy * S;
  // halo chaud : discret dedans, éclatant dehors
  const bloomA = 0.06 + 0.2 * out + 0.08 * st.kick * out + 0.04 * level;
  const bloom = ctx.createRadialGradient(cx, cy, 0, cx, cy, 820 * S);
  bloom.addColorStop(0, rgba(mix(c.pal[0], COLORS.white, 0.4), bloomA * 1.4));
  bloom.addColorStop(0.3, rgba(c.pal[1], bloomA));
  bloom.addColorStop(0.65, rgba(c.pal[3], bloomA * 0.4));
  bloom.addColorStop(1, 'rgba(0,0,0,0)');
  ctx.fillStyle = bloom;
  ctx.fillRect(0, 0, W, H);

  ctx.setTransform(S * punch, 0, 0, S * punch, cx, cy);

  // ── anneaux avec leurs espaces
  const N = d.radii.length;
  ctx.lineCap = 'butt';
  for (let k = 0; k < N; k++) {
    const R = d.radii[k];
    const u = k / (N - 1);
    const ang = ringAngle(d, c, k, t);
    const half = L.gapHalfPx / R;
    // éclair quand la balle vient de passer
    const ci = upperIndex(c.crossT[k], t) - 1;
    const flash = ci >= 0 ? Math.exp(-(t - c.crossT[k][ci]) / 0.22) : 0;
    const dim = 0.32 + 0.5 * out; // dedans : anneaux en veille ; dehors : allumés
    const alpha = Math.min(1, (dim + 0.15 * st.kick * out) * (1 - 0.35 * Math.pow(u, 1.4)) + 0.6 * flash);
    const col = mix(mix(palAt(c.pal, u), [120, 120, 140], 0.35 * (1 - out)), COLORS.white, 0.6 * flash);
    ctx.strokeStyle = rgba(col, alpha);
    ctx.lineWidth = L.ringWidth + 2.5 * flash + 0.8 * low * out;
    ctx.beginPath();
    const gs = d.ringGaps[k];
    for (let g = 0; g < gs.length; g++) {
      const next = g + 1 < gs.length ? gs[g + 1] : gs[0] + TAU;
      const a0 = ang + gs[g] + half;
      const a1 = ang + next - half;
      ctx.moveTo(Math.cos(a0) * R, Math.sin(a0) * R);
      ctx.arc(0, 0, R, a0, a1);
    }
    ctx.stroke();
  }

  // ── le rond central (porte qui s'ouvre pile sur le temps)
  const r0 = L.innerRadius;
  ctx.fillStyle = rgba([10, 7, 22], 0.6 + 0.15 * (1 - out));
  ctx.beginPath();
  ctx.arc(0, 0, r0 - 2, 0, TAU);
  ctx.fill();
  let open = 0;
  let doorAng = 0;
  for (const [td, a] of d.doors) {
    const o = smooth((t - (td - 0.16)) / 0.12) * (1 - smooth((t - (td + 0.1)) / 0.2));
    if (o > open) {
      open = o;
      doorAng = a;
    }
  }
  const ringCol = mix(c.pal[0], COLORS.white, 0.25 + 0.3 * st.kick);
  // halo du rond : fort quand la balle est dedans (on « vit » dans le rond)
  ctx.globalCompositeOperation = 'lighter';
  ctx.strokeStyle = rgba(c.pal[0], 0.16 + 0.25 * (1 - out) + 0.2 * st.beat);
  ctx.lineWidth = 16 + 8 * low;
  ctx.beginPath();
  ctx.arc(0, 0, r0, 0, TAU);
  ctx.stroke();
  ctx.globalCompositeOperation = 'source-over';
  ctx.strokeStyle = rgba(ringCol, 0.95);
  ctx.lineWidth = 4.5 + 2.5 * st.kick;
  ctx.beginPath();
  if (open > 0.01) {
    const h = 0.45 * open;
    ctx.arc(0, 0, r0, doorAng + h, doorAng + TAU - h);
  } else ctx.arc(0, 0, r0, 0, TAU);
  ctx.stroke();

  // ── étincelles aux passages dans les espaces
  drawSparks(ctx, d, c, t);

  // ── balle
  drawBall(ctx, d, frame, c.ball, out);
  ctx.setTransform(1, 0, 0, 1, 0, 0);
};

const drawSparks = (ctx: CanvasRenderingContext2D, d: BreakerData, c: Cache, t: number) => {
  const LIFE = 0.45;
  const i1 = upperIndex(c.allCrossT, t);
  for (let i = i1 - 1; i >= 0; i--) {
    const [tc, k, a] = d.crossings[i];
    const tau = t - tc;
    if (tau > LIFE) break;
    const R = d.radii[k];
    const rnd = mulberry32(i * 977 + 13);
    const col = mix(palAt(c.pal, k / (d.radii.length - 1)), COLORS.white, 0.5);
    for (let q = 0; q < 4; q++) {
      const da = (rnd() - 0.5) * 0.5 * (40 / R);
      const sp = 40 + rnd() * 110;
      const dir = rnd() < 0.5 ? -1 : 1;
      const x = Math.cos(a + da) * (R + dir * sp * tau);
      const y = Math.sin(a + da) * (R + dir * sp * tau);
      ctx.fillStyle = rgba(col, Math.pow(1 - tau / LIFE, 1.5));
      const s = 2 + rnd() * 2;
      ctx.fillRect(x - s / 2, y - s / 2, s, s);
    }
  }
};

const ballAt = (d: BreakerData, idx: number): [number, number] => {
  const n = d.ball.length / 2;
  const i = Math.max(0, Math.min(n - 1, idx));
  return [d.ball[i * 2], d.ball[i * 2 + 1]];
};

const drawBall = (ctx: CanvasRenderingContext2D, d: BreakerData, frame: number, col: RGB, out: number) => {
  const idx = frame * d.sub;
  const R = d.layout.ballRadius;
  const trailN = Math.round((0.14 + 0.1 * out) * d.fps * d.sub);
  ctx.globalCompositeOperation = 'lighter';
  ctx.lineCap = 'round';
  for (let j = 1; j < trailN; j++) {
    const [ax, ay] = ballAt(d, idx - j + 1);
    const [bx, by] = ballAt(d, idx - j);
    const u = j / trailN;
    ctx.strokeStyle = rgba(mix(COLORS.white, col, Math.min(1, 0.3 + u)), Math.pow(1 - u, 1.5) * 0.85);
    ctx.lineWidth = R * 1.7 * (1 - u) + 0.5;
    ctx.beginPath();
    ctx.moveTo(ax, ay);
    ctx.lineTo(bx, by);
    ctx.stroke();
  }
  const [x, y] = ballAt(d, idx);
  const gs = 110 + 80 * out;
  ctx.globalAlpha = 0.7 + 0.2 * out;
  ctx.drawImage(glowSprite(), x - gs / 2, y - gs / 2, gs, gs);
  ctx.globalAlpha = 1;
  ctx.globalCompositeOperation = 'source-over';
  ctx.fillStyle = rgba(col, 1);
  ctx.beginPath();
  ctx.arc(x, y, R, 0, TAU);
  ctx.fill();
  ctx.fillStyle = rgba(mix(col, COLORS.white, 0.7), 1);
  ctx.beginPath();
  ctx.arc(x - R * 0.2, y - R * 0.2, R * 0.5, 0, TAU);
  ctx.fill();
};
