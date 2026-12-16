// Rendu canvas d'une image : fond, anneaux, étiquettes, balle, particules, visualiseur.
// Tout est fonction pure du numéro d'image + des données précalculées (rendu déterministe).
import {interpolate} from 'remotion';
import {COLORS, EASE, FONT, TIMING, hexToRgb, mix, rgba, type RGB} from './theme';
import type {VizData} from './types';
import {rhythmAt, type Rhythm} from './rhythm';
import {drawSky} from './sky';

const TAU = Math.PI * 2;
const clamp01 = (x: number) => Math.max(0, Math.min(1, x));
const prog = (t: number, start: number, dur: number, ease = EASE.out) =>
  interpolate(t, [start, start + dur], [0, 1], {
    easing: ease,
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });

export const stageAt = (d: VizData, t: number) => d.timeline.transitions.filter((x) => t >= x).length;

const feat = (arr: number[], f: number) => (arr[Math.max(0, Math.min(arr.length - 1, f))] ?? 0) / 100;

// sprite de halo (créé une fois)
let glowSprite: HTMLCanvasElement | null = null;
const getGlow = () => {
  if (glowSprite) return glowSprite;
  const c = document.createElement('canvas');
  c.width = c.height = 128;
  const g = c.getContext('2d')!;
  const grd = g.createRadialGradient(64, 64, 0, 64, 64, 64);
  grd.addColorStop(0, 'rgba(255,255,255,0.9)');
  grd.addColorStop(0.18, 'rgba(255,255,255,0.35)');
  grd.addColorStop(0.5, 'rgba(255,255,255,0.08)');
  grd.addColorStop(1, 'rgba(255,255,255,0)');
  g.fillStyle = grd;
  g.fillRect(0, 0, 128, 128);
  glowSprite = c;
  return c;
};

const roundRect = (ctx: CanvasRenderingContext2D, x: number, y: number, w: number, h: number, r: number) => {
  ctx.beginPath();
  ctx.moveTo(x + r, y);
  ctx.arcTo(x + w, y, x + w, y + h, r);
  ctx.arcTo(x + w, y + h, x, y + h, r);
  ctx.arcTo(x, y + h, x, y, r);
  ctx.arcTo(x, y, x + w, y, r);
  ctx.closePath();
};

// layer : 'all' = tout ; 'bg' = fond + ciel + lune seulement ; 'fg' = tout le reste sur fond transparent
// (permet d'intercaler le clip vidéo en transparence entre le ciel et les anneaux)
export const drawFrame = (ctx: CanvasRenderingContext2D, d: VizData, frame: number, layer: 'all' | 'bg' | 'fg' = 'all') => {
  const {fps, layout: L, timeline: TL} = d;
  const t = frame / fps;
  const W = d.width;
  const H = d.height;
  const S = W / 1080;
  const accent = hexToRgb(d.accent);
  const accentLight = mix(accent, COLORS.white, 0.55);
  const stage = stageAt(d, t);
  const drop = TL.transitions[4];

  const level = feat(d.features.level, frame);
  const low = feat(d.features.low, frame);
  const high = feat(d.features.high, frame);
  const rh = rhythmAt(d, frame);

  // ── flash d'éclatement (décroissance exponentielle depuis la dernière transition)
  let flash = 0;
  for (const T of TL.transitions) {
    if (t >= T) flash = Math.max(flash, Math.exp(-(t - T) / TIMING.flash));
  }

  // ── 1. fond
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  const cx = L.cx * S;
  const cy = L.cy * S;
  if (layer === 'fg') {
    ctx.clearRect(0, 0, W, H);
  } else {
    ctx.fillStyle = COLORS.bg;
    ctx.fillRect(0, 0, W, H);
    const ambient = ctx.createRadialGradient(cx, cy, 0, cx, cy, 980 * S);
    ambient.addColorStop(0, rgba(accent, 0.035 + 0.03 * level));
    ambient.addColorStop(0.55, rgba(accent, 0.012));
    ambient.addColorStop(1, 'rgba(0,0,0,0)');
    ctx.fillStyle = ambient;
    ctx.fillRect(0, 0, W, H);
    drawSky(ctx, W, H, t, accent, 1337, clamp01(0.5 * level + 0.6 * rh.beat), flash);
    if (layer === 'bg') return;
  }
  if (flash > 0.002) {
    ctx.fillStyle = rgba(mix(accentLight, [200, 200, 200], 0.5), 0.16 * flash);
    ctx.fillRect(0, 0, W, H);
  }
  if (t >= drop && rh.snare > 0.01) {
    ctx.fillStyle = rgba(accent, 0.05 * rh.snare);
    ctx.fillRect(0, 0, W, H);
  }

  // repère centré, avec léger « punch » d'échelle à chaque éclatement
  const punch = 1 + 0.018 * flash + 0.012 * rh.kick + 0.016 * rh.build;
  ctx.setTransform(S * punch, 0, 0, S * punch, cx + rh.shakeX * S, cy + rh.shakeY * S);

  // disque sombre central (profondeur)
  const activeR = stage < 5 ? L.radii[stage] : 170;
  const hole = ctx.createRadialGradient(0, 0, 0, 0, 0, activeR * 0.98);
  hole.addColorStop(0, 'rgba(0,0,0,0.75)');
  hole.addColorStop(0.7, 'rgba(0,0,0,0.45)');
  hole.addColorStop(1, 'rgba(0,0,0,0)');
  ctx.fillStyle = hole;
  ctx.beginPath();
  ctx.arc(0, 0, activeR, 0, TAU);
  ctx.fill();

  drawShockwaves(ctx, d, frame, stage, accent, accentLight, rh);
  if (t < drop + 0.05) drawRings(ctx, d, t, frame, accent, accentLight, stage, level, low, rh);
  drawSplats(ctx, d, t);
  drawParticles(ctx, d, t, accent, accentLight);
  if (t >= drop - 0.001) drawVisualizer(ctx, d, t, frame, accent, low, high, rh);
  drawBall(ctx, d, t, frame);

  ctx.setTransform(1, 0, 0, 1, 0, 0);
};

const drawRings = (
  ctx: CanvasRenderingContext2D,
  d: VizData,
  t: number,
  frame: number,
  accent: RGB,
  accentLight: RGB,
  stage: number,
  level: number,
  low: number,
  rh: Rhythm,
) => {
  const {layout: L, timeline: TL} = d;
  ctx.lineCap = 'round';
  // du plus grand au plus petit pour que l'anneau actif passe au-dessus
  for (let i = d.rings.length - 1; i >= 0; i--) {
    const ring = d.rings[i];
    if (t >= ring.escape) continue;
    const activeStart = i === 0 ? -1 : TL.transitions[i - 1];
    const a = i <= stage ? prog(t, activeStart, TIMING.activate) : 0;
    const R = ring.radius;
    const breathe = 0.5 + 0.5 * Math.sin(t * 1.3 + i * 1.7);

    // brèche : plus large tant que l'anneau est inactif, se resserre à l'activation
    const gapHalf = L.gapHalf * (1.0 + 0.9 * (1 - a));
    const g = ring.phase + ring.omega * t;
    const a0 = g + gapHalf;
    const a1 = g + TAU - gapHalf;

    const idle = COLORS.ringIdle;
    // plus on avance, plus les anneaux restants brillent (du plus petit au plus grand)
    const lift = Math.min(1, litLevel(d, t) / 4);
    const col = mix(mix(idle, COLORS.white, 0.35 * lift), mix(accentLight, COLORS.white, 0.35 + 0.3 * lift), a);
    const idleAlpha = Math.min(0.9, 0.42 + 0.08 * breathe + 0.1 * level + 0.3 * lift);
    const alpha = Math.min(1, idleAlpha + 0.14 * rh.down * (1 - a) + (1 - idleAlpha) * a);
    const width = 3 + 0.6 * lift + a * (2.2 + 0.6 * lift + 2.6 * low + 1.2 * level + 2.2 * rh.beat + 3 * rh.kick + 2 * rh.build);

    // impacts récents de la balle sur cet anneau → déformation élastique
    const impacts: Impact[] = [];
    if (i === stage && ring.angles) {
      for (let k = ring.bounces.length - 1; k >= 0; k--) {
        const tau = t - ring.bounces[k];
        if (tau < 0) continue;
        if (tau > IMPACT_LIFE) break;
        impacts.push({tau, ang: ring.angles[k] + ring.omega * tau});
      }
    }
    const path = ringPath(R, a0, a1, impacts);

    if (a > 0.01) {
      // halo (2 passes larges et transparentes — moins cher qu'un shadowBlur)
      ctx.strokeStyle = rgba(accent, (0.08 + 0.12 * level + 0.1 * rh.beat + 0.22 * rh.build) * a * (1 + 1.2 * lift));
      ctx.lineWidth = width + 16 + 10 * low;
      ctx.stroke(path);
      ctx.strokeStyle = rgba(accentLight, (0.12 + 0.12 * level) * a * (1 + 1.0 * lift));
      ctx.lineWidth = width + 6;
      ctx.stroke(path);
    }
    ctx.strokeStyle = rgba(col, alpha);
    ctx.lineWidth = width;
    ctx.stroke(path);

    // éclat lumineux au point d'impact
    if (impacts.length) {
      const glow = getGlow();
      for (const im of impacts) {
        const e = Math.exp(-im.tau * 9);
        if (e < 0.02) continue;
        const rr = R + impactDisp(im, im.ang);
        const gs = 70 + 60 * e;
        ctx.globalAlpha = 0.9 * e;
        ctx.drawImage(glow, Math.cos(im.ang) * rr - gs / 2, Math.sin(im.ang) * rr - gs / 2, gs, gs);
      }
      ctx.globalAlpha = 1;
    }

    // montée : les bords de la brèche s'illuminent pendant la dernière mesure avant l'évasion
    if (i === stage && rh.build > 0.01) {
      const glow = getGlow();
      for (const e of [a0, a1]) {
        const gx = Math.cos(e) * R;
        const gy = Math.sin(e) * R;
        const gs = 60 + 130 * rh.build;
        ctx.globalAlpha = Math.min(1, rh.build);
        ctx.drawImage(glow, gx - gs / 2, gy - gs / 2, gs, gs);
      }
      ctx.globalAlpha = 1;
    }
  }

  // étiquettes au sommet de chaque anneau
  ctx.font = `800 21px ${FONT}`;
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  for (let i = d.rings.length - 1; i >= 0; i--) {
    const ring = d.rings[i];
    const label = d.labels[i];
    const since = t - ring.escape;
    if (since > TIMING.tagPop) continue;
    const activeStart = i === 0 ? -1 : TL.transitions[i - 1];
    const a = i <= stage ? prog(t, activeStart, TIMING.activate) : 0;
    let scale = 1 + 0.08 * a * Math.max(0, 1 - (t - activeStart) / 0.5) * Math.sin(Math.min(1, (t - activeStart) / 0.5) * Math.PI);
    let alpha = 0.5 + 0.5 * a;
    if (since >= 0) {
      const p = prog(since, 0, TIMING.tagPop, EASE.out);
      scale *= 1 + 0.5 * p;
      alpha *= 1 - p;
    }
    const tw = ctx.measureText(label).width + 22;
    const th = 32;
    ctx.save();
    ctx.translate(0, -ring.radius);
    ctx.scale(scale, scale);
    ctx.fillStyle = rgba(hexToRgb(COLORS.bg), since >= 0 ? clamp01(alpha * 1.2) : 1);
    roundRect(ctx, -tw / 2 - 4, -th / 2 - 2, tw + 8, th + 4, 6);
    ctx.fill();
    ctx.fillStyle = rgba(accent, alpha * (a > 0 ? 1 : 0.85));
    roundRect(ctx, -tw / 2, -th / 2, tw, th, 4);
    ctx.fill();
    ctx.fillStyle = rgba(hexToRgb(COLORS.tagText), 0.55 + 0.45 * a);
    ctx.globalAlpha = since >= 0 ? clamp01(alpha * 1.4) : 1;
    ctx.fillText(label, 0, 1.5);
    ctx.globalAlpha = 1;
    ctx.restore();
  }
};

let partIndexFor: VizData | null = null;
let partT0: Float64Array = new Float64Array(0);

const drawParticles = (ctx: CanvasRenderingContext2D, d: VizData, t: number, accent: RGB, accentLight: RGB) => {
  if (partIndexFor !== d) {
    partT0 = Float64Array.from(d.particles.map((p) => p[0]));
    partIndexFor = d;
  }
  // recherche dichotomique du premier événement postérieur à t
  let lo = 0;
  let hi = partT0.length;
  while (lo < hi) {
    const m = (lo + hi) >> 1;
    if (partT0[m] <= t) lo = m + 1;
    else hi = m;
  }
  const DRAG = 1.7;
  for (let i = lo - 1; i >= 0; i--) {
    const p = d.particles[i];
    const tau = t - p[0];
    if (tau > 2.4) break;
    const life = p[5];
    if (tau > life) continue;
    const k = (1 - Math.exp(-DRAG * tau)) / DRAG;
    const x = p[1] + p[3] * k;
    const y = p[2] + p[4] * k;
    const u = tau / life;
    const kind = p[7];
    let alpha: number;
    let col: RGB;
    let size = p[6];
    if (kind === 0) {
      alpha = Math.pow(1 - u, 1.4);
      col = i % 3 === 0 ? ballRgb(d) : mix(COLORS.white, accentLight, clamp01(tau * 2.5));
      size *= 1 + 0.6 * Math.exp(-tau * 8);
    } else {
      // étincelles : apparition rapide, scintillement
      alpha = Math.min(1, tau * 14) * Math.pow(1 - u, 1.2) * (0.7 + 0.3 * Math.sin(tau * 40 + i));
      col = kind === 2 ? vizPalette(d, accent)[i % 3] : accentLight;
    }
    ctx.fillStyle = rgba(col, alpha);
    ctx.fillRect(x - size / 2, y - size / 2, size, size);
  }
};

const drawBall = (ctx: CanvasRenderingContext2D, d: VizData, t: number, frame: number) => {
  const {ball, ballSub, layout: L, timeline: TL} = d;
  const n = ball.length / 2;
  const idx = Math.min(n - 1, frame * ballSub);
  const drop = TL.transitions[4];
  // la balle s'efface en quittant l'écran après le dernier anneau
  const fade = 1 - prog(t, drop + 0.25, 0.55, EASE.inOut);
  if (fade <= 0) return;
  const col = ballRgb(d);
  const lit = litLevel(d, t); // 0 → 5 : s'illumine à chaque anneau franchi
  let burst = 0;
  for (const T of TL.transitions) if (t >= T) burst = Math.max(burst, Math.exp(-(t - T) / 0.3));

  const prevOp = ctx.globalCompositeOperation;
  ctx.globalCompositeOperation = 'lighter';
  const trailN = Math.round(TIMING.trail * (1 + 0.18 * lit) * d.fps * ballSub);
  ctx.lineCap = 'round';
  for (let j = 1; j < trailN; j++) {
    const a = idx - j + 1;
    const b = idx - j;
    if (b < 0) break;
    const u = j / trailN;
    ctx.strokeStyle = rgba(mix(COLORS.white, col, Math.min(1, 0.25 + u * 1.2)), Math.pow(1 - u, 1.5) * (0.7 + 0.05 * lit) * fade);
    ctx.lineWidth = L.ballRadius * (1.8 + 0.15 * lit) * (1 - u) + 0.6;
    ctx.beginPath();
    ctx.moveTo(ball[a * 2], ball[a * 2 + 1]);
    ctx.lineTo(ball[b * 2], ball[b * 2 + 1]);
    ctx.stroke();
  }
  const x = ball[idx * 2];
  const y = ball[idx * 2 + 1];
  // halo coloré (grandit à chaque anneau franchi + éclair à chaque évasion)
  const outer = 120 * (1 + 0.32 * lit) * (1 + 0.8 * burst);
  ctx.globalAlpha = Math.min(1, (0.55 + 0.08 * lit + 0.4 * burst) * fade);
  ctx.drawImage(getGlowColored(col), x - outer / 2, y - outer / 2, outer, outer);
  const inner = 46 * (1 + 0.12 * lit);
  ctx.globalAlpha = Math.min(1, (0.7 + 0.06 * lit) * fade);
  ctx.drawImage(getGlow(), x - inner / 2, y - inner / 2, inner, inner);
  ctx.globalAlpha = 1;
  ctx.globalCompositeOperation = prevOp;
  // cœur : liseré coloré + centre blanc éclatant
  const r = L.ballRadius * (0.9 + 0.05 * lit);
  ctx.fillStyle = rgba(mix(col, COLORS.white, 0.2), fade);
  ctx.beginPath();
  ctx.arc(x, y, r, 0, TAU);
  ctx.fill();
  ctx.fillStyle = rgba(COLORS.white, fade);
  ctx.beginPath();
  ctx.arc(x, y, r * 0.62, 0, TAU);
  ctx.fill();
};

const drawVisualizer = (
  ctx: CanvasRenderingContext2D,
  d: VizData,
  t: number,
  frame: number,
  accent: RGB,
  low: number,
  high: number,
  rh: Rhythm,
) => {
  const drop = d.timeline.transitions[4];
  const spec = d.features.spectrum[Math.min(frame, d.features.spectrum.length - 1)];
  const nb = spec.length;
  const HALF = 120; // barres par côté (symétrie gauche/droite)
  const intro = prog(t, drop, TIMING.vizIntro, EASE.out);
  const pulse = 1 + 0.035 * low + 0.04 * rh.kick;
  const squareCover = !!d.cover && d.coverShape !== 'circle';
  const inner = (squareCover ? 250 : 168) * pulse;

  // disque central
  ctx.fillStyle = 'rgba(0,0,0,0.9)';
  ctx.beginPath();
  ctx.arc(0, 0, inner - 8, 0, TAU);
  ctx.fill();
  const pal = vizPalette(d, accent);
  ctx.strokeStyle = rgba(pal[0], 0.35 * intro);
  ctx.lineWidth = 2;
  ctx.beginPath();
  ctx.arc(0, 0, (inner - 8) * (0.6 + 0.4 * intro), 0, TAU);
  ctx.stroke();

  ctx.lineCap = 'butt';
  ctx.lineWidth = 2.1;
  for (let j = 0; j < HALF; j++) {
    // apparition en cascade depuis le haut
    const local = prog(t, drop + (j / HALF) * 0.22, TIMING.vizIntro * 0.7, EASE.out);
    if (local <= 0) continue;
    const pos = (j / (HALF - 1)) * (nb - 1);
    const i0 = Math.floor(pos);
    const fr = pos - i0;
    const v = (spec[i0] * (1 - fr) + (spec[Math.min(nb - 1, i0 + 1)] ?? 0) * fr) / 100;
    // micro-variation déterministe par barre (évite l'effet « bloc »)
    const jitter = 0.82 + 0.18 * Math.sin(j * 12.9898 + frame * 0.21) * Math.sin(j * 4.1);
    const len = (10 + 430 * Math.pow(v, 1.35) * jitter) * local * (1 + 0.2 * rh.kick);
    const ang = -Math.PI / 2 + ((j + 0.5) / HALF) * Math.PI;
    const alpha = (0.42 + 0.58 * v) * (0.5 + 0.5 * local);
    ctx.strokeStyle = rgba(mix(paletteAt(pal, j / (HALF - 1)), COLORS.white, 0.12 * high + 0.2 * v), alpha);
    for (const side of [1, -1]) {
      const c = Math.cos(ang) * side;
      const s = Math.sin(ang);
      ctx.beginPath();
      ctx.moveTo(c * inner, s * inner);
      ctx.lineTo(c * (inner + len), s * (inner + len));
      ctx.stroke();
    }
  }
};

// Onde de choc sur chaque 1er temps de mesure (à partir de 1/5)
const drawShockwaves = (
  ctx: CanvasRenderingContext2D,
  d: VizData,
  frame: number,
  stage: number,
  accent: RGB,
  accentLight: RGB,
  rh: Rhythm,
) => {
  if (rh.fx <= 0) return;
  const {fps, timeline: TL, features: F} = d;
  const DUR = 0.85 * fps;
  for (let i = F.downbeats.length - 1; i >= 0; i--) {
    const f0 = F.downbeats[i];
    if (f0 > frame) continue;
    if (frame - f0 > DUR) break;
    if (f0 < TL.transitionFrames[0]) break;
    const st = stageAt(d, f0 / fps + 1e-6);
    const R0 = st < 5 ? d.layout.radii[st] : 168;
    const p = EASE.out((frame - f0) / DUR);
    const strong = st >= 5 ? 1 : 0.55 + 0.1 * st;
    ctx.strokeStyle = rgba(st >= 5 ? vizPalette(d, accent)[0] : accentLight, 0.5 * strong * Math.pow(1 - p, 2) * Math.min(1, rh.fx));
    ctx.lineWidth = 3.5 * (1 - p) + 0.8;
    ctx.beginPath();
    ctx.arc(0, 0, R0 + (st >= 5 ? 520 : 200) * p, 0, TAU);
    ctx.stroke();
  }
};

// ── Déformation élastique des anneaux quand la balle les percute
type Impact = {tau: number; ang: number};
const IMPACT_LIFE = 0.9; // s
const angDiff = (a: number, b: number) => {
  const d = (((a - b) % TAU) + TAU * 1.5) % TAU - Math.PI;
  return d;
};
// déplacement radial (px, positif = vers l'extérieur) d'un point d'angle th
const impactDisp = (im: Impact, th: number) => {
  const {tau} = im;
  const env = Math.exp(-tau * 5.2);
  const osc = Math.cos(TAU * 6.5 * tau);
  const sigma = 0.3 + 1.1 * tau;
  const dl = angDiff(th, im.ang);
  // bosse locale qui s'étale + deux ondes qui se propagent le long de l'anneau
  const local = Math.exp(-(dl * dl) / (2 * sigma * sigma));
  const w1 = angDiff(th, im.ang + 2.8 * tau);
  const w2 = angDiff(th, im.ang - 2.8 * tau);
  const travel = Math.exp(-(w1 * w1) / 0.08) + Math.exp(-(w2 * w2) / 0.08);
  const whole = 0.18 * Math.sin(TAU * 4 * tau) * Math.exp(-tau * 4);
  return 15 * env * (osc * local + 0.35 * travel * Math.max(0, 1 - tau * 1.4)) + 15 * whole;
};
const ringPath = (R: number, a0: number, a1: number, impacts: Impact[]) => {
  const p = new Path2D();
  if (!impacts.length) {
    p.arc(0, 0, R, a0, a1);
    return p;
  }
  const n = Math.max(24, Math.ceil((a1 - a0) / 0.018));
  for (let k = 0; k <= n; k++) {
    const th = a0 + ((a1 - a0) * k) / n;
    let r = R;
    for (const im of impacts) r += impactDisp(im, th);
    const x = Math.cos(th) * r;
    const y = Math.sin(th) * r;
    if (k === 0) p.moveTo(x, y);
    else p.lineTo(x, y);
  }
  return p;
};

// ── Couleurs : balle, palette de la pochette, niveau d'illumination
const rgbCache = new WeakMap<VizData, {ball: RGB; pal: RGB[] | null}>();
const colorsOf = (d: VizData) => {
  let c = rgbCache.get(d);
  if (!c) {
    c = {ball: hexToRgb(d.ballColor ?? '#4DF3FF'), pal: d.palette ? d.palette.map(hexToRgb) : null};
    rgbCache.set(d, c);
  }
  return c;
};
const ballRgb = (d: VizData) => colorsOf(d).ball;
const vizPalette = (d: VizData, accent: RGB): RGB[] =>
  colorsOf(d).pal ?? [mix(accent, COLORS.white, 0.4), COLORS.white, accent];
// dégradé symétrique haut → bas à travers les couleurs de la palette
const paletteAt = (pal: RGB[], u: number): RGB => {
  const x = clamp01(u) * (pal.length - 1);
  const i = Math.min(pal.length - 2, Math.floor(x));
  return mix(pal[i], pal[i + 1], x - i);
};
// nombre d'anneaux franchis, lissé (0 → 5)
const litLevel = (d: VizData, t: number) =>
  d.timeline.transitions.reduce((acc, T) => acc + prog(t, T, 0.45, EASE.out), 0);

const glowCache = new Map<string, HTMLCanvasElement>();
const getGlowColored = (c: RGB) => {
  const key = c.join(',');
  const hit = glowCache.get(key);
  if (hit) return hit;
  const cv = document.createElement('canvas');
  cv.width = cv.height = 128;
  const g = cv.getContext('2d')!;
  const grd = g.createRadialGradient(64, 64, 0, 64, 64, 64);
  grd.addColorStop(0, rgba(mix(c, COLORS.white, 0.5), 0.95));
  grd.addColorStop(0.2, rgba(c, 0.55));
  grd.addColorStop(0.5, rgba(c, 0.14));
  grd.addColorStop(1, rgba(c, 0));
  g.fillStyle = grd;
  g.fillRect(0, 0, 128, 128);
  glowCache.set(key, cv);
  return cv;
};

// ── Éclaboussures de peinture à chaque impact de la balle
const mulberry32 = (a: number) => () => {
  a |= 0;
  a = (a + 0x6d2b79f5) | 0;
  let r = Math.imul(a ^ (a >>> 15), 1 | a);
  r = (r + Math.imul(r ^ (r >>> 7), 61 | r)) ^ r;
  return ((r ^ (r >>> 14)) >>> 0) / 4294967296;
};
const DROP_LIFE = 2.2;

// forme de tache de peinture : contour irrégulier + quelques pointes projetées
type Pt = [number, number];
const splatShape = (rnd: () => number, r: number, dirAng: number, spikes: number): Pt[] => {
  const n = 18;
  const pts: Pt[] = [];
  const spikeAt = new Set<number>();
  for (let k = 0; k < spikes; k++) spikeAt.add(Math.floor(rnd() * n));
  for (let k = 0; k < n; k++) {
    const a = (k / n) * TAU;
    // les pointes partent plutôt dans la direction du choc
    const bias = 0.5 + 0.5 * Math.cos(a - dirAng);
    let rr = r * (0.72 + rnd() * 0.32);
    if (spikeAt.has(k)) rr = r * (1.35 + rnd() * 0.9 * (0.4 + bias));
    pts.push([Math.cos(a) * rr, Math.sin(a) * rr]);
  }
  return pts;
};
const fillShape = (ctx: CanvasRenderingContext2D, pts: Pt[], x: number, y: number, rot: number, s: number) => {
  const c = Math.cos(rot) * s;
  const sn = Math.sin(rot) * s;
  const P = pts.map(([px, py]) => [x + px * c - py * sn, y + px * sn + py * c] as Pt);
  ctx.beginPath();
  const n = P.length;
  const mid = (i: number): Pt => [(P[i][0] + P[(i + 1) % n][0]) / 2, (P[i][1] + P[(i + 1) % n][1]) / 2];
  const m0 = mid(n - 1);
  ctx.moveTo(m0[0], m0[1]);
  for (let i = 0; i < n; i++) {
    const m = mid(i);
    ctx.quadraticCurveTo(P[i][0], P[i][1], m[0], m[1]);
  }
  ctx.closePath();
  ctx.fill();
};

const drawSplats = (ctx: CanvasRenderingContext2D, d: VizData, t: number) => {
  const col = ballRgb(d);
  const paint = mix(col, COLORS.white, 0.08);
  const deep = mix(col, [0, 0, 0], 0.18);
  const glow = getGlowColored(col);
  d.rings.forEach((ring, i) => {
    if (!ring.angles || t >= ring.escape + 0.3) return;
    const escFade = 1 - prog(t, ring.escape, 0.22, EASE.out);
    for (let k = 0; k < ring.bounces.length; k++) {
      const tb = ring.bounces[k];
      const tau = t - tb;
      if (tau < 0) break;
      const rnd = mulberry32((i + 1) * 7919 + k * 104729);
      // éclosion rapide avec léger rebond, puis la peinture sèche doucement
      const pop = clamp01(1 - Math.exp(-tau * 22) * Math.cos(tau * 30));
      const dry = 0.62 + 0.38 * Math.exp(-tau / 2.5);
      const alpha = escFade * dry;
      if (alpha <= 0.01) continue;
      const rot = ring.omega * tau; // collée à l'anneau qui tourne
      const base = ring.angles[k] + rot;
      const R = ring.radius;
      const inward = base + Math.PI;

      // halo lumineux sous la peinture (s'estompe)
      const hx = Math.cos(base) * R;
      const hy = Math.sin(base) * R;
      ctx.globalCompositeOperation = 'lighter';
      ctx.globalAlpha = (0.35 + 0.5 * Math.exp(-tau * 4)) * alpha;
      const gs = 120 + 120 * Math.exp(-tau * 5);
      ctx.drawImage(glow, hx - gs / 2, hy - gs / 2, gs, gs);
      ctx.globalAlpha = 1;
      ctx.globalCompositeOperation = 'source-over';

      // coulure le long de l'anneau
      const dir = rnd() < 0.5 ? -1 : 1;
      const smear = (0.09 + rnd() * 0.14) * pop;
      ctx.strokeStyle = rgba(paint, 0.9 * alpha);
      ctx.lineCap = 'round';
      ctx.lineWidth = 9 + rnd() * 5;
      ctx.beginPath();
      ctx.arc(0, 0, R + 1, Math.min(base, base + dir * smear), Math.max(base, base + dir * smear));
      ctx.stroke();

      // tache principale (forme irrégulière, pointes vers l'intérieur) + reflet « peinture fraîche »
      const mainR = (17 + rnd() * 7) * pop;
      const shape = splatShape(rnd, 1, Math.PI, 4 + Math.floor(rnd() * 3));
      ctx.fillStyle = rgba(deep, alpha);
      fillShape(ctx, shape, hx, hy, inward, mainR * 1.06);
      ctx.fillStyle = rgba(paint, alpha);
      fillShape(ctx, shape, hx, hy, inward, mainR);
      ctx.fillStyle = rgba(COLORS.white, 0.55 * alpha * Math.exp(-tau * 0.8));
      ctx.beginPath();
      ctx.arc(hx - mainR * 0.25, hy - mainR * 0.3, mainR * 0.18, 0, TAU);
      ctx.fill();

      // taches satellites autour
      const sats = 7 + Math.floor(rnd() * 5);
      for (let b = 0; b < sats; b++) {
        const da = (rnd() - 0.5) * 0.4;
        const dr = -rnd() * 46 + 10;
        const a = base + da;
        const x = Math.cos(a) * (R + dr);
        const y = Math.sin(a) * (R + dr);
        const rr = (3 + rnd() * 7) * pop;
        const sh = splatShape(rnd, 1, rnd() * TAU, 1 + Math.floor(rnd() * 2));
        ctx.fillStyle = rgba(paint, alpha * 0.95);
        fillShape(ctx, sh, x, y, rnd() * TAU, rr);
      }

      // gouttes projetées vers l'intérieur : s'étirent en vol puis se posent (monde fixe)
      if (tau < DROP_LIFE) {
        const nx = Math.cos(ring.angles[k]);
        const ny = Math.sin(ring.angles[k]);
        const drops = 14 + Math.floor(rnd() * 8);
        const fadeD = Math.pow(1 - tau / DROP_LIFE, 1.2) * escFade;
        const kk = (1 - Math.exp(-5 * tau)) / 5;
        const kPrev = (1 - Math.exp(-5 * Math.max(0, tau - 0.045))) / 5;
        ctx.lineCap = 'round';
        for (let q = 0; q < drops; q++) {
          const spread = (rnd() - 0.5) * 2.2;
          const c = Math.cos(spread);
          const sn = Math.sin(spread);
          const sp = 140 + rnd() * 420;
          const vx = (-nx * c + ny * sn) * sp;
          const vy = (-ny * c - nx * sn) * sp;
          const x0 = nx * (R - 6);
          const y0 = ny * (R - 6);
          const x = x0 + vx * kk;
          const y = y0 + vy * kk;
          const rad = 2.4 + rnd() * 4.4;
          const color = rgba(mix(paint, COLORS.white, 0.3 * Math.exp(-tau * 4)), fadeD);
          // traînée de vol (disparaît quand la goutte s'arrête)
          const speedNow = Math.exp(-5 * tau);
          if (speedNow > 0.08) {
            ctx.strokeStyle = color;
            ctx.lineWidth = rad * 1.6;
            ctx.beginPath();
            ctx.moveTo(x0 + vx * kPrev, y0 + vy * kPrev);
            ctx.lineTo(x, y);
            ctx.stroke();
          }
          ctx.fillStyle = color;
          ctx.beginPath();
          ctx.arc(x, y, rad, 0, TAU);
          ctx.fill();
        }
      }
    }
  });
};
