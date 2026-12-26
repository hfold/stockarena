// TOOLTIP UNICI per TUTTO il sito: ogni elemento con title="..." o data-tip="..." mostra lo stesso riquadro
// (stile delle schede MACRO di DAILY NEWS) che segue il mouse e si gira vicino ai bordi dello schermo.
// Sostituisce sia il tooltip del browser (title) sia quelli in CSS (data-tip ::after) delle singole pagine.
// Mano al passaggio su tutto cio' che ha un tooltip (campi di testo esclusi).
(function(){
  const css = `
  [data-tip]:hover::after{content:none !important;display:none !important}
  [data-tip]:not(input):not(textarea),[title]:not(input):not(textarea){cursor:pointer !important}
  .uitip{position:fixed;z-index:10001;max-width:320px;pointer-events:none;background:#1a0b3d;border:2px solid #00fff9;
    border-radius:4px;padding:8px 12px 7px;box-shadow:0 6px 22px rgba(0,0,0,.65),0 0 12px rgba(0,255,249,.3);
    font-family:'VT323',monospace;font-size:17px;line-height:1.25;color:#d8d2f5;white-space:pre-line;text-align:left;
    letter-spacing:0;text-transform:none;font-weight:normal;opacity:0;transition:opacity .12s}
  .uitip.on{opacity:1}`;
  const st = document.createElement('style'); st.textContent = css; document.head.appendChild(st);
  let tip = null, cur = null, timer = null, mx = 0, my = 0;
  const box = () => { if(!tip){ tip = document.createElement('div'); tip.className = 'uitip'; document.body.appendChild(tip); } return tip; };
  const place = () => {
    if(!tip || !tip.classList.contains('on')) return;
    const pad = 16, w = tip.offsetWidth, h = tip.offsetHeight;
    let x = mx + pad, y = my + pad;
    if(x + w > window.innerWidth - 8) x = Math.max(8, mx - w - pad);
    if(y + h > window.innerHeight - 8) y = Math.max(8, my - h - pad);
    tip.style.left = x + 'px'; tip.style.top = y + 'px';
  };
  // pagine col tema PAPER (html[data-theme]): testo a paragrafi, una frase per riga; in grassetto solo il termine definito
  // ("Anno in perdita = ...") e le etichette ("Cosa misura:", "Perché:"). Le altre pagine restano a testo semplice.
  const esc = s => s.replace(/[&<>]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));
  // 18/12: righe con un TAB = righe di una tabella (celle separate da tab, niente spezzatura in frasi); la prima riga
  // che comincia con un tab e' l'intestazione. Righe tabellari consecutive formano una sola tabella.
  const table = rows => '<table>' + rows.map(r => { const c = r.split('\t'), th = !c[0];
    return '<tr>' + c.map((x, j) => { const m = /^~([gb])~/.exec(x), t = esc(m ? x.slice(3) : x);
      return th ? `<th>${t}</th>` : j ? `<td${m ? ` class="${m[1]}"` : ''}>${t}</td>` : `<td class="k">${t}</td>`; }).join('') + '</tr>'; }).join('') + '</table>';
  const fmt = text => {
    const ps = [];
    let tb = null;
    text.split(/\n+/).forEach(line => {
      if(line.includes('\t')){ if(!tb){ tb = []; ps.push(tb); } tb.push(line); return; }
      tb = null;
      line.split(/(?<=[^\s\d][.!?:;])\s+(?=[A-ZÀ-ÖØ-Þ"(])/).forEach(x => { if(x.trim()) ps.push(x.trim()); });
    });
    return ps.map((p, i) => {
      if(Array.isArray(p)) return table(p);
      let h = esc(p).replace(/^(\d+)\. /, "<b>$1.</b> ");     // passi numerati: il numero in grassetto
      const m = i === 0 && /^([^=]{2,60}?) = /.exec(p);
      if(m) h = `<b>${esc(m[1])}</b> = ${esc(p.slice(m[0].length))}`;
      const lb = /^([A-Za-zÀ-ÿ][A-Za-zÀ-ÿ0-9&.' -]{1,40}): /.exec(p);                   // etichetta: "Cosa misura: ...", "Perché: ..."
      if(lb) h = `<b>${esc(lb[1])}:</b> ${esc(p.slice(lb[0].length))}`;
      return `<p>${h}</p>`;                                          // 17/12: nessuna riga in evidenza, tutte uguali
    }).join('');
  };
  const themed = () => document.documentElement.hasAttribute('data-theme');
  const hide = () => { clearTimeout(timer); cur = null; if(tip) tip.classList.remove('on'); };
  document.addEventListener('mouseover', e => {
    const el = e.target.closest && e.target.closest('[data-tip],[title]');
    if(!el || el.closest('.mcard')){ if(cur) hide(); return; }        // le schede MACRO hanno il loro tooltip
    // title del browser -> data-tip (cosi' non compare anche il tooltip di sistema); i title aggiornati dal codice
    // vengono ripresi al passaggio successivo
    if(el.hasAttribute('title')){ const t = el.getAttribute('title'); if(t) el.dataset.tip = t; el.removeAttribute('title'); }
    if(el === cur) return;
    hide(); cur = el;
    const text = el.dataset.tip; if(!text) return;
    timer = setTimeout(() => { if(cur !== el) return; const t = box(); if(themed()){ t.innerHTML = fmt(text); t.classList.add('fmt'); } else t.textContent = text; t.classList.add('on'); place(); }, 90);
  });
  document.addEventListener('mousemove', e => { mx = e.clientX; my = e.clientY; place(); }, {passive:true});
  document.addEventListener('mouseout', e => { if(cur && !(e.relatedTarget && cur.contains(e.relatedTarget))) hide(); });
  window.addEventListener('scroll', hide, {passive:true});
  document.addEventListener('mousedown', hide);
})();
