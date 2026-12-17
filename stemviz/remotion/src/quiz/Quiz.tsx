// Template 3 — QUIZ « devine le son » : extrait + 4 choix + compte à rebours, puis réponse.
import '@fontsource/inter/600.css';
import '@fontsource/inter/800.css';
import '@fontsource/inter/900.css';
import React, {useEffect, useLayoutEffect, useRef, useState} from 'react';
import {
  AbsoluteFill,
  Html5Audio,
  Img,
  OffthreadVideo,
  Sequence,
  continueRender,
  delayRender,
  interpolate,
  spring,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from 'remotion';
import {resolveJob} from '../data';
import {drawSky} from '../sky';
import {EASE, FONT, hexToRgb, mix, rgba, type RGB} from '../theme';
import type {Props} from '../types';

type Round = {
  title: string;
  choices: string[];
  answer: number;
  start: number;
  reveal: number;
  end: number;
  cover: string | null;
  clip: string | null;
  accent: string;
  thumbs?: (string | null)[];
};
type QuizData = {
  job: string;
  fps: number;
  width: number;
  height: number;
  durationInFrames: number;
  artist: string;
  heading: string;
  rounds: Round[];
  outroStart: number;
  listenFrames: number;
  seed: number;
  features: {spec: number[][]; level: number[]; kick: number[]};
};

const GREEN: RGB = [51, 227, 122];
const RED: RGB = [255, 77, 94];
const TAU = Math.PI * 2;
const CY = 690; // centre du visualiseur
const CARD_TOP = 1058;
const CARD_H = 118;
const CARD_GAP = 18;

const clamp = {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'} as const;

const useQuizData = (jobProp: string) => {
  const [data, setData] = useState<QuizData | null>(null);
  const [handle] = useState(() => delayRender('Chargement data.json (quiz)'));
  useEffect(() => {
    (async () => {
      const job = await resolveJob(jobProp);
      const d = (await (await fetch(staticFile(`jobs/${job}/data.json`))).json()) as QuizData;
      await Promise.all([
        document.fonts.load('900 100px Inter'),
        document.fonts.load('800 30px Inter'),
        document.fonts.load('600 30px Inter'),
      ]);
      setData(d);
      continueRender(handle);
    })();
  }, [jobProp, handle]);
  return data;
};

const roundAt = (d: QuizData, frame: number) => {
  for (let i = d.rounds.length - 1; i >= 0; i--) if (frame >= d.rounds[i].start) return i;
  return 0;
};

const feat = (d: QuizData, frame: number) => {
  const f = Math.max(0, Math.min(frame, d.features.level.length - 1));
  return {spec: d.features.spec[f], level: d.features.level[f] / 100, kick: d.features.kick[f] / 100};
};

// ── Fond : ciel étoilé + lune (comme les autres templates) ─────────────────
const Sky: React.FC<{d: QuizData}> = ({d}) => {
  const frame = useCurrentFrame();
  const ref = useRef<HTMLCanvasElement>(null);
  useLayoutEffect(() => {
    const ctx = ref.current?.getContext('2d', {alpha: false});
    if (!ctx) return;
    const r = d.rounds[roundAt(d, frame)];
    const {level, kick} = feat(d, frame);
    const flash = Math.exp(-Math.max(0, frame - r.reveal) / (0.12 * d.fps)) * (frame >= r.reveal ? 1 : 0);
    ctx.fillStyle = '#04030A';
    ctx.fillRect(0, 0, d.width, d.height);
    drawSky(ctx, d.width, d.height, frame / d.fps, hexToRgb(r.accent), d.seed, Math.min(1, 0.5 * level + 0.5 * kick), flash, 1.4);
  }, [d, frame]);
  return <canvas ref={ref} width={d.width} height={d.height} style={{position: 'absolute', inset: 0}} />;
};

// ── Clip de la bonne réponse, en transparence, seulement après la réponse ──
const Clips: React.FC<{d: QuizData}> = ({d}) => (
  <>
    {d.rounds.map((r, i) =>
      r.clip ? (
        <Sequence key={i} from={r.reveal} durationInFrames={(i === d.rounds.length - 1 ? d.durationInFrames : r.end) - r.reveal}>
          <ClipLayer d={d} src={r.clip} last={i === d.rounds.length - 1} />
        </Sequence>
      ) : null,
    )}
  </>
);

const ClipLayer: React.FC<{d: QuizData; src: string; last: boolean}> = ({d, src, last}) => {
  const frame = useCurrentFrame();
  const {durationInFrames} = useVideoConfig();
  const fin = interpolate(frame, [0, 0.25 * d.fps], [0, 1], clamp);
  const fout = interpolate(frame, [durationInFrames - (last ? 0.9 : 0.2) * d.fps, durationInFrames], [1, 0], clamp);
  const mask = 'linear-gradient(to bottom, rgba(0,0,0,0.6) 0%, black 12%, black 60%, transparent 80%)';
  return (
    <AbsoluteFill style={{opacity: 0.5 * fin * fout, mixBlendMode: 'screen', WebkitMaskImage: mask, maskImage: mask}}>
      <OffthreadVideo src={staticFile(`jobs/${d.job}/${src}`)} muted style={{width: '100%', height: '100%', objectFit: 'cover'}} />
    </AbsoluteFill>
  );
};

// ── Visualiseur : anneaux, particules en orbite, barres radiales, compte à rebours ──
const Viz: React.FC<{d: QuizData}> = ({d}) => {
  const frame = useCurrentFrame();
  const ref = useRef<HTMLCanvasElement>(null);
  useLayoutEffect(() => {
    const ctx = ref.current?.getContext('2d');
    if (!ctx) return;
    const W = d.width;
    const S = W / 1080;
    ctx.clearRect(0, 0, W, d.height);
    const i = roundAt(d, frame);
    const r = d.rounds[i];
    const t = frame / d.fps;
    const {spec, level, kick} = feat(d, frame);
    const acc = hexToRgb(r.accent);
    const outro = interpolate(frame, [d.outroStart, d.outroStart + 0.5 * d.fps], [0, 1], {...clamp, easing: EASE.inOut});
    const revealed = frame >= r.reveal;
    const rv = revealed ? spring({frame: frame - r.reveal, fps: d.fps, config: {damping: 13, stiffness: 170}}) : 0;
    const col = revealed ? mix(acc, GREEN, rv) : acc;
    const cx = W / 2;
    const cy = (CY + 30 * outro) * S;
    const enter = spring({frame: frame - r.start, fps: d.fps, config: {damping: 15, stiffness: 140}});
    const scale = (i === 0 ? Math.min(1, frame / (0.25 * d.fps)) * 0.15 + 0.85 : 0.88 + 0.12 * enter) * (1 + 0.03 * kick);

    ctx.save();
    ctx.translate(cx, cy);
    ctx.scale(scale, scale);

    // halo
    const halo = ctx.createRadialGradient(0, 0, 120 * S, 0, 0, 470 * S);
    halo.addColorStop(0, rgba(col, 0.16 + 0.12 * kick));
    halo.addColorStop(1, rgba(col, 0));
    ctx.fillStyle = halo;
    ctx.beginPath();
    ctx.arc(0, 0, 470 * S, 0, TAU);
    ctx.fill();

    // anneaux décoratifs + particules en orbite (vitesse = énergie)
    const rings = [282, 322, 362];
    rings.forEach((R, k) => {
      ctx.strokeStyle = rgba(mix(col, [255, 255, 255], 0.5), 0.1 + 0.05 * k + 0.12 * level);
      ctx.lineWidth = (k === 1 ? 2.4 : 1.4) * S;
      ctx.beginPath();
      ctx.arc(0, 0, R * S, 0, TAU);
      ctx.stroke();
      const nDots = 3 + k;
      for (let j = 0; j < nDots; j++) {
        const a = (k % 2 ? -1 : 1) * t * (0.6 + 0.25 * k + 0.8 * level) + (j / nDots) * TAU + k;
        const x = Math.cos(a) * R * S;
        const y = Math.sin(a) * R * S;
        const g = ctx.createRadialGradient(x, y, 0, x, y, 16 * S);
        g.addColorStop(0, rgba([255, 255, 255], 0.95));
        g.addColorStop(0.25, rgba(col, 0.8));
        g.addColorStop(1, rgba(col, 0));
        ctx.fillStyle = g;
        ctx.beginPath();
        ctx.arc(x, y, 16 * S * (1 + 0.5 * kick), 0, TAU);
        ctx.fill();
      }
    });

    // barres radiales (spectre en miroir)
    const n = spec.length;
    const bars = n * 2;
    const R0 = 200 * S;
    for (let b = 0; b < bars; b++) {
      const band = b < n ? b : bars - 1 - b;
      const v = spec[band] / 100;
      const len = (6 + 92 * v * (0.75 + 0.5 * level)) * S;
      const a = (b / bars) * TAU - Math.PI / 2;
      const c = mix(col, [255, 255, 255], Math.min(1, v * 0.45));
      ctx.strokeStyle = rgba(c, 0.35 + 0.6 * v);
      ctx.lineWidth = 5.2 * S;
      ctx.lineCap = 'round';
      ctx.beginPath();
      ctx.moveTo(Math.cos(a) * R0, Math.sin(a) * R0);
      ctx.lineTo(Math.cos(a) * (R0 + len), Math.sin(a) * (R0 + len));
      ctx.stroke();
    }

    // compte à rebours : arc qui se vide pendant l'écoute, plein (vert) à la réponse
    const RC = 172 * S;
    ctx.lineWidth = 10 * S;
    ctx.strokeStyle = 'rgba(255,255,255,0.1)';
    ctx.beginPath();
    ctx.arc(0, 0, RC, 0, TAU);
    ctx.stroke();
    let frac: number;
    let arcCol: RGB;
    if (!revealed) {
      frac = 1 - (frame - r.start) / d.listenFrames;
      const hurry = interpolate(frac, [0.15, 0.4], [1, 0], clamp);
      arcCol = mix(acc, RED, hurry);
    } else {
      frac = Math.min(1, rv);
      arcCol = GREEN;
    }
    if (outro > 0) frac *= 1 - outro;
    ctx.strokeStyle = rgba(arcCol, 1);
    ctx.shadowColor = rgba(arcCol, 0.8);
    ctx.shadowBlur = 18 * S;
    ctx.beginPath();
    ctx.arc(0, 0, RC, -Math.PI / 2, -Math.PI / 2 + TAU * Math.max(0, frac));
    ctx.stroke();
    ctx.shadowBlur = 0;

    // disque central
    ctx.fillStyle = '#06050B';
    ctx.beginPath();
    ctx.arc(0, 0, 150 * S, 0, TAU);
    ctx.fill();
    ctx.strokeStyle = rgba(col, 0.55 + 0.4 * kick);
    ctx.lineWidth = 3 * S;
    ctx.stroke();
    ctx.restore();

    // éclair de la réponse
    if (revealed) {
      const fl = Math.exp(-(frame - r.reveal) / (0.14 * d.fps));
      const g = ctx.createRadialGradient(cx, cy, 0, cx, cy, 700 * S);
      g.addColorStop(0, rgba(GREEN, 0.35 * fl));
      g.addColorStop(1, rgba(GREEN, 0));
      ctx.fillStyle = g;
      ctx.fillRect(0, 0, W, d.height);
    }
  }, [d, frame]);
  return <canvas ref={ref} width={d.width} height={d.height} style={{position: 'absolute', inset: 0}} />;
};

// ── Contenu du disque : chiffre du compte à rebours, puis pochette / ✓ ──
const Disc: React.FC<{d: QuizData}> = ({d}) => {
  const frame = useCurrentFrame();
  const S = d.width / 1080;
  const r = d.rounds[roundAt(d, frame)];
  if (frame >= d.outroStart) return null;
  const size = 290 * S;
  const top = CY * S - size / 2;
  const left = (d.width - size) / 2;
  if (frame < r.reveal) {
    const remain = (r.reveal - frame) / d.fps;
    const n = Math.ceil(remain - 1e-6);
    const since = Math.round((n - remain) * d.fps);
    const pop = spring({frame: since, fps: d.fps, config: {damping: 11, stiffness: 260, mass: 0.6}});
    const hurry = n <= 2;
    return (
      <AbsoluteFill style={{pointerEvents: 'none', fontFamily: FONT}}>
        <div
          style={{
            position: 'absolute', left, top, width: size, height: size, display: 'flex',
            alignItems: 'center', justifyContent: 'center', color: hurry ? rgba(RED, 1) : 'white',
            fontWeight: 900, fontSize: 150 * S, lineHeight: 1,
            transform: `scale(${interpolate(pop, [0, 1], [1.45, 1])})`,
            opacity: interpolate(pop, [0, 1], [0.2, 1]),
            textShadow: `0 0 ${24 * S}px ${hurry ? rgba(RED, 0.6) : rgba(hexToRgb(r.accent), 0.6)}`,
          }}
        >
          {n}
        </div>
      </AbsoluteFill>
    );
  }
  const s = spring({frame: frame - r.reveal, fps: d.fps, config: {damping: 12, stiffness: 170, mass: 0.7}});
  const inner = 280 * S;
  return (
    <AbsoluteFill style={{pointerEvents: 'none', fontFamily: FONT}}>
      <div
        style={{
          position: 'absolute', left: (d.width - inner) / 2, top: CY * S - inner / 2, width: inner, height: inner,
          borderRadius: '50%', overflow: 'hidden', display: 'flex', alignItems: 'center', justifyContent: 'center',
          transform: `scale(${interpolate(s, [0, 1], [0.4, 1])}) rotate(${interpolate(s, [0, 1], [-25, 0])}deg)`,
          opacity: Math.min(1, s * 1.6),
        }}
      >
        {r.cover ? (
          <Img src={staticFile(`jobs/${d.job}/${r.cover}`)} style={{width: '100%', height: '100%', objectFit: 'cover'}} />
        ) : (
          <div style={{color: rgba(GREEN, 1), fontWeight: 900, fontSize: 170 * S, lineHeight: 1, textShadow: `0 0 ${30 * S}px ${rgba(GREEN, 0.7)}`}}>✓</div>
        )}
      </div>
    </AbsoluteFill>
  );
};

// ── En-tête : artiste, « DEVINE LE SON », manche et progression ──
const Header: React.FC<{d: QuizData}> = ({d}) => {
  const frame = useCurrentFrame();
  const S = d.width / 1080;
  const i = roundAt(d, frame);
  const r = d.rounds[i];
  const acc = hexToRgb(r.accent);
  const intro = spring({frame, fps: d.fps, config: {damping: 14, stiffness: 150}});
  const {kick} = feat(d, frame);
  const since = frame - r.start;
  const pop = spring({frame: since, fps: d.fps, config: {damping: 13, stiffness: 220, mass: 0.6}});
  const outro = frame >= d.outroStart;
  return (
    <AbsoluteFill style={{pointerEvents: 'none', fontFamily: FONT, alignItems: 'center'}}>
      <div style={{position: 'absolute', top: 120 * S, textAlign: 'center', transform: `translateY(${(1 - intro) * -40 * S}px)`, opacity: intro}}>
        {d.artist ? (
          <div style={{color: rgba(acc, 1), fontWeight: 800, fontSize: 34 * S, letterSpacing: 10 * S, marginBottom: 8 * S}}>
            SPÉCIAL {d.artist.toUpperCase()}
          </div>
        ) : null}
        <div
          style={{
            color: 'white', fontWeight: 900, fontSize: 92 * S, letterSpacing: -2 * S, lineHeight: 1,
            transform: `scale(${1 + 0.02 * kick})`, textShadow: `0 0 ${26 * S}px ${rgba(acc, 0.45)}, 0 ${4 * S}px ${12 * S}px rgba(0,0,0,0.6)`,
          }}
        >
          {d.heading}
        </div>
      </div>
      {!outro && (
        <div style={{position: 'absolute', top: 268 * S, display: 'flex', alignItems: 'center', gap: 22 * S}}>
          <div
            style={{
              padding: `${8 * S}px ${22 * S}px`, borderRadius: 40 * S, background: rgba(acc, 0.16), border: `${2 * S}px solid ${rgba(acc, 0.7)}`,
              color: 'white', fontWeight: 800, fontSize: 30 * S, letterSpacing: 3 * S,
              transform: `scale(${interpolate(pop, [0, 1], [1.25, 1])})`,
            }}
          >
            SON {i + 1} / {d.rounds.length}
          </div>
          <div style={{display: 'flex', gap: 10 * S}}>
            {d.rounds.map((_, k) => {
              const done = k < i || (k === i && frame >= r.reveal);
              const cur = k === i;
              return (
                <div
                  key={k}
                  style={{
                    width: (cur ? 30 : 14) * S, height: 14 * S, borderRadius: 8 * S,
                    background: done ? rgba(GREEN, 1) : cur ? 'white' : 'rgba(255,255,255,0.22)',
                    boxShadow: done ? `0 0 ${10 * S}px ${rgba(GREEN, 0.7)}` : 'none',
                  }}
                />
              );
            })}
          </div>
        </div>
      )}
    </AbsoluteFill>
  );
};

// ── Les 4 réponses ──
const Cards: React.FC<{d: QuizData}> = ({d}) => {
  const frame = useCurrentFrame();
  const S = d.width / 1080;
  if (frame >= d.outroStart + 0.4 * d.fps) return null;
  const i = roundAt(d, frame);
  const r = d.rounds[i];
  const acc = hexToRgb(r.accent);
  const revealed = frame >= r.reveal;
  const rv = revealed ? spring({frame: frame - r.reveal, fps: d.fps, config: {damping: 11, stiffness: 200, mass: 0.6}}) : 0;
  const exitStart = i === d.rounds.length - 1 ? d.outroStart : r.end - 0.18 * d.fps;
  const exit = interpolate(frame, [exitStart, exitStart + 0.18 * d.fps], [0, 1], {...clamp, easing: EASE.in});
  const W = 880 * S;
  return (
    <AbsoluteFill style={{pointerEvents: 'none', fontFamily: FONT}}>
      {r.choices.map((c, k) => {
        const enter = spring({frame: frame - r.start - k * 3, fps: d.fps, config: {damping: 15, stiffness: 190, mass: 0.7}});
        const good = k === r.answer;
        const fill = revealed && good ? rgba(GREEN, 0.9 * rv) : 'rgba(255,255,255,0.07)';
        const border = revealed ? (good ? rgba(GREEN, 1) : rgba(RED, 0.5 * rv)) : 'rgba(255,255,255,0.2)';
        const op = revealed && !good ? 1 - 0.6 * rv : 1;
        const sc = revealed && good ? 1 + 0.05 * rv : 1;
        const x = (1 - enter) * 700 * S + exit * (k % 2 ? 1 : -1) * 900 * S;
        return (
          <div
            key={`${i}-${k}`}
            style={{
              position: 'absolute', left: (d.width - W) / 2, top: (CARD_TOP + k * (CARD_H + CARD_GAP)) * S, width: W, height: CARD_H * S,
              borderRadius: 26 * S, background: fill, border: `${3 * S}px solid ${border}`, display: 'flex', alignItems: 'center',
              transform: `translateX(${x}px) scale(${sc})`, opacity: op * Math.min(1, enter * 1.3),
              boxShadow: revealed && good ? `0 0 ${40 * S}px ${rgba(GREEN, 0.6 * rv)}` : `0 ${6 * S}px ${20 * S}px rgba(0,0,0,0.35)`,
              backdropFilter: 'blur(6px)',
            }}
          >
            <div
              style={{
                position: 'relative', width: 102 * S, height: 102 * S, marginLeft: 6 * S, marginRight: 24 * S, borderRadius: 20 * S,
                flexShrink: 0, overflow: 'hidden', background: rgba(acc, 0.22),
                border: `${2.5 * S}px solid ${revealed && good ? 'white' : rgba(acc, 0.75)}`,
                display: 'flex', alignItems: 'center', justifyContent: 'center', color: 'white', fontWeight: 900, fontSize: 32 * S,
              }}
            >
              {r.thumbs?.[k] ? (
                <Img src={staticFile(`jobs/${d.job}/${r.thumbs[k]}`)} style={{width: '100%', height: '100%', objectFit: 'cover'}} />
              ) : (
                'ABCD'[k]
              )}
              {revealed && good ? (
                <div
                  style={{
                    position: 'absolute', inset: 0, display: 'flex', alignItems: 'center', justifyContent: 'center',
                    background: rgba(GREEN, 0.55 * rv), color: 'white', fontSize: 46 * S, fontWeight: 900, opacity: rv,
                  }}
                >
                  ✓
                </div>
              ) : null}
            </div>
            <div style={{color: 'white', fontWeight: 900, fontSize: (c.length > 16 ? 40 : 46) * S, letterSpacing: -0.5 * S, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis'}}>
              {c.toUpperCase()}
            </div>
          </div>
        );
      })}
    </AbsoluteFill>
  );
};

// ── Fin : « T'AS EU COMBIEN ? » ──
const Outro: React.FC<{d: QuizData}> = ({d}) => {
  const frame = useCurrentFrame();
  const S = d.width / 1080;
  if (frame < d.outroStart) return null;
  const f = frame - d.outroStart;
  const s1 = spring({frame: f - 0.2 * d.fps, fps: d.fps, config: {damping: 12, stiffness: 170}});
  const s2 = spring({frame: f - 0.45 * d.fps, fps: d.fps, config: {damping: 14, stiffness: 160}});
  const s3 = spring({frame: f - 0.8 * d.fps, fps: d.fps, config: {damping: 14, stiffness: 160}});
  const {kick} = feat(d, frame);
  const acc = hexToRgb(d.rounds[d.rounds.length - 1].accent);
  const n = d.rounds.length;
  return (
    <AbsoluteFill style={{pointerEvents: 'none', fontFamily: FONT, alignItems: 'center'}}>
      <div style={{position: 'absolute', top: (CY + 30) * S, transform: `translateY(-50%) scale(${interpolate(s1, [0, 1], [0.3, 1]) * (1 + 0.04 * kick)})`, opacity: s1, textAlign: 'center'}}>
        <div style={{color: 'white', fontWeight: 900, fontSize: 120 * S, lineHeight: 1}}>?/{n}</div>
      </div>
      <div style={{position: 'absolute', top: 1090 * S, textAlign: 'center', opacity: s2, transform: `translateY(${(1 - s2) * 40 * S}px)`}}>
        <div style={{color: 'white', fontWeight: 900, fontSize: 84 * S, lineHeight: 1.05, letterSpacing: -1.5 * S}}>T'AS EU COMBIEN ?</div>
        <div style={{color: rgba(acc, 1), fontWeight: 800, fontSize: 38 * S, letterSpacing: 4 * S, marginTop: 18 * S}}>DIS-LE EN COMMENTAIRE</div>
      </div>
      <div style={{position: 'absolute', top: 1400 * S, textAlign: 'center', opacity: s3, transform: `translateY(${(1 - s3) * 30 * S}px)`}}>
        <div style={{color: 'rgba(255,255,255,0.85)', fontWeight: 800, fontSize: 32 * S, letterSpacing: 2 * S}}>ABONNE-TOI POUR LE PROCHAIN QUIZ</div>
      </div>
    </AbsoluteFill>
  );
};

const Fades: React.FC<{d: QuizData}> = ({d}) => {
  const frame = useCurrentFrame();
  const fadeIn = interpolate(frame, [0, 0.12 * d.fps], [1, 0], clamp);
  const fadeOut = interpolate(frame, [d.durationInFrames - 0.6 * d.fps, d.durationInFrames - 1], [0, 1], clamp);
  // petit flash blanc à chaque nouvelle manche
  let flash = 0;
  for (const r of d.rounds.slice(1)) {
    const f = frame - r.start;
    if (f >= 0 && f < 0.3 * d.fps) flash = Math.max(flash, 0.35 * Math.exp(-f / (0.06 * d.fps)));
  }
  return (
    <>
      {flash > 0.01 && <AbsoluteFill style={{backgroundColor: `rgba(255,255,255,${flash})`}} />}
      {Math.max(fadeIn, fadeOut) > 0 && <AbsoluteFill style={{backgroundColor: `rgba(0,0,0,${Math.max(fadeIn, fadeOut)})`}} />}
    </>
  );
};

export const Quiz: React.FC<Props> = ({job}) => {
  const d = useQuizData(job);
  if (!d) return <AbsoluteFill style={{backgroundColor: '#04030A'}} />;
  return (
    <AbsoluteFill style={{backgroundColor: '#04030A'}}>
      <Html5Audio src={staticFile(`jobs/${d.job}/audio.wav`)} />
      <Sky d={d} />
      <Clips d={d} />
      <Viz d={d} />
      <Disc d={d} />
      <Header d={d} />
      <Cards d={d} />
      <Outro d={d} />
      <Fades d={d} />
    </AbsoluteFill>
  );
};
