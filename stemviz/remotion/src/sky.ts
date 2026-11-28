// Ciel étoilé + quart de lune en bas de l'écran. Couche statique pré-rendue une fois,
// puis étoiles scintillantes et halo de lune animés à chaque image (déterministe).
import {COLORS, mix, rgba, type RGB} from './theme';

const TAU = Math.PI * 2;

export const mulberry32 = (a: number) => () => {
  a |= 0;
  a = (a + 0x6d2b79f5) | 0;
  let r = Math.imul(a ^ (a >>> 15), 1 | a);
  r = (r + Math.imul(r ^ (r >>> 7), 61 | r)) ^ r;
  return ((r ^ (r >>> 14)) >>> 0) / 4294967296;
};

type Star = {x: number; y: number; r: number; a: number; c: RGB; sp: number; ph: number; flare: boolean};
type Sky = {stars: HTMLCanvasElement; moon: HTMLCanvasElement; twinkle: Star[]; key: string; moonY: number; moonR: number};
let cache: Sky | null = null;

const STAR_TINTS: RGB[] = [
  [255, 255, 255],
  [205, 222, 255],
  [255, 236, 214],
  [222, 210, 255],
];

// géométrie de la lune : un quart du diamètre dépasse en bas
export const moonGeom = (W: number, H: number) => {
  const S = W / 1080;
  const R = 660 * S;
  const cap = R * 2 * 0.25;
  return {cx: W / 2, cy: H + R - cap, R, top: H - cap};
};

const buildStars = (W: number, H: number, accent: RGB, seed: number, density: number) => {
  const S = W / 1080;
  const cv = document.createElement('canvas');
  cv.width = W;
  cv.height = H + Math.round(120 * S);
  const g = cv.getContext('2d')!;
  const rnd = mulberry32(seed);
  // nébuleuse douce (bande diagonale)
  const blobs: [number, number, number, RGB, number][] = [
    [0.18, 0.22, 520, [70, 90, 190], 0.07],
    [0.72, 0.36, 600, mix(accent, [120, 80, 200], 0.5), 0.06],
    [0.4, 0.58, 480, [40, 110, 170], 0.05],
    [0.9, 0.08, 420, [140, 70, 170], 0.05],
  ];
  for (const [bx, by, br, c, al] of blobs) {
    const x = bx * W;
    const y = by * H;
    const grd = g.createRadialGradient(x, y, 0, x, y, br * S);
    grd.addColorStop(0, rgba(c, al));
    grd.addColorStop(0.5, rgba(c, al * 0.45));
    grd.addColorStop(1, rgba(c, 0));
    g.fillStyle = grd;
    g.fillRect(0, 0, cv.width, cv.height);
  }
  // poussière d'étoiles
  const twinkle: Star[] = [];
  const count = Math.round(1100 * density);
  for (let i = 0; i < count; i++) {
    const x = rnd() * W;
    const y = rnd() * cv.height;
    const big = rnd();
    const r = (big > 0.985 ? 1.6 + rnd() * 1.1 : big > 0.9 ? 1.0 + rnd() * 0.6 : 0.45 + rnd() * 0.55) * S;
    const a = 0.25 + rnd() * 0.65;
    const c = STAR_TINTS[Math.floor(rnd() * STAR_TINTS.length)];
    if (big > 0.93) {
      twinkle.push({x, y, r, a, c, sp: 1.2 + rnd() * 3, ph: rnd() * TAU, flare: big > 0.985});
      continue;
    }
    g.fillStyle = rgba(c, a);
    g.beginPath();
    g.arc(x, y, r, 0, TAU);
    g.fill();
  }
  return {cv, twinkle};
};

const buildMoon = (W: number, H: number, seed: number) => {
  const {R} = moonGeom(W, H);
  const pad = Math.round(R * 0.5);
  const size = Math.round(R * 2 + pad * 2);
  const cv = document.createElement('canvas');
  cv.width = cv.height = size;
  const g = cv.getContext('2d')!;
  const c = size / 2;
  const rnd = mulberry32(seed + 17);

  // halo atmosphérique
  const halo = g.createRadialGradient(c, c, R * 0.95, c, c, R + pad);
  halo.addColorStop(0, 'rgba(190,206,240,0.16)');
  halo.addColorStop(0.35, 'rgba(160,180,230,0.07)');
  halo.addColorStop(1, 'rgba(120,140,200,0)');
  g.fillStyle = halo;
  g.fillRect(0, 0, size, size);

  g.save();
  g.beginPath();
  g.arc(c, c, R, 0, TAU);
  g.clip();
  // disque, éclairé depuis le haut-gauche (volontairement tamisé : ne vole pas la vedette)
  const base = g.createRadialGradient(c - R * 0.35, c - R * 0.5, R * 0.1, c, c, R * 1.05);
  base.addColorStop(0, '#D9D6CE');
  base.addColorStop(0.55, '#A9A69F');
  base.addColorStop(1, '#6E6C68');
  g.fillStyle = base;
  g.fillRect(0, 0, size, size);
  // marbrures des hauts plateaux
  for (let i = 0; i < 160; i++) {
    const a = -Math.PI / 2 + (rnd() - 0.5) * 2.4;
    const dist = R * Math.sqrt(rnd());
    const x = c + Math.cos(a) * dist;
    const y = c + Math.sin(a) * dist;
    const r = R * (0.03 + rnd() * 0.1);
    const light = rnd() < 0.45;
    const m = g.createRadialGradient(x, y, 0, x, y, r);
    m.addColorStop(0, light ? 'rgba(255,255,250,0.07)' : 'rgba(40,40,45,0.08)');
    m.addColorStop(1, 'rgba(0,0,0,0)');
    g.fillStyle = m;
    g.fillRect(x - r, y - r, r * 2, r * 2);
  }
  // mers lunaires (grandes taches sombres aux bords flous)
  for (let i = 0; i < 7; i++) {
    const a = -Math.PI / 2 + (rnd() - 0.5) * 1.8;
    const dist = R * (0.1 + rnd() * 0.7);
    const x = c + Math.cos(a) * dist;
    const y = c + Math.sin(a) * dist;
    const r = R * (0.14 + rnd() * 0.24);
    const m = g.createRadialGradient(x, y, 0, x, y, r);
    m.addColorStop(0, 'rgba(70,72,80,0.42)');
    m.addColorStop(0.55, 'rgba(78,80,88,0.24)');
    m.addColorStop(1, 'rgba(90,90,95,0)');
    g.fillStyle = m;
    g.fillRect(x - r, y - r, r * 2, r * 2);
  }
  // cratères : surtout petits, ombre douce + rebord éclairé discret
  for (let i = 0; i < 140; i++) {
    const a = -Math.PI / 2 + (rnd() - 0.5) * 2.2;
    const dist = R * Math.sqrt(rnd()) * 0.97;
    const x = c + Math.cos(a) * dist;
    const y = c + Math.sin(a) * dist;
    const r = R * (0.004 + Math.pow(rnd(), 4) * 0.05);
    const cr = g.createRadialGradient(x + r * 0.2, y + r * 0.2, 0, x, y, r * 1.15);
    cr.addColorStop(0, 'rgba(30,30,32,0.22)');
    cr.addColorStop(0.7, 'rgba(30,30,32,0.12)');
    cr.addColorStop(0.88, 'rgba(255,255,248,0.10)');
    cr.addColorStop(1, 'rgba(255,255,248,0)');
    g.fillStyle = cr;
    g.beginPath();
    g.arc(x, y, r * 1.15, 0, TAU);
    g.fill();
  }
  // grain de surface
  for (let i = 0; i < 6000; i++) {
    const x = c + (rnd() - 0.5) * 2 * R;
    const y = c - R + rnd() * R * 0.9;
    g.fillStyle = rnd() < 0.5 ? 'rgba(0,0,0,0.07)' : 'rgba(255,255,255,0.05)';
    g.fillRect(x, y, 1.3, 1.3);
  }
  // assombrissement du bord
  const limb = g.createRadialGradient(c, c, R * 0.6, c, c, R);
  limb.addColorStop(0, 'rgba(0,0,0,0)');
  limb.addColorStop(0.85, 'rgba(0,0,0,0.18)');
  limb.addColorStop(1, 'rgba(0,0,0,0.45)');
  g.fillStyle = limb;
  g.fillRect(0, 0, size, size);
  g.restore();
  return cv;
};

export const drawSky = (
  ctx: CanvasRenderingContext2D,
  W: number,
  H: number,
  t: number,
  accent: RGB,
  seed: number,
  energy: number, // 0..1 : niveau/beat → scintillement et halo de lune
  flash: number,
  density = 1, // multiplicateur du nombre d'étoiles (template 2 : plus d'étoiles)
) => {
  const key = `${W}x${H}-${accent.join(',')}-${seed}-${density}`;
  if (!cache || cache.key !== key) {
    const {cv, twinkle} = buildStars(W, H, accent, seed, density);
    const g = moonGeom(W, H);
    cache = {stars: cv, moon: buildMoon(W, H, seed), twinkle, key, moonY: g.cy, moonR: g.R};
  }
  const S = W / 1080;
  // lente dérive des étoiles vers le haut
  const drift = (t * 4 * S) % (120 * S);
  ctx.drawImage(cache.stars, 0, -drift);
  // étoiles brillantes qui scintillent
  for (const s of cache.twinkle) {
    const y = s.y - drift;
    if (y < -10 || y > H + 10) continue;
    const tw = 0.55 + 0.45 * Math.sin(t * s.sp + s.ph);
    const al = Math.min(1, s.a * tw * (1 + 0.6 * energy + 0.5 * flash));
    ctx.fillStyle = rgba(s.c, al);
    ctx.beginPath();
    ctx.arc(s.x, y, s.r * (0.9 + 0.3 * tw), 0, TAU);
    ctx.fill();
    if (s.flare) {
      const L = (7 + 9 * tw) * S;
      ctx.strokeStyle = rgba(s.c, al * 0.55);
      ctx.lineWidth = 0.9 * S;
      ctx.beginPath();
      ctx.moveTo(s.x - L, y);
      ctx.lineTo(s.x + L, y);
      ctx.moveTo(s.x, y - L);
      ctx.lineTo(s.x, y + L);
      ctx.stroke();
    }
  }
  // lune : monte très légèrement pendant la vidéo
  const rise = Math.min(1, t / 34) * 26 * S;
  const m = cache.moon;
  const mx = W / 2 - m.width / 2;
  const my = cache.moonY - rise - m.height / 2;
  ctx.drawImage(m, mx, my);
  // halo qui respire avec la musique
  const glowA = 0.08 + 0.1 * energy + 0.15 * flash;
  const R = cache.moonR;
  const gr = ctx.createRadialGradient(W / 2, cache.moonY - rise, R * 0.98, W / 2, cache.moonY - rise, R * 1.35);
  gr.addColorStop(0, rgba(mix([210, 222, 245], COLORS.white, 0.3), glowA));
  gr.addColorStop(1, 'rgba(180,200,240,0)');
  ctx.fillStyle = gr;
  ctx.fillRect(0, H - R * 0.9, W, R * 0.9);
};
