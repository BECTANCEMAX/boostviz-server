// Remplace le module « remotion » dans le navigateur : seules interpolate() et Easing.bezier()
// sont utilisées par le moteur de dessin partagé (draw.ts, rhythm.ts, theme.ts).
type Opts = {
  easing?: (t: number) => number;
  extrapolateLeft?: 'clamp' | 'extend' | 'identity';
  extrapolateRight?: 'clamp' | 'extend' | 'identity';
};

export const interpolate = (input: number, inR: number[], outR: number[], opts: Opts = {}): number => {
  let i = 1;
  while (i < inR.length - 1 && input > inR[i]) i++;
  const a = inR[i - 1];
  const b = inR[i];
  let t = b === a ? 0 : (input - a) / (b - a);
  if (t < 0 && opts.extrapolateLeft === 'clamp') t = 0;
  if (t > 1 && opts.extrapolateRight === 'clamp') t = 1;
  if (opts.easing && t >= 0 && t <= 1) t = opts.easing(t);
  return outR[i - 1] + (outR[i] - outR[i - 1]) * t;
};

// courbe de Bézier cubique (même définition que CSS cubic-bezier)
const bezier = (x1: number, y1: number, x2: number, y2: number) => {
  const cx = 3 * x1;
  const bx = 3 * (x2 - x1) - cx;
  const ax = 1 - cx - bx;
  const cy = 3 * y1;
  const by = 3 * (y2 - y1) - cy;
  const ay = 1 - cy - by;
  const sx = (t: number) => ((ax * t + bx) * t + cx) * t;
  const sy = (t: number) => ((ay * t + by) * t + cy) * t;
  const dsx = (t: number) => (3 * ax * t + 2 * bx) * t + cx;
  return (x: number) => {
    if (x <= 0) return 0;
    if (x >= 1) return 1;
    let t = x;
    for (let k = 0; k < 8; k++) {
      const e = sx(t) - x;
      const d = dsx(t);
      if (Math.abs(e) < 1e-6 || Math.abs(d) < 1e-6) break;
      t -= e / d;
    }
    t = Math.max(0, Math.min(1, t));
    return sy(t);
  };
};

export const Easing = {bezier, linear: (t: number) => t};
export const staticFile = (p: string) => '/' + p;
