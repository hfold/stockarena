// BADGE DEL MOMENTUM DI SPY nella barra in alto di ogni pagina (18/12, al posto della vecchia regime_icon.js): forza del
// trend di SPY 0-100 (recap.json spy_momentum, la stessa di REGIME > Forza del trend): indicatore a semicerchio, TREND, il numero nel colore della
// fascia (ribassista 0-33 / neutrale / rialzista 67-100) e il verso contro la settimana prima (▲ ▼, ■ stabile).
// Click -> REGIME > Forza del trend. Stile iniettato qui: le pagine includono solo questo file.
(function(){
  const css = `
  .tb .tgb{display:inline-flex;align-items:center;gap:7px;font-size:12.5px;color:var(--text2);padding:3px 12px 3px 9px;border:1px solid var(--line);
    border-radius:999px;white-space:nowrap;text-decoration:none;transition:border-color .15s,color .15s}
  .tb .tgb:hover{color:var(--text);border-color:var(--text2);text-decoration:none}
  .tb .tgb .ar{font-size:10px}
  .tb .tgb svg{display:block;flex:none}
  .tb .tgb b{font-family:var(--f-num);font-weight:600;font-size:14px;color:var(--text)}
  .tb .tgb .k{font-size:10.5px;letter-spacing:1.1px;text-transform:uppercase;color:var(--muted);font-weight:600}
`;
  const st = document.createElement('style'); st.textContent = css; document.head.appendChild(st);
  const IT = window.IT, L = (en, it) => IT ? it : en;
  const LAB = {BULLISH: [L('bullish', 'rialzista'), 'var(--pos)'], NEUTRAL: [L('neutral', 'neutrale'), 'var(--warn)'], BEARISH: [L('bearish', 'ribassista'), 'var(--neg)']};
  function gauge(v){
    const R = 13, cx = 16, cy = 16, sw = 4.5;
    const pt = a => [cx + R * Math.cos(Math.PI * a / 180), cy - R * Math.sin(Math.PI * a / 180)];
    const arc = (a1, a2, c) => { const [x1, y1] = pt(a1), [x2, y2] = pt(a2);
      return `<path d="M${x1.toFixed(1)} ${y1.toFixed(1)} A${R} ${R} 0 0 1 ${x2.toFixed(1)} ${y2.toFixed(1)}" fill="none" style="stroke:${c}" stroke-width="${sw}"/>`; };
    // stesse soglie della pagina: 0-33 ribassista, 34-66 neutrale, 67-100 rialzista (fasce staccate), pallino sul valore
    const [dx, dy] = pt(180 - Math.max(0, Math.min(100, v)) * 1.8);
    return `<svg width="32" height="19" viewBox="0 0 32 19">${arc(180, 123, 'var(--neg)')}${arc(117, 63, 'var(--warn)')}${arc(57, 0, 'var(--pos)')}`
      + `<circle cx="${dx.toFixed(1)}" cy="${dy.toFixed(1)}" r="3.6" style="fill:var(--text);stroke:var(--bg)" stroke-width="1.5"/></svg>`;
  }
  function put(){
    const tools = document.querySelector('.tb .tools'); if(!tools) return;
    fetch('recap.json?v=' + Date.now()).then(r => r.json()).then(j => {
      const s = j.spy_momentum; if(!s || s.value == null) return;
      const [lab, col] = LAB[s.label] || [s.label, 'var(--text2)'];
      // verso: contro la settimana prima (stabile se si muove di meno di 3 punti)
      const ser = s.series || [], prev = ser.length >= 2 ? ser[ser.length - 2].mom : null, d = prev == null ? 0 : s.value - prev;
      const [ar, acol, aw] = d >= 3 ? ['▲', 'var(--pos)', L('rising', 'in salita')] : d <= -3 ? ['▼', 'var(--neg)', L('falling', 'in discesa')] : ['■', 'var(--muted)', L('stable', 'stabile')];
      const a = document.createElement('a');
      a.className = 'tgb'; a.href = 'regime.html?view=trend';
      a.innerHTML = `${gauge(s.value)}<span class="k">${L('Trend', 'Trend')}</span><b style="color:${col}">${s.value}</b><span class="ar" style="color:${acol}">${ar}</span>`;
      a.title = L(`Trend strength of SPY: ${s.value}/100, ${lab}; ${aw}${prev != null ? ` (${prev} a week earlier)` : ''}.`, `Forza del trend di SPY: ${s.value}/100, ${lab}; ${aw}${prev != null ? ` (${prev} la settimana prima)` : ''}.`) + ' ' + L(`Weekly momentum (recent weeks weigh more) ranked against the last ${s.window_months || 36} months: 67 or more = bullish, 33 or less = bearish. Click for Regime > Trend strength.`,
                  `Momentum settimanale (le settimane recenti pesano di più) messo in classifica sugli ultimi ${s.window_months || 36} mesi: 67 o più = rialzista, 33 o meno = ribassista. Clicca per Regime > Forza del trend.`);
      tools.insertBefore(a, tools.firstChild);
    }).catch(() => {});
  }
  if(document.readyState === 'loading') document.addEventListener('DOMContentLoaded', put); else put();
})();
