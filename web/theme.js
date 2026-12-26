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
