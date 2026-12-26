// LINGUA (17/12, prima su stock.html). Va nel <head> dopo theme.js e prima degli script della pagina.
// Scelta, in ordine:
//   1. ?lang=it / ?lang=en nell'indirizzo (resta salvata), poi la scelta salvata (sa-lang, dal selettore EN/IT);
//   2. italiano se il visitatore e' in Italia (cookie sa-geo, solo il codice del paese, scritto dalla edge function
//      netlify/edge-functions/geo.js) o se la lingua principale del browser e' l'italiano;
//   3. inglese.
// I testi stanno nella pagina accanto all'inglese: L('Price', 'Prezzo'). Senza traduzione resta l'inglese.
(function(){
  const q = new URLSearchParams(location.search).get('lang');
  let lang = null;
  try {
    if(q === 'it' || q === 'en'){ lang = q; localStorage.setItem('sa-lang', q); }
    else lang = localStorage.getItem('sa-lang');
  } catch(e) {}
  if(lang !== 'it' && lang !== 'en'){
    const geo = (document.cookie.match(/(?:^|;\s*)sa-geo=([A-Za-z]{2})/) || [])[1];
    const br = (navigator.language || '').toLowerCase();
    lang = (geo && geo.toUpperCase() === 'IT') || br.startsWith('it') ? 'it' : 'en';
  }
  document.documentElement.lang = lang;
  window.LANG = lang;
  window.IT = lang === 'it';
  window.L = (en, it) => (lang === 'it' && it != null) ? it : en;
  // la scelta va anche nell'indirizzo (?lang=): funziona pure dove il browser non salva (localStorage bloccato)
  window.setLang = l => { if(l === lang) return; try { localStorage.setItem('sa-lang', l); } catch(e) {}
    const u = new URL(location.href); u.searchParams.set('lang', l); location.replace(u.toString()); };
  // settori GICS: i nomi arrivano in inglese dai dati
  const SEC_IT = {'Information Technology': 'Tecnologia', 'Health Care': 'Sanità', 'Financials': 'Finanziari',
    'Consumer Discretionary': 'Consumi discrezionali', 'Consumer Staples': 'Beni di prima necessità', 'Industrials': 'Industriali',
    'Energy': 'Energia', 'Materials': 'Materiali', 'Utilities': 'Utility', 'Real Estate': 'Immobiliare',
    'Communication Services': 'Servizi di comunicazione', 'Other': 'Altro'};
  window.secName = s => (lang === 'it' && SEC_IT[s]) || s;
  // barra in alto: voci del menu e selettore della lingua, uguali in tutte le pagine. I nomi delle pagine restano in
  // inglese anche in italiano (deciso dall'utente 17/12), come i nomi dei fattori e dei portafogli
  const NAV = [['portfolio.html', 'Portfolios'], ['news.html', 'Daily news'], ['stocks.html', 'Explorer'],
               ['regime.html', 'Regime'], ['themes.html', 'Macro themes'], ['politicians.html', 'Smart money'], ['movers.html', 'Big movers']];
  // le pagine figlie accendono la voce del loro gruppo (insider/buyback/short/politician -> Smart money, stock -> Explorer)
  const NAV_OF = {'insider.html': 'politicians.html', 'buyback.html': 'politicians.html', 'short.html': 'politicians.html', 'politician.html': 'politicians.html', 'stock.html': 'stocks.html', 'macro.html': 'regime.html', 'theme_memory.html': 'themes.html'};
  window.navHtml = here => NAV.map(([h, nm]) => `<a href="${h}"${h === (NAV_OF[here] || here) ? ' class="here"' : ''}>${nm}</a>`).join('');
  window.langHtml = () => `<span class="langsw" title="${L('Language', 'Lingua')}">`
    + `<a class="${lang === 'en' ? 'on' : ''}" onclick="setLang('en')" lang="en">EN</a>`
    + `<a class="${lang === 'it' ? 'on' : ''}" onclick="setLang('it')" lang="it">IT</a></span>`;
})();
