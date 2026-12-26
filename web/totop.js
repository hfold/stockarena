// FRECCIA "TORNA IN CIMA" su TUTTE le pagine: cerchio scuro in basso a destra con la freccia verso l'alto,
// compare quando si scende di una schermata, click = risale in cima. Stile iniettato qui, come regime_icon.js.
(function(){
  const css = `
  .totop{position:fixed;right:28px;bottom:28px;z-index:9000;width:52px;height:52px;border-radius:50%;
    display:flex;align-items:center;justify-content:center;cursor:pointer;background:rgba(26,11,61,.92);
    border:2px solid rgba(0,255,249,.55);box-shadow:0 4px 16px rgba(0,0,0,.55),0 0 10px rgba(0,255,249,.18);
    opacity:0;transform:translateY(12px);pointer-events:none;transition:opacity .2s,transform .2s,border-color .15s,box-shadow .15s}
  .totop.show{opacity:1;transform:none;pointer-events:auto}
  .totop:hover{border-color:#00fff9;box-shadow:0 4px 16px rgba(0,0,0,.55),0 0 14px rgba(0,255,249,.45)}
  .totop svg{display:block;width:auto;height:auto;background:none;border:none}`;
  const st = document.createElement('style'); st.textContent = css; document.head.appendChild(st);
  const b = document.createElement('div');
  b.className = 'totop'; b.title = 'back to top';
  b.innerHTML = '<svg width="22" height="14" viewBox="0 0 22 14"><path d="M2 12 L11 3 L20 12" fill="none" stroke="#00fff9" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/></svg>';
  b.onclick = () => window.scrollTo({top:0, behavior:'smooth'});
  document.body.appendChild(b);
  const upd = () => b.classList.toggle('show', window.scrollY > window.innerHeight * 0.8);
  window.addEventListener('scroll', upd, {passive:true}); upd();
})();
