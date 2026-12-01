/* EDUVERSE AI Teacher chat */
(function () {
  const C = window.EV_AI, T = C.i18n;
  const thread = document.getElementById('ai-thread'), form = document.getElementById('ai-form'), input = document.getElementById('ai-input');
  const courseSel = document.getElementById('ctx-course'), lessonSel = document.getElementById('ctx-lesson'), langSel = document.getElementById('ctx-lang');
  const lessonsMap = JSON.parse(document.getElementById('lessons-map').textContent);
  let mode = 'chat', conversation = C.conversation, busy = false, context = C.context, files = [];
  const $ = (id) => document.getElementById(id);
  // ---- SCHOOL / LEARNING context switch (locked once a conversation exists) ----
  document.getElementById('ctx-switch').addEventListener('click', (e) => {
    const a = e.target.closest('[data-ctx]'); if (!a) return; e.preventDefault();
    if (conversation || a.classList.contains('disabled')) return;
    context = a.dataset.ctx;
    document.querySelectorAll('#ctx-switch a').forEach((x) => x.className = x.dataset.ctx === context ? (context === 'school' ? 'on-school' : 'on-learning') : '');
    $('ctx-learning').classList.toggle('d-none', context === 'school'); $('ctx-school')?.classList.toggle('d-none', context !== 'school');
  });
  // ---- attachments ----
  const renderFiles = () => { $('ai-files').innerHTML = files.map((f, i) => `<span class="ev-chip"><i class="bi bi-paperclip"></i>${ev.escape(f.name)} <button type="button" class="btn btn-link btn-sm p-0" data-rm="${i}">×</button></span>`).join(''); };
  $('ai-file').addEventListener('change', (e) => { files = files.concat([...e.target.files]).slice(0, 4); e.target.value = ''; renderFiles(); });
  $('ai-files').addEventListener('click', (e) => { const b = e.target.closest('[data-rm]'); if (b) { files.splice(Number(b.dataset.rm), 1); renderFiles(); } });
  // ---- voice input (Web Speech API) ----
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  $('ai-mic').addEventListener('click', () => {
    if (!SR) { ev.toast(C.i18n.noMic, '', null, 'error'); return; }
    const rec = new SR(); rec.lang = { ru: 'ru-RU', en: 'en-US', tg: 'tg-TJ' }[$('ctx-lang').value] || 'ru-RU'; rec.interimResults = true;
    const base = input.value; $('ai-mic').classList.add('text-danger'); input.placeholder = C.i18n.listening;
    rec.onresult = (ev2) => { input.value = (base + ' ' + [...ev2.results].map((r) => r[0].transcript).join(' ')).trim(); };
    rec.onend = () => { $('ai-mic').classList.remove('text-danger'); };
    rec.start();
  });

  function fillLessons() {
    if (courseSel.disabled) return;
    const current = lessonSel.value, items = lessonsMap[courseSel.value] || [];
    lessonSel.innerHTML = lessonSel.options[0].outerHTML + items.map(([id, t]) => `<option value="${id}">${ev.escape(t)}</option>`).join('');
    if ([...lessonSel.options].some((o) => o.value === current)) lessonSel.value = current;
  }
  courseSel.addEventListener('change', fillLessons); fillLessons();
  { const pre = new URLSearchParams(location.search).get('lesson'); if (pre) lessonSel.value = pre; }

  function setMode(m) { mode = m; document.querySelectorAll('#ai-modes [data-mode]').forEach((b) => b.classList.toggle('ev-chip-primary', b.dataset.mode === m)); }
  document.getElementById('ai-modes').addEventListener('click', (e) => { const b = e.target.closest('[data-mode]'); if (b) setMode(b.dataset.mode); });
  document.getElementById('ai-suggestions')?.addEventListener('click', (e) => { const b = e.target.closest('[data-q]'); if (!b) return; setMode(b.dataset.mode); input.value = b.dataset.q; form.requestSubmit(); });

  function speak(text) {
    if (!('speechSynthesis' in window)) return;
    speechSynthesis.cancel();
    const u = new SpeechSynthesisUtterance(text.replace(/[#*`>_|]/g, ''));
    u.lang = { ru: 'ru-RU', en: 'en-US', tg: 'tg-TJ' }[langSel.value] || 'ru-RU';
    const v = speechSynthesis.getVoices().find((x) => x.lang.startsWith(u.lang.slice(0, 2))); if (v) u.voice = v;
    speechSynthesis.speak(u);
  }

  function renderQuiz(box, quiz, msgId) {
    const qs = quiz.questions.map((q, i) => {
      const body = q.kind === 'text'
        ? `<input class="form-control form-control-sm" data-text="${i}" placeholder="${T.yourAnswer}">`
        : q.options.map((o, j) => `<div class="form-check"><input class="form-check-input" type="${q.kind === 'single' ? 'radio' : 'checkbox'}" name="q${msgId}_${i}" value="${j}" id="q${msgId}_${i}_${j}"><label class="form-check-label" for="q${msgId}_${i}_${j}">${ev.escape(o.text)}</label></div>`).join('');
      return `<div class="mb-3" data-q="${i}"><div class="fw-semibold mb-1">${i + 1}. ${ev.escape(q.text)}</div>${body}<div class="small mt-1 d-none" data-fb></div></div>`;
    }).join('');
    box.insertAdjacentHTML('beforeend', `<div class="mt-3 p-3 rounded" style="background:var(--ev-surface-2)">${qs}<button class="btn btn-primary btn-sm" data-check>${T.check}</button> <span class="ms-2 fw-semibold" data-score></span></div>`);
    box.querySelector('[data-check]').addEventListener('click', () => {
      let ok = 0;
      quiz.questions.forEach((q, i) => {
        const wrap = box.querySelector(`[data-q="${i}"]`), fb = wrap.querySelector('[data-fb]');
        let right;
        if (q.kind === 'text') right = (wrap.querySelector('input').value.trim().toLowerCase() === (q.answer || '').trim().toLowerCase());
        else { const chosen = [...wrap.querySelectorAll('input:checked')].map((x) => Number(x.value)).sort().join(); right = chosen === q.options.map((o, j) => (o.correct ? j : null)).filter((x) => x !== null).join(); }
        if (right) ok++;
        const correctText = q.kind === 'text' ? q.answer : q.options.filter((o) => o.correct).map((o) => o.text).join('; ');
        fb.className = 'small mt-1 ' + (right ? 'text-success' : 'text-danger');
        fb.innerHTML = `${right ? '✓' : '✗'} ${T.answer}: ${ev.escape(correctText)}${q.explanation ? `<div class="text-muted">${ev.escape(q.explanation)}</div>` : ''}`;
      });
      box.querySelector('[data-score]').textContent = `${T.score}: ${ok}/${quiz.questions.length}`;
    });
    if (C.canSaveExam) { const tpl = document.getElementById('tpl-to-exam').content.cloneNode(true); tpl.querySelector('form').action = `/ai/teacher/messages/${msgId}/to-exam/`; box.appendChild(tpl); }
  }

  function renderVideos(box, data) {
    if (!data.videos || !data.videos.length) { if (!data.error) box.insertAdjacentHTML('beforeend', `<p class="small text-muted mt-2">${T.noVideos}</p>`); return; }
    box.insertAdjacentHTML('beforeend', `<div class="row g-2 mt-2">${data.videos.map((v) => `<div class="col-sm-6"><a href="/ai/video/${v.id}/" class="d-flex gap-2 text-reset p-2 rounded ev-card-hover" style="background:var(--ev-surface-2)">
      <div class="position-relative flex-shrink-0"><img src="${ev.escape(v.thumb)}" width="120" class="rounded" alt=""><span class="ev-duration">${ev.escape(v.duration)}</span></div>
      <div class="min-w-0 small"><div class="fw-semibold">${ev.escape(v.title)}</div><div class="text-muted">${ev.escape(v.channel)}</div></div></a></div>`).join('')}</div>`);
  }

  function addMessage(m) {
    document.getElementById('ai-welcome')?.classList.add('d-none');
    const el = document.createElement('div');
    el.className = 'ev-bubble ' + (m.role === 'user' ? 'ev-bubble-user' : 'ev-bubble-ai');
    if (m.role === 'user') {
      el.innerHTML = ev.escape(m.content).replace(/\n/g, '<br>');
      (m.attachments || []).forEach((a) => { el.insertAdjacentHTML('beforeend', a.mime.startsWith('image/') ? `<a href="${a.url}" target="_blank"><img src="${a.url}" alt="" class="d-block mt-2 rounded" style="max-width:220px"></a>` : `<a href="${a.url}" class="d-block mt-2 text-white"><i class="bi bi-paperclip"></i> ${ev.escape(a.name)}</a>`); });
    }
    else {
      el.innerHTML = `<div class="ev-prose">${evMarkdown(m.content)}</div>`;
      if (m.data && m.data.quiz) renderQuiz(el, m.data.quiz, m.id);
      if (m.mode === 'videos') renderVideos(el, m.data || {});
      const tools = document.createElement('div'); tools.className = 'd-flex gap-2 mt-2';
      tools.innerHTML = `<button class="btn btn-ghost btn-sm py-0" data-copy><i class="bi bi-clipboard"></i> ${T.copy}</button><button class="btn btn-ghost btn-sm py-0" data-speak><i class="bi bi-volume-up"></i> ${T.listen}</button>`;
      tools.querySelector('[data-copy]').onclick = () => navigator.clipboard?.writeText(m.content);
      tools.querySelector('[data-speak]').onclick = () => speak(m.content);
      el.appendChild(tools);
    }
    thread.appendChild(el); thread.scrollTop = thread.scrollHeight;
    return el;
  }
  const initial = JSON.parse(document.getElementById('ai-history').textContent);
  initial.forEach(addMessage);

  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    const text = input.value.trim(); if ((!text && !files.length) || busy) return;
    busy = true; input.value = '';
    const sending = files; files = []; renderFiles();
    const pending = addMessage({ role: 'user', content: text || '📎', attachments: sending.map((f) => ({ name: f.name, mime: '', url: '#' })) });
    const typing = document.createElement('div'); typing.className = 'ev-bubble ev-bubble-ai ev-typing'; typing.innerHTML = '<span></span><span></span><span></span>';
    thread.appendChild(typing); thread.scrollTop = thread.scrollHeight;
    try {
      const fd = new FormData();
      const fields = { message: text, mode, language: langSel.value, context, conversation: conversation || '',
        course: courseSel.value, lesson: lessonSel.value, book: $('ctx-book').value,
        subject: $('ctx-subject')?.value || '', homework: $('ctx-homework')?.value || '', textbook: $('ctx-textbook')?.value || '' };
      Object.entries(fields).forEach(([k, v]) => { if (v !== null && v !== undefined && v !== '') fd.append(k, v); });
      sending.forEach((f) => fd.append('files', f));
      const r = await ev.fetchJSON(C.sendUrl, { method: 'POST', body: fd });
      if (r.user_message && pending) { pending.remove(); addMessage(r.user_message); }
      if (!conversation) { conversation = r.conversation; history.replaceState(null, '', `/ai/teacher/c/${conversation}/`); document.querySelectorAll('#ctx-learning select, #ctx-school select').forEach((x) => { x.disabled = true; }); }
      typing.remove(); addMessage(r.message);
    } catch (err) {
      typing.remove();
      const el = document.createElement('div'); el.className = 'alert alert-danger py-2 small'; el.textContent = err.message; thread.appendChild(el);
      input.value = text; files = sending; renderFiles();
    } finally { busy = false; }
  });
  input.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); form.requestSubmit(); } });
  thread.scrollTop = initial.length ? thread.scrollHeight : 0;
})();
