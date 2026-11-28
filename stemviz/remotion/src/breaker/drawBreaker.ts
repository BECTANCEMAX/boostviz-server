// Template 2 « Ring Breaker » : rendu canvas d'une image (fonction pure du numéro d'image).
import {interpolate} from 'remotion';
import {drawSky, mulberry32} from '../sky';
import {COLORS, EASE, hexToRgb, mix, rgba, type RGB} from '../theme';
import type {BreakerData} from './types';

const TAU = Math.PI * 2;
const ROT_SPEED = 0.06; // rad/s — rotation lente de la couche d'anneaux (les traits gommés tournent)
const clamp01 = (x: number) => Math.max(0, Math.min(1, x));
const prog = (t: number, start: number, dur: number, ease = EASE.out) =>
  interpolate(t, [start, start + dur], [0, 1], {easing: ease, extrapolateLeft: 'clamp', extrapolateRight: 'clamp'});
const feat = (arr: number[], f: number) => (arr[Math.max(0, Math.min(arr.length - 1, f))] ?? 0) / 100;

const lastBefore = (arr: number[], v: number) => {
  let lo = 0;
  let hi = arr.length;
  while (lo < hi) {
    const m = (lo + hi) >> 1;
    if (arr[m] <= v) lo = m + 1;
    else hi = m;
  }
  return lo - 1;
};

type Cache = {pal: RGB[]; ball: RGB; kickF: number[]; layer: HTMLCanvasElement | null};
const caches = new WeakMap<BreakerData, Cache>();
const getCache = (d: BreakerData): Cache => {
  let c = caches.get(d);
  if (!c) {
    c = {
      pal: d.ringColors.map(hexToRgb),
      ball: hexToRgb(d.ballColor),
      kickF: (d.features.kicks ?? []).map((k) => k[0]),
      layer: null,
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

let glow: HTMLCanvasElement | null = null;
const glowSprite = () => {
  if (glow) return glow;
  const c = document.createElement('canvas');
  c.width = c.height = 128;
  const g = c.getContext('2d')!;
  const grd = g.createRadialGradient(64, 64, 0, 64, 64, 64);
  grd.addColorStop(0, 'rgba(255,255,255,0.95)');
  grd.addColorStop(0.2, 'rgba(255,255,255,0.4)');
  grd.addColorStop(0.5, 'rgba(255,255,255,0.08)');
  grd.addColorStop(1, 'rgba(255,255,255,0)');
  g.fillStyle = grd;
  g.fillRect(0, 0, 128, 128);
  glow = c;
  return c;
};

/** État rythmique / phase utile au rendu et aux textes. */
export const breakerState = (d: BreakerData, frame: number) => {
  const t = frame / d.fps;
  const c = getCache(d);
  const fx = d.beatFx ?? 1;
  const ki = lastBefore(c.kickF, frame);
  let kick = 0;
  if (ki >= 0) {
    const [f, s] = d.features.kicks![ki];
    kick = Math.min(1, s) * Math.exp(-(frame - f) / (0.085 * d.fps)) * fx;
  }
  const bi = lastBefore(d.features.beats, frame);
  const beat = bi >= 0 ? Math.exp(-(frame - d.features.beats[bi]) / (0.11 * d.fps)) * fx : 0;
  // cassage en cours ?
  let active = 0;
  let sinceStart = 99;
  let current: BreakerData['breaks'][number] | null = null;
  for (const b of d.breaks) {
    if (t >= b.t0 - 0.05 && t <= b.t1 + 0.25) {
      active = Math.max(active, prog(t, b.t0 - 0.05, 0.12) * (1 - prog(t, b.t1, 0.35)));
      current = b;
    }
    if (t >= b.t0) sinceStart = Math.min(sinceStart, t - b.t0);
  }
  const fin = d.breaks.find((b) => b.final);
  const finale = fin ? prog(t, fin.t1 + 0.55, 0.5) : 0; // « 0 » reste affiché ~0,5 s
  return {t, kick, beat, active, sinceStart, current, finale, fin};
};

export const drawBreaker = (ctx: CanvasRenderingContext2D, d: BreakerData, frame: number) => {
  const {fps, layout: L} = d;
  const W = d.width;
  const H = d.height;
  const S = W / 1080;
  const c = getCache(d);
  const st = breakerState(d, frame);
  const t = st.t;
  const level = feat(d.features.level, frame);
  const low = feat(d.features.low, frame);
  const Dv = d.dv[Math.min(frame, d.dv.length - 1)] ?? 0;
  const punch = 1 + 0.03 * Math.exp(-st.sinceStart * 7) + 0.012 * st.kick;

  // ── 1. ciel (plus d'étoiles que le template 1) + lune
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.fillStyle = '#04030A';
  ctx.fillRect(0, 0, W, H);
  drawSky(ctx, W, H, t, c.pal[2], 4242, clamp01(0.5 * level + 0.6 * st.beat + 0.5 * st.active), 0, 2.4);

  const cx = L.cx * S;
  const cy = L.cy * S;
  // halo chaud au centre, s'intensifie pendant les cassages
  const bloomA = 0.1 + 0.22 * st.active + 0.1 * st.kick + 0.05 * level;
  const bloom = ctx.createRadialGradient(cx, cy, 0, cx, cy, 760 * S);
  bloom.addColorStop(0, rgba(mix(c.pal[0], COLORS.white, 0.5), bloomA * 1.4));
  bloom.addColorStop(0.25, rgba(c.pal[1], bloomA));
  bloom.addColorStop(0.6, rgba(c.pal[3], bloomA * 0.4));
  bloom.addColorStop(1, 'rgba(0,0,0,0)');
  ctx.fillStyle = bloom;
  ctx.fillRect(0, 0, W, H);

  // ── 2. couche d'anneaux (offscreen) puis gommage par les traits de la balle
  if (!c.layer) {
    c.layer = document.createElement('canvas');
    c.layer.width = W;
    c.layer.height = H;
  }
  const lay = c.layer.getContext('2d')!;
  lay.setTransform(1, 0, 0, 1, 0, 0);
  lay.globalCompositeOperation = 'source-over';
  lay.clearRect(0, 0, W, H);
  lay.setTransform(S * punch, 0, 0, S * punch, cx, cy);
  const rot = ROT_SPEED * t;
  const r0 = L.innerRadius;
  const span = L.maxRadius - r0;
  const ringsGone = st.fin && t >= st.fin.t1;
  if (!ringsGone) {
    const kStart = Math.floor(Dv) - 1;
    const bright = 0.72 + 0.28 * st.active + 0.15 * st.kick;
    lay.lineWidth = L.ringWidth;
    for (let k = kStart; ; k++) {
      const r = r0 + (k - Dv) * L.gap;
      if (r > L.maxRadius) break;
      if (r < r0 - L.gap) continue;
      const u = (r - r0) / span;
      let a = bright * (1 - 0.55 * Math.pow(u, 1.5));
      if (r < r0) a *= clamp01((r - (r0 - L.gap)) / L.gap); // anneaux avalés pendant l'effondrement
      const col = mix(palAt(c.pal, u), COLORS.white, 0.25 * st.active * (1 - u));
      lay.strokeStyle = rgba(col, a);
      lay.beginPath();
      lay.arc(0, 0, r, 0, TAU);
      lay.stroke();
    }
    // traits gommés : on efface les anneaux sous le passage de la balle…
    lay.globalCompositeOperation = 'destination-out';
    strokeAll(lay, d, t, Dv, rot, 'rgba(0,0,0,1)', 1);
    lay.globalCompositeOperation = 'source-over';
    // anneau intérieur (bord du disque) : doré, épais, lumineux
    lay.strokeStyle = rgba(mix(c.pal[0], COLORS.white, 0.3), 0.9);
    lay.lineWidth = 3.2 + 2 * st.kick;
    lay.beginPath();
    lay.arc(0, 0, r0, 0, TAU);
    lay.stroke();
  }
  ctx.drawImage(c.layer, 0, 0);
  // …et on y pose une encre noire profonde (comme la référence), légèrement transparente
  if (!ringsGone) {
    ctx.setTransform(S * punch, 0, 0, S * punch, cx, cy);
    // l'encre ne recouvre pas le disque central (compteur)
    ctx.save();
    ctx.beginPath();
    ctx.rect(-W, -H, W * 3, H * 3);
    ctx.arc(0, 0, L.innerRadius + 2, 0, TAU, true);
    ctx.clip('evenodd');
    strokeAll(ctx, d, t, Dv, rot, 'rgba(3,2,8,0.88)', 0.92);
    ctx.restore();
    ctx.setTransform(1, 0, 0, 1, 0, 0);
  }

  // ── 3. disque central (on voit le ciel au travers, légèrement assombri)
  ctx.setTransform(S * punch, 0, 0, S * punch, cx, cy);
  const disk = ctx.createRadialGradient(0, -r0 * 0.3, 0, 0, 0, r0);
  disk.addColorStop(0, 'rgba(40,26,70,0.55)');
  disk.addColorStop(1, 'rgba(12,8,26,0.7)');
  ctx.fillStyle = disk;
  ctx.beginPath();
  ctx.arc(0, 0, r0 - 2, 0, TAU);
  ctx.fill();
  if (!ringsGone) {
    ctx.globalCompositeOperation = 'lighter';
    ctx.strokeStyle = rgba(c.pal[0], 0.22 + 0.3 * st.active + 0.2 * st.kick);
    ctx.lineWidth = 14 + 10 * low;
    ctx.beginPath();
    ctx.arc(0, 0, r0, 0, TAU);
    ctx.stroke();
    ctx.globalCompositeOperation = 'source-over';
  }

  // ── 4. poussière d'anneaux brisés derrière la balle pendant les cassages
  drawDebris(ctx, d, frame, c, st.active);

  // ── 5. balle
  drawBall(ctx, d, frame, c.ball, st.active);

  // ── 6. éclat final
  if (st.fin) {
    const f = Math.exp(-Math.max(0, t - st.fin.t1) / 0.25) * (t >= st.fin.t1 ? 1 : 0);
    if (f > 0.01) {
      ctx.setTransform(1, 0, 0, 1, 0, 0);
      ctx.fillStyle = rgba(mix(c.pal[0], COLORS.white, 0.6), 0.35 * f);
      ctx.fillRect(0, 0, W, H);
    }
  }
  ctx.setTransform(1, 0, 0, 1, 0, 0);
};

const ballAt = (d: BreakerData, idx: number): [number, number] => {
  const n = d.ball.length / 2;
  const i = Math.max(0, Math.min(n - 1, idx));
  return [d.ball[i * 2], d.ball[i * 2 + 1]];
};

const drawDebris = (ctx: CanvasRenderingContext2D, d: BreakerData, frame: number, c: Cache, active: number) => {
  if (active <= 0.01) return;
  const idx = frame * d.sub;
  const r0 = d.layout.innerRadius;
  for (let j = 2; j < 70; j += 2) {
    const [x, y] = ballAt(d, idx - j);
    const rr = Math.hypot(x, y);
    if (rr < r0 + 4) continue;
    const rnd = mulberry32((idx - j) * 31 + 7);
    for (let q = 0; q < 3; q++) {
      const a = rnd() * TAU;
      const dist = j * (0.8 + rnd() * 1.6);
      const px = x + Math.cos(a) * dist;
      const py = y + Math.sin(a) * dist;
      const u = (rr - r0) / (d.layout.maxRadius - r0);
      ctx.fillStyle = rgba(mix(palAt(c.pal, u), COLORS.white, 0.4), (1 - j / 70) * 0.9 * active);
      const s = 1.5 + rnd() * 2.5;
      ctx.fillRect(px - s / 2, py - s / 2, s, s);
    }
  }
};

const drawBall = (ctx: CanvasRenderingContext2D, d: BreakerData, frame: number, col: RGB, active: number) => {
  const idx = frame * d.sub;
  const R = d.layout.ballRadius;
  const trailN = Math.round((0.16 + 0.1 * active) * d.fps * d.sub);
  ctx.globalCompositeOperation = 'lighter';
  ctx.lineCap = 'round';
  for (let j = 1; j < trailN; j++) {
    const [ax, ay] = ballAt(d, idx - j + 1);
    const [bx, by] = ballAt(d, idx - j);
    const u = j / trailN;
    ctx.strokeStyle = rgba(mix(COLORS.white, col, Math.min(1, 0.3 + u)), Math.pow(1 - u, 1.5) * 0.8);
    ctx.lineWidth = R * 1.7 * (1 - u) + 0.5;
    ctx.beginPath();
    ctx.moveTo(ax, ay);
    ctx.lineTo(bx, by);
    ctx.stroke();
  }
  const [x, y] = ballAt(d, idx);
  const g = glowSprite();
  const gs = 120 + 70 * active;
  ctx.globalAlpha = 0.75;
  ctx.drawImage(g, x - gs / 2, y - gs / 2, gs, gs);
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

// Traits de pinceau (coordonnées d'anneaux → écran), réutilisés pour gommer et pour l'encre
const strokeAll = (
  g: CanvasRenderingContext2D,
  d: BreakerData,
  t: number,
  Dv: number,
  rot: number,
  style: string,
  wScale: number,
) => {
  const L = d.layout;
  g.lineCap = 'round';
  g.lineJoin = 'round';
  g.strokeStyle = style;
  g.fillStyle = style;
  for (const s of d.strokes) {
    if (s.t0 > t) break;
    const rnd = mulberry32(s.seed);
    const pts: [number, number, number][] = [];
    for (const p of s.pts) {
      if (p[0] > t) break;
      const rr = p[2] - Dv * L.gap;
      const th = p[1] - ROT_SPEED * p[0] + rot; // repère de la couche qui tourne
      pts.push([Math.cos(th) * rr, Math.sin(th) * rr, p[3] * wScale]);
    }
    if (pts.length < 2) continue;
    // corps du trait par tronçons (largeur variable) + poils de pinceau effilochés sur les bords
    const CH = 6;
    for (let i = 1; i < pts.length; i += CH) {
      const end = Math.min(pts.length - 1, i + CH);
      g.beginPath();
      g.moveTo(pts[i - 1][0], pts[i - 1][1]);
      let w = 0;
      for (let j = i; j <= end; j++) {
        g.lineTo(pts[j][0], pts[j][1]);
        w += pts[j][2];
      }
      g.lineWidth = w / (end - i + 1);
      g.stroke();
    }
    for (let b = 0; b < 7; b++) {
      const off = (rnd() < 0.5 ? -1 : 1) * (0.42 + rnd() * 0.22);
      const wMul = 0.08 + rnd() * 0.14;
      const from = Math.floor(rnd() * pts.length * 0.3);
      const to = pts.length - Math.floor(rnd() * pts.length * 0.15);
      g.beginPath();
      for (let i = from; i < to; i++) {
        const [x, y, w] = pts[i];
        const j = Math.max(0, i - 1);
        const k = Math.min(pts.length - 1, i + 1);
        const dx = pts[k][0] - pts[j][0];
        const dy = pts[k][1] - pts[j][1];
        const n = Math.hypot(dx, dy) || 1;
        const px = x + (-dy / n) * off * w * 1.15;
        const py = y + (dx / n) * off * w * 1.15;
        if (i === from) g.moveTo(px, py);
        else g.lineTo(px, py);
      }
      g.lineWidth = Math.max(2, (pts.reduce((a, p) => a + p[2], 0) / pts.length) * wMul);
      g.stroke();
    }
    // éclaboussures d'encre autour du trait
    for (let q = 0; q < Math.min(40, pts.length / 3); q++) {
      const i = Math.floor(rnd() * pts.length);
      const [x, y, w] = pts[i];
      const a = rnd() * Math.PI * 2;
      const dist = w * (0.55 + rnd() * 0.5);
      g.beginPath();
      g.arc(x + Math.cos(a) * dist, y + Math.sin(a) * dist, 1.5 + rnd() * w * 0.08, 0, Math.PI * 2);
      g.fill();
    }
  }
};
