import '@fontsource/inter/800.css';
import '@fontsource/inter/900.css';
import React, {useEffect, useLayoutEffect, useRef, useState} from 'react';
import {
  AbsoluteFill,
  Html5Audio,
  Img,
  continueRender,
  delayRender,
  interpolate,
  spring,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from 'remotion';
import {loadData, resolveJob} from '../data';
import {EASE, FONT, hexToRgb, rgba} from '../theme';
import type {Props} from '../types';
import {breakerState, drawBreaker} from './drawBreaker';
import type {BreakerData} from './types';

const useBreakerData = (jobProp: string) => {
  const [data, setData] = useState<BreakerData | null>(null);
  const [handle] = useState(() => delayRender('Chargement data.json (breaker)'));
  useEffect(() => {
    (async () => {
      const job = await resolveJob(jobProp);
      const d = (await loadData(job)) as unknown as BreakerData;
      await Promise.all([document.fonts.load('900 100px Inter'), document.fonts.load('800 30px Inter')]);
      setData(d);
      continueRender(handle);
    })();
  }, [jobProp, handle]);
  return data;
};

const Canvas: React.FC<{data: BreakerData}> = ({data}) => {
  const frame = useCurrentFrame();
  const ref = useRef<HTMLCanvasElement>(null);
  useLayoutEffect(() => {
    const ctx = ref.current?.getContext('2d', {alpha: false});
    if (ctx) drawBreaker(ctx, data, frame);
  }, [data, frame]);
  return <canvas ref={ref} width={data.width} height={data.height} style={{position: 'absolute', inset: 0}} />;
};

// Compteur central : pulse à chaque anneau détruit et sur la grosse caisse
const Counter: React.FC<{data: BreakerData}> = ({data}) => {
  const frame = useCurrentFrame();
  const {fps, width} = useVideoConfig();
  const S = width / 1080;
  const st = breakerState(data, frame);
  const value = data.counter[Math.min(frame, data.counter.length - 1)];
  // dernier changement de valeur → petit « pop »
  let lastChange = 0;
  for (let f = frame; f > Math.max(0, frame - 20); f--) {
    if (data.counter[f] !== data.counter[f - 1]) {
      lastChange = frame - f;
      break;
    }
    lastChange = 99;
  }
  const pop = Math.exp(-lastChange / (0.06 * fps));
  const fadeForCover = data.cover ? 1 - interpolate(st.finale, [0, 0.6], [0, 1], {extrapolateRight: 'clamp'}) : 1;
  const accent = hexToRgb(data.ringColors[0]);
  const scale = (1 + 0.07 * pop + 0.04 * st.kick) * (value === 0 ? 1 + 0.25 * st.finale : 1);
  return (
    <AbsoluteFill style={{fontFamily: FONT, pointerEvents: 'none'}}>
      <div
        style={{
          position: 'absolute',
          left: 0,
          right: 0,
          top: data.layout.cy * S,
          transform: `translateY(-50%) scale(${scale})`,
          textAlign: 'center',
          color: 'white',
          fontWeight: 900,
          fontSize: (String(value).length > 3 ? 104 : 120) * S,
          letterSpacing: -2 * S,
          lineHeight: 1,
          opacity: fadeForCover,
          textShadow: `0 0 ${20 * S}px ${rgba(accent, 0.55 + 0.35 * pop)}, 0 ${3 * S}px ${10 * S}px rgba(0,0,0,0.6)`,
        }}
      >
        {value}
      </div>
    </AbsoluteFill>
  );
};

// Fin : la pochette (ou le nom du morceau) apparaît au centre quand tout est cassé
const Finale: React.FC<{data: BreakerData}> = ({data}) => {
  const frame = useCurrentFrame();
  const {fps, width} = useVideoConfig();
  const S = width / 1080;
  const fin = data.breaks.find((b) => b.final);
  if (!fin) return null;
  const start = Math.round((fin.t1 + 0.7) * fps);
  if (frame < start) return null;
  const st = breakerState(data, frame);
  const s = spring({frame: frame - start, fps, config: {damping: 12, stiffness: 160, mass: 0.7}});
  const accent = hexToRgb(data.ringColors[0]);
  const size = 420 * S;
  const breathe = 1 + 0.035 * st.kick;
  if (data.cover) {
    return (
      <AbsoluteFill style={{pointerEvents: 'none'}}>
        <div
          style={{
            position: 'absolute',
            left: (width - size) / 2,
            top: data.layout.cy * S - size / 2,
            width: size,
            height: size,
            borderRadius: 22 * S,
            overflow: 'hidden',
            opacity: Math.min(1, s * 1.5),
            transform: `scale(${interpolate(s, [0, 1], [0.3, 1]) * breathe}) rotate(${interpolate(s, [0, 1], [-20, 0])}deg)`,
            boxShadow: `0 0 ${60 * S}px ${rgba(accent, 0.5)}, 0 0 0 ${3 * S}px ${rgba(accent, 0.9)}`,
          }}
        >
          <Img src={staticFile(`jobs/${data.job}/${data.cover}`)} style={{width: '100%', height: '100%', objectFit: 'cover'}} />
        </div>
      </AbsoluteFill>
    );
  }
  if (!data.song?.title) return null;
  return (
    <AbsoluteFill style={{fontFamily: FONT, pointerEvents: 'none', alignItems: 'center', justifyContent: 'center'}}>
      <div style={{position: 'absolute', top: (data.layout.cy + 110) * S, textAlign: 'center', opacity: s, transform: `translateY(${(1 - s) * 20 * S}px)`}}>
        <div style={{color: rgba(accent, 1), fontWeight: 800, fontSize: 34 * S, letterSpacing: 6 * S}}>{(data.song.artist || '').toUpperCase()}</div>
        <div style={{color: 'white', fontWeight: 900, fontSize: 64 * S}}>{data.song.title.toUpperCase()}</div>
      </div>
    </AbsoluteFill>
  );
};

const Fades: React.FC<{data: BreakerData}> = ({data}) => {
  const frame = useCurrentFrame();
  const {fps, durationInFrames} = useVideoConfig();
  const fadeIn = interpolate(frame, [0, 0.12 * fps], [1, 0], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'});
  const fadeOut = interpolate(frame, [data.timeline.fadeOutFrame, durationInFrames - 2], [0, 1], {
    easing: EASE.inOut,
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  const v = Math.max(fadeIn, fadeOut);
  return v > 0 ? <AbsoluteFill style={{backgroundColor: `rgba(0,0,0,${v})`}} /> : null;
};

export const RingBreaker: React.FC<Props> = ({job}) => {
  const data = useBreakerData(job);
  if (!data) return <AbsoluteFill style={{backgroundColor: '#04030A'}} />;
  return (
    <AbsoluteFill style={{backgroundColor: '#04030A'}}>
      <Html5Audio src={staticFile(`jobs/${data.job}/audio.wav`)} />
      <Canvas data={data} />
      <Counter data={data} />
      <Finale data={data} />
      <Fades data={data} />
    </AbsoluteFill>
  );
};
