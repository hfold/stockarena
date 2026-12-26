// PAPER.JS (18/12): pezzi comuni delle pagine nel tema PAPER (portfolio.html, news.html, ...), dopo theme.js e i18n.js.
// Testata (menu, lingua, giorno/notte), formati dei numeri, barra fissa delle sezioni, grafico a linee in base 100
// (stile della pagina del titolo, con tooltip e misura di un periodo trascinando), tabelle ordinabili, colori delle
// correlazioni. La pagina definisce render() (ridisegno dopo un ordinamento) e, se ha grafici, assegna redraw.
const $ = id => document.getElementById(id);
(function(){
  const here = (location.pathname.split('/').pop() || 'portfolio.html');
  const nav = $('nav'); if(nav) nav.innerHTML = navHtml(here);
  const ls = $('langsw'); if(ls) ls.innerHTML = langHtml();
})();
function renderTools(){
  const b = $('modebtn'); if(!b) return;
  const r = document.documentElement.dataset;
  b.innerHTML = r.mode==='night' ? '&#9790; '+L('Night','Notte') : '&#9788; '+L('Day','Giorno');
  b.title = r.mode==='night' ? L('Switch to day','Passa al giorno') : L('Switch to night','Passa alla notte');
}
renderTools();

const sgnc = v => v == null ? '' : (v > 0 ? 'pos' : (v < 0 ? 'neg' : ''));
const pct = (v, d = 2) => v == null ? '–' : (v >= 0 ? '+' : '') + v.toFixed(d) + '%';
const pt = (v, d = 1) => v == null ? '–' : (v >= 0 ? '+' : '') + v.toFixed(d) + ' pt';
const eur = (v, d = 0) => v == null ? '–' : '€' + Math.round(v).toLocaleString(IT ? 'it-IT' : 'en-US', {useGrouping: 'always'});
const esc = s => String(s == null ? '' : s).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const attr = s => esc(String(s).replace(/<[^>]+>/g, ''));

function secnav(items, right){
  return `<nav class="secnav" id="secnav">${items.map(([id, t]) => `<a data-s="${id}" onclick="toSec('${id}')">${t}</a>`).join('')}${right ? `<span class="cur">${right}</span>` : ''}</nav>`;
}
// sotto le barre fisse (--stick); window.MINI_H = striscia che compare quando la testata esce (pagina NEWS, 21/12)
function stickNow(){ return parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--stick')) || 104; }
function toSec(id){
  const e = $(id); if(!e) return;
  const extra = window.MINI_H && !document.body.classList.contains('mini') ? window.MINI_H : 0;
  scrollTo({top: e.getBoundingClientRect().top + scrollY - Math.max(110, stickNow() + 8 + extra), behavior: 'smooth'});
}
// altezza delle barre fisse in cima (barra del sito, sezioni, viste): li' si fermano le intestazioni delle tabelle
function stickTop(){
  let b = 0;
  for(const el of document.querySelectorAll('.tb, #secnav, .vnav')){ const cs = getComputedStyle(el); if(cs.position === 'sticky') b = Math.max(b, (parseFloat(cs.top) || 0) + el.offsetHeight); }
  if(b) document.documentElement.style.setProperty('--stick', b + 'px');
  // una tabella dentro un contenitore che scorre (overflow) non puo' bloccare l'intestazione sotto le barre: la si
  // fermerebbe dentro il contenitore, spostata in basso sopra le righe. Li' l'intestazione resta normale.
  for(const t of document.querySelectorAll('.tbl:not(.inner)')){
    let e = t.parentElement, clip = false;
    for(; e && e !== document.body; e = e.parentElement){ const cs = getComputedStyle(e); if(cs.overflowX !== 'visible' || cs.overflowY !== 'visible'){ clip = true; break; } }
    t.classList.toggle('nostick', clip);
  }
}
addEventListener('resize', stickTop);
function spy(){
  stickTop();
  const nav = $('secnav'); if(!nav) return;
  const as = [...nav.querySelectorAll('a[data-s]')]; let on = as[0];
  const lim = Math.max(140, stickNow() + 36);
  for(const a of as){ const e = $(a.dataset.s); if(e && e.getBoundingClientRect().top < lim) on = a; }
  as.forEach(a => a.classList.toggle('on', a === on));
}
addEventListener('scroll', spy, {passive: true});

// ───────────── grafico (stile della pagina del titolo) ─────────────
// series: [{name, col, pts:[{d, v}], w, dash, fill}] in base 100; o: {h, end (etichette a fine linea), day (variazione del giorno)}
const CH = {};
function lineChart(id, series, o = {}){
  const el = $(id); if(!el) return;
  series = series.filter(s => s.pts.length);
  const dates = [...new Set(series.flatMap(s => s.pts.map(p => p.d)))].sort();
  if(dates.length < 2){ el.innerHTML = `<div class="chempty">${L('Not enough sessions yet for a chart.', 'Ancora troppo poche sedute per un grafico.')}</div>`; return; }
  const T = {grid: tok('--c-grid'), muted: tok('--muted'), text: tok('--text'), pos: tok('--pos'), neg: tok('--neg'), font: tok('--f-body'), surf: tok('--surface')};
  const W = Math.max(320, el.clientWidth || 860), H = o.h || Math.round(Math.min(380, Math.max(250, innerHeight - 420)));
  const padL = 46, padR = o.end ? 62 : 10, padT = 12, padB = 24;
  const di = Object.fromEntries(dates.map((d, i) => [d, i]));
  const vals = series.flatMap(s => s.pts.map(p => p.v)).concat([100]);
  let lo = Math.min(...vals), hi = Math.max(...vals); const pd = (hi - lo) * 0.08 || 1; lo -= pd; hi += pd;
  const x = i => padL + (W - padL - padR) * i / (dates.length - 1), y = v => H - padB - (H - padT - padB) * (v - lo) / (hi - lo);
  const txt = (xx, yy, s, a, ex) => `<text x="${xx}" y="${yy}" fill="${T.muted}" font-size="11.5" text-anchor="${a || 'start'}" ${ex || ''}>${s}</text>`;
  let g = '';
  // tacche tonde in percentuale dall'inizio (1, 2, 2.5, 5, 10... punti)
  const raw = (hi - lo) / 4, mag = 10 ** Math.floor(Math.log10(raw)), f = raw / mag, st = (f < 1.5 ? 1 : f < 2.25 ? 2 : f < 3.5 ? 2.5 : f < 7 ? 5 : 10) * mag;
  for(let t = Math.ceil((lo - 100) / st) * st; t <= hi - 100 + 1e-9; t += st){ const yy = y(t + 100).toFixed(1), tv = Math.abs(t) < 1e-9 ? 0 : t;
    g += `<line x1="${padL}" y1="${yy}" x2="${W - padR}" y2="${yy}" stroke="${T.grid}"/>` + txt(padL - 8, (+yy + 4).toFixed(1), (tv > 0 ? '+' : '') + tv.toFixed(Math.abs(st % 1) > 1e-9 ? 1 : 0) + '%', 'end'); }
  g += `<line x1="${padL}" y1="${y(100).toFixed(1)}" x2="${W - padR}" y2="${y(100).toFixed(1)}" stroke="${T.muted}" stroke-dasharray="2 4" opacity=".7"/>`;
  const path = s => s.pts.map((p, k) => (k ? 'L' : 'M') + x(di[p.d]).toFixed(1) + ' ' + y(p.v).toFixed(1)).join(' ');
  let fills = '', lines = '';
  for(const s of series){
    const d = path(s);
    if(s.fill){ const a = s.pts[0], b = s.pts[s.pts.length - 1];
      fills += `<path d="${d} L${x(di[b.d]).toFixed(1)} ${H - padB} L${x(di[a.d]).toFixed(1)} ${H - padB} Z" fill="${s.fill}"/>`; }
    lines += `<path d="${d}" fill="none" stroke="${s.col}" stroke-width="${s.w || 2}" stroke-dasharray="${s.dash || ''}" stroke-linejoin="round" stroke-linecap="round"/>`;
  }
  let ends = '';
  if(o.end){
    const e = series.map(s => { const l = s.pts[s.pts.length - 1]; return {col: s.col, x: x(di[l.d]), y: y(l.v), r: l.v - 100}; }).sort((a, b) => a.y - b.y);
    for(let i = 1; i < e.length; i++) if(e[i].y - e[i - 1].y < 13) e[i].y = e[i - 1].y + 13;
    ends = e.map(z => `<text x="${(z.x + 6).toFixed(1)}" y="${(z.y + 4).toFixed(1)}" fill="${z.col}" font-size="12" font-weight="700">${(z.r >= 0 ? '+' : '') + z.r.toFixed(1)}%</text>`).join('');
  }
  const lab = [0, Math.floor((dates.length - 1) / 2), dates.length - 1].map((i, k) => txt(x(i).toFixed(1), H - 6, dates[i], k === 0 ? 'start' : k === 2 ? 'end' : 'middle')).join('');
  // o.marks: [{d, v, col, tip}] pallini sulla linea (segnali); il tooltip della seduta vicina aggiunge il loro testo
  const marks = (o.marks || []).filter(m => di[m.d] != null);
  const mk = marks.map(m => `<circle cx="${x(di[m.d]).toFixed(1)}" cy="${y(m.v).toFixed(1)}" r="5.5" fill="${m.col}" stroke="${T.surf}" stroke-width="2"/>`).join('');
  CH[id] = {dates, di, series, x, y, W, H, padL, padR, padT, padB, day: o.day, unit: o.unit, sel: null, marks};
  el.innerHTML = `<svg viewBox="0 0 ${W} ${H}" font-family="${T.font}">${g}${fills}${lines}${mk}${ends}${lab}
    <line class="cx" x1="0" x2="0" y1="${padT}" y2="${H - padB}" stroke="${T.muted}" stroke-dasharray="3 3" visibility="hidden"/>
    <rect class="sel" x="0" y="${padT}" width="0" height="${H - padT - padB}" fill="${T.text}" opacity=".07" visibility="hidden" pointer-events="none"/>
    <g class="dots"></g>
    <rect class="hv" x="${padL}" y="0" width="${W - padL - padR}" height="${H}" fill="transparent"
      onmousemove="chMove('${id}',evt)" onmousedown="chDown('${id}',evt)" onmouseleave="chLeave('${id}')"/></svg>`;
}
function chIdx(id, e){
  const C = CH[id], r = $(id).querySelector('svg').getBoundingClientRect(), xs = (e.clientX - r.left) / r.width * C.W;
  const f = (xs - C.padL) / (C.W - C.padL - C.padR) * (C.dates.length - 1); return Math.max(0, Math.min(C.dates.length - 1, Math.round(f)));
}
const valAt = (s, d) => { const p = s.pts.find(q => q.d === d); return p ? p.v : null; };
function tipAt(e, html){
  const t = $('chtip'); t.innerHTML = html; t.style.display = 'block';
  let l = e.clientX + 16, tp = e.clientY + 16;
  if(l + t.offsetWidth > innerWidth - 8) l = e.clientX - t.offsetWidth - 16;
  if(tp + t.offsetHeight > innerHeight - 8) tp = e.clientY - t.offsetHeight - 16;
  t.style.left = l + 'px'; t.style.top = tp + 'px';
}
const sw = c => `<span class="sw" style="background:${c}"></span>`;
function chMove(id, e){
  const C = CH[id]; if(!C) return; const i = chIdx(id, e), svg = $(id).querySelector('svg'), d = C.dates[i];
  if(C.sel != null && i !== C.sel){
    const a = Math.min(C.sel, i), b = Math.max(C.sel, i), r = svg.querySelector('.sel');
    r.setAttribute('x', C.x(a)); r.setAttribute('width', Math.max(1, C.x(b) - C.x(a))); r.setAttribute('visibility', 'visible');
    svg.querySelector('.cx').setAttribute('visibility', 'hidden');
    const rs = C.series.map(s => { const va = valAt(s, C.dates[a]), vb = valAt(s, C.dates[b]); return va && vb ? {s, r: (vb / va - 1) * 100} : null; }).filter(Boolean);
    let h = `<b>${C.dates[a]} &rarr; ${C.dates[b]}</b> <span class="d">${b - a} ${C.unit || L('sessions', 'sedute')}</span>`
      + rs.map(z => `<br>${sw(z.s.col)}${esc(z.s.name)} <b>${pct(z.r)}</b>`).join('');
    if(rs.length === 2) h += `<br><span class="d">${L('difference', 'differenza')} ${pt(rs[0].r - rs[1].r, 2)}</span>`;
    tipAt(e, h); return;
  }
  const cx = svg.querySelector('.cx'); cx.setAttribute('x1', C.x(i)); cx.setAttribute('x2', C.x(i)); cx.setAttribute('visibility', 'visible');
  svg.querySelector('.dots').innerHTML = C.series.map(s => { const v = valAt(s, d); return v == null ? '' : `<circle cx="${C.x(i)}" cy="${C.y(v)}" r="3.5" fill="${s.col}" stroke="${tok('--surface')}" stroke-width="1.5"/>`; }).join('');
  const rows = C.series.map(s => { const v = valAt(s, d); if(v == null) return null;
      const k = s.pts.findIndex(q => q.d === d), dd = C.day && k > 0 ? (v / s.pts[k - 1].v - 1) * 100 : null;
      return {s, v: v - 100, dd}; }).filter(Boolean).sort((a, b) => b.v - a.v);
  tipAt(e, `<b>${d}</b> <span class="d">${L('since the start', 'dall\'inizio')}${C.day ? ' · ' + L('day', 'giorno') : ''}</span>`
    + rows.map(z => `<br>${sw(z.s.col)}${esc(z.s.name)} <b>${pct(z.v)}</b>${z.dd != null ? ` <span class="d">${pct(z.dd)}</span>` : ''}`).join('')
    + (C.marks || []).filter(m => Math.abs(C.di[m.d] - i) <= Math.max(2, C.dates.length / 150)).map(m => `<br>${sw(m.col)}${m.tip}`).join('')
    + `<br><span class="d">${L('drag to measure a period', 'trascina per misurare un periodo')}</span>`);
}
function chDown(id, e){ const C = CH[id]; if(!C) return; C.sel = chIdx(id, e); $(id).querySelector('.sel').setAttribute('visibility', 'hidden'); e.preventDefault(); }
function chLeave(id){ const C = CH[id]; if(!C || C.sel != null) return; const s = $(id).querySelector('svg');
  if(s){ s.querySelector('.cx').setAttribute('visibility', 'hidden'); s.querySelector('.dots').innerHTML = ''; } $('chtip').style.display = 'none'; }
addEventListener('mouseup', () => { for(const k in CH) if(CH[k].sel != null){ CH[k].sel = null; } });
let redraw = null;          // ridisegna i grafici della vista aperta (cambio di tema o di larghezza)
addEventListener('themechange', () => { renderTools(); if(redraw) redraw(); });
let rzT = null; addEventListener('resize', () => { clearTimeout(rzT); rzT = setTimeout(() => { if(redraw) redraw(); }, 150); });

// ───────────── tabelle ordinabili ─────────────
const SORTS = {};                       // ordinamento delle tabelle: chiave tabella -> {k, dir}
function sortRows(key, rows, def){
  const s = SORTS[key] || def; if(!s) return rows;
  return rows.slice().sort((a, b) => { const va = a[s.k], vb = b[s.k];
    if(typeof va === 'string' || typeof vb === 'string') return s.dir * String(va || '').localeCompare(String(vb || ''));
    return s.dir * ((va ?? -1e9) - (vb ?? -1e9)); });
}
function th(key, k, lab, o = {}){
  const s = SORTS[key] || o.def || {}, on = s.k === k;
  return `<th class="s${o.l ? ' l' : ''}${on ? ' on' : ''}" onclick="setSort('${key}','${k}',${o.str ? 1 : -1})"${o.tip ? ` data-tip="${attr(o.tip)}"` : ''}>${lab}${on ? (s.dir > 0 ? ' ▲' : ' ▼') : ''}</th>`;
}
function setSort(key, k, first){ const s = SORTS[key]; SORTS[key] = s && s.k === k ? {k, dir: -s.dir} : {k, dir: first}; render(); }

function corrBg(v){ if(v == null) return 'transparent'; const a = Math.round(Math.min(1, Math.abs(v)) * 70);
  return `color-mix(in srgb,var(${v >= 0 ? '--accent2' : '--c-ma'}) ${a}%,transparent)`; }
const corrLegend = () => `<div class="clegend"><span>-1</span><i></i><span>+1</span><span style="margin-left:8px">${L('blue = they move in opposite directions, terracotta = together', 'blu = si muovono in direzioni opposte, terracotta = insieme')}</span></div>`;
