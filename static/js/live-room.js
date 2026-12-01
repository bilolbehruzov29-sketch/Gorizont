/* EDUVERSE Live Classroom — WebRTC mesh + Channels signaling */
(function () {
  const R = window.EV_ROOM, T = R.i18n;
  const ICE = JSON.parse(document.getElementById('ice-servers').textContent);
  const $ = (id) => document.getElementById(id);
  const grid = $('video-grid');

  let ws = null, me = null, myPeer = null, status = null, joined = false, closedByServer = false;
  let localStream = new MediaStream(), camTrack = null, micTrack = null, screenTrack = null;
  const state = { audio: false, video: false, screen: false, hand: false };
  const peers = new Map(); // peerId -> {pc, user, stream, tile, pending: []}
  let canDraw = R.isHost, wbOps = [], recorder = null, recChunks = [], recTimer = null, unreadChat = 0;

  const send = (msg) => { if (ws && ws.readyState === 1) ws.send(JSON.stringify(msg)); };
  const setConn = (text, cls) => { const el = $('conn-status'); el.textContent = text; el.className = 'ms-auto ev-status ' + cls; };

  // ---------------- Media ----------------
  async function startMedia() {
    if (camTrack || micTrack) return;
    try {
      const s = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true }, video: { width: { ideal: 1280 }, height: { ideal: 720 } } });
      micTrack = s.getAudioTracks()[0] || null; camTrack = s.getVideoTracks()[0] || null;
    } catch (e) {
      try { const s = await navigator.mediaDevices.getUserMedia({ audio: true }); micTrack = s.getAudioTracks()[0]; }
      catch (e2) { ev.toast(T.noMedia, '', null, 'error'); }
    }
    localStream = new MediaStream([micTrack, camTrack].filter(Boolean));
    state.audio = !!micTrack; state.video = !!camTrack;
    renderLocalTile(); syncButtons();
  }
  const currentVideoTrack = () => screenTrack || camTrack;

  function syncButtons() {
    $('btn-mic').className = 'ev-ctrl ' + (state.audio ? 'on' : 'off');
    $('btn-mic').innerHTML = `<i class="bi ${state.audio ? 'bi-mic-fill' : 'bi-mic-mute-fill'}"></i>`;
    $('btn-cam').className = 'ev-ctrl ' + (state.video ? 'on' : 'off');
    $('btn-cam').innerHTML = `<i class="bi ${state.video ? 'bi-camera-video-fill' : 'bi-camera-video-off-fill'}"></i>`;
    $('btn-screen').className = 'ev-ctrl ' + (state.screen ? 'on' : '');
    $('btn-hand').className = 'ev-ctrl ' + (state.hand ? 'on' : '');
    const t = peersTile('local'); if (t) updateTileState(t, state, me);
  }
  const broadcastMedia = () => send({ type: 'media', ...state });

  $('btn-mic').onclick = () => { if (!micTrack) return ev.toast(T.noMedia); micTrack.enabled = !micTrack.enabled; state.audio = micTrack.enabled; syncButtons(); broadcastMedia(); };
  $('btn-cam').onclick = () => { if (!camTrack) return ev.toast(T.noMedia); camTrack.enabled = !camTrack.enabled; state.video = camTrack.enabled; syncButtons(); broadcastMedia(); };
  $('btn-hand').onclick = () => { state.hand = !state.hand; syncButtons(); broadcastMedia(); };
  $('btn-screen').onclick = async () => {
    if (screenTrack) return stopScreen();
    try {
      const s = await navigator.mediaDevices.getDisplayMedia({ video: true, audio: false });
      screenTrack = s.getVideoTracks()[0];
      screenTrack.onended = stopScreen;
      replaceVideo(screenTrack); state.screen = true; renderLocalTile(); syncButtons(); broadcastMedia();
    } catch (e) { /* user cancelled */ }
  };
  function stopScreen() { if (!screenTrack) return; screenTrack.stop(); screenTrack = null; replaceVideo(camTrack); state.screen = false; renderLocalTile(); syncButtons(); broadcastMedia(); }
  function replaceVideo(track) {
    peers.forEach((p) => p.pc.getTransceivers().forEach((tr) => { if (tr.receiver.track && tr.receiver.track.kind === 'video') tr.sender.replaceTrack(track || null); }));
  }

  // ---------------- Tiles ----------------
  const peersTile = (id) => grid.querySelector(`[data-peer="${id}"]`);
  function makeTile(id, user, isLocal) {
    let tile = peersTile(id);
    if (tile) return tile;
    tile = document.createElement('div');
    tile.className = 'ev-tile'; tile.dataset.peer = id;
    tile.innerHTML = `<video autoplay playsinline ${isLocal ? 'muted' : ''}></video>
      <div class="ev-tile-off"><span class="ev-avatar ev-avatar-lg">${ev.escape(user?.initials || '?')}</span></div>
      <div class="ev-tile-name"><i class="bi bi-mic-mute-fill text-danger d-none" data-ind="mic"></i><span data-ind="hand" class="d-none">✋</span>${ev.escape(isLocal ? T.you : user?.name || '')}${user?.is_host ? ` · <span style="color:#a5b4fc">${T.host}</span>` : ''}</div>`;
    grid.appendChild(tile);
    return tile;
  }
  function updateTileState(tile, st, user) {
    if (!tile) return;
    tile.querySelector('[data-ind="mic"]').classList.toggle('d-none', !!st.audio);
    tile.querySelector('[data-ind="hand"]').classList.toggle('d-none', !st.hand);
    tile.querySelector('.ev-tile-off').classList.toggle('d-none', !!(st.video || st.screen));
    tile.classList.toggle('screen', !!st.screen);
  }
  function renderLocalTile() {
    const tile = makeTile('local', me, true);
    const v = tile.querySelector('video');
    const s = new MediaStream([currentVideoTrack()].filter(Boolean));
    v.srcObject = s; updateTileState(tile, state, me);
  }

  // ---------------- Peer connections ----------------
  function createPeer(peerId, user) {
    if (peers.has(peerId)) return peers.get(peerId);
    const pc = new RTCPeerConnection({ iceServers: ICE });
    const stream = new MediaStream();
    const p = { pc, user, stream, pending: [], media: {} };
    peers.set(peerId, p);
    const tile = makeTile(peerId, user, false);
    tile.querySelector('video').srcObject = stream;
    pc.onicecandidate = (e) => { if (e.candidate) send({ type: 'signal', to: peerId, data: { candidate: e.candidate } }); };
    pc.ontrack = (e) => { if (!stream.getTracks().includes(e.track)) stream.addTrack(e.track); e.track.onunmute = () => tile.querySelector('video').play().catch(() => {}); };
    pc.onconnectionstatechange = () => { if (pc.connectionState === 'failed') { pc.restartIce?.(); } if (pc.connectionState === 'closed') removePeer(peerId); };
    return p;
  }
  function removePeer(peerId) {
    const p = peers.get(peerId); if (!p) return;
    try { p.pc.close(); } catch (e) {}
    peers.delete(peerId); peersTile(peerId)?.remove();
  }
  async function callPeer(peerId, user, media) {
    const p = createPeer(peerId, user);
    p.media = media || {};
    updateTileState(peersTile(peerId), p.media);
    p.pc.addTransceiver(micTrack || 'audio', { direction: 'sendrecv' });
    p.pc.addTransceiver(currentVideoTrack() || 'video', { direction: 'sendrecv' });
    const offer = await p.pc.createOffer();
    await p.pc.setLocalDescription(offer);
    send({ type: 'signal', to: peerId, data: { sdp: p.pc.localDescription }, media: state });
  }
  async function onSignal(msg) {
    const { from, data, user } = msg;
    if (data.sdp) {
      if (data.sdp.type === 'offer') {
        const existing = peers.get(from);
        if (existing && existing.pc.signalingState === 'have-local-offer') {
          // Glare: both sides offered at once. The peer with the larger id wins; the other restarts as answerer.
          if (myPeer > from) return;
          removePeer(from);
        }
        const p = createPeer(from, user);
        p.media = msg.media || {}; updateTileState(peersTile(from), p.media);
        await p.pc.setRemoteDescription(data.sdp);
        p.pc.getTransceivers().forEach((tr) => {
          const kind = tr.receiver.track && tr.receiver.track.kind;
          tr.direction = 'sendrecv';
          tr.sender.replaceTrack(kind === 'audio' ? micTrack : currentVideoTrack() || null);
        });
        const answer = await p.pc.createAnswer();
        await p.pc.setLocalDescription(answer);
        send({ type: 'signal', to: from, data: { sdp: p.pc.localDescription }, media: state });
        flushCandidates(p);
      } else if (data.sdp.type === 'answer') {
        const p = peers.get(from); if (!p) return;
        await p.pc.setRemoteDescription(data.sdp); flushCandidates(p);
      }
    } else if (data.candidate) {
      const p = peers.get(from); if (!p) return;
      if (p.pc.remoteDescription) await p.pc.addIceCandidate(data.candidate).catch(() => {}); else p.pending.push(data.candidate);
    }
  }
  function flushCandidates(p) { p.pending.splice(0).forEach((c) => p.pc.addIceCandidate(c).catch(() => {})); }

  async function joinMesh() {
    if (joined) return;
    joined = true;
    $('lobby').classList.add('d-none');
    await startMedia();
    send({ type: 'ready', media: state });
  }

  // ---------------- Chat ----------------
  function addChat(m) {
    const log = $('chat-log'), mine = me && m.user_id === me.id;
    const d = document.createElement('div');
    d.className = 'ev-bubble ' + (mine ? 'ev-bubble-user' : 'ev-bubble-ai');
    d.style.maxWidth = '92%'; d.style.padding = '8px 12px'; d.style.fontSize = '.86rem';
    d.innerHTML = `${mine ? '' : `<div class="small fw-semibold">${ev.escape(m.user)}</div>`}${ev.escape(m.text)}<div class="small opacity-75 text-end">${ev.escape(m.time)}</div>`;
    log.appendChild(d); log.scrollTop = log.scrollHeight;
    if (!$('tab-chat').classList.contains('active') && !mine) { unreadChat++; $('chat-badge').textContent = unreadChat; $('chat-badge').classList.remove('d-none'); }
  }
  document.querySelector('[data-bs-target="#tab-chat"]').addEventListener('shown.bs.tab', () => { unreadChat = 0; $('chat-badge').classList.add('d-none'); });
  $('chat-form').onsubmit = (e) => { e.preventDefault(); const v = $('chat-input').value.trim(); if (v) send({ type: 'chat', text: v }); $('chat-input').value = ''; };

  // ---------------- Participants ----------------
  let consentRequested = false;
  function renderPeople(items) {
    $('people-count').textContent = items.filter((i) => i.online).length;
    $('people-list').innerHTML = items.map((p) => {
      const consent = consentRequested ? `<span class="small ${p.consent === true ? 'text-success' : p.consent === false ? 'text-danger' : 'text-muted'}">${p.consent === true ? T.consentYes : p.consent === false ? T.consentNo : T.consentWait}</span>` : '';
      const controls = R.isHost && me && p.user_id !== me.id && p.online ? `<button class="btn btn-ghost btn-sm" data-act="mute" data-uid="${p.user_id}" title="${T.mute}"><i class="bi bi-mic-mute"></i></button>
        <button class="btn btn-ghost btn-sm text-danger" data-act="remove" data-uid="${p.user_id}" title="${T.remove}"><i class="bi bi-person-x"></i></button>` : '';
      return `<li><span class="ev-avatar ev-avatar-sm">${ev.escape(p.initials)}</span><div class="flex-fill min-w-0 small"><div class="text-truncate">${ev.escape(p.name)}${p.is_host ? ` <span class="ev-chip ev-chip-primary">${T.host}</span>` : ''}</div>${consent}</div>
        <span class="ev-status ${p.online ? 'st-live' : 'st-completed'}">${p.online ? 'online' : 'offline'}</span>${controls}</li>`;
    }).join('');
  }
  $('people-list').addEventListener('click', (e) => {
    const b = e.target.closest('[data-act]'); if (!b) return;
    if (b.dataset.act === 'remove' && !confirm(T.remove + '?')) return;
    send({ type: 'host', action: b.dataset.act, user_id: Number(b.dataset.uid) });
  });
  $('allow-draw')?.addEventListener('change', (e) => send({ type: 'host', action: 'allow_draw', value: e.target.checked }));
  $('btn-consent')?.addEventListener('click', () => { consentRequested = true; send({ type: 'host', action: 'request_consent' }); });
  document.querySelectorAll('[data-consent]').forEach((b) => b.addEventListener('click', () => send({ type: 'consent', value: b.dataset.consent === '1' })));

  // ---------------- Whiteboard ----------------
  const wbWrap = $('wb-wrap'), canvas = $('wb-canvas'), ctx = canvas.getContext('2d');
  let wbColor = '#161a33', drawing = null;
  function wbResize() { const r = canvas.getBoundingClientRect(); canvas.width = r.width * devicePixelRatio; canvas.height = r.height * devicePixelRatio; wbRedraw(); }
  function drawOp(op) {
    if (op.kind !== 'stroke' || !op.points.length) return;
    ctx.strokeStyle = op.color; ctx.lineWidth = op.size * devicePixelRatio * (canvas.width / devicePixelRatio / 1000) * 1.6; ctx.lineCap = 'round'; ctx.lineJoin = 'round';
    ctx.beginPath(); op.points.forEach(([x, y], i) => { const px = x * canvas.width, py = y * canvas.height; i ? ctx.lineTo(px, py) : ctx.moveTo(px, py); });
    if (op.points.length === 1) ctx.lineTo(op.points[0][0] * canvas.width + 0.1, op.points[0][1] * canvas.height);
    ctx.stroke();
  }
  function wbRedraw() { ctx.fillStyle = '#fff'; ctx.fillRect(0, 0, canvas.width, canvas.height); wbOps.forEach(drawOp); if (drawing) drawOp(drawing); }
  function applyOp(op) { if (op.kind === 'clear') wbOps = []; else if (op.kind === 'undo') wbOps.pop(); else wbOps.push(op); wbRedraw(); }
  function setDrawPermission(v) { canDraw = R.isHost || v; $('wb-readonly').classList.toggle('d-none', canDraw); ['wb-undo', 'wb-clear', 'wb-size'].forEach((id) => { $(id).disabled = !canDraw; }); }
  function showWb(show) { wbWrap.classList.toggle('show', show); $('btn-wb').classList.toggle('on', show); if (show) requestAnimationFrame(wbResize); }
  const pt = (e) => { const r = canvas.getBoundingClientRect(); return [Math.min(Math.max((e.clientX - r.left) / r.width, 0), 1), Math.min(Math.max((e.clientY - r.top) / r.height, 0), 1)].map((n) => Math.round(n * 10000) / 10000); };
  canvas.addEventListener('pointerdown', (e) => { if (!canDraw) return; canvas.setPointerCapture(e.pointerId); const size = Number($('wb-size').value); drawing = { kind: 'stroke', color: size === 24 ? '#ffffff' : wbColor, size, points: [pt(e)] }; wbRedraw(); });
  canvas.addEventListener('pointermove', (e) => { if (!drawing) return; drawing.points.push(pt(e)); wbRedraw(); });
  const endStroke = () => { if (!drawing) return; const op = drawing; drawing = null; if (op.points.length > 400) op.points = op.points.filter((_, i) => i % 2 === 0); wbOps.push(op); wbRedraw(); send({ type: 'wb', op }); };
  canvas.addEventListener('pointerup', endStroke); canvas.addEventListener('pointercancel', endStroke);
  document.querySelectorAll('.ev-wb-color').forEach((c) => c.addEventListener('click', () => { document.querySelectorAll('.ev-wb-color').forEach((x) => x.classList.remove('active')); c.classList.add('active'); wbColor = c.dataset.color; }));
  $('wb-undo').onclick = () => { applyOp({ kind: 'undo' }); send({ type: 'wb', op: { kind: 'undo' } }); };
  $('wb-clear').onclick = () => { applyOp({ kind: 'clear' }); send({ type: 'wb', op: { kind: 'clear' } }); };
  $('btn-wb').onclick = () => { const show = !wbWrap.classList.contains('show'); showWb(show); if (R.isHost) send({ type: 'wb_show', show }); };
  $('wb-close').onclick = () => { showWb(false); if (R.isHost) send({ type: 'wb_show', show: false }); };
  window.addEventListener('resize', () => { if (wbWrap.classList.contains('show')) wbResize(); });

  // ---------------- Host controls ----------------
  $('btn-start')?.addEventListener('click', async () => { await ev.fetchJSON(R.startUrl, { method: 'POST' }); });
  $('btn-end')?.addEventListener('click', async () => { if (!confirm(T.confirmEnd)) return; if (recorder) await stopRecording(); await ev.fetchJSON(R.endUrl, { method: 'POST' }); location.href = R.detailUrl; });
  $('btn-rec')?.addEventListener('click', () => { if (recorder) { send({ type: 'host', action: 'recording', value: false }); stopRecording(); } else send({ type: 'host', action: 'recording', value: true }); });

  function startRecording() {
    if (!R.isHost || recorder) return;
    const c = document.createElement('canvas'); c.width = 1280; c.height = 720; const cx = c.getContext('2d');
    const draw = () => {
      cx.fillStyle = '#0a0c1b'; cx.fillRect(0, 0, c.width, c.height);
      if (wbWrap.classList.contains('show')) { cx.drawImage(canvas, 0, 0, c.width, c.height); return; }
      const vids = [...grid.querySelectorAll('video')].filter((v) => v.videoWidth);
      const n = Math.max(vids.length, 1), cols = Math.ceil(Math.sqrt(n)), rows = Math.ceil(n / cols), w = c.width / cols, h = c.height / rows;
      vids.forEach((v, i) => cx.drawImage(v, (i % cols) * w, Math.floor(i / cols) * h, w, h));
    };
    recTimer = setInterval(draw, 1000 / 15);
    const ac = new AudioContext(), dest = ac.createMediaStreamDestination();
    [localStream, ...[...peers.values()].map((p) => p.stream)].forEach((s) => { if (s.getAudioTracks().length) ac.createMediaStreamSource(s).connect(dest); });
    const mixed = new MediaStream([...c.captureStream(15).getVideoTracks(), ...dest.stream.getAudioTracks()]);
    recChunks = [];
    recorder = new MediaRecorder(mixed, { mimeType: MediaRecorder.isTypeSupported('video/webm;codecs=vp8,opus') ? 'video/webm;codecs=vp8,opus' : 'video/webm' });
    recorder.ondataavailable = (e) => e.data.size && recChunks.push(e.data);
    recorder.start(2000); recorder._ac = ac;
    $('btn-rec').classList.add('off');
  }
  function stopRecording() {
    return new Promise((resolve) => {
      if (!recorder) return resolve();
      recorder.onstop = async () => {
        clearInterval(recTimer); recorder._ac.close();
        const fd = new FormData(); fd.append('file', new Blob(recChunks, { type: 'video/webm' }), 'recording.webm');
        try { await ev.fetchJSON(R.recUrl, { method: 'POST', body: fd }); ev.toast(T.recSaved); } catch (e) { ev.toast('Recording', e.message, null, 'error'); }
        recorder = null; $('btn-rec')?.classList.remove('off'); resolve();
      };
      recorder.stop();
    });
  }

  // ---------------- WebSocket ----------------
  function connect() {
    ws = new WebSocket(ev.wsUrl(`/ws/live/${R.id}/`));
    ws.onopen = () => setConn(T.connected, 'st-live');
    ws.onclose = (e) => {
      if (e.code === 4403) { if (!closedByServer) alert(T.forbidden); location.href = R.detailUrl; return; }
      if (e.code === 4000) { alert(T.ended); location.href = R.detailUrl; return; }
      setConn(T.reconnecting, 'st-pending');
      peers.forEach((_, id) => removePeer(id)); joined = false;
      setTimeout(connect, 2000);
    };
    ws.onmessage = async (e) => {
      const m = JSON.parse(e.data);
      switch (m.type) {
        case 'welcome':
          me = m.user; myPeer = m.peer; status = m.status;
          $('chat-log').innerHTML = ''; m.chat.forEach(addChat);
          wbOps = m.whiteboard || []; setDrawPermission(m.students_can_draw);
          if (status === 'live' || R.isHost) { if (status !== 'live') $('lobby').classList.remove('d-none'); else joinMesh(); }
          else $('lobby').classList.remove('d-none');
          if (R.isHost && status !== 'live') { await startMedia(); }
          break;
        case 'class_started': status = 'live'; joinMesh(); break;
        case 'class_ended': if (!R.isHost) { closedByServer = true; } break;
        case 'peer_joined': if (joined) callPeer(m.peer, m.user, m.media); break;
        case 'peer_left': removePeer(m.peer); break;
        case 'signal': if (joined) await onSignal(m); break;
        case 'media': { const p = peers.get(m.peer); if (p) { p.media = m.state; updateTileState(peersTile(m.peer), m.state); if (m.state.hand && R.isHost) ev.toast(`✋ ${p.user.name} ${T.raisedHand}`); } break; }
        case 'chat': addChat(m.message); break;
        case 'participants': renderPeople(m.items); break;
        case 'wb': applyOp(m.op); break;
        case 'wb_show': showWb(m.show); break;
        case 'draw_permission': setDrawPermission(m.value); break;
        case 'consent_request': consentRequested = true; bootstrap.Modal.getOrCreateInstance($('consent-modal')).show(); break;
        case 'recording_state': $('rec-indicator').classList.toggle('d-none', !m.value); if (m.value) startRecording(); break;
        case 'host_action':
          if (m.action === 'mute' && micTrack) { micTrack.enabled = false; state.audio = false; syncButtons(); broadcastMedia(); ev.toast(T.mutedByHost); }
          if (m.action === 'stop_video' && camTrack) { camTrack.enabled = false; state.video = false; syncButtons(); broadcastMedia(); }
          if (m.action === 'removed') { closedByServer = true; alert(T.removed); }
          break;
        case 'error': if (m.error === 'consent_missing') ev.toast(T.consentMissing, '', null, 'error'); break;
      }
    };
  }
  window.addEventListener('beforeunload', () => { try { ws && ws.close(); } catch (e) {} });
  connect();
})();
