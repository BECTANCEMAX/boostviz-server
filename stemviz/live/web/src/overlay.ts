// Overlay du LIVE (source navigateur OBS 1080×1920) : rendu temps réel du template 1.
// Moteur de dessin = exactement celui des vidéos (draw.ts / sky.ts), cadencé par l'horloge audio.
import '@fontsource/inter/600.css';
import '@fontsource/inter/800.css';
import '@fontsource/inter/900.css';
import './overlay.css';
import {drawFrame, stageAt} from '../../../remotion/src/draw';
import {drawSky} from '../../../remotion/src/sky';
import {hexToRgb, rgba} from '../../../remotion/src/theme';
import type {VizData} from '../../../remotion/src/types';

type Item = {id: string; track_id: string; title: string; artist: string; requester: string; nickname: string; source: string; status: string};
type Pkg = {url: string; data: VizData & {lyrics?: [number, string][]}; buffer: AudioBuffer};
type Settings = {accent_color?: string; ball_color?: string; beat_effects?: number; show_lyrics?: boolean; show_commands?: boolean; volume?: number};

const W = 1080;
const H = 1920;
const $ = <T extends HTMLElement = HTMLElement>(sel: string) => document.querySelector(sel) as T;
const params = new URLSearchParams(location.search);

// ─────────────────────────── mise à l'échelle de la scène
const stage = $('#stage');
const fit = () => {
  const s = Math.min(window.innerWidth / W, window.innerHeight / H);
  stage.style.transform = `translate(-50%, -50%) scale(${s})`;
};
window.addEventListener('resize', fit);
fit();

const bgCanvas = $<HTMLCanvasElement>('#bg');
const fgCanvas = $<HTMLCanvasElement>('#fg');
const bgCtx = bgCanvas.getContext('2d', {alpha: false})!;
const fgCtx = fgCanvas.getContext('2d', {alpha: true})!;
const clip = $<HTMLVideoElement>('#clip');

// ─────────────────────────── audio (Web Audio : horloge précise, volume, pause)
const actx = new AudioContext({latencyHint: 'interactive'});
const gain = actx.createGain();
gain.connect(actx.destination);
let source: AudioBufferSourceNode | null = null;
let t0 = 0; // actx.currentTime au temps 0 du morceau
let playing = false;
const latency = () => (actx.outputLatency || 0) + (actx.baseLatency || 0);
const audioTime = () => actx.currentTime - t0 - latency();

const unlock = $('#unlock');
const tryResume = async () => {
  try {
    await actx.resume();
  } catch {
    /* ignore */
  }
  unlock.classList.toggle('show', actx.state !== 'running');
};
unlock.addEventListener('click', tryResume);
document.addEventListener('click', tryResume);

// ─────────────────────────── chargement des paquets (cache mémoire, préchargement)
const pkgCache = new Map<string, Promise<Pkg>>();
const loadPkg = (url: string): Promise<Pkg> => {
  if (!pkgCache.has(url)) {
    const p = (async () => {
      const [data, buf] = await Promise.all([
        fetch(url + 'data.json').then((r) => {
          if (!r.ok) throw new Error('data.json ' + r.status);
          return r.json();
        }),
        fetch(url + 'audio.wav').then((r) => {
          if (!r.ok) throw new Error('audio ' + r.status);
          return r.arrayBuffer();
        }),
      ]);
      const buffer = await actx.decodeAudioData(buf);
      return {url, data, buffer} as Pkg;
    })();
    p.catch(() => pkgCache.delete(url));
    pkgCache.set(url, p);
    // garde au plus 4 morceaux en mémoire
    while (pkgCache.size > 4) pkgCache.delete(pkgCache.keys().next().value as string);
  }
  return pkgCache.get(url)!;
};

// ─────────────────────────── état
let settings: Settings = {};
let current: {item: Item; pkg: Pkg; data: VizData & {lyrics?: [number, string][]}} | null = null;
let phase: 'idle' | 'loading' | 'intro' | 'playing' | 'ended' = 'idle';
let introUntil = 0;
let paused = false;
let endedSent = false;
let lastState: any = null;

const applySettings = (d: VizData, pal: VizData): VizData => {
  // couleurs / effets modifiables en direct depuis l'admin
  const out: any = {...pal};
  if (settings.accent_color) out.accent = settings.accent_color;
  if (settings.ball_color && settings.ball_color !== 'auto') out.ballColor = settings.ball_color;
  if (settings.beat_effects !== undefined) out.beatFx = settings.beat_effects;
  return out as VizData;
  void d;
};

// ─────────────────────────── WebSocket (reconnexion automatique)
let ws: WebSocket | null = null;
let wsDelay = 500;
const send = (m: object) => {
  if (ws && ws.readyState === 1) ws.send(JSON.stringify(m));
};
const connect = () => {
  ws = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/ws?role=overlay`);
  ws.onopen = () => {
    wsDelay = 500;
    $('#offline').classList.remove('show');
  };
  ws.onclose = () => {
    $('#offline').classList.add('show');
    setTimeout(connect, wsDelay);
    wsDelay = Math.min(8000, wsDelay * 2);
  };
  ws.onmessage = (ev) => onMessage(JSON.parse(ev.data));
};

const onMessage = (m: any) => {
  switch (m.type) {
    case 'state':
      lastState = m;
      if (m.settings) setSettings(m.settings);
      renderHud(m);
      break;
    case 'play':
      if (m.settings) setSettings(m.settings);
      startTrack(m.item, m.pkg, m.offset || 0, m.intro || 0);
      break;
    case 'preload':
      loadPkg(m.pkg).catch(() => undefined);
      break;
    case 'pause':
      paused = true;
      actx.suspend();
      clip.pause();
      break;
    case 'resume':
      paused = false;
      actx.resume();
      if (phase === 'playing') clip.play().catch(() => undefined);
      break;
    case 'idle':
      stopAudio();
      current = null;
      phase = 'idle';
      break;
    case 'settings':
      setSettings(m.settings);
      break;
    case 'toast':
      toast(m.text, m.kind);
      break;
  }
};

const setSettings = (s: Settings) => {
  settings = s || {};
  gain.gain.setTargetAtTime(settings.volume ?? 0.9, actx.currentTime, 0.05);
  if (settings.accent_color) document.documentElement.style.setProperty('--accent', settings.accent_color);
  document.body.classList.toggle('no-lyrics', settings.show_lyrics === false);
  document.body.classList.toggle('no-commands', settings.show_commands === false);
  if (current) current.data = applySettings(current.data, current.pkg.data);
};

const stopAudio = () => {
  if (source) {
    try {
      source.onended = null;
      source.stop();
    } catch {
      /* déjà arrêté */
    }
    source.disconnect();
    source = null;
  }
  playing = false;
  clip.pause();
};

let startToken = 0;
const startTrack = async (item: Item, url: string, offset: number, intro: number) => {
  const tok = ++startToken;
  stopAudio();
  phase = 'loading';
  endedSent = false;
  showIntro(item, intro > 0);
  try {
    const pkg = await loadPkg(url);
    if (tok !== startToken) return;
    current = {item, pkg, data: applySettings(pkg.data, pkg.data)};
    setupTrackDom(current.data, url);
    introUntil = performance.now() + intro * 1000;
    phase = intro > 0 ? 'intro' : 'playing';
    const begin = () => {
      if (tok !== startToken) return;
      hideIntro();
      source = actx.createBufferSource();
      source.buffer = pkg.buffer;
      source.connect(gain);
      const off = Math.max(0, Math.min(offset, pkg.buffer.duration - 0.1));
      const when = actx.currentTime + 0.06;
      source.start(when, off);
      t0 = when - off;
      playing = true;
      phase = 'playing';
      if (current?.data.bg) {
        clip.currentTime = off;
        clip.play().catch(() => undefined);
      }
    };
    if (intro > 0) setTimeout(begin, intro * 1000);
    else begin();
  } catch (e: any) {
    send({type: 'error', item_id: item.id, error: `chargement impossible : ${e?.message || e}`});
    phase = 'idle';
    hideIntro();
  }
};

// ─────────────────────────── DOM du morceau (titres, pochette, paroles)
const titleEl = $('#stageTitle');
const counterEl = $('#stageCounter');
const coverWrap = $('#cover');
const coverImg = $<HTMLImageElement>('#coverImg');
const coverArtist = $('#coverArtist');
const coverTitle = $('#coverTitle');
const lyricEl = $('#lyric');
let lastStage = -1;
let lastLyric = '';

const setupTrackDom = (d: VizData, url: string) => {
  lastStage = -1;
  lastLyric = '';
  lyricEl.textContent = '';
  coverWrap.classList.remove('show');
  if (d.cover) coverImg.src = url + d.cover;
  coverWrap.classList.toggle('has-cover', !!d.cover);
  coverArtist.textContent = (d.song?.artist || '').toUpperCase();
  coverTitle.textContent = (d.song?.title || '').toUpperCase();
  const acc = hexToRgb((d as any).palette?.[0] ?? d.accent);
  coverArtist.style.color = rgba(acc, 1);
  if (d.bg) {
    clip.src = url + d.bg.src;
    clip.style.setProperty('--clip-op', String(d.bg.opacity));
    clip.classList.add('show');
  } else {
    clip.removeAttribute('src');
    clip.classList.remove('show');
  }
};

const updateTrackDom = (d: VizData & {lyrics?: [number, string][]}, t: number) => {
  const st = stageAt(d, t);
  if (st !== lastStage) {
    lastStage = st;
    titleEl.textContent = d.titles[st];
    counterEl.textContent = `${st} / 5`;
    titleEl.classList.remove('pop');
    void titleEl.offsetWidth; // relance l'animation
    if (st > 0) titleEl.classList.add('pop');
    coverWrap.classList.toggle('show', st >= 5);
  }
  if (d.lyrics && d.lyrics.length) {
    let line = '';
    for (const [lt, txt] of d.lyrics) {
      if (lt <= t + 0.05) line = txt;
      else break;
    }
    if (line !== lastLyric) {
      lastLyric = line;
      lyricEl.classList.remove('in');
      void lyricEl.offsetWidth;
      lyricEl.textContent = line;
      if (line) lyricEl.classList.add('in');
    }
  }
};

// ─────────────────────────── carton d'intro / écran d'attente / toasts
const introEl = $('#intro');
const showIntro = (it: Item, visible: boolean) => {
  $('#introTitle').textContent = it.title;
  $('#introArtist').textContent = it.artist;
  $('#introBy').textContent =
    it.source === 'fallback' ? 'PLAYLIST AUTO' : it.source === 'admin' ? 'SÉLECTION DU LIVE' : `demandé par @${it.requester}`;
  introEl.classList.toggle('show', visible);
};
const hideIntro = () => introEl.classList.remove('show');

const toastBox = $('#toasts');
const toast = (text: string, kind = 'info') => {
  const el = document.createElement('div');
  el.className = `toast ${kind}`;
  el.textContent = text;
  toastBox.prepend(el);
  while (toastBox.children.length > 3) toastBox.lastElementChild?.remove();
  setTimeout(() => el.classList.add('out'), 4200);
  setTimeout(() => el.remove(), 4800);
};

// ─────────────────────────── HUD (file, stats, morceau en cours)
const fmtNum = (n: number) => (n >= 1e6 ? (n / 1e6).toFixed(1) + 'M' : n >= 1e4 ? (n / 1e3).toFixed(1) + 'K' : String(n));
const fmtTime = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`;
const esc = (s: string) => s.replace(/[&<>"]/g, (c) => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'})[c]!);

const renderHud = (s: any) => {
  $('#statRequests').textContent = fmtNum(s.requests || 0);
  $('#statLikes').textContent = fmtNum(s.likes || 0);
  $('#statQueue').textContent = String(s.queue?.length || 0);
  const it: Item | null = s.player?.item;
  $('#npTitle').textContent = it ? it.title : 'En attente d’une demande';
  $('#npArtist').textContent = it ? it.artist : 'tape !son titre artiste';
  $('#npBy').textContent = !it ? '' : it.source === 'fallback' ? 'PLAYLIST AUTO' : it.source === 'admin' ? 'SÉLECTION DU LIVE' : `@${it.requester}`;
  $('#npBy').classList.toggle('hide', !it);
  const q: Item[] = s.queue || [];
  $('#queueList').innerHTML = q.length
    ? q
        .slice(0, 4)
        .map(
          (x, i) =>
            `<li><span class="n">${i + 1}</span><span class="t">${esc(x.title)}<em>${esc(x.artist)}</em></span><span class="u">@${esc(x.requester || 'live')}</span>${
              x.status !== 'ready' ? '<span class="prep"></span>' : ''
            }</li>`,
        )
        .join('') + (q.length > 4 ? `<li class="more">+${q.length - 4} autres</li>` : '')
    : '<li class="empty">Personne en attente — à toi de jouer !</li>';
  $('#voteBox').textContent = s.votes ? `!next ${s.votes}/${s.votes_needed}` : '';
  $('#idleCount').textContent = '';
};

// ─────────────────────────── boucle de rendu
let frames = 0;
let fps = 0;
let fpsT = performance.now();
let lastSent = 0;
let lastT = 0;
let bgMs = 0;
let fgMs = 0;
const progressFill = $('#npFill');
const progressTime = $('#npTime');

const loop = () => {
  requestAnimationFrame(loop);
  const now = performance.now();
  frames++;
  if (now - fpsT >= 1000) {
    fps = Math.round((frames * 1000) / (now - fpsT));
    frames = 0;
    fpsT = now;
    $('#fps').textContent = params.has('debug') ? `${fps} fps` : '';
    (window as any).__live = {fps, phase, t: lastT, track: current?.item.title ?? null, ctx: actx.state, bgMs: +bgMs.toFixed(2), fgMs: +fgMs.toFixed(2), heapMb: Math.round(((performance as any).memory?.usedJSHeapSize || 0) / 1e6), pkgs: pkgCache.size};
  }
  try {
    if (current && (phase === 'playing' || phase === 'intro' || phase === 'ended')) {
      const d = current.data;
      const t = phase === 'playing' ? Math.max(0, audioTime()) : phase === 'ended' ? lastT : 0;
      lastT = t;
      const frame = Math.min(d.durationInFrames - 1, Math.max(0, Math.floor(t * d.fps)));
      const a0 = performance.now();
      // un seul calque si pas de clip en fond (moins de composition), sinon ciel | clip | reste
      const split = !!d.bg;
      drawFrame(bgCtx, d, frame, split ? 'bg' : 'all');
      const a1 = performance.now();
      if (split) drawFrame(fgCtx, d, frame, 'fg');
      fgCanvas.style.visibility = split ? 'visible' : 'hidden';
      const a2 = performance.now();
      bgMs = bgMs * 0.9 + (a1 - a0) * 0.1;
      fgMs = fgMs * 0.9 + (a2 - a1) * 0.1;
      updateTrackDom(d, t);
      const dur = d.durationInFrames / d.fps;
      progressFill.style.transform = `scaleX(${Math.min(1, t / dur)})`;
      progressTime.textContent = `${fmtTime(t)} / ${fmtTime(dur)}`;
      // clip en fond : recalage doux sur l'horloge audio
      if (d.bg && phase === 'playing' && !paused && Math.abs(clip.currentTime - t) > 0.2) clip.currentTime = t;
      if (phase === 'playing' && playing && !endedSent && t >= dur - 0.03) {
        endedSent = true;
        phase = 'ended';
        send({type: 'ended', item_id: current.item.id});
      }
      if (now - lastSent > 500) {
        lastSent = now;
        send({type: 'progress', item_id: current.item.id, t, dur, fps, phase: phase === 'playing' ? 'playing' : 'intro'});
      }
      document.body.classList.remove('idle');
    } else {
      // écran d'attente : ciel animé (jamais d'écran noir)
      const t = now / 1000;
      bgCtx.setTransform(1, 0, 0, 1, 0, 0);
      bgCtx.fillStyle = '#050404';
      bgCtx.fillRect(0, 0, W, H);
      drawSky(bgCtx, W, H, t, hexToRgb(settings.accent_color || '#E9B8AE'), 1337, 0.3 + 0.2 * Math.sin(t * 2), 0);
      fgCanvas.style.visibility = 'hidden';
      document.body.classList.add('idle');
      if (now - lastSent > 1000) {
        lastSent = now;
        send({type: 'fps', fps});
      }
    }
  } catch (e: any) {
    // une erreur de dessin ne doit jamais figer l'overlay
    console.error(e);
    if (now - lastSent > 2000) {
      lastSent = now;
      send({type: 'error', item_id: current?.item.id, error: 'rendu : ' + (e?.message || e)});
    }
  }
};

document.fonts.ready.then(() => {
  connect();
  tryResume();
  requestAnimationFrame(loop);
});
void lastState;
