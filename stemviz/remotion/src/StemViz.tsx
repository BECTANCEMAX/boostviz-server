import '@fontsource/inter/600.css';
import '@fontsource/inter/800.css';
import '@fontsource/inter/900.css';
import React, {useEffect, useLayoutEffect, useRef, useState} from 'react';
import {
  AbsoluteFill,
  Html5Audio,
  Img,
  OffthreadVideo,
  continueRender,
  delayRender,
  interpolate,
  spring,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from 'remotion';
import {loadData, resolveJob} from './data';
import {drawFrame, stageAt} from './draw';
import {COLORS, EASE, FONT, TIMING, hexToRgb, rgba} from './theme';
import type {Props, VizData} from './types';
import {rhythmAt} from './rhythm';

const useVizData = (jobProp: string) => {
  const [data, setData] = useState<VizData | null>(null);
  const [handle] = useState(() => delayRender('Chargement data.json + polices'));
  useEffect(() => {
    let alive = true;
    (async () => {
      const job = await resolveJob(jobProp);
      const d = await loadData(job);
      await Promise.all([
        document.fonts.load(`800 21px Inter`),
        document.fonts.load(`900 90px Inter`),
        document.fonts.load(`600 40px Inter`),
      ]);
      if (alive) setData(d);
      continueRender(handle);
    })().catch((e) => {
      console.error(e);
      throw e;
    });
    return () => {
      alive = false;
    };
  }, [jobProp, handle]);
  return data;
};

const Canvas: React.FC<{data: VizData; layer?: 'all' | 'bg' | 'fg'}> = ({data, layer = 'all'}) => {
  const frame = useCurrentFrame();
  const ref = useRef<HTMLCanvasElement>(null);
  useLayoutEffect(() => {
    const ctx = ref.current?.getContext('2d', {alpha: layer === 'fg'});
    if (ctx) drawFrame(ctx, data, frame, layer);
  }, [data, frame, layer]);
  return <canvas ref={ref} width={data.width} height={data.height} style={{position: 'absolute', inset: 0}} />;
};

// Clip vidéo en fond, en transparence, entre le ciel et les anneaux ; s'efface avant la lune
const BgClip: React.FC<{data: VizData}> = ({data}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const bg = data.bg!;
  const rh = rhythmAt(data, frame);
  const fadeIn = interpolate(frame, [0, 0.6 * fps], [0, 1], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'});
  // un peu plus présent au son complet, respire légèrement sur la grosse caisse
  const full = frame >= data.timeline.transitionFrames[4] ? 1 : 0;
  const op = bg.opacity * fadeIn * (1 + 0.25 * full) * (1 + 0.15 * rh.kick);
  const mask = 'linear-gradient(to bottom, rgba(0,0,0,0.55) 0%, black 14%, black 62%, transparent 80%)';
  return (
    <AbsoluteFill style={{opacity: Math.min(1, op), mixBlendMode: 'screen', WebkitMaskImage: mask, maskImage: mask}}>
      <OffthreadVideo src={staticFile(`jobs/${data.job}/${bg.src}`)} muted style={{width: '100%', height: '100%', objectFit: 'cover'}} />
    </AbsoluteFill>
  );
};

const Titles: React.FC<{data: VizData}> = ({data}) => {
  const frame = useCurrentFrame();
  const {fps, width} = useVideoConfig();
  const S = width / 1080;
  const t = frame / fps;
  const stage = stageAt(data, t);
  const since = stage === 0 ? frame : frame - data.timeline.transitionFrames[stage - 1];
  const pop = spring({frame: since, fps, config: {damping: 14, stiffness: 220, mass: 0.6}});
  const scale = stage === 0 ? 1 : interpolate(pop, [0, 1], [1.22, 1]);
  const opacity = stage === 0 ? 1 : interpolate(since, [0, 0.07 * fps], [0, 1], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'});
  const y = stage === 0 ? 0 : interpolate(pop, [0, 1], [10, 0]);
  const rh = rhythmAt(data, frame);
  const beatScale = 1 + (stage >= 5 ? 0.035 * rh.kick : 0.012 * rh.beat);
  const counterOpacity = stage === 0 ? 1 : interpolate(since, [0.03 * fps, 0.14 * fps], [0.2, 1], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'});

  return (
    <AbsoluteFill style={{fontFamily: FONT, alignItems: 'center'}}>
      <div
        style={{
          position: 'absolute',
          top: 248 * S,
          width: '100%',
          textAlign: 'center',
          color: 'white',
          fontWeight: 900,
          fontSize: 88 * S,
          letterSpacing: -1.5 * S,
          lineHeight: 1,
          transform: `translateY(${y * S}px) scale(${scale * beatScale})`,
          opacity,
          textShadow: `0 0 ${24 * S}px rgba(255,255,255,0.12)`,
        }}
      >
        {data.titles[stage]}
      </div>
      <div
        style={{
          position: 'absolute',
          top: 372 * S,
          width: '100%',
          textAlign: 'center',
          color: COLORS.counter,
          fontWeight: 600,
          fontSize: 36 * S,
          letterSpacing: 2 * S,
          opacity: Math.min(1, counterOpacity * (0.8 + 0.2 * rh.beat + 0.2)),
        }}
      >
        {stage} / 5
      </div>
    </AbsoluteFill>
  );
};

const Cta: React.FC<{data: VizData}> = ({data}) => {
  const frame = useCurrentFrame();
  const {fps, width} = useVideoConfig();
  if (!data.cta.text) return null;
  const S = width / 1080;
  const start = data.timeline.transitionFrames[4] + Math.round((data.cta.delay ?? TIMING.ctaDelay) * fps);
  const accent = hexToRgb(data.accent);
  // option : le texte pulse sur les temps (pour retenir le spectateur)
  const rh = rhythmAt(data, frame);
  const pulse = data.cta.pulse ? 1 + 0.07 * rh.beat + 0.04 * rh.kick : 1;
  const enter = (delay: number) => {
    const s = spring({frame: frame - start - delay, fps, config: {damping: 18, stiffness: 160}});
    return {opacity: s, transform: `translateY(${(1 - s) * 26 * S}px) scale(${(0.96 + 0.04 * s) * pulse})`};
  };
  return (
    <AbsoluteFill style={{fontFamily: FONT}}>
      <div
        style={{
          position: 'absolute',
          top: 1560 * S,
          width: '100%',
          textAlign: 'center',
          color: rgba(accent, 1),
          fontWeight: 800,
          fontSize: 38 * S,
          letterSpacing: 0.5 * S,
          textShadow: `0 ${2 * S}px ${10 * S}px rgba(0,0,0,0.85), 0 0 ${3 * S}px rgba(0,0,0,0.9)`,
          ...enter(0),
        }}
      >
        {data.cta.text}
      </div>
      {data.cta.sub ? (
        <div
          style={{
            position: 'absolute',
            top: 1610 * S,
            width: '100%',
            textAlign: 'center',
            color: '#E8E4E0',
            fontWeight: 600,
            fontSize: 26 * S,
            textShadow: `0 ${2 * S}px ${8 * S}px rgba(0,0,0,0.9)`,
            ...enter(Math.round(0.08 * fps)),
          }}
        >
          {data.cta.sub}
        </div>
      ) : null}
    </AbsoluteFill>
  );
};

// Nom du morceau dans le disque central, à l'arrivée du son complet
// Pochette dans le disque central, à l'arrivée du son complet (remplace le nom du morceau)
const Cover: React.FC<{data: VizData}> = ({data}) => {
  const frame = useCurrentFrame();
  const {fps, width} = useVideoConfig();
  const S = width / 1080;
  const start = data.timeline.transitionFrames[4] + Math.round(0.12 * fps);
  if (frame < start - 1) return null;
  const rh = rhythmAt(data, frame);
  const accent = hexToRgb(data.accent);
  const enter = spring({frame: frame - start, fps, config: {damping: 12, stiffness: 170, mass: 0.7}});
  const ringIn = spring({frame: frame - start - Math.round(0.12 * fps), fps, config: {damping: 20, stiffness: 120}});
  const square = data.coverShape !== 'circle';
  const song = data.song;
  const withName = square && !!song?.title;
  // avec le nom du morceau : pochette un peu plus petite et remontée, le nom dessous dans le disque
  const size = (withName ? 262 : square ? 300 : 304) * S;
  const yOff = (withName ? -38 : 0) * S;
  const title = (song?.title ?? '').toUpperCase();
  const artist = (song?.artist ?? '').toUpperCase();
  const titleSize = Math.max(22, Math.min(40, 350 / (Math.max(1, title.length) * 0.62)));
  const artistSize = Math.max(16, Math.min(22, 300 / (Math.max(1, artist.length) * 0.75)));
  const sName = spring({frame: frame - start - Math.round(0.22 * fps), fps, config: {damping: 16, stiffness: 150}});
  const t = frame / fps;
  const scale = interpolate(enter, [0, 1], [0.4, 1]) * (1 + 0.04 * rh.kick + 0.006 * Math.sin(t * 2.2));
  const rot = interpolate(enter, [0, 1], [-25, 0]) + Math.sin(t * 0.7) * 1.2;
  return (
    <AbsoluteFill style={{pointerEvents: 'none'}}>
      <div
        style={{
          position: 'absolute',
          left: (width - size) / 2,
          top: data.layout.cy * S - size / 2 + yOff,
          width: size,
          height: size,
          borderRadius: square ? 18 * S : '50%',
          overflow: 'hidden',
          opacity: Math.min(1, enter * 1.5),
          transform: `scale(${scale}) rotate(${rot}deg)`,
          filter: `blur(${(1 - Math.min(1, enter)) * 8 * S}px) brightness(${1 + 0.18 * rh.kick})`,
          boxShadow: `0 0 ${(30 + 40 * rh.kick) * S}px ${rgba(accent, 0.25 + 0.35 * rh.kick)}, 0 0 0 ${3 * S * ringIn}px ${rgba(accent, 0.85 * ringIn)}`,
        }}
      >
        <Img src={staticFile(`jobs/${data.job}/${data.cover}`)} style={{width: '100%', height: '100%', objectFit: 'cover'}} />
      </div>
      {withName ? (
        <div
          style={{
            position: 'absolute',
            left: 0,
            right: 0,
            top: data.layout.cy * S + yOff + size / 2 + 16 * S,
            textAlign: 'center',
            fontFamily: FONT,
            opacity: sName,
            transform: `translateY(${(1 - sName) * 14 * S}px) scale(${1 + 0.03 * rh.kick})`,
          }}
        >
          {artist ? (
            <div style={{color: rgba(hexToRgb(data.palette?.[0] ?? data.accent), 1), fontWeight: 800, fontSize: artistSize * S, letterSpacing: 4 * S, lineHeight: 1.1}}>
              {artist}
            </div>
          ) : null}
          <div
            style={{
              color: 'white',
              fontWeight: 900,
              fontSize: titleSize * S,
              letterSpacing: -0.5 * S,
              lineHeight: 1.1,
              textShadow: `0 0 ${14 * S}px ${rgba(accent, 0.4 + 0.3 * rh.kick)}`,
            }}
          >
            {title}
          </div>
        </div>
      ) : null}
    </AbsoluteFill>
  );
};

const SongName: React.FC<{data: VizData}> = ({data}) => {
  const frame = useCurrentFrame();
  const {fps, width} = useVideoConfig();
  const song = data.song;
  if (!song || !song.title) return null;
  const S = width / 1080;
  const start = data.timeline.transitionFrames[4] + Math.round(0.18 * fps);
  if (frame < start) return null;
  const rh = rhythmAt(data, frame);
  const accent = hexToRgb(data.accent);
  const title = song.title.toUpperCase();
  const artist = (song.artist || '').toUpperCase();
  // taille auto pour tenir dans le disque (~280 px)
  const titleSize = Math.max(28, Math.min(78, 290 / (title.length * 0.64)));
  const artistSize = Math.max(18, Math.min(30, 250 / (Math.max(1, artist.length) * 0.8)));
  const sTitle = spring({frame: frame - start, fps, config: {damping: 13, stiffness: 180, mass: 0.7}});
  const sArtist = spring({frame: frame - start - Math.round(0.1 * fps), fps, config: {damping: 16, stiffness: 160}});
  const sLine = spring({frame: frame - start - Math.round(0.2 * fps), fps, config: {damping: 20, stiffness: 140}});
  const breathe = 1 + 0.035 * rh.kick + 0.006 * Math.sin((frame / fps) * 2.2);
  return (
    <AbsoluteFill style={{fontFamily: FONT, pointerEvents: 'none'}}>
      <div
        style={{
          position: 'absolute',
          left: 0,
          right: 0,
          top: data.layout.cy * S,
          transform: `translateY(-50%) scale(${breathe})`,
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
          gap: 10 * S,
        }}
      >
        {artist ? (
          <div
            style={{
              color: rgba(accent, 1),
              fontWeight: 800,
              fontSize: artistSize * S,
              letterSpacing: 5 * S,
              opacity: sArtist,
              transform: `translateY(${(1 - sArtist) * 14 * S}px)`,
            }}
          >
            {artist}
          </div>
        ) : null}
        <div
          style={{
            color: 'white',
            fontWeight: 900,
            fontSize: titleSize * S,
            letterSpacing: -0.5 * S,
            lineHeight: 1,
            maxWidth: 300 * S,
            textAlign: 'center',
            opacity: Math.min(1, sTitle * 1.4),
            transform: `scale(${interpolate(sTitle, [0, 1], [0.55, 1])})`,
            filter: `blur(${(1 - Math.min(1, sTitle)) * 6 * S}px)`,
            textShadow: `0 0 ${18 * S}px ${rgba(accent, 0.35 + 0.4 * rh.kick)}`,
          }}
        >
          {title}
        </div>
        <div
          style={{
            width: 70 * S * sLine,
            height: 3 * S,
            borderRadius: 2 * S,
            backgroundColor: rgba(accent, 0.8),
            opacity: sLine,
          }}
        />
      </div>
    </AbsoluteFill>
  );
};

// Petite étiquette en haut (ex. « SON 1 / 2 ») : visible toute la vidéo
const Badge: React.FC<{data: VizData}> = ({data}) => {
  const frame = useCurrentFrame();
  const {fps, width} = useVideoConfig();
  if (!data.badge) return null;
  const S = width / 1080;
  const s = spring({frame: frame - Math.round(0.1 * fps), fps, config: {damping: 16, stiffness: 170}});
  const accent = hexToRgb(data.palette?.[0] ?? data.accent);
  return (
    <AbsoluteFill style={{fontFamily: FONT, pointerEvents: 'none'}}>
      <div style={{position: 'absolute', top: 168 * S, width: '100%', display: 'flex', justifyContent: 'center'}}>
        <div
          style={{
            padding: `${8 * S}px ${22 * S}px`,
            borderRadius: 999,
            backgroundColor: rgba(accent, 0.95),
            color: '#120D0D',
            fontWeight: 900,
            fontSize: 26 * S,
            letterSpacing: 3 * S,
            opacity: s,
            transform: `translateY(${(1 - s) * -16 * S}px) scale(${0.9 + 0.1 * s})`,
            boxShadow: `0 0 ${18 * S}px ${rgba(accent, 0.45)}`,
          }}
        >
          {data.badge}
        </div>
      </div>
    </AbsoluteFill>
  );
};

const Fades: React.FC<{data: VizData}> = ({data}) => {
  const frame = useCurrentFrame();
  const {fps, durationInFrames} = useVideoConfig();
  const fadeIn = interpolate(frame, [0, TIMING.fadeIn * fps], [1, 0], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'});
  const fadeOut = interpolate(frame, [data.timeline.fadeOutFrame, durationInFrames - 2], [0, 1], {
    easing: EASE.inOut,
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  const v = Math.max(fadeIn, fadeOut);
  return v > 0 ? <AbsoluteFill style={{backgroundColor: `rgba(0,0,0,${v})`}} /> : null;
};

// Grain très léger (bruit déterministe, change à chaque image) — évite le banding du fond noir
const Grain: React.FC = () => {
  const frame = useCurrentFrame();
  const seed = (frame * 7919) % 1000;
  return (
    <AbsoluteFill style={{opacity: 0.022, mixBlendMode: 'screen', pointerEvents: 'none'}}>
      <svg width="100%" height="100%">
        <filter id="g">
          <feTurbulence type="fractalNoise" baseFrequency="0.9" numOctaves="2" seed={seed} stitchTiles="stitch" />
          <feColorMatrix type="saturate" values="0" />
        </filter>
        <rect width="100%" height="100%" filter="url(#g)" />
      </svg>
    </AbsoluteFill>
  );
};

export const StemViz: React.FC<Props> = ({job}) => {
  const data = useVizData(job);
  if (!data) return <AbsoluteFill style={{backgroundColor: COLORS.bg}} />;
  return (
    <AbsoluteFill style={{backgroundColor: COLORS.bg}}>
      <Html5Audio src={staticFile(`jobs/${data.job}/audio.wav`)} />
      {data.bg ? (
        <>
          <Canvas data={data} layer="bg" />
          <BgClip data={data} />
          <Canvas data={data} layer="fg" />
        </>
      ) : (
        <Canvas data={data} />
      )}
      <Titles data={data} />
      <Badge data={data} />
      {data.cover ? <Cover data={data} /> : <SongName data={data} />}
      <Cta data={data} />
      <Grain />
      <Fades data={data} />
    </AbsoluteFill>
  );
};
