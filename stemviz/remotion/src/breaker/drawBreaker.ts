// Template 2 « tunnel d'anneaux » : dedans = rond central (son étouffé, décor figé) ;
// dehors = la balle avance, les anneaux défilent vers le centre et passent par leur ouverture.
import {interpolate} from 'remotion';
import {drawSky, mulberry32} from '../sky';
import {COLORS, EASE, hexToRgb, mix, rgba, type RGB} from '../theme';
import type {BreakerData} from './types';

const TAU = Math.PI * 2;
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
  return lo;
};

type Cache = {pal: RGB[]; ball: RGB; kickF: number[]; jitter: [number, number, number][]};
const caches = new WeakMap<BreakerData, Cache>();
const getCache = (d: BreakerData): Cache => {
  let c = caches.get(d);
  if (!c) {
    const jitter: [number, number, number][] = [];
    for (let k = 0; k < d.nRings; k++) {
      const r = mulberry32(k * 7919 + 3);
      jitter.push([0.8 + r() * 0.45, 0.8 + r() * 0.45, r()]);
    }
    c = {pal: d.ringColors.map(hexToRgb), ball: hexToRgb(d.ballColor), kickF: (d.features.kicks ?? []).map((k) => k[0]), jitter};
    caches.set(d, c);
  }
  return c;
};
const palAt = (pal: RGB[], u: number): RGB => {
  const x = clamp01(u) * (pal.length - 1);
  const i = Math.min(pal.length - 2, Math.floor(x));
  return mix(pal[i], pal[i + 1], x - i);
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
    out = Math.max(out, prog(t, a - 0.02, 0.15) * (1 - prog(t, b - 0.12, 0.25)));
    if (t >= a) sinceExit = Math.min(sinceExit, t - a);
  }
  const fi = Math.min(frame, d.P.length - 1);
  const speed = fi > 0 ? (d.P[fi] - d.P[fi - 1]) * d.fps : 0; // px/s d'avancée
  const lastCross = Math.max(...d.ringCross.filter((x) => x < 1e8));
  const finale = prog(t, lastCross + 0.15, 0.5);
  return {t, kick, beat, out, sinceExit, speed, finale, lastCross};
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
  const rush = clamp01(st.speed / (L.advanceSpeed * 1.3)); // intensité du défilement
  const P = d.P[Math.min(frame, d.P.length - 1)];

  // ── ciel dense + lune
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.fillStyle = '#04030A';
  ctx.fillRect(0, 0, W, H);
  drawSky(ctx, W, H, t, c.pal[2], 4242, clamp01(0.3 * level + 0.5 * st.beat * out + 0.3 * out), 0, 2.4);
  const cx = L.cx * S;
  const cy = L.cy * S;

  // halo : lumière blanche-chaude au bout du tunnel quand la balle avance
  const bloomA = 0.06 + 0.16 * out + 0.22 * rush + 0.08 * st.kick * out;
  const bloom = ctx.createRadialGradient(cx, cy, 0, cx, cy, 760 * S);
  bloom.addColorStop(0, rgba(mix(c.pal[0], COLORS.white, 0.55), Math.min(1, bloomA * 1.6)));
  bloom.addColorStop(0.22, rgba(mix(c.pal[1], COLORS.white, 0.3), bloomA));
  bloom.addColorStop(0.6, rgba(c.pal[3], bloomA * 0.35));
  bloom.addColorStop(1, 'rgba(0,0,0,0)');
  ctx.fillStyle = bloom;
  ctx.fillRect(0, 0, W, H);

  const punch = 1 + 0.02 * Math.exp(-st.sinceExit * 6) + 0.008 * st.kick * out;
  ctx.setTransform(S * punch, 0, 0, S * punch, cx, cy);

  // porte : le rond (et les quelques anneaux entre le rond et la balle) s'ouvrent au passage
  let open = 0;
  let doorAng = 0;
  for (const [td, a] of d.doors) {
    const o = smooth((t - (td - 0.22)) / 0.12) * (1 - smooth((t - (td + 0.3)) / 0.2));
    if (o > open) {
      open = o;
      doorAng = a;
    }
  }
  const rDoor = L.innerRadius + L.ballOffset + L.ballRadius + 6;

  // ── anneaux visibles du tunnel
  const r0 = L.innerRadius;
  const sp = L.spacing;
  const kMin = Math.max(0, Math.floor((P - sp) / sp) - 1);
  const kMax = Math.min(d.nRings - 1, Math.ceil((P + L.maxRadius - r0) / sp));
  const span = L.maxRadius - r0;
  // 1) lignes d'anneaux (sans leur ouverture)
  for (let k = kMin; k <= kMax; k++) {
    const r = r0 + (k + 1) * sp - P;
    if (r < r0 - sp || r > L.maxRadius) continue;
    const u = clamp01((r - r0) / span);
    const ang = ringAngle(d, k, t);
    const h = d.ringHalf[k];
    let a = (0.38 + 0.42 * out + 0.12 * st.kick * out) * (1 - 0.45 * Math.pow(u, 1.3));
    if (r < r0) a *= clamp01((r - (r0 - sp)) / sp); // avalé par le rond
    const near = Math.exp(-(r - r0) / 120) * (0.5 * out + 0.6 * rush); // anneaux proches : blanchis
    const col = mix(mix(palAt(c.pal, u), [120, 118, 140], 0.35 * (1 - out)), COLORS.white, clamp01(near));
    ctx.strokeStyle = rgba(col, Math.min(1, a + 0.35 * near));
    ctx.lineWidth = L.ringWidth + 0.6 * low * out;
    ctx.beginPath();
    if (open > 0.01 && r < rDoor) {
      // deux ouvertures : la sienne + la porte de sortie/rentrée de la balle
      arcsExcluding(ctx, r, [
        [ang, h],
        [doorAng, open * ((L.ballRadius + 14) / r + 0.12)],
      ]);
    } else ctx.arc(0, 0, r, ang + h, ang + TAU - h);
    ctx.stroke();
  }
  // 2) ouvertures : encre noire irrégulière (elles s'alignent en traînée derrière la balle)
  ctx.lineCap = 'round';
  for (let k = kMin; k <= kMax; k++) {
    const r = r0 + (k + 1) * sp - P;
    if (r < r0 + 2 || r > L.maxRadius + 20) continue;
    const ang = ringAngle(d, k, t);
    const h = d.ringHalf[k];
    const [j1, j2, jw] = c.jitter[k];
    ctx.strokeStyle = 'rgba(3,2,8,0.93)';
    ctx.lineWidth = sp * (1.05 + 0.5 * jw);
    ctx.beginPath();
    ctx.arc(0, 0, r, ang - h * j1, ang + h * j2);
    ctx.stroke();
  }

  // ── rond central (porte qui s'ouvre pile sur le temps)
  ctx.fillStyle = rgba([10, 7, 22], 0.62 + 0.12 * (1 - out));
  ctx.beginPath();
  ctx.arc(0, 0, r0 - 2, 0, TAU);
  ctx.fill();
  ctx.globalCompositeOperation = 'lighter';
  ctx.strokeStyle = rgba(c.pal[0], 0.15 + 0.3 * (1 - out) + 0.2 * st.beat);
  ctx.lineWidth = 16 + 8 * low;
  ctx.beginPath();
  ctx.arc(0, 0, r0, 0, TAU);
  ctx.stroke();
  ctx.globalCompositeOperation = 'source-over';
  ctx.strokeStyle = rgba(mix(c.pal[0], COLORS.white, 0.25 + 0.3 * st.kick), 0.95);
  ctx.lineWidth = 4.5 + 2 * st.kick;
  ctx.beginPath();
  if (open > 0.01) {
    const hh = 0.42 * open;
    ctx.arc(0, 0, r0, doorAng + hh, doorAng + TAU - hh);
  } else ctx.arc(0, 0, r0, 0, TAU);
  ctx.stroke();

  // ── balle
  drawBall(ctx, d, frame, c.ball, out, rush);
  ctx.setTransform(1, 0, 0, 1, 0, 0);
};

const ballAt = (d: BreakerData, idx: number): [number, number] => {
  const n = d.ball.length / 2;
  const i = Math.max(0, Math.min(n - 1, idx));
  return [d.ball[i * 2], d.ball[i * 2 + 1]];
};

const drawBall = (ctx: CanvasRenderingContext2D, d: BreakerData, frame: number, col: RGB, out: number, rush: number) => {
  const idx = frame * d.sub;
  const R = d.layout.ballRadius;
  const trailN = Math.round(0.16 * d.fps * d.sub);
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
  // pendant l'avancée : éclat lumineux et petite traînée « de vitesse » vers le centre
  const gs = 100 + 60 * out + 50 * rush;
  ctx.globalAlpha = 0.7 + 0.25 * rush;
  ctx.drawImage(glowSprite(), x - gs / 2, y - gs / 2, gs, gs);
  if (rush > 0.05) {
    const n = Math.hypot(x, y) || 1;
    ctx.strokeStyle = rgba(mix(col, COLORS.white, 0.4), 0.55 * rush);
    ctx.lineWidth = R * 1.4;
    ctx.beginPath();
    ctx.moveTo(x, y);
    ctx.lineTo(x - (x / n) * 34 * rush, y - (y / n) * 34 * rush);
    ctx.stroke();
  }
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

// arc complet privé de plusieurs ouvertures [centre, demi-largeur]
const arcsExcluding = (ctx: CanvasRenderingContext2D, r: number, gaps: [number, number][]) => {
  const iv = gaps
    .map(([c, h]) => {
      const a = (((c - h) % TAU) + TAU) % TAU;
      return [a, a + 2 * h] as [number, number];
    })
    .sort((x, y) => x[0] - y[0]);
  // fusion des ouvertures qui se chevauchent
  const m: [number, number][] = [];
  for (const g of iv) {
    if (m.length && g[0] <= m[m.length - 1][1]) m[m.length - 1][1] = Math.max(m[m.length - 1][1], g[1]);
    else m.push([...g]);
  }
  for (let i = 0; i < m.length; i++) {
    const from = m[i][1];
    const to = i + 1 < m.length ? m[i + 1][0] : m[0][0] + TAU;
    if (to - from > 1e-3) {
      ctx.moveTo(Math.cos(from) * r, Math.sin(from) * r);
      ctx.arc(0, 0, r, from, to);
    }
  }
};

// angle de l'ouverture de l'anneau k : rotation commune + décalage qui se résorbe à l'approche de la balle
const ringAngle = (d: BreakerData, k: number, t: number) => {
  const left = d.ringCross[k] - t;
  const x = Math.max(0, Math.min(1, left / d.swing));
  return d.ringPhase[k] + d.ringOmega[k] * t + d.ringAmp[k] * x * x * (3 - 2 * x);
};
