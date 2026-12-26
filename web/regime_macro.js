// REGIME > CURRENT / STATS (ex pagina MACRO, unita a REGIME il 12/12): fase Fed x inflazione, cosa ha funzionato,
// strade d'uscita, storia. Tutto dentro una funzione: i nomi non toccano quelli della pagina regime.html.
// 18/12: tema PAPER e testi in inglese e italiano (L()); colori dei 6 regimi in regime_macro.css (--rg-*), letti con tok()
// per l'SVG e ridisegnati al cambio giorno/notte. I dati (nomi delle epoche, racconti) restano in inglese.
(function(){
'use strict';
let NOW = null, HIST = null;
const ORDER = ['hike_up','hike_down','hold_up','hold_down','cut_up','cut_down'];
// colori dei regimi e del tema per l'SVG (valori del modo attuale); nell'HTML si usa var(--rg-...) / var(--...)
const SCOL = {}, C = {};
function readCols(){
  ORDER.forEach(c => { SCOL[c] = tok('--rg-'+c) || '#888'; });
  ['text','text2','muted','line','line2','c-grid','bg','surface','surface2','pos','neg','warn','accent','accent2','c-ma','c-spy']
    .forEach(k => { C[k] = tok('--'+k); });
}
const RV = c => `var(--rg-${c})`;
const FEDW = {hike:L('Fed hiking','Fed che alza i tassi'), hold:L('Fed on hold','Fed ferma'), cut:L('Fed cutting','Fed che taglia')};
const INFW = {up:L('inflation rising','inflazione in salita'), down:L('inflation cooling','inflazione in calo')};
const SNL = c => c ? `${FEDW[c.split('_')[0]]} · ${INFW[c.split('_')[1]]}` : '–';
// short form with arrows: Fed ↑ hiking, → on hold, ↓ cutting; inflation ↑ rising, ↓ cooling
const ARW = a => `<span class="arw">${a}</span>`;
const SN = c => c ? `Fed ${ARW(({hike:'↑',hold:'→',cut:'↓'})[c.split('_')[0]])} · ${L('Inflation','Inflazione')} ${ARW(({up:'↑',down:'↓'})[c.split('_')[1]])}` : '–';
const MON = IT ? ['gen','feb','mar','apr','mag','giu','lug','ago','set','ott','nov','dic']
               : ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
const ym = s => s ? `${MON[+s.slice(5,7)-1]} ${s.slice(0,4)}` : '';
const ymd = s => s ? `${+s.slice(8,10)} ${MON[+s.slice(5,7)-1]} ${s.slice(0,4)}` : '';
const pct = (v, d=0) => v==null ? '–' : `${(v*100).toFixed(d)}%`;
const sgn = (v, d=1) => v==null ? '–' : `${v>0?'+':''}${(+v).toFixed(d)}`;
const esc = s => String(s).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const short = l => l.replace(/ \(.*\)/,'');
const cap = s => s.charAt(0).toUpperCase() + s.slice(1);
const mo = n => IT ? `${n} ${n===1?'mese':'mesi'}` : `${n} mo`;
const POSC = v => v>=0 ? 'var(--pos)' : 'var(--neg)';
// ultimo anno coi dati (le etichette 1966-AAAA e 1996-AAAA seguono i dati, non un anno scritto a mano)
const YE = () => (NOW && NOW.asof ? NOW.asof.slice(0,4) : String(new Date().getFullYear()));
// nomi fissi che arrivano dai dati in inglese (voci, attivi, fattori, settori, gruppi): in italiano si traducono qui
const ALAB = {'Fed funds':'Fed funds', 'Inflation, 1 year':'Inflazione, 1 anno', 'Core inflation':'Inflazione core',
  '10Y Treasury':'Treasury 10 anni', 'Real 10Y (TIPS)':'Reale 10 anni (TIPS)', 'Oil (WTI)':'Petrolio (WTI)',
  'S&P 500, 1 year':'S&P 500, 1 anno', 'Oil, 1 year':'Petrolio, 1 anno', 'Gold, 1 year':'Oro, 1 anno',
  'Dollar, 1 year':'Dollaro, 1 anno', 'Unemployment':'Disoccupazione',
  'US stocks (over cash)':'Azioni USA (oltre la liquidità)', '10Y Treasury (over cash)':'Treasury 10 anni (oltre la liquidità)',
  'Gold (over cash)':'Oro (oltre la liquidità)', 'Oil (over cash)':'Petrolio (oltre la liquidità)', 'US dollar':'Dollaro USA',
  'Value (cheap minus expensive)':'Value (economiche meno care)', 'Quality (profitable minus weak)':'Quality (redditizie meno deboli)',
  'Momentum (winners minus losers)':'Momentum (vincenti meno perdenti)', 'Low volatility (calm minus volatile)':'Low volatility (tranquille meno volatili)',
  'Energy':'Energia', 'Utilities':'Utility', 'Health care':'Sanità', 'Consumer staples':'Beni di prima necessità',
  'Consumer durables (autos...)':'Beni durevoli (auto...)', 'Retail':'Commercio al dettaglio', 'Technology':'Tecnologia',
  'Financials':'Finanziari', 'Manufacturing':'Manifattura', 'Chemicals':'Chimica', 'Telecom':'Telecomunicazioni',
  'Stocks':'Azioni', 'Bonds':'Obbligazioni', 'Gold':'Oro', 'Oil':'Petrolio', 'Cash':'Liquidità',
  'Asset classes':'Classi di attivi', 'Factors':'Fattori', 'Sectors vs market':'Settori contro il mercato'};
const lab = s => (IT && ALAB[s]) || s;

// ── chart tooltip ──
const T = document.getElementById('ctip');
function tipShow(html, ev){ T.innerHTML = html; T.classList.add('on'); tipMove(ev); }
function tipMove(ev){
  const pad = 16, w = T.offsetWidth, h = T.offsetHeight;
  let x = ev.clientX + pad, y = ev.clientY + pad;
  if(x + w > innerWidth - 8) x = ev.clientX - w - pad;
  if(y + h > innerHeight - 8) y = ev.clientY - h - pad;
  T.style.left = Math.max(4, x) + 'px'; T.style.top = Math.max(4, y) + 'px';
}
function tipHide(){ T.classList.remove('on'); }
document.addEventListener('mouseover', e => { const el = e.target.closest('[data-ct]'); if(el) tipShow(el.dataset.ct, e); });
document.addEventListener('mousemove', e => { if(e.target.closest('[data-ct]')) tipMove(e); });
document.addEventListener('mouseout', e => { if(e.target.closest('[data-ct]')) tipHide(); });
const ct = html => `data-ct="${esc(html)}"`;
const INFO = html => ` <span class="info" ${ct(html)}>i</span>`;
// click: fattori e settori sotto le azioni, "come e' fatta la pagina", riquadro del cambio di regime -> la sua strada
document.addEventListener('click', e => {
  const a = e.target.closest('[data-act]'); if(!a) return;
  if(a.dataset.act==='more'){ a.classList.toggle('open'); document.querySelectorAll('#view-now .wmore').forEach(r=>r.classList.toggle('on')); }
  else if(a.dataset.act==='method'){ a.classList.toggle('open'); const m = a.nextElementSibling; if(m) m.classList.toggle('on'); }
  else if(a.dataset.act==='road'){ const r = document.getElementById('road-'+a.dataset.road); if(r) r.scrollIntoView({behavior:'smooth', block:'start'}); }
});

const lin = (d0, d1, r0, r1) => v => r0 + (v - d0) / (d1 - d0 || 1) * (r1 - r0);
function ticks(lo, hi, n=5){
  const span = hi - lo || 1, raw = span / n, mag = Math.pow(10, Math.floor(Math.log10(raw)));
  const step = [1,2,2.5,5,10].map(k=>k*mag).find(s => span/s <= n) || mag*10;
  const out = []; for(let v = Math.ceil(lo/step)*step; v <= hi + 1e-9; v += step) out.push(+v.toFixed(10)); return out;
}
const SW = (c, cls='') => `<i class="sw ${cls}" style="background:${c};border-color:${c}"></i>`;

// la pagina (regime.html) sceglie la vista; qui si mostra e si disegna. TAB = vista chiesta, anche prima dei dati.
let TAB = null;
function showTab(t){
  TAB = t;
  document.getElementById('view-now').style.display = t==='now' ? '' : 'none';
  document.getElementById('view-hist').style.display = t==='hist' ? '' : 'none';
  if(t==='hist') renderHist(); else renderNow();
}
window.MACRO = {show: showTab, zoom: id => zoomEra(id), mode: k => { HMODE = k; renderHist(); }};

// small line chart: series [[ym, v]], dashed thresholds, tooltip per month
function spark(series, o){
  if(!series || !series.length) return '';
  const w=o.w, h=o.h, pl=2, pr=5, pt=5, pb=5;
  const exs = o.extra ? o.extra.slice(-series.length) : null;
  const vals = series.map(d=>d[1]).concat((exs||[]).map(d=>d[1])).concat(o.thr||[]).concat(o.zero?[0]:[]);
  let lo = Math.min(...vals), hi = Math.max(...vals); if(hi-lo<1e-9){hi+=1;lo-=1;}
  const pad=(hi-lo)*0.08; lo-=pad; hi+=pad;
  const x = lin(0, series.length-1, pl, w-pr), y = lin(lo, hi, h-pb, pt);
  const path = (s, c, wd, dash) => `<polyline fill="none" stroke="${c}" stroke-width="${wd}" stroke-linejoin="round" stroke-linecap="round"${dash?` stroke-dasharray="${dash}"`:''} points="${s.map((d,i)=>`${x(i).toFixed(1)},${y(d[1]).toFixed(1)}`).join(' ')}"/>`;
  const thr = (o.thr||[]).map(t=>`<line x1="${pl}" x2="${w-pr}" y1="${y(t)}" y2="${y(t)}" stroke="${C.muted}" stroke-width="1" stroke-dasharray="3 3"/>`).join('');
  const zero = o.zero ? `<line x1="${pl}" x2="${w-pr}" y1="${y(0)}" y2="${y(0)}" stroke="${C.line}" stroke-width="1"/>` : '';
  // o.frame: linee di sfondo in posizioni fisse (sopra, meta', sotto), cosi' due grafici affiancati hanno la griglia alla stessa altezza
  const grid = (o.frame ? [lo, (lo+hi)/2, hi] : ticks(lo, hi, 3)).map(v=>`<line x1="${pl}" x2="${w-pr}" y1="${y(v).toFixed(1)}" y2="${y(v).toFixed(1)}" stroke="${C['c-grid']}" stroke-width="1"/>`).join('');
  const ex = exs ? path(exs, o.extraColor, 1.5, '4 3') : '';
  const bw = (w-pl-pr)/series.length;
  const hits = series.map((d,i)=>`<rect x="${(x(i)-bw/2).toFixed(1)}" y="0" width="${bw.toFixed(1)}" height="${h}" fill="transparent" ${ct(`${ym(d[0])}: <b>${d[1]}${o.unit||''}</b>`+(exs&&exs[i]?`<br><span class=k>${o.extraName||''} ${exs[i][1]}${o.unit||''}</span>`:''))}/>`).join('');
  const last = series[series.length-1];
  return `<svg width="100%" viewBox="0 0 ${w} ${h}" style="${o.fill?'':`max-width:${w}px;`}display:block">${grid}${zero}${thr}${ex}${path(series,o.color,2)}
    <circle cx="${x(series.length-1)}" cy="${y(last[1])}" r="3.5" fill="${o.color}" stroke="${C.bg}" stroke-width="2"/>${hits}</svg>`;
}

const cellTxt = c => c ? `${sgn(c.ann)}%` : '–';
const star = c => c.robust ? ' <span class="rg-star">★</span>' : (c.one_half ? ` <span class="h96" ${ct(L('This regime was rare before 1996 (under 2 years of months), so this result rests on the years since 1996 only.',"Questo regime era raro prima del 1996 (meno di 2 anni di mesi), quindi questo risultato si basa solo sugli anni dal 1996."))}>${L('since 1996','dal 1996')}</span>` : '');
const vcol = c => c && c.ann>=0 ? 'var(--pos)' : 'var(--neg)';
const sxh = (id, title, sub, right) => `<section class="sx" id="${id}"><div class="sxh"><h2>${title}</h2>${sub?`<span class="sub">${sub}</span>`:''}${right?`<span class="right">${right}</span>`:''}</div>`;

// ═══════════════════════════ NOW ═══════════════════════════
function renderNow(){
  if(!NOW) return;
  readCols();
  const N = NOW, g = N.regime, fed = N.gauges.fed, inf = N.gauges.inflation;
  const chip = c => {
    const yoy = c.key.endsWith('_yoy');
    const v = c.value==null ? '–' : (yoy ? sgn(c.value, 0)+'%' : (c.unit==='$' ? '$'+c.value : c.value + (c.unit==='%'?'%':'')));
    const ch = c.chg6==null ? '' : `<i>${c.chg6>0?'▲':(c.chg6<0?'▼':'■')}${Math.abs(c.chg6)}</i>`;
    return `<span class="chip" ${ct(`<b>${lab(c.label)}</b><br>${v} (${ym(c.date)})<br><span class=k>${L('change over 6 months','variazione in 6 mesi')}: ${c.chg6==null?'–':sgn(c.chg6, yoy||c.unit==='$' ? 0 : 2)}</span>`)}>${lab(c.label)}<b>${v}</b>${ch}</span>`;
  };
  const ECON = ['ff','infl','core','unr'];
  const chipsEcon = ECON.map(k=>N.context.find(c=>c.key===k)).filter(Boolean).map(chip).join('');
  const chipsMkt = N.context.filter(c=>!ECON.includes(c.key)).map(chip).join('');
  const ff6 = fed.ff - fed.chg6, it = N.triggers.find(t=>t.kind==='infl');
  const NC = N.fed_nowcast, mv = NC && NC.moves && NC.moves.length ? NC.moves[NC.moves.length-1] : null;
  const fedTxt = IT
    ? `${({hold:'Ferma', hike:'Alza i tassi', cut:'Taglia'})[g.fed]}: ${f2(fed.ff)}% contro il ${f2(ff6)}% di sei mesi prima (${sgn(fed.chg6,2)}).`
      + (mv ? `<br>Dal ${ymd(mv.date)} il tasso giornaliero è ${f2(mv.to)}% (prima ${f2(mv.from)}%).` : '')
    : `${g.fed==='hold'?'On hold':(g.fed==='hike'?'Hiking':'Cutting')}: ${f2(fed.ff)}% against ${f2(ff6)}% six months earlier (${sgn(fed.chg6,2)}).`
      + (mv ? `<br>Since ${ymd(mv.date)} the daily rate is ${f2(mv.to)}% (${f2(mv.from)}% before).` : '');
  const infTxt = !it ? '' : IT
    ? `${g.infl==='up'?'In salita':'In calo'}: in media sui 3 mesi è al ${f2(it.value)}%, contro il ${f2(it.value - inf.dir)}% di sei mesi prima (${sgn(inf.dir,2)}).`
    : `${g.infl==='up'?'Rising':'Cooling'}: averaged over 3 months it is ${f2(it.value)}%, against ${f2(it.value - inf.dir)}% six months earlier (${sgn(inf.dir,2)}).`;
  // month by month: the regime and how markets did that month and over the whole stretch
  const HM = HIST ? HIST.months : null, hi = d => HM ? HM.date.indexOf(d) : -1;
  const chg = (k, i) => (HM && i>0 && HM[k][i]!=null && HM[k][i-1]) ? (HM[k][i]/HM[k][i-1]-1)*100 : null;
  const pc = v => v==null ? '–' : `<b style="color:${POSC(v)}">${sgn(v)}%</b>`;
  const stripTip = (d, c, j) => {
    const i = hi(d); let t = `<b>${ym(d)}</b> · <span style='color:${RV(c)}'>${SNL(c)}</span>`;
    if(i < 0) return t;
    t += `<br><span class=k>S&amp;P 500 (${ARW('≈')} SPY)</span> ${pc(HM.eq[i])}<br><span class=k>${L('gold','oro')}</span> ${pc(chg('gold', i))}<br><span class=k>${L('oil','petrolio')}</span> ${pc(chg('oil', i))}`;
    let a = j, b = j; while(a>0 && N.recent[a-1][1]===c) a--; while(b<N.recent.length-1 && N.recent[b+1][1]===c) b++;
    let r = 1, n = 0; for(let q=a;q<=b;q++){ const k = hi(N.recent[q][0]); if(k>=0 && HM.eq[k]!=null){ r *= 1 + HM.eq[k]/100; n++; } }
    if(n) t += `<br><span class=k>${L('stocks over this stretch','azioni in questo tratto')} (${ym(N.recent[a][0])} – ${b===N.recent.length-1?L('now','oggi'):ym(N.recent[b][0])}, ${mo(b-a+1)})</span> ${pc((r-1)*100)}`;
    return t; };
  const strip = N.recent.map(([d,c],j)=>`<span style="background:${RV(c)}" ${ct(stripTip(d, c, j))}></span>`).join('');
  const W = N.works, TT = N.this_time, tmap = TT ? Object.fromEntries(TT.items.map(x=>[x.key,x])) : {};
  // la Fed ha gia' mosso il tasso nel mese dopo l'ultima media mensile: riquadro a destra della testata verso il regime
  // che arriva appena esce la media (spiegazione nel tooltip, click = la strada qui sotto, che sta in cima)
  const fedNext = (()=>{
    if(!NC || NC.state===g.fed) return '';
    const nxt = `${NC.state}_${g.infl}`, M = ym(NC.month), nm = MON[(+NC.month.slice(5,7))%12];
    const line = NC.ref + (NC.state==='cut' ? -0.25 : 0.25);
    let tip;
    if(IT){
      const word = {hike:'che alza i tassi', cut:'che taglia', hold:'ferma'}[NC.state];
      const act = mv ? `La Fed ha ${mv.to>mv.from?'alzato':'tagliato'} il tasso: tasso effettivo giornaliero <b>${f2(mv.to)}%</b> dal ${ymd(mv.date)} (prima ${f2(mv.from)}%).<br>` : '';
      const avg = NC.complete ? `media di ${M} <b>${f2(NC.est)}%</b>` : `media di ${M} circa <b>${f2(NC.est)}%</b> se il tasso resta lì`;
      const cmp = NC.state==='hold' ? `entro 0.25 dal ${f2(NC.ref)}% di sei mesi prima` : `${NC.state==='hike'?'sopra':'sotto'} la soglia del ${f2(line)}%`;
      tip = `<b>Cambio di regime in corso</b><br>${act}${cap(avg)}, ${cmp}: il regime segnerà la Fed <b>${word}</b> quando esce il dato di ${M} (inizio ${nm}). L'inflazione resta ${g.infl==='up'?'in salita':'in calo'} almeno fino al CPI di ${M}.<br><br>`
        + `<span class=k>Il regime usa la media mensile dei Fed funds, che esce a inizio del mese dopo; il tasso giornaliero (FRED, DFF) esce il giorno dopo. Noti ${NC.days_known} giorni su ${NC.days}. Clicca per la strada qui sotto.</span>`;
    } else {
      const word = {hike:'hiking', cut:'cutting', hold:'on hold'}[NC.state];
      const act = mv ? `The Fed ${mv.to>mv.from?'raised':'cut'} its rate: daily effective rate <b>${f2(mv.to)}%</b> since ${ymd(mv.date)} (${f2(mv.from)}% before).<br>` : '';
      const avg = NC.complete ? `${M} average <b>${f2(NC.est)}%</b>` : `${M} average about <b>${f2(NC.est)}%</b> if the rate stays there`;
      const cmp = NC.state==='hold' ? `within 0.25 of the ${f2(NC.ref)}% of six months earlier` : `${NC.state==='hike'?'above':'below'} the ${f2(line)}% line`;
      tip = `<b>Regime change under way</b><br>${act}${avg}, ${cmp}: the Fed side turns to <b>${word}</b> when the ${M} figure comes out (early ${nm}). Inflation stays ${g.infl==='up'?'rising':'cooling'} at least until the ${M} CPI.<br><br>`
        + `<span class=k>The regime uses the monthly average of the Fed funds rate, out early the following month; the daily rate (FRED, DFF) comes out the next day. ${NC.days_known} of ${NC.days} days known. Click for the road below.</span>`;
    }
    // a destra della testata, come il numero grande delle altre pagine: cosa cambia (solo la parte Fed) e quando diventa ufficiale
    const [fedPart, ...rest] = cap(SNL(nxt)).split(' · ');
    const when = IT ? `ufficiale col dato di ${M} (inizio ${nm})${rest.length ? ' · ' + rest.join(' · ') : ''}` : `official with the ${M} figure (early ${nm})${rest.length ? ' · ' + rest.join(' · ') : ''}`;
    return `<div class="rg-next" data-act="road" data-road="${nxt}" ${ct(tip)}>
      <div class="eyebrow">${L('Regime change under way','Cambio di regime in corso')}</div>
      <div class="nx"><span class="rg-sq" style="background:${RV(nxt)}"></span>${fedPart}</div><div class="when">${when}</div></div>`;
  })();
  // oil shock: the price is known at once, the regime only months later
  const OA = N.oil_alert, oilBox = (()=>{
    if(!OA || !OA.active) return '';
    const T = OA.turn, hi = OA.core > OA.core_high, G = OA.recession[hi?'high':'low'];
    // shown only when this shock falls in the group where recessions usually followed
    if(!G.n || G.rec/G.n < 0.5) return '';
    const RH = OA.recession.high, RL = OA.recession.low, bad = G.n && G.rec/G.n>=0.5;
    let tip, l1, l2, title;
    if(IT){
      tip = `<b>Shock petrolifero</b> = petrolio in rialzo di oltre il ${OA.threshold}% in un anno. Il prezzo del petrolio si conosce subito; il regime solo circa 2 mesi dopo il mese a cui si riferisce, quindi uno shock si vede prima.<br><br>`
        + `Shock passati dal 1970, escluso quello attuale. Pochi casi: leggili come un indizio, non come una regola.<br>`
        + (T.n ? `Inflazione in calo all'inizio dello shock: ${T.cases.map(c=>`${c.date.slice(0,4)} (${c.lead==null?'non si è girata':'girata dopo '+mo(c.lead)})`).join(', ')}.<br>` : '')
        + `Recessione entro 18 mesi, core sopra il ${OA.core_high}%: ${RH.rec} su ${RH.n} (${RH.cases.join(', ')||'nessuna'}); core sotto: ${RL.rec} su ${RL.n} (${RL.cases.join(', ')||'nessuna'}).`;
      l1 = g.infl==='down' && T.n ? `<div>Con l'inflazione in calo, uno shock così l'ha fatta tornare a salire <b>${T.turned} volte su ${T.n}</b>${T.max_lead!=null?`, entro ${T.max_lead} mesi`:''}.</div>` : '';
      l2 = `<div>Inflazione core al ${OA.core.toFixed(1)}% (${ym(OA.core_date)}), ${hi?'sopra':'sotto'} il ${OA.core_high}%: dopo gli shock con la core ${hi?'sopra':'sotto'} il ${OA.core_high}%, è seguita una recessione entro 18 mesi <b style="color:${bad?'var(--neg)':'var(--pos)'}">${G.rec} volte su ${G.n}</b>.</div>`;
      title = `Rischio recessione · shock petrolifero, petrolio ${sgn(OA.oil_yoy,0)}% in un anno (${ym(OA.date)})`;
    } else {
      tip = `<b>Oil shock</b> = oil up more than ${OA.threshold}% in a year. The oil price is known at once; the regime only about 2 months after the month it refers to, so a shock shows up earlier.<br><br>`
        + `Past shocks since 1970, the current one left out. Few cases: read them as a hint, not a rule.<br>`
        + (T.n ? `Inflation cooling when the shock began: ${T.cases.map(c=>`${c.date.slice(0,4)} (${c.lead==null?'did not turn':'turned after '+c.lead+' mo'})`).join(', ')}.<br>` : '')
        + `Recession within 18 months, core above ${OA.core_high}%: ${RH.rec} of ${RH.n} (${RH.cases.join(', ')||'none'}); core below: ${RL.rec} of ${RL.n} (${RL.cases.join(', ')||'none'}).`;
      l1 = g.infl==='down' && T.n ? `<div>When inflation was cooling, a shock like this turned it to rising <b>${T.turned} of ${T.n}</b> times${T.max_lead!=null?`, within ${T.max_lead} months`:''}.</div>` : '';
      l2 = `<div>Core inflation ${OA.core.toFixed(1)}% (${ym(OA.core_date)}), ${hi?'above':'below'} ${OA.core_high}%: after shocks with core ${hi?'above':'below'} ${OA.core_high}%, a recession followed within 18 months <b style="color:${bad?'var(--neg)':'var(--pos)'}">${G.rec} of ${G.n}</b> times.</div>`;
      title = `Recession risk · oil shock, oil ${sgn(OA.oil_yoy,0)}% in a year (${ym(OA.date)})`;
    }
    return `<div class="rg-alert"><div class="eyebrow">${title}${INFO(tip)}</div>${l1}${l2}</div>`;
  })();
  const thisTime = TT ? `<span class="rg-thd">${ymd(TT.start)} → ${ymd(TT.end)}</span>` : '';
  const moreTog = `<span class="rg-tog" data-act="more">${L('factors and sectors','fattori e settori')}</span>`;
  const html = `
  <div class="hd rg-hd">
    <div class="id"><div class="eyebrow">${L('Regime · Current','Regime · Attuale')}</div>
      <h1 class="rg-h1" ${ct(IT
        ? `<b>Il regime di oggi.</b> Lo decidono due cose: cosa fa la <b>Fed</b> con i tassi e se l'<b>inflazione</b> sale o scende.<br>Dati sull'inflazione fino a ${ym(N.asof)}, Fed fino a ${ym(N.fed_asof)}.`
        : `<b>The regime now.</b> Two things set it: what the <b>Fed</b> is doing with rates and whether <b>inflation</b> is rising or cooling.<br>Inflation data through ${ym(N.asof)}, Fed through ${ym(N.fed_asof)}.`)}><span class="rg-sq" style="background:${RV(g.code)}"></span>${cap(SNL(g.code))}</h1>
      <div class="tag">${L('since','dal')} ${ym(g.since)} · ${IT?`${g.months} ${g.months>1?'mesi':'mese'} finora`:`${g.months} month${g.months>1?'s':''} so far`} · ${L('usually lasts','di solito dura')} ${g.avg_months} ${L('months','mesi')}</div>
    </div>${fedNext}
  </div>
  ${oilBox}

    <div class="two rg-why">
      <div class="rg-axis"><div class="eyebrow">${L('The Fed','La Fed')}</div>
        <div class="big">${fed.ff.toFixed(2)}% <small>${sgn(fed.chg6,2)} ${L('in 6 months','in 6 mesi')}</small></div>
        <div class="ad">${fedTxt}</div>
        <div class="axchart">${spark(fed.series, {w:520,h:70,fill:true,frame:true,color:C.accent,unit:'%',extra:fed.series6,extraColor:C['c-spy'],extraName:L('six months earlier','sei mesi prima')})}
        <div class="rg-leg"><span>${SW('var(--accent)')}${L('Fed funds rate','tasso Fed funds')}</span><span>${SW('var(--c-spy)','dash')}${L('the rate six months earlier','il tasso di sei mesi prima')}</span></div></div></div>
      <div class="rg-axis"><div class="eyebrow">${L('Inflation · 3-month average','Inflazione · media a 3 mesi')}</div>
        <div class="big" style="color:${g.infl==='up'?'var(--neg)':'var(--pos)'}">${it?f2(it.value):inf.infl.toFixed(1)}% <small>${sgn(inf.dir,2)} ${L('in 6 months','in 6 mesi')}</small></div>
        <div class="ad">${infTxt}</div>
        <div class="axchart">${spark(inf.avg3, {w:520,h:70,fill:true,frame:true,color:C.accent2,unit:'%',extra:inf.avg3_6,extraColor:C['c-spy'],extraName:L('six months earlier','sei mesi prima')})}
        <div class="rg-leg"><span>${SW('var(--accent2)')}${L('inflation, 3-month average','inflazione, media a 3 mesi')}</span><span>${SW('var(--c-spy)','dash')}${L('the same average six months earlier','la stessa media di sei mesi prima')}</span></div></div></div>
    </div>
  </section>

  ${sxh('rg-strip', L('The last three years','Gli ultimi tre anni'), L('month by month, coloured by regime; move over a month for how markets did','mese per mese, colorati per regime; passa sopra un mese per vedere i mercati'))}
    <div class="rg-strip">${strip}</div>
    <div class="rg-stripax"><span>${ym(N.recent[0][0])}</span><span>${ym(N.recent[N.recent.length-1][0])}</span></div>
    <div class="rg-leg">${ORDER.map(c=>`<span ${ct(SNL(c))}>${SW(RV(c),'sq')}${SN(c)}</span>`).join('')}</div>
  </section>

  ${sxh('rg-ctx', L('Backdrop and markets','Contesto e mercati'), L('latest value and change over the last 6 months','ultimo valore e variazione negli ultimi 6 mesi'))}
    <div class="two rg-bg">
      <div><div class="eyebrow rg-el">${L('The economy','L\'economia')}${INFO(L('The economy behind the regime: the latest value and, after ▲▼, the change in the last 6 months (in points). Move over a box for the date.',"L'economia dietro il regime: l'ultimo valore e, dopo ▲▼, la variazione degli ultimi 6 mesi (in punti). Passa sopra un riquadro per la data."))}</div><div class="rg-chips">${chipsEcon}</div></div>
      <div><div class="eyebrow rg-el">${L('Markets','Mercati')}${INFO(L('Rates, oil, gold and the dollar: the latest value and, after ▲▼, the change in the last 6 months (in points, $ for oil). Move over a box for the date.',"Tassi, petrolio, oro e dollaro: l'ultimo valore e, dopo ▲▼, la variazione degli ultimi 6 mesi (in punti, $ per il petrolio). Passa sopra un riquadro per la data."))}</div><div class="rg-chips">${chipsMkt}</div></div>
    </div>
  </section>

  ${sxh('rg-works', L('What has worked in this regime','Cosa ha funzionato in questo regime') + INFO(IT
      ? `<b>1966-${YE()}, 1966-1995, 1996-${YE()}</b>: rendimento medio annuo nei mesi in cui c'era questo regime, contati dal mese dopo quello in cui si poteva sapere (i dati sull'inflazione escono con circa 2 mesi di ritardo).<br><b>Di solito</b>: il rendimento medio annuo su tutti i mesi dal 1966, con qualsiasi regime.<br><b>Questa volta</b>: rendimento totale dell'ETF indicato, dal giorno in cui sono usciti i dati che mostrano questo regime fino a oggi.<br>Azioni, Treasury, oro e petrolio sono misurati oltre la liquidità (Treasury bills; SHY per Questa volta).<br><b>★</b> = stesso segno nel 1966-95 e dal 1996, e statisticamente chiaro. <b>dal 1996</b> = il regime era troppo raro prima del 1996, quindi contano solo gli anni dopo.<br>Una tendenza, non una garanzia: un singolo episodio può andare al contrario.`
      : `<b>1966-${YE()}, 1966-1995, 1996-${YE()}</b>: average return per year in the months when this regime was in place, counted from the month after it could be known (the inflation data come out about 2 months late).<br><b>Usual</b>: the average return per year over all months since 1966, whatever the regime.<br><b>This time</b>: total return of the ETF shown, from the day the data showing this regime came out until today.<br>Stocks, Treasuries, gold and oil are measured over cash (Treasury bills; SHY for This time).<br><b>★</b> = same sign in 1966-95 and since 1996, and statistically clear. <b>since 1996</b> = the regime was too rare before 1996, so only the later years count.<br>A tilt, not a guarantee: a single episode can go the other way.`),
    L('average return per year in this regime since 1966, and this time','rendimento medio annuo in questo regime dal 1966, e questa volta'))}
    <div class="rg-wrap"><table class="tbl rg-works"><thead><tr><th class="l">${L('Asset','Attivo')}</th><th>1966-${YE()}</th><th>${L('Usual','Di solito')}</th><th>1966-1995</th><th>1996-${YE()}</th><th>${L('This time','Questa volta')}${thisTime}</th></tr></thead>
    <tbody>${W.map(w=>{const t=tmap[w.key]; return `<tr><td class="l">${lab(w.label)}${t?` <span class="muted">· ${t.etf}</span>`:''}${w.key==='eq_x'&&N.works_more?` ${moreTog}`:''}</td>
      <td style="color:${vcol(w.all)}">${cellTxt(w.all)}${star(w)}</td><td class="muted">${usualTxt(w.key)}</td><td>${cellTxt(w.a)}</td><td>${cellTxt(w.b)}</td>
      <td style="color:${t?POSC(t.ret):'inherit'}">${t?sgn(t.ret)+'%':'–'}</td></tr>${w.key==='eq_x'?moreRows(N):''}`;}).join('')}</tbody></table></div>
  </section>

  ${sxh('rg-roads', L('The next regime','Il prossimo regime') + INFO(IT
      ? `Il regime finisce quando cambia una delle sue due parti: l'inflazione gira, o la Fed si muove. Restano quindi ${N.triggers.length} strade d'uscita. Dal 1966 questo regime è finito ${N.exits.total} volte.`
      : `The regime ends when one of its two parts changes: inflation turns, or the Fed moves. That leaves ${N.triggers.length} roads out. Since 1966 this regime has ended ${N.exits.total} times.`),
    IT ? `${N.triggers.length} strade d'uscita, la prima è quella già in corso` : `${N.triggers.length} roads out, the one under way first`)}
    ${[...N.triggers].sort((a,b)=>(b.nowcast?1:0)-(a.nowcast?1:0)).map((t,i)=>exitCard(t,i+1)).join('')}
    <span class="rg-tog" data-act="method">${L('How this page is built','Come è fatta questa pagina')}</span>
    <div class="rg-method note">${methodHtml()}</div>
  </section>`;
  document.getElementById('view-now').innerHTML = html;
}

// month arithmetic on 'YYYY-MM'
const mIdx = d => (+d.slice(0,4))*12 + (+d.slice(5,7)) - 1;
const mLab = i => `${MON[i%12]} '${String(Math.floor(i/12)).slice(2)}`;
const f2 = v => (+v).toFixed(2);

// big chart for one road out: actual level and the line it has to cross, up to today (nothing drawn ahead)
function levelChart(t, col){
  const W = 640, H = 240, ml = 44, mr = 14, mt = 14, mb = 28;
  const act = t.series, lh = t.line_hist || [], N0 = t.nowcast, lf = N0 ? [[N0.month, N0.line]] : [];
  const i0 = mIdx(act[0][0]), iNow = mIdx(act[act.length-1][0]), i1 = Math.max(iNow, ...lf.map(d=>mIdx(d[0])));
  const all = act.concat(lh.filter(d=>mIdx(d[0])>=i0), lf, N0 ? [[N0.month, N0.est]] : []).map(d=>d[1]);
  let lo = Math.min(...all), hi = Math.max(...all); const pad = (hi-lo)*0.12 || 0.5; lo -= pad; hi += pad;
  const x = lin(i0, i1, ml, W-mr), y = lin(lo, hi, H-mb, mt);
  const pts = arr => arr.filter(d=>mIdx(d[0])>=i0).map(d=>`${x(mIdx(d[0])).toFixed(1)},${y(d[1]).toFixed(1)}`).join(' ');
  let s = `<svg viewBox="0 0 ${W} ${H}" width="100%" style="display:block">`;
  ticks(lo, hi, 4).forEach(v=> s += `<line x1="${ml}" x2="${W-mr}" y1="${y(v)}" y2="${y(v)}" stroke="${C['c-grid']}"/><text x="${ml-6}" y="${y(v)+4}" fill="${C.muted}" font-size="11.5" text-anchor="end">${v}%</text>`);
  for(let i=i0;i<=i1;i++) if(i%6===0) s += `<text x="${x(i)}" y="${H-8}" fill="${C.muted}" font-size="11.5" text-anchor="middle">${mLab(i)}</text>`;
  if(lh.length) s += `<polyline fill="none" stroke="${C.text2}" stroke-width="1.5" stroke-dasharray="5 4" points="${pts(lh.concat(lf))}"/>`;
  s += `<polyline fill="none" stroke="${col}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" points="${pts(act)}"/>`;
  const last = act[act.length-1];
  s += `<circle cx="${x(iNow)}" cy="${y(last[1])}" r="4.5" fill="${col}" stroke="${C.bg}" stroke-width="2"/>`;
  if(N0){ const ie = mIdx(N0.month);
    s += `<line x1="${x(iNow)}" y1="${y(last[1])}" x2="${x(ie)}" y2="${y(N0.est)}" stroke="${col}" stroke-width="1.5" stroke-dasharray="3 3"/>`
      + `<circle cx="${x(ie)}" cy="${y(N0.est)}" r="4.5" fill="${C.bg}" stroke="${col}" stroke-width="2"/>`; }
  // tooltips per month
  const by = {}; const put = (arr, k) => arr.forEach(d=>{ (by[d[0]] = by[d[0]] || {})[k] = d[1]; });
  put(act,'a'); put(lh,'l'); put(lf,'l'); if(N0) put([[N0.month, N0.est]],'e');
  const bw = (W-ml-mr)/(i1-i0+1);
  Object.keys(by).filter(d=>mIdx(d)>=i0).forEach(d=>{ const o = by[d];
    const tip = `<b>${ym(d)}</b>${o.a!=null?`<br>${t.kind==='infl'?L('inflation, 3-month avg','inflazione, media a 3 mesi'):'Fed funds'}: <b>${f2(o.a)}%</b>`:''}${o.e!=null?`<br>${L('Fed funds, estimate from the daily rate','Fed funds, stima dal tasso giornaliero')}: <b>${f2(o.e)}%</b>`:''}${o.l!=null?`<br><span class=k>${L('line to cross','soglia da superare')}: ${f2(o.l)}% (${MON[(mIdx(d)-6)%12]} ${Math.floor((mIdx(d)-6)/12)} ${t.offset<0?'−':'+'} ${Math.abs(t.offset)})</span>`:''}`;
    s += `<rect x="${x(mIdx(d))-bw/2}" y="${mt}" width="${bw}" height="${H-mb-mt}" fill="transparent" ${ct(tip)}/>`; });
  s += '</svg>';
  const off = Math.abs(t.offset);
  const lineTxt = IT
    ? `la soglia da superare = ${t.kind==='infl'?'la stessa media':'il tasso'} di sei mesi prima ${t.offset<0?'meno':'più'} ${off}`
    : `the line it has to cross = ${t.kind==='infl'?'the same average':'the rate'} six months earlier ${t.offset<0?'minus':'plus'} ${off}`;
  const lg = `<div class="rg-leg"><span>${SW(col)}${t.kind==='infl'?L('inflation, average of the last 3 monthly readings','inflazione, media delle ultime 3 letture mensili'):L('Fed funds rate','tasso Fed funds')}</span>
    <span>${SW('var(--text2)','dash')}${lineTxt}</span>
    ${N0?`<span><i class="sw ring" style="border-color:${col}"></i>${ym(N0.month)}, ${L('estimate from the daily rate','stima dal tasso giornaliero')}</span>`:''}
</div>`;
  return s + lg;
}

const ttCell = (N, k) => { const m = N.this_time && N.this_time.more && N.this_time.more[k];
  return m ? `<td style="color:${POSC(m.ret)}">${sgn(m.ret)}% <span class="muted">· ${m.etf}</span></td>` : '<td class="muted">–</td>'; };
const usualTxt = k => { const b = NOW.base && NOW.base[k]; return b && b.all!=null ? sgn(b.all)+'%' : '–'; };
// hidden rows under US stocks: factors and sectors in the current regime, best first
function moreRows(N){
  if(!N.works_more) return '';
  return N.works_more.map(g=>{
    const it = [...g.items].sort((a,b)=>(b.all?b.all.ann:-99)-(a.all?a.all.ann:-99));
    const ttl = g.group==='Factors'
      ? L('Factors · long-short, per year · this time: factor ETF minus SPY',"Fattori · long-short, all'anno · questa volta: ETF del fattore meno SPY")
      : L('Sectors · against the whole market, per year · this time: sector ETF minus SPY',"Settori · contro tutto il mercato, all'anno · questa volta: ETF del settore meno SPY");
    const head = `<tr class="wmore"><td class="l" colspan="6" style="padding-top:16px"><span class="rg-sl">${ttl}</span></td></tr>`;
    return head + it.map(a=>`<tr class="wmore"><td class="l rg-sub">${lab(a.label)}</td>
      <td style="color:${vcol(a.all)}">${cellTxt(a.all)}${star(a)}</td><td class="muted">${usualTxt(a.key)}</td><td>${cellTxt(a.a)}</td><td>${cellTxt(a.b)}</td>${ttCell(N, a.key)}</tr>`).join('');
  }).join('');
}

// what to favour and avoid in the regime a road leads to: better or worse than the asset's own average (all months),
// in the same direction in 1966-95 and since 1996, by at least 2 points a year
const GTAG = {'Asset classes':'', 'Factors':L('factor','fattore'), 'Sectors vs market':L('sector','settore')};
const edge = (c, b, h) => (c[h] && b && b[h]!=null) ? c[h].ann - b[h] : null;
function pickSide(c, b){
  const e = edge(c, b, 'all');
  if(e==null || Math.abs(e) < 2) return 0;
  const s = Math.sign(e), ea = edge(c, b, 'a'), eb = edge(c, b, 'b');
  if(ea!=null && eb!=null) return (Math.sign(ea)===s && Math.sign(eb)===s) ? s : 0;
  const one = ea!=null ? ea : eb;                 // only one half has enough months: stricter
  return (one!=null && Math.sign(one)===s && Math.abs(e) >= 4) ? s : 0;
}
function picksHtml(t){
  const B = NOW.base || {};
  const D = (t.detail||[]).map(c=>({...c, u:B[c.key], side:pickSide(c, B[c.key]), e:edge(c, B[c.key], 'all')}));
  const h = (c, k) => c[k] ? `${cellTxt(c[k])} (${L('usual','di solito')} ${c.u&&c.u[k]!=null?sgn(c.u[k])+'%':'–'})` : L('too few months','troppo pochi mesi');
  const chip = c => `<span class="xa" ${ct(`<b>${lab(c.label)}</b><br>${L('in this regime vs usual, per year',"in questo regime contro il solito, all'anno")}<br>1966-${YE()}: ${h(c,'all')}<br>1966-1995: ${h(c,'a')}<br>1996-${YE()}: ${h(c,'b')}`)}>${short(lab(c.label))}${GTAG[c.group]?` <span class="muted">${GTAG[c.group]}</span>`:''} <b style="color:${vcol(c.all)}">${cellTxt(c.all)}</b> <span class="muted">${L('usual','di solito')} ${sgn(c.u.all)}</span>${c.one_half?` <span class="h96">${L('since 1996 only','solo dal 1996')}</span>`:''}</span>`;
  const fav = D.filter(c=>c.side>0).sort((a,b)=>b.e-a.e), avo = D.filter(c=>c.side<0).sort((a,b)=>a.e-b.e);
  const any96 = fav.concat(avo).some(c=>c.one_half);
  const help = IT
    ? `<b>Favorire</b>: almeno 2 punti l'anno meglio del suo solito in questo regime, sia prima sia dopo il 1996. <b>Evitare</b>: almeno 2 punti peggio.<br><b>di solito</b>: il suo rendimento medio su tutti i mesi dal 1966.${any96?"<br><b>solo dal 1996</b>: questo regime era raro prima del 1996, quindi contano solo gli anni da allora (e servono 4 punti, non 2).":''}<br>Azioni, Treasury, oro e petrolio sono misurati oltre la liquidità; i fattori come long-short; i settori contro tutto il mercato.<br>Passa sopra una voce per i numeri prima e dopo il 1996.`
    : `<b>Favour</b>: at least 2 points a year better than its usual in this regime, both before and after 1996. <b>Avoid</b>: at least 2 points worse.<br><b>usual</b>: its average return over every month since 1966.${any96?'<br><b>since 1996 only</b>: this regime was rare before 1996, so only the years since then count (and it needs 4 points, not 2).':''}<br>Stocks, Treasuries, gold and oil are measured over cash; factors as long-short; sectors against the whole market.<br>Move over an item for its numbers before and after 1996.`;
  const none = `<span class="muted">${L('nothing consistent','niente di costante')}</span>`;
  return `<div class="rg-picks"><div class="eyebrow">${L('What has worked there, per year since 1966',"Cosa ha funzionato lì, all'anno dal 1966")}${INFO(help)}</div>
    <div class="rg-prow"><span class="rg-pk" style="color:var(--pos)">${L('Favour','Favorire')}</span><div class="rg-xd">${fav.length?fav.map(chip).join(''):none}</div></div>
    <div class="rg-prow"><span class="rg-pk" style="color:var(--neg)">${L('Avoid','Evitare')}</span><div class="rg-xd">${avo.length?avo.map(chip).join(''):none}</div></div></div>`;
}

function exitCard(t, k){
  const nc = SCOL[t.next], off = Math.abs(t.offset);
  let rule = '', where = '';
  if(t.kind==='infl'){
    const down = t.offset < 0, l0 = t.line[0], need = down ? t.value - l0[1] : l0[1] - t.value;
    if(IT){
      rule = `L'inflazione conta come ${down?'in calo':'in salita'} quando la sua media degli ultimi 3 mesi è almeno ${off} punti ${down?'sotto':'sopra'} il livello di sei mesi prima. La soglia è quindi quel livello ${down?'meno':'più'} ${off}: si conosce in anticipo e si sposta mese per mese.`;
      where = `Ora <b>${f2(t.value)}%</b> (media a 3 mesi fino a ${ym(t.date)}). La soglia per ${ym(l0[0])} è <b>${f2(l0[1])}%</b>: `
        + (need <= 0 ? `già ${down?'sotto':'sopra'}.` : `mancano <b>${f2(need)} punti</b> ${down?'in discesa':'in salita'}.`);
    } else {
      rule = `Inflation counts as ${down?'cooling':'rising'} once its average over the last 3 months is at least ${off} points ${down?'below':'above'} where it was six months earlier. So the line is simply that earlier level ${down?'minus':'plus'} ${off}: it is known in advance and moves month by month.`;
      where = `Now <b>${f2(t.value)}%</b> (3-month average to ${ym(t.date)}). The line for ${ym(l0[0])} is <b>${f2(l0[1])}%</b>: `
        + (need <= 0 ? `already ${down?'below':'above'} it.` : `<b>${f2(need)} points</b> to go ${down?'down':'up'}.`);
    }
  } else {
    const up = t.offset > 0, l0 = t.line[0], n0 = t.moves && t.moves[0] ? t.moves[0][1] : null;
    if(IT){
      rule = t.id==='hold'
        ? `La Fed conta come ferma quando il tasso è entro ${off} punti dal livello di sei mesi prima.`
        : `La Fed conta come ${up?'in rialzo':'in taglio'} quando i Fed funds sono più di ${off} punti ${up?'sopra':'sotto'} il livello di sei mesi prima. La soglia è quel livello ${up?'più':'meno'} ${off}, quindi si sposta man mano che i mesi vecchi escono; la Fed si muove a passi di 0.25.`;
      const away = n0===null ? 'fuori portata a passi di 0.25' : (n0===0 ? 'già raggiunta' : `a <b>${n0} ${n0>1?(up?'rialzi':'tagli'):(up?'rialzo':'taglio')} da 0.25</b>`);
      where = `Ora <b>${f2(t.value)}%</b> (${ym(t.date)}). La soglia per ${ym(l0[0])} è <b>${f2(l0[1])}%</b>`
        + (t.id==='hold' ? ` (entro ${off} conta come ferma): ` : ` (il tasso deve stare ${up?'sopra':'sotto'}): `) + away + '.';
    } else {
      const word = up ? 'hike' : 'cut';
      rule = t.id==='hold'
        ? `The Fed counts as on hold once the rate is within ${off} points of where it was six months earlier.`
        : `The Fed counts as ${up?'hiking':'cutting'} once the Fed funds rate is more than ${off} points ${up?'above':'below'} where it was six months earlier. The line is that earlier level ${up?'plus':'minus'} ${off}, so it moves as old months drop out; the Fed moves in steps of 0.25.`;
      const away = n0===null ? 'out of reach with steps of 0.25' : (n0===0 ? 'already there' : `<b>${n0} ${word}${n0>1?'s':''} of 0.25</b> away`);
      where = `Now <b>${f2(t.value)}%</b> (${ym(t.date)}). The line for ${ym(l0[0])} is <b>${f2(l0[1])}%</b>`
        + (t.id==='hold' ? ` (within ${off} of it counts as on hold): ` : ` (the rate has to be ${up?'above':'below'} it): `) + away + '.';
    }
  }
  const NCt = t.nowcast;
  if(NCt) where += `<div class="rg-nc" style="border-left-color:${RV(t.next)}">` + (IT
    ? `<b>Già superata sul tasso giornaliero:</b> ${NCt.complete?'la':"se il tasso resta dov'è, la"} media di ${ym(NCt.month)} ${NCt.complete?'è':'sarà circa'} <b>${f2(NCt.est)}%</b> contro la soglia del ${f2(NCt.line)}%. Conta quando esce il dato di ${ym(NCt.month)}.`
    : `<b>Already crossed on the daily rate:</b> ${NCt.complete?'the':'if the rate stays where it is, the'} ${ym(NCt.month)} average ${NCt.complete?'is':'will be about'} <b>${f2(NCt.est)}%</b> against the ${f2(NCt.line)}% line. It counts when the ${ym(NCt.month)} figure comes out.`) + '</div>';
  const often = IT
    ? `Presa <b>${t.times} volte su ${t.of}</b> in cui questo regime è finito. Da un mese qualsiasi in questo regime, l'economia era in questo nuovo regime il ${pct(t.after3)} delle volte 3 mesi dopo e il ${pct(t.after6)} 6 mesi dopo.`
    : `Taken <b>${t.times} of the ${t.of}</b> times this regime ended. From any month in this regime, the economy was in this new regime ${pct(t.after3)} of the time 3 months later and ${pct(t.after6)} 6 months later.`;
  // title = the regime it leads to, said as what changes and what stays
  const [f0, i0] = NOW.regime.code.split('_'), [f1, i1] = t.next.split('_');
  const FKEEP = IT ? {hold:'la Fed resta ferma', hike:'la Fed continua ad alzare i tassi', cut:'la Fed continua a tagliare'}
                   : {hold:'the Fed keeps holding', hike:'the Fed keeps hiking', cut:'the Fed keeps cutting'};
  const FSTART = IT ? {hold:'la Fed si ferma', hike:'la Fed inizia ad alzare i tassi', cut:'la Fed inizia a tagliare'}
                    : {hold:'the Fed pauses', hike:'the Fed starts hiking', cut:'the Fed starts cutting'};
  const title = IT
    ? (f1===f0 ? `L'inflazione inizia a ${i1==='down'?'scendere':'salire'} e ${FKEEP[f0]}` : cap(`${FSTART[f1]} e l'inflazione continua a ${i0==='up'?'salire':'scendere'}`))
    : (f1===f0 ? `Inflation starts ${i1==='down'?'cooling':'rising'} and ${FKEEP[f0]}` : cap(`${FSTART[f1]} and inflation keeps ${i0==='up'?'rising':'cooling'}`));
  return `<div class="rg-road" id="road-${t.next}" style="border-top-color:${RV(t.next)}">
    <div class="rg-rhd"><h3><span class="rg-sq" style="background:${RV(t.next)}"></span>${L('Road','Strada')} ${k} · ${esc(title)}${INFO(L('<b>The rule.</b> ','<b>La regola.</b> ')+rule)}${NCt?`<span class="rg-uw" style="color:${RV(t.next)}">${L('Under way','In corso')}</span>`:''}</h3>
      <span class="rg-freq" ${ct(often)}>${IT?`presa ${t.times} volte su ${t.of}`:`taken ${t.times} of ${t.of} times`}</span></div>
    <div class="rg-xgrid">
      <div>${levelChart(t, nc)}</div>
      <div class="rg-xinfo"><div class="eyebrow">${L('Where it stands','A che punto è')} · ${SNL(t.next)}</div><div>${where}</div></div>
    </div>
    ${picksHtml(t)}
  </div>`;
}

function methodHtml(){
  if(IT) return `<p><b>Dati.</b> FRED (Federal Reserve di St. Louis) per tassi, inflazione, lavoro, produzione industriale e petrolio; la data library di Kenneth French per i rendimenti di azioni, fattori e settori; World Bank e Yahoo per l'oro; Shiller per l'S&amp;P 500 di lungo periodo. Dati mensili, rivisti (non come pubblicati la prima volta).</p>
  <p><b>Regime.</b> La Fed "alza i tassi" quando i Fed funds sono saliti di oltre 0.25 punti in 6 mesi, "taglia" quando sono scesi di oltre 0.25, altrimenti è "ferma". L'inflazione è "in salita" o "in calo" secondo la variazione a 6 mesi della media a 3 mesi dell'inflazione annua dei prezzi al consumo; dentro ±0.25 resta la lettura precedente, così non cambia per il rumore.</p>
  <p><b>Rendimenti.</b> Misurati nel mese dopo quello in cui il regime era noto, lasciando due mesi per l'uscita dei dati. Azioni, Treasury, oro e petrolio oltre la liquidità (meno quanto pagavano i Treasury bills a 3 mesi); settori contro tutto il mercato; fattori come portafogli long-short accademici. ★ = stesso segno nel 1966-95 e dal 1996 e una statistica t di almeno 1.5 sull'intero periodo.</p>
  <p><b>Limiti.</b> Alcuni regimi erano rari prima del 1996 (la Fed si fermava di rado); i regimi durano pochi mesi; un singolo episodio può andare contro la media. Contesto per decidere, non un segnale operativo.</p>`;
  return `<p><b>Data.</b> FRED (Federal Reserve of St. Louis) for rates, inflation, jobs, industrial production and oil; Kenneth French's data library for stock, factor and sector returns; World Bank and Yahoo for gold; Shiller for the long-run S&amp;P 500. Monthly, revised data (not as first published).</p>
  <p><b>Regime.</b> The Fed is "hiking" when the Fed funds rate rose more than 0.25 points in 6 months, "cutting" when it fell more than 0.25, otherwise "on hold". Inflation is "rising" or "cooling" from the 6-month change of the 3-month average of yearly consumer-price inflation; inside ±0.25 the previous reading is kept, so it does not flip on noise.</p>
  <p><b>Returns.</b> Measured in the month after a regime was known, allowing two months for the data to come out. Stocks, Treasuries, gold and oil over cash (minus what 3-month Treasury bills paid); sectors against the whole market; factors as academic long-short portfolios. ★ = same sign in 1966-95 and since 1996 and a t-statistic of at least 1.5 overall.</p>
  <p><b>Limits.</b> Some regimes were rare before 1996 (the Fed seldom paused); regimes last a few months; a single episode can go against the average. Context for decisions, not a trading signal.</p>`;
}

// ═══════════════════════════ HISTORY ═══════════════════════════
let ZOOM, HMODE = 'all';             // ZOOM undefined = not chosen yet: opens on the last era
function renderHist(){
  if(!HIST) return;
  readCols();
  const H = HIST;
  if(ZOOM===undefined) ZOOM = H.eras[H.eras.length-1].id;
  const seg = `<span class="seg">${[['all','1966-'+YE()],['a','1966-1995'],['b','1996-'+YE()]].map(([k,l])=>`<span class="${HMODE===k?'on':''}" onclick="MACRO.mode('${k}')">${l}</span>`).join('')}</span>`;
  const html = `
  <div class="hd rg-hd">
    <div class="id"><div class="eyebrow">${L('Regime · Stats','Regime · Statistiche')}</div>
      <h1>${L('Sixty years of regimes',"Sessant'anni di regimi")}</h1>
      <div class="tag">${L('Fed and inflation since 1966: the eras, what worked in each regime, how long regimes last and how often a recession followed',
        "Fed e inflazione dal 1966: le epoche, cosa ha funzionato in ogni regime, quanto durano i regimi e quanto spesso è seguita una recessione")}</div>
    </div>
  </div>
  ${sxh('rg-eras', L('The eras','Le epoche'), L('pick a period: the numbers and charts below follow it','scegli un periodo: numeri e grafici qui sotto lo seguono'))}
    <div class="rg-eras">${[H.all_period].concat(H.eras).map(eraPick).join('')}</div>
    <div id="timeline"></div>
  </section>
  ${sxh('rg-heat', L('What works in each regime','Cosa funziona in ogni regime') + INFO(IT
      ? `Rendimento medio annuo nel mese dopo che un regime è noto (l'inflazione esce in ritardo).<br>Azioni, Treasury, oro e petrolio: <b>oltre la liquidità</b>. Dollaro: variazione dell'indice. Settori: <b>contro tutto il mercato</b>. Fattori: differenze long-short.<br><b>★</b> = stesso segno nel 1966-95 e dal 1996, e statisticamente chiaro. Sbiadito = non solido.`
      : 'Average return per year in the month after a regime is known (inflation comes out with a lag).<br>Stocks, Treasuries, gold and oil: <b>over cash</b>. Dollar: change of the index. Sectors: <b>against the whole market</b>. Factors: long-short spreads.<br><b>★</b> = same sign in 1966-95 and since 1996, and statistically clear. Dimmed = not robust.'),
    L('% a year','% all\'anno'), seg)}
    <div class="rg-wrap">${heatmap(H.heatmap)}</div>
  </section>
  ${sxh('rg-stats', L('How regimes behave','Come si comportano i regimi') + INFO(L('How often each regime occurs, how long it lasts, how stocks did over cash once it was known and how often it came with a recession. Move over a column title for what it measures.',
      "Quanto spesso capita ogni regime, quanto dura, come sono andate le azioni oltre la liquidità una volta noto e quanto spesso è arrivato con una recessione. Passa sopra il titolo di una colonna per sapere cosa misura.")),
    L('since 1966','dal 1966'))}
    <div class="rg-wrap">${stateStats(H.stats)}</div>
  </section>
  ${sxh('rg-oil', L('Recession study: oil shocks and core inflation','Studio sulle recessioni: shock petroliferi e inflazione core') + INFO(L('One dot for every oil shock. The dashed line is core inflation today. Move over a dot for the details.',
      "Un punto per ogni shock petrolifero. La linea tratteggiata è l'inflazione core di oggi. Passa sopra un punto per i dettagli.")))}
    <p class="note rg-lead">${L('Every time oil rose 40% in a year since 1970. When core inflation was already high, a recession followed almost every time; when core was low, rarely.',
      "Ogni volta che il petrolio è salito del 40% in un anno, dal 1970. Quando l'inflazione core era già alta, è seguita una recessione quasi sempre; con la core bassa, di rado.")}</p>
    <div id="oilchart"></div>
  </section>`;
  document.getElementById('view-hist').innerHTML = html;
  drawTimeline(); drawOil();
}
function zoomEra(id){ ZOOM = id; renderHist(); }

const allName = () => L('All years since 1966','Tutti gli anni dal 1966');
function eraPick(e){
  const id = e.id ? `'${e.id}'` : 'null', on = ZOOM===e.id || (ZOOM==null && e.id==null);
  const txt = e.id ? esc(e.story) : L(`Every month since 1966, all ${HIST.eras.length} eras together.`, `Ogni mese dal 1966, tutte le ${HIST.eras.length} epoche insieme.`);
  return `<div class="rg-era ${on?'on':''}" onclick="MACRO.zoom(${id})" ${ct(`<b>${e.id ? e.name : allName()}</b><br>${txt}`)}>
    <div class="en">${e.id ? e.name : allName()}</div><div class="ey">${e.start.slice(0,4)} – ${e.end?e.end.slice(0,4):L('today','oggi')}</div></div>`;
}
// the period's numbers: inflation, rates, oil, recessions and the real return of each asset
function periodBox(e){
  const r = e.real, keys = Object.keys(r).filter(k=>r[k]!=null);
  const mx = Math.max(4, ...keys.map(k=>Math.abs(r[k])));
  const bars = keys.map(k=>{ const v=r[k], w=Math.min(100, Math.abs(v)/mx*100);
    return `<div class="scr"><span class="n">${lab(k)}</span><span class="b"><span>${v<0?`<i style="width:${w}%"></i>`:''}</span><span>${v>=0?`<i style="width:${w}%"></i>`:''}</span></span><span class="v ${v>=0?'pos':'neg'}">${sgn(v)}%</span></div>`; }).join('');
  return `<div class="rg-pbox"><div><div class="eyebrow">${e.id?e.name:allName()} · ${e.start.slice(0,4)} – ${e.end?e.end.slice(0,4):L('today','oggi')}</div><div class="rg-kv">
      <span>${L('inflation avg / peak','inflazione media / picco')}</span><b>${e.infl_avg}% / ${e.infl_max}%</b><span>${L('Fed funds avg','Fed funds medio')}</span><b>${e.ff_avg}%</b>
      <span>${L('10Y yield, start → end','rendimento 10 anni, inizio → fine')}</span><b>${e.y10_start}% → ${e.y10_end}%</b><span>${L('oil price','prezzo del petrolio')}</span><b>×${e.oil_x}</b><span>${L('months in recession','mesi in recessione')}</span><b>${e.recession_months}</b></div></div>
    <div><div class="eyebrow">${L('Real return per year','Rendimento reale annuo')}${INFO(L('After inflation, per year over the period. Stocks with dividends, 10-year Treasuries, gold, oil and cash (Treasury bills).',"Al netto dell'inflazione, all'anno sul periodo. Azioni con dividendi, Treasury a 10 anni, oro, petrolio e liquidità (Treasury bills)."))}</div>${bars}</div></div>`;
}

function heatmap(HM){
  const head = `<tr><th></th>${ORDER.map(c=>`<th><span style="border-top-color:${RV(c)}" ${ct(SNL(c))}>${SN(c).replace(' · ','<br>')}</span></th>`).join('')}</tr>`;
  let rows = '', grp = null;
  HM.assets.forEach(a=>{
    if(a.group!==grp){ grp=a.group; rows += `<tr class="grp"><td colspan="7">${lab(grp)}</td></tr>`; }
    const cells = ORDER.map(k=>{
      const c = HM.cells[a.key][k], v = c && c[HMODE];
      if(!v) return `<td class="na">–</td>`;
      const a2 = Math.min(1, Math.abs(v.ann)/15), bg = `color-mix(in srgb, var(${v.ann>=0?'--pos':'--neg'}) ${Math.round(10+48*a2)}%, transparent)`;
      const tip = `<b>${lab(a.label)}</b> · <span style='color:${RV(k)}'>${SN(k)}</span><br>1966-${YE()}: ${c.all?sgn(c.all.ann)+'% (t '+c.all.t+', '+c.all.n+' '+L('months','mesi')+')':'–'}<br>1966-1995: ${c.a?sgn(c.a.ann)+'% (t '+c.a.t+')':L('too few months','troppo pochi mesi')}<br>1996-${YE()}: ${c.b?sgn(c.b.ann)+'% (t '+c.b.t+')':L('too few months','troppo pochi mesi')}<br><span class=k>${c.robust?L('★ robust','★ solido'):L('not robust: do not lean on it','non solido: meglio non contarci')}</span>`;
      return `<td style="background:${bg}"${c.robust?'':' class="weak"'} ${ct(tip)}>${sgn(v.ann)}${c.robust?'<span class="rb">★</span>':''}</td>`;
    }).join('');
    rows += `<tr><td class="l">${lab(a.label)}</td>${cells}</tr>`;
  });
  return `<table class="hm">${head}${rows}</table>`;
}

function stateStats(S){
  const mx = Math.max(...ORDER.map(c=>S.share[c]||0)), st = S.stocks || {}, rc = S.recessions || {}, B = S.rec || {};
  const cur = NOW && NOW.regime ? NOW.regime.code : null;
  const stc = v => v==null ? 'var(--muted)' : (v >= (S.stocks_all||0) ? 'var(--pos)' : (v < 0 ? 'var(--neg)' : 'var(--warn)'));
  const rows = ORDER.map(c=>`<tr${c===cur?' class="cur"':''}>
    <td class="l" ${ct(SNL(c))}>${SW(RV(c),'sq')}${SN(c)}${c===cur?` <span class="muted">${L('← now','← ora')}</span>`:''}</td>
    <td><span class="rg-bar"><i style="width:${(S.share[c]||0)/mx*100}%;background:${RV(c)}"></i></span></td>
    <td>${pct(S.share[c])}</td><td>${S.avg_months[c]} ${L('mo','mesi')}</td>
    <td style="color:${stc(st[c])}">${st[c]==null?'–':sgn(st[c])+'%'}</td>
    <td>${rc[c]==null?'–':rc[c]}</td>
    <td>${B[c]?pct(B[c].in_rec):'–'}</td>
    <td style="color:${B[c]&&B[c].rec12>=0.5?'var(--neg)':'inherit'}">${B[c]?pct(B[c].rec12):'–'}</td></tr>`).join('');
  const tot = `<tr class="tot"><td class="l">${L('All months','Tutti i mesi')}</td><td></td><td></td><td></td><td>${S.stocks_all==null?'–':sgn(S.stocks_all)+'%'}</td><td>${S.recessions_all??'–'}</td><td>${B.all?pct(B.all.in_rec):'–'}</td><td>${B.all?pct(B.all.rec12):'–'}</td></tr>`;
  const TIP = IT ? {
    share: 'Quota di tutti i mesi dal 1966 passati in questo regime.',
    dur: 'Quanto dura il regime ogni volta, in mesi, in media.',
    stocks: "Azioni USA con dividendi (tutto il mercato, che si muove con SPY quasi uno a uno) <b>meno quanto pagavano i Treasury bills</b>, in media all'anno, contando dal mese dopo quello in cui il regime si poteva sapere: i dati sull'inflazione escono con circa 2 mesi di ritardo. È la stessa misura di \"Cosa ha funzionato in questo regime\" nella vista del regime attuale.<br>È più basso di quanto hanno fatto le azioni mentre il regime era in corso, perché gran parte di quel guadagno arriva prima che i dati mostrino il regime.<br>Verde = meglio di tutti i mesi, ambra = positivo ma sotto, rosso = negativo.",
    began: 'Recessioni (date NBER) iniziate mentre il regime era in corso.',
    inrec: 'Quota dei mesi del regime con una recessione già in corso. Un regime può avere molti mesi in recessione ma poche recessioni iniziate al suo interno: di solito la Fed inizia a tagliare quando la recessione è già in corso.',
    rec12: 'Quota dei mesi del regime con una recessione in corso o che inizia entro un anno.' } : {
    share: 'Share of all months since 1966 spent in this regime.',
    dur: 'How long the regime lasts each time, in months, on average.',
    stocks: 'US stocks with dividends (the whole market, which moves with SPY almost one for one) <b>minus what Treasury bills paid</b>, on average per year, counted from the month after the regime could be known: inflation data come out about 2 months late. The same measure as "What has worked in this regime" in the Current view.<br>It is lower than what stocks made while the regime was in place, because much of that gain comes before the data show the regime.<br>Green = better than all months, amber = positive but below, red = negative.',
    began: 'Recessions (NBER dates) that started while the regime was in place.',
    inrec: 'Share of the regime’s months with a recession already under way. A regime can have many months in recession but few recessions that began in it: the Fed usually starts cutting once a recession is already under way.',
    rec12: 'Share of the regime’s months with a recession under way or starting within a year.' };
  const th = (k, t, cs) => `<th${cs?` colspan="${cs}"`:''} ${ct(TIP[k])}><span class="rg-dt">${t}</span></th>`;
  return `<table class="tbl rg-stt"><thead><tr><th class="l">${L('Regime','Regime')}</th>${th('share',L('Share of months','Quota dei mesi'),2)}${th('dur',L('Average<br>duration','Durata<br>media'))}${th('stocks',L('Stocks over cash<br>a year, once known',"Azioni oltre la liquidità<br>all'anno, una volta noto"))}${th('began',L('Recessions<br>began','Recessioni<br>iniziate'))}${th('inrec',L('Months in<br>recession','Mesi in<br>recessione'))}${th('rec12',L('Recession now or<br>within 12 months','Recessione ora o<br>entro 12 mesi'))}</tr></thead><tbody>${rows}${tot}</tbody></table>
`;
}

// oil shocks: drawn at the real width, same text sizes as the other charts
function drawOil(){
  const el = document.getElementById('oilchart'); if(!el || !HIST) return;
  const E = HIST.oil_shocks, W = Math.min(980, Math.max(560, el.clientWidth || 900)), H = 260, ml = 62, mr = 14, mt = 10, mb = 42;
  const pts = E.filter(e=>e.stocks_12m!=null);
  const xs = pts.map(e=>e.core), ys = pts.map(e=>e.stocks_12m);
  const ylo = Math.min(-40, ...ys)-3, yhi = Math.max(40, ...ys)+3, xhi = Math.ceil(Math.max(12, ...xs)) + 0.5;
  const x = lin(0, xhi, ml, W-mr), y = lin(ylo, yhi, H-mb, mt);
  let s = `<svg viewBox="0 0 ${W} ${H}" width="${W}" style="display:block;max-width:100%">`;
  s += `<rect x="${x(4)}" y="${mt}" width="${W-mr-x(4)}" height="${H-mb-mt}" fill="${C.neg}" opacity=".06"/>`;
  s += `<text x="${x(4)+6}" y="${mt+14}" fill="${C.neg}" font-size="11.5">${L('core above 4%','core sopra il 4%')}</text>`;
  ticks(ylo, yhi, 4).forEach(v=> s += `<line x1="${ml}" x2="${W-mr}" y1="${y(v)}" y2="${y(v)}" stroke="${v===0?C.muted:C['c-grid']}"${v===0?' stroke-opacity=".6"':''}/><text x="${ml-6}" y="${y(v)+4}" fill="${C.muted}" font-size="11.5" text-anchor="end">${v>0?'+':''}${v}%</text>`);
  for(let v=0; v<=xhi; v+=2) s += `<text x="${x(v)}" y="${H-mb+16}" fill="${C.muted}" font-size="11.5" text-anchor="middle">${v}%</text>`;
  s += `<text x="${(ml+W-mr)/2}" y="${H-4}" fill="${C.muted}" font-size="11.5" text-anchor="middle">${L('core inflation when the shock started',"inflazione core all'inizio dello shock")}</text>`;
  s += `<text x="12" y="${(mt+H-mb)/2}" fill="${C.muted}" font-size="11.5" text-anchor="middle" transform="rotate(-90 12 ${(mt+H-mb)/2})">${L('stocks, next 12 months','azioni, 12 mesi dopo')}</text>`;
  const core = NOW ? NOW.gauges.inflation.core : null;
  if(core!=null) s += `<line x1="${x(core)}" x2="${x(core)}" y1="${mt}" y2="${H-mb}" stroke="${C.text}" stroke-dasharray="3 4" stroke-opacity=".55"/><text x="${x(core)+5}" y="${H-mb-6}" fill="${C.text2}" font-size="11.5">${L('today','oggi')} ${core.toFixed(1)}%</text>`;
  const placed = [];
  pts.slice().sort((a,b)=>a.core-b.core).forEach(e=>{
    const c = e.recession_18m ? C.neg : (e.recession_18m===false ? C['c-ma'] : C.muted);
    const cx = x(e.core), cy = y(e.stocks_12m);
    const tip = IT
      ? `<b>${ym(e.date)}</b>: petrolio ${sgn(e.oil_yoy,0)}% in un anno<br>inflazione core ${e.core}%, generale ${e.infl}%<br>azioni nei 12 mesi dopo <b>${sgn(e.stocks_12m)}%</b><br>${e.recession_18m?'<span style=color:var(--neg)>recessione entro 18 mesi</span>':'nessuna recessione entro 18 mesi'}`
      : `<b>${ym(e.date)}</b>: oil ${sgn(e.oil_yoy,0)}% on a year<br>core inflation ${e.core}%, headline ${e.infl}%<br>stocks next 12 months <b>${sgn(e.stocks_12m)}%</b><br>${e.recession_18m?'<span style=color:var(--neg)>recession within 18 months</span>':'no recession within 18 months'}`;
    s += `<circle cx="${cx}" cy="${cy}" r="5" fill="${c}" fill-opacity=".85" stroke="${C.bg}" stroke-width="1.5" style="cursor:help" ${ct(tip)}/>`;
    // year label to the right, or to the left when it would sit on another label
    let lx = cx + 8, anchor = 'start';
    if(placed.some(p=>Math.abs(p.y-cy)<11 && lx < p.x2 && lx + 22 > p.x1)){ lx = cx - 8; anchor = 'end'; }
    if(!placed.some(p=>Math.abs(p.y-cy)<11 && (anchor==='end' ? (lx-22 < p.x2 && lx > p.x1) : false))){
      s += `<text x="${lx}" y="${cy+4}" fill="${C.muted}" font-size="11" text-anchor="${anchor}" pointer-events="none">'${e.date.slice(2,4)}</text>`;
      placed.push({x1: anchor==='start'?lx:lx-22, x2: anchor==='start'?lx+22:lx, y: cy});
    }
  });
  el.innerHTML = s + `</svg><div class="rg-leg"><span>${SW('var(--neg)','dot')}${L('recession within 18 months','recessione entro 18 mesi')}</span><span>${SW('var(--c-ma)','dot')}${L('no recession','nessuna recessione')}</span><span>${SW('var(--text)','dash')}${L('core inflation today',"inflazione core oggi")}</span></div>`;
}

// one chart per measure, each with its own legend and its own tooltip (colours = theme variables, read at draw time)
const TL_PANELS = () => [
  {key:'rates', title:L('Inflation and rates','Inflazione e tassi'), h:170, unit:'%', lines:[['infl',L('CPI inflation, 1 year','inflazione CPI, 1 anno'),'--accent2',1],['ff',L('Fed funds rate','tasso Fed funds'),'--accent',2],['y10',L('10-year Treasury yield','rendimento Treasury 10 anni'),'--c-ma',2]]},
  {key:'oil', title:L('Oil','Petrolio'), name:L('WTI oil','petrolio WTI'), h:120, log:true, pre:'$', lines:[['oil',L('WTI, $ per barrel · log scale','WTI, $ al barile · scala logaritmica'),'--accent2',0]]},
  {key:'gold', title:L('Gold','Oro'), name:L('Gold','Oro'), h:120, log:true, pre:'$', lines:[['gold',L('$ per ounce · log scale',"$ l'oncia · scala logaritmica"),'--warn',0]]},
  {key:'usd', title:L('US dollar','Dollaro USA'), name:L('Dollar index','indice del dollaro'), h:110, lines:[['usd',L('trade-weighted index','indice ponderato per il commercio'),'--c-ma',0]]},
  {key:'spx', title:L('US stocks','Azioni USA'), name:L('S&P 500 after inflation',"S&P 500 al netto dell'inflazione"), h:130, log:true, lines:[['spx_real',L('S&P 500 after inflation · log scale',"S&P 500 al netto dell'inflazione · scala logaritmica"),'--pos',0]]},
];
function drawTimeline(){
  const H = HIST, M = H.months, el = document.getElementById('timeline'); if(!el) return;
  const PANELS = TL_PANELS();
  const W = Math.max(600, el.clientWidth || 1000);
  let i0 = 0, i1 = M.date.length - 1;
  if(ZOOM){ const e = H.eras.find(x=>x.id===ZOOM); i0 = Math.max(0, M.date.indexOf(e.start)); const j = e.end ? M.date.indexOf(e.end) : -1; i1 = j>=0 ? j : M.date.length-1; }
  // the last months may have no regime yet (inflation not out): stop where the data stop
  const ml = 54, mr = 14, x = lin(i0, i1, ml, W-mr), bw = (W-ml-mr)/(i1-i0+1);
  const yearStep = (i1-i0)/12 > 30 ? 5 : ((i1-i0)/12 > 12 ? 2 : 1);
  const years = (y) => { let t = ''; for(let i=i0;i<=i1;i++){ const d=M.date[i]; if(d.endsWith('-01') && (+d.slice(0,4))%yearStep===0) t += `<text x="${x(i)}" y="${y}" fill="${C.muted}" font-size="11.5" text-anchor="middle">${d.slice(0,4)}</text>`; } return t; };
  const recBands = []; let rs = null;
  for(let i=i0;i<=i1;i++){ if(M.rec[i]===1 && rs===null) rs=i; if(M.rec[i]!==1 && rs!==null){ recBands.push([rs,i-1]); rs=null; } } if(rs!==null) recBands.push([rs,i1]);
  let out = '';
  const P = ZOOM ? H.eras.find(e=>e.id===ZOOM) : H.all_period;
  if(P) out += periodBox(P);
  // 1) eras + regime strip, with the regime legend right under it
  const eraH = ZOOM ? 0 : 24, stripH = 28, sH = eraH + stripH + 24;
  let s = `<svg id="tl_strip" viewBox="0 0 ${W} ${sH}" width="100%" style="display:block">`;
  if(!ZOOM) H.eras.forEach(e=>{
    const a = Math.max(i0, M.date.indexOf(e.start)), bj = e.end ? M.date.indexOf(e.end) : i1, b = Math.min(i1, bj<0?i1:bj);
    if(b < i0 || a > i1) return;
    s += `<rect x="${x(a)-bw/2}" y="0" width="${x(b)-x(a)+bw}" height="${eraH-5}" fill="${C.surface2}" stroke="${C.bg}" stroke-width="2"/>`;
    // nome dell'epoca solo se ci sta (circa 6.3 px a lettera), altrimenti accorciato coi puntini
    const room = Math.floor((x(b)-x(a)) / 6.3), nm = e.name.length <= room ? e.name : e.name.slice(0, Math.max(0, room-1)).trim() + '…';
    if(room >= 8) s += `<text x="${(x(a)+x(b))/2}" y="${eraH-10}" fill="${C.text2}" font-size="11.5" text-anchor="middle">${esc(nm)}</text>`;
  });
  if(!ZOOM) s += `<text x="0" y="${eraH-10}" fill="${C.muted}" font-size="11.5">${L('era','epoca')}</text>`;
  s += `<text x="0" y="${eraH+stripH/2+4}" fill="${C.muted}" font-size="11.5">regime</text>`;
  if(recBands.length) s += `<text x="0" y="${eraH+stripH+9}" fill="${C.neg}" font-size="10">${L('recess.','recess.')}</text>`;
  for(let i=i0;i<=i1;i++){ const c = M.state[i]; if(c) s += `<rect x="${x(i)-bw/2}" y="${eraH}" width="${bw+0.6}" height="${stripH}" fill="${SCOL[c]}"/>`; }
  recBands.forEach(([a,b])=> s += `<rect x="${x(a)-bw/2}" y="${eraH+stripH+3}" width="${x(b)-x(a)+bw}" height="4" fill="${C.neg}" opacity=".85"/>`);
  s += years(sH-2) + `<line class="tlx" x1="0" x2="0" y1="0" y2="${eraH+stripH}" stroke="${C.text}" stroke-width="1" opacity="0"/><rect class="tlhit" x="${ml}" y="0" width="${W-ml-mr}" height="${eraH+stripH+8}" fill="transparent"/></svg>`;
  const legTip = L('<b>Each month coloured by its regime</b><br>','<b>Ogni mese colorato col suo regime</b><br>') + ORDER.map(c=>`<span style="color:${RV(c)}">■</span> ${SN(c)} <span class=k>${SNL(c)}</span>`).join('<br>')
    + `<br><span style="color:var(--neg)">▬</span> <span class=k>${L('recession (NBER dates)','recessione (date NBER)')}</span><br>${L('Move over the bar for the month, its regime and how stocks did.','Passa sopra la barra per il mese, il suo regime e come sono andate le azioni.')}`;
  out += `<h3 class="rg-h3">${L('Regimes, month by month','Regimi, mese per mese')}${INFO(legTip)}</h3><div class="tlbox" data-k="strip">${s}</div>
    <div class="rg-leg">${ORDER.map(c=>`<span ${ct(SNL(c))}>${SW(RV(c),'sq')}${SN(c)}</span>`).join('')}${recBands.length?`<span>${SW('var(--neg)')}${L('recession','recessione')}</span>`:''}</div>`;
  // 1b) each regime in the range shown: months, stocks per month and in total (stretches in the tooltip)
  const segs = []; for(let j=i0;j<=i1;j++){ const c = M.state[j]; if(!c) continue;
    if(segs.length && segs[segs.length-1].c===c && segs[segs.length-1].b===j-1) segs[segs.length-1].b = j; else segs.push({c, a:j, b:j}); }
  const comp = (a, b) => { let r = 1, n = 0; for(let j=a;j<=b;j++) if(M.eq[j]!=null){ r *= 1 + M.eq[j]/100; n++; } return {r, n}; };
  const rc = v => v==null ? 'var(--muted)' : POSC(v);
  const lastKnown = (()=>{ for(let j=M.date.length-1;j>=0;j--) if(M.state[j]) return j; return -1; })();
  const agg = ORDER.map(c=>{
    const ss = segs.filter(g=>g.c===c); if(!ss.length) return null;
    let r = 1, n = 0, months = 0, recm = 0;
    ss.forEach(g=>{ const q = comp(g.a, g.b); r *= q.r; n += q.n; months += g.b-g.a+1; for(let j=g.a;j<=g.b;j++) if(M.rec[j]===1) recm++; });
    const tip = `<b>${cap(SNL(c))}</b><br>` + ss.map(g=>{ const q = comp(g.a, g.b);
      return `${ym(M.date[g.a])} – ${g.b===lastKnown?L('now','oggi'):ym(M.date[g.b])} · ${mo(g.b-g.a+1)} · <b>${q.n?sgn((q.r-1)*100)+'%':'–'}</b>`; }).join('<br>');
    return {c, k: ss.length, months, recm, tot: n ? (r-1)*100 : null, mon: n ? (Math.pow(r,1/n)-1)*100 : null, tip};
  }).filter(Boolean);
  const all = (()=>{ let r = 1, n = 0, months = 0; segs.forEach(g=>{ const q = comp(g.a, g.b); r *= q.r; n += q.n; months += g.b-g.a+1; }); return {months, tot: n?(r-1)*100:null, mon: n?(Math.pow(r,1/n)-1)*100:null}; })();
  const num = (v, d) => v==null ? '–' : `<span style="color:${rc(v)}">${sgn(v,d)}%</span>`;
  out += `<h3 class="rg-h3">${L('How each regime did','Come è andato ogni regime')}${INFO(IT
      ? `Mesi passati in ogni regime nel periodo mostrato e cosa hanno fatto le azioni in quei mesi: tutto il mercato USA con dividendi (${ARW('≈')} SPY), non oltre la liquidità. Passa sopra un regime per ciascuno dei suoi tratti.`
      : `Months spent in each regime in the period shown and what stocks made in them: the whole US market with dividends (${ARW('≈')} SPY), not over cash. Move over a regime for each of its stretches.`)}</h3>
  <div class="rg-wrap"><table class="tbl rg-mini"><thead><tr><th class="l">Regime</th><th>${L('Months','Mesi')}</th><th>${L('Stocks / month','Azioni / mese')}</th><th>${L('Stocks total','Azioni totale')}</th><th>${L('In recession','In recessione')}</th></tr></thead><tbody>${agg.map(g=>`<tr>
    <td class="l" ${ct(g.tip)}>${SW(RV(g.c),'sq')}${SN(g.c)}</td><td>${g.months}</td><td>${num(g.mon,2)}</td><td>${num(g.tot,1)}</td>
    <td>${g.recm?`<span class="neg">${mo(g.recm)}</span>`:'–'}</td></tr>`).join('')}
    <tr class="tot"><td class="l">${L('All','Tutti')}</td><td>${all.months}</td><td>${num(all.mon,2)}</td><td>${num(all.tot,1)}</td><td></td></tr></tbody></table></div>`;

  // 2) one chart per measure
  out += `<h3 class="rg-h3">${L('Markets over the period','I mercati nel periodo')}${INFO(L('Grey bands in every chart are recessions (NBER dates). Move across a chart to read its values for any month.','Le bande grigie in ogni grafico sono le recessioni (date NBER). Muoviti su un grafico per leggerne i valori in qualsiasi mese.'))}</h3>`;
  PANELS.forEach(p=>{
    const top = 8, bot = p.h - 22;
    const vals = []; p.lines.forEach(([k])=>{ for(let i=i0;i<=i1;i++){ const v=M[k][i]; if(v!=null && (!p.log || v>0)) vals.push(v);} });
    if(!vals.length) return;
    let lo = Math.min(...vals), hi = Math.max(...vals);
    const tf = p.log ? Math.log10 : (v=>v);
    if(!p.log){ const pad=(hi-lo)*.06 || 1; lo = p.key==='rates' ? Math.min(0, lo-pad) : lo-pad; hi += pad; }
    const y = lin(tf(lo), tf(hi), bot, top);
    let c = `<svg viewBox="0 0 ${W} ${p.h}" width="100%" style="display:block">`;
    recBands.forEach(([a,b])=> c += `<rect x="${x(a)-bw/2}" y="${top}" width="${x(b)-x(a)+bw}" height="${bot-top}" fill="${C.text}" opacity=".07"/>`);
    let tk = p.log ? (()=>{ const o=[]; for(let e=Math.floor(Math.log10(lo)); e<=Math.ceil(Math.log10(hi)); e++){ [1,2,5].forEach(m=>{ const v=m*Math.pow(10,e); if(v>=lo*0.98 && v<=hi*1.02) o.push(v); }); } return o.length>5?o.filter((_,i)=>i%2===0):o; })() : ticks(lo, hi, p.h>140?5:4);
    if(p.log && tk.length<3){ tk.length=0; ticks(lo, hi, 3).filter(v=>v>0 && v>=lo && v<=hi).forEach(v=>tk.push(v)); }
    tk.forEach(v=> c += `<line x1="${ml}" x2="${W-mr}" y1="${y(tf(v))}" y2="${y(tf(v))}" stroke="${C['c-grid']}"/><text x="${ml-6}" y="${y(tf(v))+4}" fill="${C.muted}" font-size="11.5" text-anchor="end">${p.pre||''}${v>=1000?(v/1000)+'k':v}${p.unit||''}</text>`);
    if(p.key==='rates' && lo<0) c += `<line x1="${ml}" x2="${W-mr}" y1="${y(0)}" y2="${y(0)}" stroke="${C.muted}" stroke-opacity=".6"/>`;
    p.lines.forEach(([k,label,cv])=>{
      let d = '', pen = false;
      for(let i=i0;i<=i1;i++){ const v = M[k][i]; if(v==null || (p.log && v<=0)){ pen=false; continue; } d += `${pen?'L':'M'}${x(i).toFixed(1)},${y(tf(v)).toFixed(1)}`; pen = true; }
      c += `<path d="${d}" fill="none" stroke="${tok(cv)}" stroke-width="1.6" stroke-linejoin="round"/>`;
    });
    c += years(p.h-4) + `<line class="tlx" x1="0" x2="0" y1="${top}" y2="${bot}" stroke="${C.text}" stroke-width="1" opacity="0"/><rect class="tlhit" x="${ml}" y="${top}" width="${W-ml-mr}" height="${bot-top}" fill="transparent"/></svg>`;
    out += `<div class="tlbox rg-tlc" data-k="${p.key}"><div class="rg-tlhead"><span class="eyebrow">${p.title}</span><span class="rg-leg">${p.lines.map(([k,label,cv])=>`<span>${p.lines.length>1?SW(`var(${cv})`):''}${label}</span>`).join('')}</span></div>${c}</div>`;
  });
  el.innerHTML = out;
  // tooltips: each chart shows only its own numbers
  const fmt = (k, d, pre='', unit='') => (i) => M[k][i]==null ? '–' : `${pre}${(+M[k][i]).toFixed(d)}${unit}`;
  el.querySelectorAll('.tlbox').forEach(box=>{
    const svg = box.querySelector('svg'), line = box.querySelector('.tlx'), hit = box.querySelector('.tlhit'), key = box.dataset.k;
    const p = PANELS.find(q=>q.key===key);
    hit.addEventListener('mousemove', ev=>{
      const r = svg.getBoundingClientRect(), px = (ev.clientX - r.left) * W / r.width;
      const i = Math.max(i0, Math.min(i1, Math.round(i0 + (px-ml)/(W-ml-mr)*(i1-i0))));
      line.setAttribute('x1', x(i)); line.setAttribute('x2', x(i)); line.setAttribute('opacity', '.55');
      const rec = M.rec[i]===1 ? ` · <span style=color:var(--neg)>${L('recession','recessione')}</span>` : '';
      let t = `<b>${ym(M.date[i])}</b>${rec}`;
      if(key==='strip'){
        const era = H.eras.find(e=> M.date[i] >= e.start && (!e.end || M.date[i] <= e.end)), c = M.state[i];
        t += `<br><span style="color:${c?RV(c):'inherit'}">${c?SN(c)+' <span class=k>('+SNL(c)+')</span>':L('regime not known yet','regime non ancora noto')}</span><br><span class=k>${era?era.name:''}</span>`;
        if(M.eq[i]!=null) t += `<br><span class=k>${L('US stocks (≈ SPY) this month','azioni USA (≈ SPY) nel mese')}</span> <b>${sgn(M.eq[i],1)}%</b>`;
        if(c){
          let a = i, b = i; while(a>0 && M.state[a-1]===c) a--; while(b<M.date.length-1 && M.state[b+1]===c) b++;
          let g = 1, n = 0; for(let j=a;j<=b;j++) if(M.eq[j]!=null){ g *= 1 + M.eq[j]/100; n++; }
          if(n) t += `<br><span class=k>${L('over this stretch','in questo tratto')} (${ym(M.date[a])} – ${ym(M.date[b])}, ${mo(b-a+1)})</span> <b>${sgn((g-1)*100,1)}%</b>`;
        }
      } else {
        p.lines.forEach(([k,label,cv,d])=>{ t += `<br><span style="color:var(${cv})">■</span> <span class=k>${p.name||label.replace(/ \(.*\)/,'')}</span> <b>${fmt(k, d, p.pre||'', p.unit||'')(i)}</b>`; });
        if(key==='rates' && M.core[i]!=null) t += `<br><span class=k>${L('core inflation','inflazione core')}</span> ${(+M.core[i]).toFixed(1)}%`;
        if(key==='spx' && M.cape[i]!=null) t += `<br><span class=k>${L('CAPE (price / 10-year real earnings)','CAPE (prezzo / utili reali di 10 anni)')}</span> ${(+M.cape[i]).toFixed(1)}`;
      }
      tipShow(t, ev);
    });
    hit.addEventListener('mouseleave', ()=>{ line.setAttribute('opacity','0'); tipHide(); });
  });
}

let rz = null;
addEventListener('resize', ()=>{ clearTimeout(rz); rz = setTimeout(()=>{ if(TAB==='hist' && document.getElementById('view-hist').offsetParent){ readCols(); drawTimeline(); drawOil(); } }, 200); });
// giorno/notte: theme.js lancia 'themechange' sulla finestra; si ridisegna la vista aperta coi colori nuovi
addEventListener('themechange', ()=>{ if(TAB) showTab(TAB); });

Promise.all([fetch('macro.json?v='+Date.now()).then(r=>r.json()), fetch('macro_history.json?v='+Date.now()).then(r=>r.json())])
  .then(([n,h])=>{ NOW = n; HIST = h; if(TAB) showTab(TAB); })
  .catch(e=>{ document.getElementById('view-now').innerHTML = `<div class="none">${L('Macro data not available right now','Dati macro non disponibili al momento')} (${esc(e.message)}).</div>`; });
})();
