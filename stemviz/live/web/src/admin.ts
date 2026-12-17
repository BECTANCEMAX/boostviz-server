// Tableau de bord administrateur du LIVE (invisible pour les spectateurs).
import './admin.css';

const $ = <T extends HTMLElement = HTMLElement>(s: string) => document.querySelector(s) as T;
const token = new URLSearchParams(location.search).get('token') || '';
const api = async (method: string, path: string, body?: unknown) => {
  const r = await fetch(path + (token ? (path.includes('?') ? '&' : '?') + 'token=' + token : ''), {
    method,
    headers: body instanceof FormData ? {} : {'content-type': 'application/json'},
    body: body instanceof FormData ? body : body ? JSON.stringify(body) : undefined,
  });
  if (!r.ok) throw new Error(`${r.status} ${await r.text()}`);
  return r.json();
};
const esc = (s: string) => String(s ?? '').replace(/[&<>"]/g, (c) => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'})[c]!);
const fmt = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`;

let state: any = null;

// ── WebSocket temps réel
const connect = () => {
  const ws = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/ws?role=admin${token ? '&token=' + token : ''}`);
  ws.onopen = () => setConn(true);
  ws.onclose = () => {
    setConn(false);
    setTimeout(connect, 1500);
  };
  ws.onmessage = (e) => {
    const m = JSON.parse(e.data);
    if (m.type === 'state') {
      state = m;
      render();
    } else if (m.type === 'toast') addChat(`→ ${m.text}`, m.kind === 'error' ? 'e' : 'r');
  };
};
const setConn = (on: boolean) => {
  const b = $('#conn');
  b.textContent = on ? 'connecté' : 'déconnecté';
  b.className = 'badge ' + (on ? 'on' : 'off');
};

const render = () => {
  const s = state;
  const it = s.player.item;
  $('#nowInfo').innerHTML = it
    ? `${esc(it.title)} <small>${esc(it.artist)} · ${it.source === 'fallback' ? 'playlist auto' : '@' + esc(it.requester)} · ${s.player.status}${s.player.paused ? ' (pause)' : ''}</small>`
    : `<small>Rien en lecture (${s.player.status})</small>`;
  $('#nowFill').style.width = s.player.dur ? `${(100 * s.player.t) / s.player.dur}%` : '0';
  $('#qCount').textContent = `${s.queue.length} · ${s.requests} demandes · ${s.likes} likes · votes ${s.votes}/${s.votes_needed}`;
  $('#queue').innerHTML =
    s.queue
      .map(
        (q: any) => `<li data-id="${q.id}"><span class="t">${esc(q.title)}<small>${esc(q.artist)} · @${esc(q.requester)}</small></span>
        <span class="st ${q.status}">${q.status}${q.error ? ' : ' + esc(q.error.slice(0, 40)) : ''}</span>
        <button data-mv="-1">↑</button><button data-mv="1">↓</button><button data-rm>✕</button></li>`,
      )
      .join('') || '<li class="muted">File vide</li>';
  const st = s.stats || {};
  const gpu = st.gpu;
  $('#perf').innerHTML = `
    <div><b>${st.overlay_fps ?? '—'}</b><span>FPS overlay (${st.overlays ?? 0} connecté)</span></div>
    <div><b>${st.cpu ?? '—'}%</b><span>CPU</span></div>
    <div><b>${st.ram_used_gb ?? '—'} / ${st.ram_total_gb ?? '—'} Go</b><span>RAM (${st.ram_pct ?? '—'}%)</span></div>
    <div><b>${gpu ? gpu.util + '%' : '—'}</b><span>GPU ${gpu ? esc(gpu.name) : '(nvidia-smi absent)'}</span></div>
    <div><b>${gpu ? Math.round(gpu.mem_used) + ' / ' + Math.round(gpu.mem_total) + ' Mo' : '—'}</b><span>VRAM</span></div>
    <div><b>${st.server_rss_mb ?? '—'} Mo</b><span>RAM serveur · ${fmt(st.uptime || 0)} en ligne</span></div>`;
  const pr = s.prep || {};
  $('#prepInfo').textContent = `Préparation : ${pr.inflight ? 'en cours → ' + pr.inflight : 'au repos'} · en attente : ${pr.pending?.length || 0} · moteur : ${pr.device?.device || '?'}${pr.device?.gpu ? ' (' + pr.device.gpu + ')' : ''}`;
  $('#tikStatus').textContent = s.tikfinity;
  if (!settingsLoaded) loadSettings();
  const vol = $<HTMLInputElement>('#volume');
  if (document.activeElement !== vol) vol.value = String(s.settings.volume ?? 0.9);
  $('#volOut').textContent = Math.round(parseFloat(vol.value) * 100) + '%';
};

// ── actions lecture / file
document.addEventListener('click', async (e) => {
  const el = e.target as HTMLElement;
  const act = el.dataset.act;
  if (act) await api('POST', `/api/admin/player/${act}`).catch(alert);
  const li = el.closest('li[data-id]') as HTMLElement | null;
  if (li && el.dataset.mv) await api('POST', `/api/admin/queue/${li.dataset.id}/move`, {delta: +el.dataset.mv});
  if (li && el.hasAttribute('data-rm')) await api('DELETE', `/api/admin/queue/${li.dataset.id}`);
  if (el.dataset.sim) await sim($<HTMLInputElement>('#simUser').value, el.dataset.sim);
  if (el.dataset.add) {
    const r = await api('POST', '/api/admin/queue', {track_id: el.dataset.add});
    addChat(r.text, r.ok ? 'r' : 'e');
  }
  if (el.dataset.prep) {
    await api('POST', `/api/admin/library/${el.dataset.prep}/prepare`);
    loadLib();
  }
  if (el.dataset.uncache) {
    await api('DELETE', `/api/admin/library/${el.dataset.uncache}/cache`);
    loadLib();
  }
  if (el.dataset.unmiss) await api('DELETE', `/api/admin/missing/${encodeURIComponent(el.dataset.unmiss)}`);
  if (el.dataset.toggle) {
    await api('POST', `/api/admin/library/${el.dataset.toggle}/enabled`, {enabled: el.dataset.on !== '1'});
    loadLib();
  }
});
$('#addBtn').onclick = async () => {
  const r = await api('POST', '/api/admin/queue', {query: $<HTMLInputElement>('#addQuery').value});
  addChat(r.text, r.ok ? 'r' : 'e');
};
let volT = 0;
$('#volume').oninput = () => {
  clearTimeout(volT);
  volT = window.setTimeout(() => api('POST', '/api/admin/settings', {volume: parseFloat($<HTMLInputElement>('#volume').value)}), 120);
};

// ── simulateur
const addChat = (txt: string, cls = 'c') => {
  const log = $('#chatlog');
  const d = document.createElement('div');
  d.className = cls;
  d.textContent = `${new Date().toLocaleTimeString()}  ${txt}`;
  log.prepend(d);
  while (log.children.length > 200) log.lastElementChild?.remove();
};
const sim = async (user: string, text: string) => {
  addChat(`@${user}: ${text}`);
  const r = await api('POST', '/api/chat', {user, nickname: user, text});
  if (r.kind === 'ignored') addChat('(ignoré)', 'w');
};
$('#simSend').onclick = () => sim($<HTMLInputElement>('#simUser').value, $<HTMLInputElement>('#simText').value);
$('#simText').onkeydown = (e) => {
  if ((e as KeyboardEvent).key === 'Enter') $('#simSend').click();
};
$('#simLikes').onclick = () => api('POST', '/api/chat', {kind: 'like', count: 50});
$('#simRandom').onclick = async () => {
  const lib = await api('GET', '/api/admin/library');
  for (let i = 0; i < 5; i++) {
    const t = lib[Math.floor(Math.random() * lib.length)];
    await sim(`viewer_${Math.floor(Math.random() * 900 + 100)}`, `!son ${t.title} ${t.artist}`);
  }
};
$('#bots').onchange = () =>
  api('POST', '/api/admin/bots', {enabled: $<HTMLInputElement>('#bots').checked, per_minute: +$<HTMLInputElement>('#botRate').value});

// ── réglages
let settingsLoaded = false;
const loadSettings = async () => {
  settingsLoaded = true;
  const c = await api('GET', '/api/admin/settings');
  const set = (id: string, v: any) => {
    const el = $<HTMLInputElement>('#' + id);
    if (el.type === 'checkbox') el.checked = !!v;
    else el.value = v ?? '';
  };
  set('preDrop', c.excerpt?.pre_drop);
  set('postDrop', c.excerpt?.post_drop);
  set('accent', c.visual?.accent_color);
  set('ball', c.visual?.ball_color);
  set('beatFx', c.visual?.beat_effects);
  set('intro', c.intro_seconds);
  set('lyrics', c.visual?.show_lyrics);
  set('cmds', c.visual?.show_commands);
  set('fallback', c.fallback?.enabled);
  set('maxQueue', c.limits?.max_queue);
  set('perUser', c.limits?.per_user_pending);
  set('cooldown', c.limits?.user_cooldown_s);
  set('minVotes', c.vote?.min_votes);
  set('tikOn', c.tikfinity?.enabled);
  set('tikUrl', c.tikfinity?.url);
};
$('#saveSettings').onclick = async () => {
  const v = (id: string) => $<HTMLInputElement>('#' + id);
  const pre = +v('preDrop').value;
  const post = +v('postDrop').value;
  await api('POST', '/api/admin/settings', {
    excerpt: {pre_drop: pre, post_drop: post, target: pre + post + 1},
    intro_seconds: +v('intro').value,
    visual: {accent_color: v('accent').value, ball_color: v('ball').value || 'auto', beat_effects: +v('beatFx').value,
      show_lyrics: v('lyrics').checked, show_commands: v('cmds').checked},
    fallback: {enabled: v('fallback').checked},
    limits: {max_queue: +v('maxQueue').value, per_user_pending: +v('perUser').value, user_cooldown_s: +v('cooldown').value},
    vote: {min_votes: +v('minVotes').value},
    tikfinity: {enabled: v('tikOn').checked, url: v('tikUrl').value},
  });
  $('#saveMsg').textContent = 'enregistré ✓';
  setTimeout(() => ($('#saveMsg').textContent = ''), 2000);
};

// ── bibliothèque
const loadLib = async () => {
  const q = $<HTMLInputElement>('#libSearch').value;
  const lib = await api('GET', '/api/admin/library' + (q ? '?q=' + encodeURIComponent(q) : ''));
  $('#libCount').textContent = `${lib.length} morceaux · ${lib.filter((t: any) => t.ready).length} prêts`;
  $('#lib').innerHTML = lib
    .map(
      (t: any) => `<tr><td>${esc(t.title)}<small>${esc(t.artist)} · ${esc(t.file)}</small></td><td>${fmt(t.duration)}</td>
      <td>${t.ready ? '<span class="st ready">prêt</span>' : t.job ? `<span class="st ${t.job === 'error' ? 'error' : 'preparing'}">${({started: 'en préparation', error: 'erreur', done: 'prêt'} as any)[t.job] || t.job}</span>` : '<span class="st">à préparer</span>'}${t.enabled ? '' : ' <span class="st error">désactivé</span>'}</td>
      <td>${t.lyrics ? '✓' : ''}</td><td>${t.clip ? '✓' : ''}</td>
      <td><button data-add="${t.id}">+ file</button> <button data-prep="${t.id}">préparer</button> <button data-uncache="${t.id}">vider cache</button>
      <button data-toggle="${t.id}" data-on="${t.enabled ? 1 : 0}">${t.enabled ? 'désactiver' : 'activer'}</button></td></tr>`,
    )
    .join('');
};
let libT = 0;
$('#libSearch').oninput = () => {
  clearTimeout(libT);
  libT = window.setTimeout(loadLib, 200);
};
$('#prepAll').onclick = async () => {
  const r = await api('POST', '/api/admin/library/prepare_all');
  addChat(`${r.queued} son(s) mis en préparation`, 'r');
};
$('#libScan').onclick = async () => {
  await api('POST', '/api/admin/library/scan');
  loadLib();
};
$('#upload').onchange = async () => {
  const files = $<HTMLInputElement>('#upload').files!;
  for (const f of Array.from(files)) {
    const fd = new FormData();
    fd.append('file', f);
    await api('POST', '/api/admin/library/upload', fd).catch((e) => addChat(String(e), 'e'));
  }
  loadLib();
};

// ── erreurs + souhaits (rafraîchis toutes les 3 s)
const poll = async () => {
  try {
    const miss = await api('GET', '/api/admin/missing');
    $('#missing').innerHTML =
      miss
        .map(
          (m: any) => `<tr><td>${m.identified ? `<b>${esc(m.identified.title)}</b> · ${esc(m.identified.artist)}<small>${esc(m.message || '')}${m.identified.link ? ` · <a href="${esc(m.identified.link)}" target="_blank">fiche</a>` : ''}</small>` : esc(m.raw || m.query) + `<small>${esc(m.message || 'recherche…')}</small>`}</td><td>${m.count}</td><td>${m.users.map((u: any) => '@' + esc(u[0])).slice(0, 4).join(', ')}</td>
          <td><button data-unmiss="${esc(m.key)}">ignorer</button></td></tr>`,
        )
        .join('') || '<tr><td colspan="4" class="muted">Aucune pour l’instant</td></tr>';
    const errs = await api('GET', '/api/admin/errors');
    $('#errors').innerHTML = errs
      .slice()
      .reverse()
      .map((e: any) => `<div class="${e.level === 'ERROR' ? 'e' : 'w'}">${new Date(e.t * 1000).toLocaleTimeString()} [${esc(e.src)}] ${esc(e.msg)}</div>`)
      .join('') || '<div class="c">Aucune erreur</div>';
  } catch {
    /* serveur indisponible : la reconnexion WS s'en charge */
  }
};
setInterval(poll, 3000);
setInterval(loadLib, 8000);
connect();
poll();
loadLib();
