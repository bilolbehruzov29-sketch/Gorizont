/* EDUVERSE shared client helpers */
(function () {
  const ev = (window.ev = window.ev || {});

  ev.getCookie = function (name) {
    const m = document.cookie.match('(^|;)\\s*' + name + '\\s*=\\s*([^;]+)');
    return m ? decodeURIComponent(m.pop()) : '';
  };

  ev.escape = function (s) {
    return String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  };

  ev.fetchJSON = async function (url, options = {}) {
    const opts = Object.assign({ credentials: 'same-origin', headers: {} }, options);
    opts.headers = Object.assign({ 'X-CSRFToken': ev.getCookie('csrftoken'), Accept: 'application/json' }, opts.headers);
    if (opts.body && !(opts.body instanceof FormData) && typeof opts.body !== 'string') {
      opts.headers['Content-Type'] = 'application/json';
      opts.body = JSON.stringify(opts.body);
    }
    const res = await fetch(url, opts);
    let data = null;
    try { data = await res.json(); } catch (e) { data = null; }
    if (!res.ok) {
      const err = new Error((data && (data.error || data.detail)) || res.statusText);
      err.status = res.status; err.data = data; throw err;
    }
    return data;
  };

  ev.toast = function (title, body, url, tone) {
    const stack = document.getElementById('toast-stack');
    if (!stack) return;
    const el = document.createElement(url ? 'a' : 'div');
    el.className = 'ev-toast d-block';
    if (url) el.href = url;
    el.innerHTML = `<div class="d-flex gap-2"><i class="bi ${tone === 'error' ? 'bi-exclamation-circle text-danger' : 'bi-bell text-primary'}"></i>
      <div class="min-w-0"><div class="fw-semibold">${ev.escape(title)}</div>${body ? `<div class="small text-muted">${ev.escape(body)}</div>` : ''}</div></div>`;
    stack.appendChild(el);
    setTimeout(() => el.remove(), 6000);
  };

  ev.wsUrl = function (path) {
    return (location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + path;
  };

  ev.formatTime = function (sec) {
    sec = Math.max(0, Math.floor(sec || 0));
    const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
    return (h ? h + ':' + String(m).padStart(2, '0') : m) + ':' + String(s).padStart(2, '0');
  };

  document.addEventListener('DOMContentLoaded', function () {
    // Modals must live directly under <body>; animated containers create stacking contexts.
    document.querySelectorAll('.modal').forEach((m) => document.body.appendChild(m));
    // Sidebar (mobile)
    const sb = document.getElementById('ev-sidebar'), bd = document.getElementById('ev-backdrop');
    const toggle = document.getElementById('ev-sidebar-toggle');
    if (toggle && sb) {
      toggle.addEventListener('click', () => { sb.classList.toggle('open'); bd.classList.toggle('show'); });
      bd.addEventListener('click', () => { sb.classList.remove('open'); bd.classList.remove('show'); });
    }
    // Theme
    const themeBtn = document.getElementById('ev-theme-toggle');
    if (themeBtn) {
      const sync = () => { themeBtn.innerHTML = document.documentElement.dataset.bsTheme === 'dark' ? '<i class="bi bi-sun"></i>' : '<i class="bi bi-moon"></i>'; };
      sync();
      themeBtn.addEventListener('click', () => {
        const next = document.documentElement.dataset.bsTheme === 'dark' ? 'light' : 'dark';
        document.documentElement.dataset.bsTheme = next;
        try { localStorage.setItem('ev-theme', next); } catch (e) {}
        sync();
      });
    }
    // Breadcrumb from the page title ("Page · EDUVERSE")
    const crumb = document.getElementById('ev-crumb-current');
    if (crumb) crumb.textContent = document.title.split(' · ')[0];
    // Ctrl/Cmd + K focuses global search
    const gs = document.getElementById('ev-global-search');
    if (gs) document.addEventListener('keydown', (e) => { if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); gs.focus(); } });
    // Notifications dropdown
    const nb = document.getElementById('ev-notif-btn');
    const countEl = document.getElementById('ev-notif-count');
    const setCount = (n) => { if (!countEl) return; countEl.textContent = n; countEl.classList.toggle('d-none', !n); };
    if (nb) {
      nb.addEventListener('show.bs.dropdown', async () => {
        const list = document.getElementById('ev-notif-list');
        try {
          const data = await ev.fetchJSON(nb.dataset.url);
          list.innerHTML = data.items.length ? data.items.map((n) => `
            <a class="d-flex gap-2 px-3 py-2 border-bottom text-reset ${n.is_read ? '' : 'bg-body-tertiary'}" href="/notifications/${n.id}/open/">
              <i class="bi ${n.icon} text-primary mt-1"></i><div class="min-w-0"><div class="small fw-semibold">${ev.escape(n.title)}</div>
              <div class="small text-muted text-truncate">${ev.escape(n.body)}</div><div class="small text-muted">${ev.escape(n.when)}</div></div></a>`).join('')
            : '<div class="ev-empty small"><i class="bi bi-bell-slash"></i>—</div>';
          setCount(data.unread);
        } catch (e) { list.innerHTML = '<div class="ev-empty small">Error</div>'; }
      });
    }
    // Realtime notifications
    if (document.body.dataset.userId && 'WebSocket' in window) {
      let retry = 1000;
      const connect = () => {
        const ws = new WebSocket(ev.wsUrl('/ws/notifications/'));
        ws.onmessage = (e) => {
          const data = JSON.parse(e.data);
          if (data.event === 'notification') { setCount(data.unread); ev.toast(data.title, data.body, data.url ? `/notifications/${data.id}/open/` : null); }
          document.dispatchEvent(new CustomEvent('ev:realtime', { detail: data }));
        };
        ws.onopen = () => { retry = 1000; };
        ws.onclose = () => { setTimeout(connect, retry); retry = Math.min(retry * 2, 30000); };
      };
      connect();
    }
  });
})();
