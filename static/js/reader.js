/* EDUVERSE PDF reader (pdf.js): lazy rendering, outline, full-text search, bookmarks, notes, progress, favorites */
import * as pdfjsLib from '../vendor/pdfjs/pdf.min.mjs';

const R = window.EV_READER, T = R.i18n, $ = (id) => document.getElementById(id);
pdfjsLib.GlobalWorkerOptions.workerSrc = R.worker;
const pagesEl = $('r-pages');
let pdf = null, scale = 1.0, current = 1, rendered = new Map(), textCache = new Map(), saveTimer = null;

const api = (what, body) => ev.fetchJSON(R.base + what + '/', { method: 'POST', body });

function fitScale(page) {
  const w = pagesEl.clientWidth - 40, vp = page.getViewport({ scale: 1 });
  return Math.min(2.5, Math.max(0.5, w / vp.width));
}

async function renderPage(n) {
  if (rendered.get(n) === scale) return;
  rendered.set(n, scale);
  const page = await pdf.getPage(n), vp = page.getViewport({ scale: scale * (window.devicePixelRatio || 1) });
  const canvas = pagesEl.querySelector(`canvas[data-page="${n}"]`);
  canvas.width = vp.width; canvas.height = vp.height;
  canvas.style.width = vp.width / (window.devicePixelRatio || 1) + 'px';
  await page.render({ canvasContext: canvas.getContext('2d'), viewport: vp }).promise;
}

async function layout() {
  pagesEl.innerHTML = ''; rendered.clear();
  const first = await pdf.getPage(1), vp1 = first.getViewport({ scale });
  for (let n = 1; n <= pdf.numPages; n++) {
    const c = document.createElement('canvas'); c.dataset.page = n; c.setAttribute('aria-label', `${T.page} ${n}`);
    c.width = vp1.width; c.height = vp1.height; c.style.width = vp1.width + 'px';
    pagesEl.appendChild(c); observer.observe(c);
  }
}

const observer = new IntersectionObserver((entries) => {
  entries.forEach((e) => { if (e.isIntersecting) renderPage(Number(e.target.dataset.page)); });
  const visible = entries.filter((e) => e.isIntersecting).sort((a, b) => b.intersectionRatio - a.intersectionRatio)[0];
  if (visible) setCurrent(Number(visible.target.dataset.page), false);
}, { root: pagesEl, threshold: [0.1, 0.5, 0.9] });

function setCurrent(n, scroll = true) {
  n = Math.min(Math.max(1, n), pdf.numPages);
  current = n; $('r-page').value = n;
  $('r-progress').style.width = Math.round(n * 100 / pdf.numPages) + '%';
  if (scroll) pagesEl.querySelector(`canvas[data-page="${n}"]`)?.scrollIntoView({ block: 'start' });
  clearTimeout(saveTimer);
  saveTimer = setTimeout(() => api('progress', { page: current, total: pdf.numPages }).catch(() => {}), 800);
}

async function buildOutline() {
  const box = $('r-outline'), outline = await pdf.getOutline();
  if (!outline || !outline.length) { box.innerHTML = `<div class="small text-muted p-2">${T.noOutline}</div>`; return; }
  box.innerHTML = '';
  const add = async (items, depth) => {
    for (const item of items) {
      const a = document.createElement('a'); a.href = '#'; a.textContent = item.title; a.style.paddingLeft = 10 + depth * 14 + 'px';
      a.onclick = async (e) => {
        e.preventDefault();
        let dest = item.dest; if (typeof dest === 'string') dest = await pdf.getDestination(dest);
        if (dest) setCurrent((await pdf.getPageIndex(dest[0])) + 1);
      };
      box.appendChild(a);
      if (item.items?.length) await add(item.items, depth + 1);
    }
  };
  await add(outline, 0);
}

async function pageText(n) {
  if (!textCache.has(n)) { const tc = await (await pdf.getPage(n)).getTextContent(); textCache.set(n, tc.items.map((i) => i.str).join(' ')); }
  return textCache.get(n);
}

$('r-search-form').onsubmit = async (e) => {
  e.preventDefault();
  const q = $('r-q').value.trim().toLowerCase(), out = $('r-results'); if (q.length < 2) return;
  out.textContent = T.searching; const hits = [];
  for (let n = 1; n <= pdf.numPages && hits.length < 50; n++) {
    const text = await pageText(n), idx = text.toLowerCase().indexOf(q);
    if (idx >= 0) hits.push({ n, snippet: text.slice(Math.max(0, idx - 40), idx + q.length + 60), q });
  }
  out.innerHTML = hits.length ? hits.map((h) => `<a href="#" class="ev-search-hit" data-p="${h.n}"><b>${T.page} ${h.n}</b> — ${ev.escape(h.snippet).replace(new RegExp(ev.escape(h.q).replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), 'ig'), (m) => `<mark>${m}</mark>`)}</a>`).join('') : T.noResults;
};
$('r-results').onclick = (e) => { const a = e.target.closest('[data-p]'); if (a) { e.preventDefault(); setCurrent(Number(a.dataset.p)); } };

function renderMarks(list) {
  $('r-marks').innerHTML = list.length ? list.map((b) => `<li class="d-flex align-items-center gap-2 py-1"><a href="#" data-p="${b.page}" class="flex-fill"><i class="bi bi-bookmark-fill text-primary"></i> ${T.page} ${b.page}${b.label ? ' — ' + ev.escape(b.label) : ''}</a><button class="btn btn-ghost btn-sm" data-del-mark="${b.id}" aria-label="${T.del}"><i class="bi bi-x"></i></button></li>`).join('') : `<li class="small text-muted">${T.empty}</li>`;
}
function renderNotes(list) {
  $('r-notes').innerHTML = list.length ? list.map((n) => `<div class="p-2 mb-2 rounded" style="background:var(--ev-surface-2)"><div class="d-flex"><a href="#" data-p="${n.page}" class="small fw-semibold">${T.page} ${n.page}</a><button class="btn btn-ghost btn-sm ms-auto py-0" data-del-note="${n.id}" aria-label="${T.del}"><i class="bi bi-x"></i></button></div><div class="small" style="white-space:pre-wrap">${ev.escape(n.text)}</div></div>`).join('') : `<div class="small text-muted">${T.empty}</div>`;
}
let state = { bookmarks: [], notes: [], favorite: false };
function renderFav() { const b = $('r-fav'); b.querySelector('i').className = state.favorite ? 'bi bi-heart-fill text-danger' : 'bi bi-heart'; b.querySelector('span').textContent = state.favorite ? T.fav : T.addFav; }

document.addEventListener('click', async (e) => {
  const jump = e.target.closest('#r-marks [data-p], #r-notes [data-p]');
  if (jump) { e.preventDefault(); setCurrent(Number(jump.dataset.p)); }
  const dm = e.target.closest('[data-del-mark]'), dn = e.target.closest('[data-del-note]');
  if (dm) { await api('delete-bookmark', { id: Number(dm.dataset.delMark) }); state.bookmarks = state.bookmarks.filter((b) => b.id !== Number(dm.dataset.delMark)); renderMarks(state.bookmarks); }
  if (dn) { await api('delete-note', { id: Number(dn.dataset.delNote) }); state.notes = state.notes.filter((n) => n.id !== Number(dn.dataset.delNote)); renderNotes(state.notes); }
});
$('r-bookmark').onclick = async () => { const b = await api('bookmark', { page: current }); state.bookmarks.push(b); state.bookmarks.sort((a, c) => a.page - c.page); renderMarks(state.bookmarks); ev.toast(`🔖 ${T.page} ${current}`); };
$('r-note-form').onsubmit = async (e) => { e.preventDefault(); const text = $('r-note').value.trim(); if (!text) return; const n = await api('note', { page: current, text }); state.notes.push(n); renderNotes(state.notes); $('r-note').value = ''; };
$('r-fav').onclick = async () => { state.favorite = (await api('favorite', {})).favorite; renderFav(); };
$('r-prev').onclick = () => setCurrent(current - 1);
$('r-next').onclick = () => setCurrent(current + 1);
$('r-page').onchange = (e) => setCurrent(Number(e.target.value));
const rezoom = async (f) => { scale = Math.min(3, Math.max(0.4, scale * f)); $('r-zoom').textContent = Math.round(scale * 100) + '%'; const keep = current; await layout(); setCurrent(keep); };
$('r-zoom-in').onclick = () => rezoom(1.2);
$('r-zoom-out').onclick = () => rezoom(1 / 1.2);
pagesEl.addEventListener('keydown', (e) => { if (e.key === 'ArrowRight' || e.key === 'PageDown') setCurrent(current + 1); if (e.key === 'ArrowLeft' || e.key === 'PageUp') setCurrent(current - 1); });

(async () => {
  try {
    pdf = await pdfjsLib.getDocument({ url: R.file, withCredentials: true }).promise;
    $('r-total').textContent = pdf.numPages; $('r-page').max = pdf.numPages;
    scale = fitScale(await pdf.getPage(1)); $('r-zoom').textContent = Math.round(scale * 100) + '%';
    await layout();
    state = await ev.fetchJSON(R.base + 'state/');
    renderMarks(state.bookmarks); renderNotes(state.notes); renderFav();
    setCurrent(state.progress ? state.progress.page : 1);
    buildOutline();
  } catch (err) { pagesEl.innerHTML = `<div class="ev-empty"><i class="bi bi-file-earmark-x"></i>${T.error}</div>`; console.error(err); }
})();
