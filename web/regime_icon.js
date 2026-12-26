// ICONA REGIME nella barra in alto di TUTTE le pagine: quadratino col momentum SPY (0-100, da recap.json) disegnato
// come un gauge "fear & greed" (arco a tre fasce bearish / neutral / bullish, pallino sul valore, numero dentro).
// Click -> pagina REGIME. Stile iniettato qui, cosi' le pagine includono solo questo file.
(function(){
  const css = `
  .topbar .rgicon{margin-left:auto;margin-right:60px;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:1px;
    width:62px;height:56px;box-sizing:border-box;padding:4px 0 3px;text-decoration:none;border:2px solid rgba(0,255,249,.55);
    border-radius:4px;background:rgba(26,11,61,.75);box-shadow:0 0 8px rgba(0,255,249,.15);transition:border-color .15s,box-shadow .15s}
  .topbar .rgicon:hover{border-color:#00fff9;box-shadow:0 0 12px rgba(0,255,249,.4)}
  .topbar .rgicon .rgk{font-family:'VT323',monospace;font-size:10px;letter-spacing:1px;color:#00fff9;line-height:1}
  .topbar .rgicon svg{display:block;width:auto;height:auto;background:none;border:none}`;   /* portfolio.html ha uno stile generico su svg (grafici) */
  const st = document.createElement('style'); st.textContent = css; document.head.appendChild(st);
  const bar = document.querySelector('.topbar'); if(!bar) return;
  const a = document.createElement('a');
  a.className = 'rgicon'; a.href = 'regime.html?view=trend'; a.hidden = true;
  a.innerHTML = '<span class="rgk">MOMENTUM</span><span class="rgg"></span>';
  bar.appendChild(a);
  fetch('recap.json?v=' + Date.now()).then(r => r.json()).then(j => {
    const s = j.spy_momentum; if(!s) return;
    const col = s.label === 'BULLISH' ? '#39ff14' : (s.label === 'BEARISH' ? '#ff3131' : '#ffe600');
    const v = Math.max(0, Math.min(100, s.value));
    const W = 54, R = 22, cx = 27, cy = 26, sw = 6;
    const pt = (ang, r) => [cx + r * Math.cos(Math.PI * ang / 180), cy - r * Math.sin(Math.PI * ang / 180)];
    const arc = (a1, a2, c) => { const [x1, y1] = pt(a1, R), [x2, y2] = pt(a2, R);
      return `<path d="M${x1.toFixed(1)} ${y1.toFixed(1)} A${R} ${R} 0 0 1 ${x2.toFixed(1)} ${y2.toFixed(1)}" fill="none" stroke="${c}" stroke-width="${sw}"/>`; };
    // stesse soglie delle fasi: 0-33 bearish, 34-66 neutral, 67-100 bullish (fasce staccate)
    const bands = arc(180, 123, '#ff3131') + arc(117, 63, '#ffe600') + arc(57, 0, '#39ff14');
    const [dx, dy] = pt(180 - v * 1.8, R);
    const dot = `<circle cx="${dx.toFixed(1)}" cy="${dy.toFixed(1)}" r="4" fill="#fff" stroke="#140a2e" stroke-width="1.5"/>`;
    const num = `<text x="${cx}" y="${cy - 1}" text-anchor="middle" font-family="'Press Start 2P',monospace" font-size="10" fill="${col}">${s.value}</text>`;
    a.querySelector('.rgg').innerHTML = `<svg width="${W}" height="${cy + 4}" viewBox="-2 -2 ${W + 4} ${cy + 6}">${bands}${dot}${num}</svg>`;
    a.title = `SPY momentum (trend strength) ${s.value}/100 ${s.label}`;
    a.hidden = false;
  }).catch(() => {});
})();
