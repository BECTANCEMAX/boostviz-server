// Thème unique du projet : couleurs, typo, timings, courbes.
import {Easing} from 'remotion';

export const FONT = 'Inter, "Helvetica Neue", Arial, sans-serif';

export const COLORS = {
  bg: '#050404',
  bgCenter: '#000000',
  ringIdle: [150, 146, 146] as const, // anneaux pas encore actifs
  white: [255, 255, 255] as const,
  counter: '#8C8686',
  tagText: '#1B1414',
  sub: '#9A9393',
};

export const TIMING = {
  activate: 0.38, // s — passage gris → actif d'un anneau
  flash: 0.1, // s — constante de décroissance du flash d'éclatement
  tagPop: 0.28, // s — disparition de l'étiquette de l'anneau éclaté
  trail: 0.2, // s — longueur de la traînée de la balle
  vizIntro: 0.55, // s — apparition du visualiseur radial
  ctaDelay: 2.4, // s après le drop
  fadeIn: 0.12,
};

export const EASE = {
  out: Easing.bezier(0.16, 1, 0.3, 1),
  inOut: Easing.bezier(0.65, 0, 0.35, 1),
  in: Easing.bezier(0.7, 0, 0.84, 0),
};

export type RGB = readonly [number, number, number];

export const hexToRgb = (hex: string): RGB => {
  const h = hex.replace('#', '');
  const v = h.length === 3 ? h.split('').map((c) => c + c).join('') : h;
  return [parseInt(v.slice(0, 2), 16), parseInt(v.slice(2, 4), 16), parseInt(v.slice(4, 6), 16)];
};

export const mix = (a: RGB, b: RGB, t: number): RGB => [
  a[0] + (b[0] - a[0]) * t,
  a[1] + (b[1] - a[1]) * t,
  a[2] + (b[2] - a[2]) * t,
];

export const rgba = (c: RGB, a: number) =>
  `rgba(${Math.round(c[0])},${Math.round(c[1])},${Math.round(c[2])},${Math.max(0, Math.min(1, a)).toFixed(3)})`;
