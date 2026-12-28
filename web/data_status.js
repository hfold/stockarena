// BANNER STATO DATI su TUTTE le pagine (17/11/2026): legge data_status.json (src/orchestrate/data_status.py) e,
// se i prezzi non arrivano all'ultima seduta attesa (calendario NYSE) o un titolo detenuto / in un ordine non ha il
// prezzo, avvisa. Niente banner quando e' tutto allineato.
// Espone window.DATA_STATUS e l'evento 'datastatus' (portfolio.html lo usa nel riquadro NEXT OPEN).
(function(){
  const css = `
  .dsban{max-width:1280px;margin:6px auto 0;padding:9px 14px;box-sizing:border-box;font-size:15px;line-height:1.35;
    border:2px solid;display:flex;gap:12px;align-items:flex-start}
  .dsban b{font-family:'Press Start 2P',monospace;font-size:9px;letter-spacing:1px;white-space:nowrap;padding-top:3px}
  .dsban.stale{border-color:#ff3b5c;background:rgba(255,59,92,.10);color:#ffd0d8} .dsban.stale b{color:#ff3b5c}
  .dsban.warning{border-color:#ff9f1c;background:rgba(255,159,28,.08);color:#ffe2bd} .dsban.warning b{color:#ff9f1c}
  .dsban.note{border-color:rgba(107,92,165,.6);background:rgba(107,92,165,.08);color:#b9b0d9} .dsban.note b{color:#b9b0d9}
  .dsban p{margin:0}`;
  const st = document.createElement('style'); st.textContent = css; document.head.appendChild(st);
  const T = (en, it) => (typeof window.L === 'function' ? window.L(en, it) : en);   // lingua dove c'e' i18n.js
  fetch('data_status.json?v=' + Date.now()).then(r => r.ok ? r.json() : null).then(s => {
    if(!s) return;
    // GIRI FERMI (24/11): data_status.json lo scrive il giro; se i giri si bloccano per giorni resta 'ok' sulla
    // seduta vecchia. Con il calendario che contiene (sedute NYSE dalla libreria) la seduta attesa si ricalcola
    // QUI, adesso: se una seduta chiusa manca e mancano meno di 2 ore alla prossima apertura (o e' gia' passata),
    // gli ordini di quell'apertura sarebbero decisi su prezzi vecchi -> rosso. Prima di allora e' il normale
    // attesa del giro notturno (01:15 UTC, anche con ore di ritardo) e non si dice nulla.
    if(s.status !== 'stale' && Array.isArray(s.calendar) && s.last_session){
      const now = Date.now(), H2 = 2 * 3600e3;
      const done = s.calendar.filter(c => Date.parse(c.ready) <= now);
      const exp = done.length ? done[done.length - 1] : null;
      const nxt = exp && s.calendar.find(c => c.s > exp.s);
      if(exp && exp.s > s.last_session && (!nxt || now >= Date.parse(nxt.open) - H2)){
        const miss = s.calendar.filter(c => c.s > s.last_session && c.s <= exp.s).length;
        s.status = 'stale'; s.expected_session = exp.s; s.next_open = nxt ? nxt.s : s.next_open;
        const gen = s.generated.slice(0, 16).replace('T', ' ');
        s.messages = [T(`Prices stop at the close of ${s.last_session}, but the session of ${exp.s} is missing `
          + `(${miss} session${miss > 1 ? 's' : ''} behind): the daily run has not updated the site since `
          + `${gen} UTC. Portfolios and next-open orders are NOT valid.`,
          `I prezzi si fermano alla chiusura del ${s.last_session}, ma manca la seduta del ${exp.s} `
          + `(${miss} ${miss > 1 ? 'sedute' : 'seduta'} indietro): il giro giornaliero non aggiorna il sito dal `
          + `${gen} UTC. Portafogli e ordini della prossima apertura NON sono validi.`)];
      }
    }
    window.DATA_STATUS = s;
    window.dispatchEvent(new CustomEvent('datastatus', {detail: s}));
    // BANNER GLOBALE solo se manca una SEDUTA (e' sbagliato tutto). Un titolo senza prezzo (warning) si mostra
    // SOLO nella scheda dei portafogli che lo tengono o lo devono comprare/vendere (portfolio.html, dsHoles);
    // la nota sui dati ETF solo sulla pagina NEWS, l'unica che li usa
    // DATI NON AGGIORNATI (18/12, utente): niente banner sul sito, l'avviso arriva su Telegram alle chat di /gapsalert
    // (netlify/functions/stale-watch.mjs, stessa regola). window.DATA_STATUS resta, per chi lo usa nella pagina.
    let cls, lbl, msgs;
    if(s.status === 'stale') return;
    else if(s.etf_asof && s.last_session && s.etf_asof < s.last_session && /news\.html/.test(location.pathname)){
      cls = 'note'; lbl = 'NOTE'; msgs = s.messages.filter(m => /^ETF data/.test(m)); }
    // BILANCI IN RITARDO su EDGAR (04/12): sulla lista dei titoli tutti, sulla pagina di un titolo solo il suo
    // SERIE MACRO FERME (27/12, FRED): solo sulla pagina Regime, l'unica che le usa
    else if((s.macro_stale || []).length && /regime\.html/.test(location.pathname)){
      cls = 'note'; lbl = T('NOTE', 'NOTA');
      const ls = s.macro_stale.map(x => `${x.label} ${T('stops at', 'ferma al')} ${x.last || '–'}`).join(', ');
      msgs = [T(`Macro data from FRED is not updating (${ls}): this page shows the last reading.`,
                `I dati macro di FRED non si aggiornano (${ls}): la pagina mostra l'ultima lettura.`)]; }
    else if((s.fundamentals_lag || []).length && /stocks\.html/.test(location.pathname)){
      cls = 'note'; lbl = 'NOTE'; msgs = s.messages.filter(m => /^Financial data of/.test(m)); }
    else if(/stock\.html/.test(location.pathname)){
      const t = (new URLSearchParams(location.search).get('t') || '').toUpperCase();
      const x = (s.fundamentals_lag || []).find(l => l.ticker === t);
      if(!x) return;
      cls = 'note'; lbl = T('NOTE', 'NOTA');
      msgs = [T(`${t} filed a new report on ${x.filed}, but EDGAR has not loaded its numbers yet: value, quality and `
              + `growth still use the report filed on ${x.data_until}.`,
              `${t} ha depositato un nuovo bilancio il ${x.filed}, ma EDGAR non ne ha ancora caricato i numeri: value, quality e `
              + `growth usano ancora il bilancio depositato il ${x.data_until}.`)];
    }
    else return;
    const b = document.createElement('div');
    b.className = 'dsban ' + cls;
    b.innerHTML = `<b>${lbl}</b><div>${msgs.map(m => `<p>${m}</p>`).join('')}</div>`;
    const top = document.querySelector('header.topbar, header.tb');
    if(top) top.insertAdjacentElement('afterend', b); else document.body.prepend(b);
  }).catch(() => {});
})();
