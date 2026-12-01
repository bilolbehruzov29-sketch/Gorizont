/* EDUVERSE AI Video Tutor: YouTube player + synced subtitles + AI voice */
(function () {
  const V = window.EV_VIDEO, T = V.i18n, $ = (id) => document.getElementById(id);
  const base = `/ai/video/${V.id}/`;
  const LANGS = JSON.parse($('lang-names').textContent);
  let player = null, cues = [], activeIdx = -1, tracks = [], userPicked = false, pollTimer = null;

  /* ---------- Single voice controller: never two voice tracks at once ---------- */
  const Voice = {
    supported: 'speechSynthesis' in window, owner: null, onEnd: null,
    voices() { return this.supported ? speechSynthesis.getVoices() : []; },
    pick(lang) {
      const sel = $('vo-voice').value, all = this.voices();
      return all.find((v) => v.voiceURI === sel && v.lang.toLowerCase().startsWith(lang)) || all.find((v) => v.lang.toLowerCase().startsWith(lang));
    },
    speak(text, lang, owner, onend) {
      if (!this.supported) return false;
      this.stop();
      const u = new SpeechSynthesisUtterance(text);
      const voice = this.pick(lang);
      u.lang = voice ? voice.lang : lang;
      if (voice) { try { u.voice = voice; } catch (e) { /* voice object rejected by the engine: use default for lang */ } }
      u.rate = parseFloat($('vo-rate').value);
      u.volume = parseFloat($('vo-volume').value);
      this.owner = owner; this.onEnd = onend;
      u.onend = () => { if (this.owner === owner) { this.owner = null; const cb = this.onEnd; this.onEnd = null; cb && cb(); } };
      u.onerror = u.onend;
      speechSynthesis.speak(u);
      return true;
    },
    stop() { if (!this.supported) return; this.owner = null; this.onEnd = null; speechSynthesis.cancel(); },
    speaking() { return this.supported && (speechSynthesis.speaking || speechSynthesis.pending); },
  };

  function currentLang() { const t = tracks.find((x) => String(x.id) === $('sub-lang').value); return (t ? t.language : 'ru').slice(0, 2); }
  function fillVoices() {
    const sel = $('vo-voice'), lang = $('vo-toggle').checked ? currentLang() : $('ex-lang').value, prev = sel.value;
    const list = Voice.voices().filter((v) => v.lang.toLowerCase().startsWith(lang));
    sel.innerHTML = list.map((v) => `<option value="${ev.escape(v.voiceURI)}">${ev.escape(v.name)} (${v.lang})</option>`).join('') || `<option value="">—</option>`;
    if ([...sel.options].some((o) => o.value === prev)) sel.value = prev;
    const warn = $('voice-warning');
    const msg = !Voice.supported ? T.noSpeech : (!list.length && Voice.voices().length ? T.noVoice : '');
    warn.classList.toggle('d-none', !msg); warn.querySelector('span').textContent = msg;
  }
  if (Voice.supported) { speechSynthesis.onvoiceschanged = fillVoices; setTimeout(fillVoices, 300); } else fillVoices();
  $('vo-rate').addEventListener('input', () => { $('vo-rate-val').textContent = $('vo-rate').value + '×'; });

  /* ---------- YouTube player ---------- */
  window.onYouTubeIframeAPIReady = function () {
    player = new YT.Player('yt-player', {
      videoId: V.id, playerVars: { rel: 0, modestbranding: 1, cc_load_policy: 0, start: Math.max(0, V.start - 3), playsinline: 1 },
      events: { onStateChange: onState },
    });
  };
  if (window.YT && window.YT.Player) window.onYouTubeIframeAPIReady();
  let waitingForVoice = false;
  function onState(e) {
    if (e.data === YT.PlayerState.PLAYING) {
      if ($('vo-toggle').checked) player.setVolume(15);
      if (exState.playing) exPause(); // watching video stops the stand-alone explanation
    }
  }
  const time = () => (player && player.getCurrentTime ? player.getCurrentTime() : 0);

  /* ---------- Subtitle sync ---------- */
  function findCue(t) {
    let lo = 0, hi = cues.length - 1;
    while (lo <= hi) { const mid = (lo + hi) >> 1; if (cues[mid].end < t) lo = mid + 1; else if (cues[mid].start > t) hi = mid - 1; else return mid; }
    return -1;
  }
  function tick() {
    if (!player || !player.getCurrentTime) return;
    const idx = findCue(time());
    if (idx !== activeIdx) {
      activeIdx = idx;
      const ov = $('sub-overlay');
      ov.innerHTML = idx >= 0 && $('sub-toggle').checked ? `<span>${ev.escape(cues[idx].text)}</span>` : '';
      document.querySelectorAll('.ev-cue.active').forEach((el) => el.classList.remove('active'));
      if (idx >= 0) {
        const el = document.querySelector(`.ev-cue[data-i="${idx}"]`);
        if (el) { el.classList.add('active'); const list = $('cue-list'); if (list.offsetParent) list.scrollTop = el.offsetTop - list.clientHeight / 2; }
        if ($('vo-toggle').checked) voiceCue(idx);
      }
    }
  }
  setInterval(tick, 150);
  function voiceCue(idx) {
    const cue = cues[idx];
    if ($('vo-wait').checked && Voice.speaking() && Voice.owner === 'voiceover' && player.getPlayerState() === YT.PlayerState.PLAYING) {
      // keep audio in sync: hold the video until the previous line has been spoken
      player.pauseVideo(); waitingForVoice = true;
      Voice.onEnd = () => { waitingForVoice = false; player.playVideo(); Voice.speak(cue.text, currentLang(), 'voiceover', afterLine); };
      return;
    }
    Voice.speak(cue.text, currentLang(), 'voiceover', afterLine);
  }
  function afterLine() { if (waitingForVoice) { waitingForVoice = false; player.playVideo(); } }
  $('sub-toggle').addEventListener('change', () => { activeIdx = -2; tick(); });
  $('vo-toggle').addEventListener('change', (e) => {
    if (e.target.checked) { exStop(); if (player) player.setVolume(15); fillVoices(); activeIdx = -2; }
    else { Voice.stop(); waitingForVoice = false; if (player) player.setVolume(100); }
  });

  /* ---------- Tracks ---------- */
  function renderCues() {
    $('cue-count').textContent = cues.length ? `${cues.length} ${T.cues}` : '';
    $('cue-list').innerHTML = cues.length ? cues.map((c, i) => `<div class="ev-cue" data-i="${i}"><time>${ev.formatTime(c.start)}</time><span>${ev.escape(c.text)}</span></div>`).join('')
      : `<div class="ev-empty small"><i class="bi bi-badge-cc"></i>${T.none}</div>`;
  }
  $('cue-list').addEventListener('click', (e) => { const el = e.target.closest('.ev-cue'); if (el && player) { player.seekTo(cues[el.dataset.i].start, true); player.playVideo(); } });
  async function loadTrack(id) {
    Voice.stop(); cues = []; activeIdx = -2; renderCues();
    const exp = $('vtt-export');
    if (!id) { exp.classList.add('d-none'); return; }
    const data = await ev.fetchJSON(`${base}tracks/${id}/`);
    cues = data.cues; renderCues(); exp.href = `${base}tracks/${id}/?format=vtt`; exp.classList.remove('d-none'); fillVoices();
  }
  $('sub-lang').addEventListener('change', (e) => { userPicked = true; loadTrack(e.target.value); });

  const langName = (code) => LANGS[(code || '').slice(0, 2)] || code || '?';
  function renderTracks() {
    const ready = tracks.filter((t) => t.status === 'ready');
    const sel = $('sub-lang'), prev = sel.value;
    sel.innerHTML = ready.length ? ready.map((t) => `<option value="${t.id}">${ev.escape(t.label)} — ${ev.escape(langName(t.language))}</option>`).join('') : `<option value="">${T.noReady}</option>`;
    const ru = ready.find((t) => t.language.startsWith('ru'));
    const want = userPicked && ready.some((t) => String(t.id) === prev) ? prev : (ru || ready[0] || {}).id;
    if (want !== undefined && String(want) !== prev) { sel.value = want; loadTrack(want); } else if (want !== undefined) sel.value = want;
    $('track-list').innerHTML = tracks.length ? tracks.map((t) => {
      const badge = { ready: 'st-ready', processing: 'st-processing', pending: 'st-pending', failed: 'st-failed' }[t.status];
      const target = $('tr-target').value;
      const canTranslate = t.status === 'ready' && !t.language.startsWith(target) && V.ai && !tracks.some((x) => x.from === t.id && x.language === target && x.status !== 'failed');
      return `<li class="mb-2"><div class="d-flex gap-2 align-items-center"><span class="ev-status ${badge}">${t.status === 'processing' ? t.progress + '%' : t.status}</span>
        <span class="flex-fill">${ev.escape(t.label)} <span class="text-muted">· ${ev.escape(t.source_label)}${t.count ? ' · ' + t.count : ''}</span></span>
        ${canTranslate ? `<button class="btn btn-soft btn-sm py-0" data-translate="${t.id}">${T.translate}</button>` : ''}</div>
        ${t.error ? `<div class="text-danger small">${ev.escape(t.error)}</div>` : ''}${t.status === 'processing' ? `<div class="ev-progress mt-1" style="height:4px"><span style="width:${t.progress}%"></span></div>` : ''}</li>`;
    }).join('') : `<li class="text-muted">${T.none}</li>`;
  }
  async function refreshTracks() {
    try { const data = await ev.fetchJSON(`${base}tracks/`); tracks = data.tracks; renderTracks(); renderCaptions(data.captions || []); } catch (e) { /* ignore */ }
    clearTimeout(pollTimer);
    if (tracks.some((t) => t.status === 'pending' || t.status === 'processing')) pollTimer = setTimeout(refreshTracks, 2500);
  }
  function renderCaptions(caps) {
    if (!caps.length) { if ($('yt-captions').children.length === 0) $('yt-captions').innerHTML = '<li class="text-muted">—</li>'; return; }
    $('yt-captions').innerHTML = caps.map((c) => `<li class="d-flex gap-2 align-items-center mb-1"><i class="bi bi-badge-cc"></i><span class="flex-fill">${ev.escape(langName(c.language))} <span class="text-muted">(${ev.escape(c.language)}${c.auto ? ', ' + T.auto : ''})</span></span>
      ${V.canManage && V.ytOauth ? `<button class="btn btn-ghost btn-sm py-0" data-fetch="${ev.escape(c.id)}">${T.fetch}</button>` : ''}</li>`).join('');
  }
  document.addEventListener('click', async (e) => {
    const tr = e.target.closest('[data-translate]'), fe = e.target.closest('[data-fetch]');
    try {
      if (tr) { tr.disabled = true; await ev.fetchJSON(`${base}translate/`, { method: 'POST', body: { track: Number(tr.dataset.translate), target: $('tr-target').value } }); refreshTracks(); }
      if (fe) { fe.disabled = true; await ev.fetchJSON(`${base}fetch-captions/`, { method: 'POST', body: { caption: fe.dataset.fetch } }); refreshTracks(); }
    } catch (err) { ev.toast('Error', err.message, null, 'error'); if (tr) tr.disabled = false; if (fe) fe.disabled = false; }
  });
  for (const [formId, url] of [['upload-form', 'upload-subtitles/'], ['stt-form', 'stt/']]) {
    const f = $(formId); if (!f) continue;
    f.addEventListener('submit', async (e) => {
      e.preventDefault(); const btn = f.querySelector('button'); btn.disabled = true;
      try { await ev.fetchJSON(base + url, { method: 'POST', body: new FormData(f) }); f.reset(); refreshTracks(); } catch (err) { ev.toast('Error', err.message, null, 'error'); }
      btn.disabled = false;
    });
  }
  $('tr-target').addEventListener('change', renderTracks);
  renderCaptions(JSON.parse($('yt-captions-data').textContent) || []);
  refreshTracks();

  /* ---------- AI explanation (listen without watching) ---------- */
  const exState = { sentences: [], idx: 0, playing: false };
  function exRender() {
    $('ex-text').innerHTML = exState.sentences.map((s, i) => `<span data-s="${i}" style="${i === exState.idx && exState.playing ? 'background:var(--ev-primary-50);color:var(--ev-primary)' : ''}">${ev.escape(s)} </span>`).join('');
    $('ex-pos').textContent = exState.sentences.length ? `${T.sentence} ${Math.min(exState.idx + 1, exState.sentences.length)}/${exState.sentences.length}` : '';
    $('ex-play').innerHTML = exState.playing ? '<i class="bi bi-pause-fill"></i> Pause' : '<i class="bi bi-play-fill"></i> Play';
  }
  function exNext() {
    if (!exState.playing) return;
    if (exState.idx >= exState.sentences.length) { exState.playing = false; exState.idx = 0; exRender(); return; }
    exRender();
    Voice.speak(exState.sentences[exState.idx], $('ex-lang').value, 'explain', () => { exState.idx++; exNext(); });
  }
  function exPlay() {
    if (!exState.sentences.length) return;
    $('vo-toggle').checked = false; $('vo-toggle').dispatchEvent(new Event('change'));
    if (player && player.pauseVideo) player.pauseVideo();
    exState.playing = true; exNext();
  }
  function exPause() { exState.playing = false; Voice.stop(); exRender(); }
  function exStop() { exState.playing = false; exState.idx = 0; if (Voice.owner === 'explain') Voice.stop(); exRender(); }
  $('ex-play').addEventListener('click', () => (exState.playing ? exPause() : exPlay()));
  $('ex-stop').addEventListener('click', exStop);
  $('ex-text').addEventListener('click', (e) => { const s = e.target.closest('[data-s]'); if (s) { exState.idx = Number(s.dataset.s); exPlay(); } });
  $('ex-lang').addEventListener('change', fillVoices);
  $('ex-generate')?.addEventListener('click', async () => {
    const btn = $('ex-generate'); btn.disabled = true; exStop(); $('ex-text').innerHTML = `<div class="ev-typing"><span></span><span></span><span></span></div> ${T.generating}`;
    try {
      const r = await ev.fetchJSON(`${base}explain/`, { method: 'POST', body: { language: $('ex-lang').value } });
      exState.sentences = r.text.replace(/\s+/g, ' ').match(/[^.!?…]+[.!?…]+|[^.!?…]+$/g).map((s) => s.trim()).filter(Boolean);
      $('ex-source').textContent = `${T.basedOn}: ${r.based_on}`;
      $('ex-play').disabled = $('ex-stop').disabled = false; fillVoices(); exRender();
    } catch (err) { $('ex-text').innerHTML = `<div class="text-danger">${ev.escape(err.message)}</div>`; }
    btn.disabled = false;
  });

  /* ---------- Watch progress ---------- */
  let lastSent = 0;
  setInterval(() => {
    if (!player || !player.getPlayerState || player.getPlayerState() !== YT.PlayerState.PLAYING) return;
    const pos = Math.floor(time());
    ev.fetchJSON(`${base}progress/`, { method: 'POST', body: { position: pos, delta: lastSent ? 15 : 0 } }).catch(() => {});
    lastSent = pos;
  }, 15000);
})();
