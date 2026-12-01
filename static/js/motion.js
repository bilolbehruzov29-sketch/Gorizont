/* Горизонт — анимации: переключатель окружений, смена страниц, появление карточек, счётчики, волна на кнопках */
(function () {
  const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const body = document.body;

  // Плавный уход со страницы при переходе по внутренней ссылке
  function leaveTo(url) {
    if (reduce) { window.location.href = url; return; }
    body.classList.add('uhodstr');
    setTimeout(() => { window.location.href = url; }, 170);
  }
  window.addEventListener('pageshow', () => body.classList.remove('uhodstr'));

  document.addEventListener('click', (e) => {
    const a = e.target.closest('a[href]');
    if (!a || e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    const href = a.getAttribute('href');
    if (!href || href.startsWith('#') || a.target === '_blank' || a.hasAttribute('download') || a.dataset.bsToggle || a.dataset.noAnim !== undefined) return;
    const url = new URL(a.href, location.href);
    if (url.origin !== location.origin || /\/(media|static)\//.test(url.pathname) || (url.pathname === location.pathname && url.search === location.search && url.hash)) return;
    // Переключатель «Школа / Обучение»: сначала едет таблетка
    const sw = a.closest('.ev-env-switch');
    if (sw && a.dataset.envTarget && sw.dataset.active !== a.dataset.envTarget) {
      e.preventDefault();
      sw.dataset.active = a.dataset.envTarget;
      sw.classList.add('pereklyuchaem');
      sw.querySelectorAll('a').forEach((x) => x.classList.remove('on-school', 'on-learning'));
      a.classList.add(a.dataset.envTarget === 'school' ? 'on-school' : 'on-learning');
      body.dataset.env = a.dataset.envTarget;
      setTimeout(() => leaveTo(a.href), reduce ? 0 : 280);
      return;
    }
    e.preventDefault();
    leaveTo(a.href);
  });

  // Индикатор загрузки на кнопке после отправки обычной формы (без двойной отправки)
  document.addEventListener('submit', (e) => {
    if (e.defaultPrevented) return;
    const form = e.target; const btn = e.submitter || form.querySelector('button[type=submit], button:not([type])');
    if (!btn || form.method.toLowerCase() === 'get' || form.dataset.noLoading !== undefined) return;
    if (form.target === '_blank') return;
    setTimeout(() => {
      if (e.defaultPrevented) return; // форму обработал JavaScript (AJAX) — у него свой индикатор
      btn.classList.add('zagruzka'); btn.setAttribute('aria-busy', 'true');
      setTimeout(() => { btn.classList.remove('zagruzka'); btn.removeAttribute('aria-busy'); }, 8000); // например, если ответ — скачивание файла
    }, 0);
  });
  window.addEventListener('pageshow', () => document.querySelectorAll('.zagruzka').forEach((b) => { b.classList.remove('zagruzka'); b.removeAttribute('aria-busy'); }));

  // Короткая подсказка в поиске на узком экране
  const gs = document.getElementById('ev-global-search');
  if (gs && window.matchMedia('(max-width: 575.98px)').matches) gs.placeholder = gs.getAttribute('aria-label') || gs.placeholder;

  // Тестовый режим без постоянного хранилища: предупреждение у каждого поля загрузки файла
  const eph = body.dataset.mediaEphemeral;
  if (eph) document.querySelectorAll('input[type=file]').forEach((inp) => {
    const n = document.createElement('div'); n.className = 'vremfail'; n.textContent = eph; inp.insertAdjacentElement('afterend', n);
  });

  // Волна по кнопке
  document.addEventListener('pointerdown', (e) => {
    const btn = e.target.closest('.btn');
    if (!btn || reduce || btn.disabled) return;
    const r = btn.getBoundingClientRect(); const size = Math.max(r.width, r.height);
    const s = document.createElement('span'); s.className = 'volna';
    s.style.cssText = `width:${size}px;height:${size}px;left:${e.clientX - r.left - size / 2}px;top:${e.clientY - r.top - size / 2}px`;
    btn.appendChild(s); setTimeout(() => s.remove(), 650);
  });

  // Появление карточек по очереди
  const targets = document.querySelectorAll('.ev-content .ev-card, .ev-content .ev-course-card, .ev-hub .ev-env-card, .ev-content .ev-stat-card');
  if (!reduce && 'IntersectionObserver' in window) {
    let i = 0;
    const io = new IntersectionObserver((entries) => {
      entries.forEach((en) => { if (en.isIntersecting) { en.target.classList.add('vidno'); io.unobserve(en.target); } });
    }, { rootMargin: '0px 0px -40px 0px' });
    targets.forEach((el) => {
      if (el.closest('.modal') || el.closest('.poyavlenie')) return;
      el.classList.add('poyavlenie'); el.style.setProperty('--d', `${Math.min(i++, 10) * 55}ms`); io.observe(el);
    });
    setTimeout(() => targets.forEach((el) => el.classList.add('vidno')), 1500); // страховка
  }

  // Счётчики чисел в карточках статистики
  if (!reduce) {
    document.querySelectorAll('.ev-stat-value').forEach((el) => {
      const m = el.textContent.trim().match(/^(\d+(?:[.,]\d+)?)(.*)$/);
      if (!m) return;
      const target = parseFloat(m[1].replace(',', '.')); const dec = (m[1].split(/[.,]/)[1] || '').length; const sep = m[1].includes(',') ? ',' : '.'; const tail = m[2];
      if (!target) return;
      const t0 = performance.now(); const dur = 900;
      const tick = (t) => { const p = Math.min(1, (t - t0) / dur); const v = target * (1 - Math.pow(1 - p, 3));
        el.textContent = v.toFixed(dec).replace('.', sep) + tail; if (p < 1) requestAnimationFrame(tick); };
      requestAnimationFrame(tick);
    });
  }
})();
