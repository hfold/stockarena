// TEMA e MODALITA' (16/12, prima su stock.html). Va incluso nel <head> PRIMA del CSS della pagina, cosi' la pagina
// non lampeggia nel tema sbagliato. Scelto 16/12: PAPER, di default NOTTE (non segue il dispositivo), il pulsante
// passa a giorno e la scelta resta salvata (sa-mode). ?theme= e ?mode= nell'indirizzo per provare.
(function(){
  const q = new URLSearchParams(location.search), root = document.documentElement;
  const THEMES = ['paper'];
  const fam = t => 'paper';   // struttura comune: le varianti di PAPER ne condividono l'impaginazione
  let th = q.get('theme');
  if(THEMES.includes(th)) localStorage.setItem('sa-theme', th); else th = localStorage.getItem('sa-theme');
  if(!THEMES.includes(th)) th = 'paper';
  root.dataset.theme = th; root.dataset.family = fam(th);
  root.dataset.mode = q.get('mode') || localStorage.getItem('sa-mode') || 'night';
  const fire = () => dispatchEvent(new Event('themechange'));
  window.THEME = {
    themes: THEMES,
    setMode(m){ localStorage.setItem('sa-mode', m); root.dataset.mode = m; fire(); },
    toggleMode(){ this.setMode(root.dataset.mode === 'night' ? 'day' : 'night'); },
    setTheme(t){ localStorage.setItem('sa-theme', t); root.dataset.theme = t; root.dataset.family = fam(t); fire(); },
  };
})();
// valore di una variabile del tema (per i colori dell'SVG)
function tok(name){ return getComputedStyle(document.documentElement).getPropertyValue(name).trim(); }
// CTRL/CMD+CLICK e CLICK CENTRALE (29/12): righe e titoli cliccabili sono onclick="location.href='...'" (non link veri),
// che il browser non apre in un'altra scheda. Qui, prima dell'onclick, con Ctrl/Cmd o tasto centrale la pagina si apre
// in una scheda nuova. Il primo onclick risalendo dal punto cliccato decide: se non e' un location.href non si tocca.
(function(){
  function newTab(e){
    if(!(e.ctrlKey || e.metaKey || e.button === 1)) return;
    if(e.target.closest && e.target.closest('a[href]')) return;      // i link veri li gestisce il browser
    for(let el = e.target; el && el !== document; el = el.parentElement){
      const oc = el.getAttribute && el.getAttribute('onclick');
      if(!oc) continue;
      const m = oc.match(/location\.href\s*=\s*'([^']+)'/);
      if(!m) return;
      e.preventDefault(); e.stopImmediatePropagation();
      window.open(m[1], '_blank');
      return;
    }
  }
  document.addEventListener('click', newTab, true);
  document.addEventListener('auxclick', newTab, true);
})();
