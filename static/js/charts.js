/* EDUVERSE chart helpers (Chart.js). Palette validated for CVD/contrast in both themes. */
(function () {
  const ENV = () => (document.body.dataset.env === 'school' ? 'school' : 'learning');
  // Validated (CVD + contrast) against the card surfaces #0F1626 (dark) and #FFFFFF (light)
  const PALETTES = { learning: { dark: ['#3b82f6', '#f472b6'], light: ['#2563eb', '#db2777'] }, school: { dark: ['#38bdf8', '#f472b6'], light: ['#0284c7', '#db2777'] } };
  const charts = [];
  const mode = () => (document.documentElement.dataset.bsTheme === 'dark' ? 'dark' : 'light');
  const ink = () => (mode() === 'dark' ? { text: '#94a3b8', grid: 'rgba(148,163,184,.12)', surface: '#0f1626' } : { text: '#526078', grid: 'rgba(20,32,57,.07)', surface: '#ffffff' });

  function build(el, cfg) {
    const colors = PALETTES[ENV()][mode()], c = ink();
    const datasets = cfg.series.map((s, i) => {
      const color = colors[i % colors.length];
      const base = { label: s.label, data: s.data, borderColor: color, backgroundColor: color };
      if (cfg.type === 'line') return Object.assign(base, { borderWidth: 2, pointRadius: 0, pointHoverRadius: 5, pointHoverBorderWidth: 2, pointHoverBorderColor: c.surface, tension: 0.3, fill: false });
      return Object.assign(base, { borderRadius: { topLeft: 4, topRight: 4 }, borderSkipped: 'bottom', maxBarThickness: 26, borderWidth: 0 });
    });
    return new Chart(el, {
      type: cfg.type,
      data: { labels: cfg.labels, datasets },
      options: {
        responsive: true, maintainAspectRatio: false,
        interaction: { mode: 'index', intersect: false },
        plugins: {
          legend: { display: cfg.series.length > 1, position: 'top', align: 'end', labels: { color: c.text, usePointStyle: true, pointStyle: 'rectRounded', boxWidth: 10 } },
          tooltip: { backgroundColor: mode() === 'dark' ? '#20223c' : '#142039', padding: 10, cornerRadius: 8, displayColors: cfg.series.length > 1,
            callbacks: cfg.suffix ? { label: (ctx) => `${ctx.dataset.label}: ${ctx.formattedValue}${cfg.suffix}` } : {} },
        },
        scales: {
          x: { grid: { display: false }, ticks: { color: c.text, maxRotation: 0, autoSkipPadding: 12 }, border: { color: c.grid } },
          y: { beginAtZero: true, grid: { color: c.grid }, ticks: { color: c.text, precision: 0, callback: (v) => v + (cfg.suffix || '') }, border: { display: false }, max: cfg.max },
        },
      },
    });
  }

  window.evChart = function (canvasId, cfg) {
    const el = document.getElementById(canvasId);
    if (!el || !window.Chart) return;
    const entry = { el, cfg, chart: build(el, cfg) };
    charts.push(entry);
    // Accessible table view
    const holder = document.querySelector(`[data-table-for="${canvasId}"]`);
    if (holder) {
      const head = '<tr><th></th>' + cfg.series.map((s) => `<th>${ev.escape(s.label)}</th>`).join('') + '</tr>';
      const rows = cfg.labels.map((l, i) => `<tr><td>${ev.escape(l)}</td>${cfg.series.map((s) => `<td>${s.data[i]}${cfg.suffix || ''}</td>`).join('')}</tr>`).join('');
      holder.innerHTML = `<table class="table table-sm ev-table small mb-0"><thead>${head}</thead><tbody>${rows}</tbody></table>`;
    }
  };
  document.addEventListener('click', (e) => {
    if (!e.target.closest('#ev-theme-toggle')) return;
    setTimeout(() => charts.forEach((c) => { c.chart.destroy(); c.chart = build(c.el, c.cfg); }), 0);
  });
})();
