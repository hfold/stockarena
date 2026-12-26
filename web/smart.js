// SMART.JS (18/12): le quattro pagine SMART MONEY (politicians, insider, buyback, short) nel tema PAPER e bilingui.
// Ogni pagina definisce PAGE prima di caricare questo file; qui la configurazione di ognuna (dati, colonne, testi)
// e la pagina comune: categorie, testata, periodo, riquadri del "caso medio", classifica e operazioni recenti.
// Prima: una vista per volta con un pulsante per cambiarla; ora le due sezioni una sotto l'altra con la barra fissa.
const TFW = t => { const n = parseInt(t), y = t.slice(-1) === 'y'; return y ? L(`${n} year${n > 1 ? 's' : ''}`, `${n} ann${n > 1 ? 'i' : 'o'}`) : L(`${n} month${n > 1 ? 's' : ''}`, `${n} mes${n > 1 ? 'i' : 'e'}`); };
const p1 = v => v == null ? '–' : (v > 0 ? '+' : '') + v + '%';
const pc = v => `<td class="${sgnc(v)}">${p1(v)}</td>`;
const money = m => m == null ? '–' : (m >= 1000 ? '$' + (m / 1000).toFixed(1) + 'B' : '$' + m + 'M');
const tkCell = t => `<td class="l"><a class="tk" href="stock.html?t=${t}">${t}</a><span class="nm">${esc((NAMES[t] || '').slice(0, 28))}</span></td>`;
let NAMES = {};
const CATS = [
  ['politicians', 'politicians.html', L('Politicians', 'Politici'), L('Stock buys disclosed by US politicians: who beat the S&P 500 after buying, and their latest trades.', 'Acquisti di azioni dichiarati dai politici USA: chi ha battuto l\'S&P 500 dopo aver comprato, e le loro ultime operazioni.')],
  ['insider', 'insider.html', 'Insider', L('Open-market buys by company insiders (Form 4): how the stock did after the buy, against the market and against its own trend.', 'Acquisti sul mercato dei dirigenti delle società (Form 4): com\'è andato il titolo dopo l\'acquisto, rispetto al mercato e al suo stesso trend.')],
  ['buyback', 'buyback.html', 'Buyback', L('New share buyback announcements: how the stock did after the announcement, against the market and against its own trend.', 'Nuovi annunci di riacquisto di azioni proprie: com\'è andato il titolo dopo l\'annuncio, rispetto al mercato e al suo stesso trend.')],
  ['short', 'short.html', 'Short warning', L('Short interest spikes of 200% or more (FINRA): the payoff turns against the holder for about 3 months, so the ranking applies a penalty.', 'Salti dello short interest del 200% o più (FINRA): per circa 3 mesi il rendimento gira contro chi tiene il titolo, quindi la classifica applica una penalità.')]];
const EFFECT_TIP = ev => L(`Extra over the S&P 500 after the ${ev} minus the same stock's extra in the same window before. It separates the signal from the stock's own trend and from the market.`,
  `Extra rispetto all'S&P 500 dopo ${ev === 'buy' ? 'l\'acquisto' : ev === 'spike' ? 'il salto' : 'l\'annuncio'} meno l'extra dello stesso titolo nella stessa finestra prima. Separa il segnale dal trend del titolo e dal mercato.`);

const CFG = {
  insider: {json: 'insider.json', tf: '3m', ev: 'buy', h1: L('Insider buys', 'Acquisti degli insider'),
    what: L('buys', 'acquisti'),
    tiles: o => [['avg', L('Average return', 'Rendimento medio'), L('Average price return of all insider buys, over the window after the filing.', 'Rendimento medio di tutti gli acquisti degli insider, nella finestra dopo il deposito.')],
      ['alpha', L('Extra vs S&P 500', 'Extra su S&P 500'), L('Return minus the S&P 500 over the same window. Above 0 = beat the market.', 'Rendimento meno l\'S&P 500 nella stessa finestra. Sopra 0 = ha battuto il mercato.')],
      ['effect', L('Effect', 'Effetto'), EFFECT_TIP('buy') + L(' Above 0 = insiders bought before an upturn.', ' Sopra 0 = gli insider hanno comprato prima di una ripresa.')],
      ['beat', L('Beat the S&P 500', 'Battono l\'S&P 500'), L('Share of insider buys that beat the S&P 500 over this window.', 'Quota degli acquisti che hanno battuto l\'S&P 500 in questa finestra.'), 'share'],
      ['n', L('Buys measured', 'Acquisti misurati'), L('Insider buys old enough to measure this window.', 'Acquisti abbastanza vecchi da misurare questa finestra.'), 'count']],
    rank: {minN: 3, by: 'effect', dir: -1, rows: (D, tf) => D.tickers.map(r => ({ticker: r.ticker, ...(r[tf] || {})})),
      cols: [['ticker', L('Company', 'Società'), {l: 1, str: 1}], ['n', L('Buys', 'Acquisti'), {tip: L('Insider buys old enough to measure this window (at least 3 to be ranked).', 'Acquisti abbastanza vecchi da misurare questa finestra (almeno 3 per entrare in classifica).')}],
        ['avg', L('Avg return', 'Rend. medio')], ['alpha', L('Extra vs S&P', 'Extra su S&P')], ['effect', L('Effect', 'Effetto'), {bar: 1, tip: EFFECT_TIP('buy')}]],
      note: L('Companies ranked by effect over the chosen window: extra after the buys minus extra before (at least 3 buys).', 'Società in classifica per effetto nella finestra scelta: extra dopo gli acquisti meno extra prima (almeno 3 acquisti).')},
    recent: {h2: L('Recent buys', 'Acquisti recenti'), sub: L('one by one: who, how much, entry price, return to date', 'uno per uno: chi, quanto, prezzo d\'ingresso, rendimento a oggi'),
      head: [L('Filed', 'Depositato'), L('Stock', 'Titolo'), 'Insider', L('Size', 'Importo'), L('Entry', 'Ingresso'), L('To date', 'A oggi'), 'vs S&P 500'],
      tips: [0, 0, 0, L('Net value of the purchase, from the Form 4.', 'Valore netto dell\'acquisto, dal Form 4.'), L('Closing price on the filing date: the entry you could actually have got.', 'Prezzo di chiusura del giorno del deposito: l\'ingresso che si poteva davvero avere.'), L('Price return from the filing date to today.', 'Rendimento dal giorno del deposito a oggi.'), L('Return minus the S&P 500 over the same period.', 'Rendimento meno l\'S&P 500 nello stesso periodo.')],
      row: a => `<td class="l d">${a.filed_date}</td>${tkCell(a.ticker)}<td class="l nm" style="margin:0">${esc(a.insider || '–')}</td><td>${a.value_musd != null ? '$' + a.value_musd + 'M' : '–'}</td><td>$${a.entry_price}</td>${pc(a.ret_now)}${pc(a.alpha_now)}`}},
  buyback: {json: 'buyback.json', tf: '3m', ev: 'announcement', h1: L('Buyback announcements', 'Annunci di buyback'),
    what: L('announcements', 'annunci'),
    tiles: o => [['avg', L('Average return', 'Rendimento medio'), L('Average price return of all announcements, over the window after the filing.', 'Rendimento medio di tutti gli annunci, nella finestra dopo il deposito.')],
      ['alpha', L('Extra vs S&P 500', 'Extra su S&P 500'), L('Return minus the S&P 500 over the same window. Above 0 = beat the market.', 'Rendimento meno l\'S&P 500 nella stessa finestra. Sopra 0 = ha battuto il mercato.')],
      ['effect', L('Effect', 'Effetto'), EFFECT_TIP('announcement') + L(' Above 0 = the stock sped up after announcing.', ' Sopra 0 = il titolo ha accelerato dopo l\'annuncio.')],
      ['beat', L('Beat the S&P 500', 'Battono l\'S&P 500'), L('Share of announcements that beat the S&P 500 over this window.', 'Quota degli annunci che hanno battuto l\'S&P 500 in questa finestra.'), 'share'],
      ['n', L('Announcements', 'Annunci'), L('Announcements old enough to measure this window.', 'Annunci abbastanza vecchi da misurare questa finestra.'), 'count']],
    rank: {minN: 1, by: 'effect', dir: -1, rows: (D, tf) => D.tickers.map(r => ({ticker: r.ticker, size: r.avg_musd, size_pct: r.avg_pct, ...(r[tf] || {})})),
      cols: [['ticker', L('Company', 'Società'), {l: 1, str: 1}], ['n', L('Announcements', 'Annunci'), {tip: L('Announcements old enough to measure this window.', 'Annunci abbastanza vecchi da misurare questa finestra.')}],
        ['size_pct', L('Average size', 'Importo medio'), {tip: L('Average program size, with its share of market cap. The share is what matters: $2B is huge for a mid cap and marginal for a mega cap.', 'Importo medio del programma, con la sua quota della capitalizzazione. Conta la quota: 2 miliardi sono tanti per una media società e pochi per una gigante.'), fmt: r => `${money(r.size)} <span class="d" style="color:var(--muted)">${r.size_pct != null ? r.size_pct + '%' : ''}</span>`}],
        ['avg', L('Avg return', 'Rend. medio')], ['alpha', L('Extra vs S&P', 'Extra su S&P')], ['effect', L('Effect', 'Effetto'), {bar: 1, tip: EFFECT_TIP('announcement')}]],
      note: L('A company announces a buyback about once a year, so here the average case counts more than the single company. Ranked by effect: extra after the announcement minus extra before.', 'Una società annuncia un buyback circa una volta l\'anno, quindi qui conta più il caso medio che la singola società. In classifica per effetto: extra dopo l\'annuncio meno extra prima.')},
    recent: {h2: L('Recent announcements', 'Annunci recenti'), sub: L('one by one: program size, entry price, return to date', 'uno per uno: importo del programma, prezzo d\'ingresso, rendimento a oggi'),
      head: [L('Filed', 'Depositato'), L('Stock', 'Titolo'), L('Program', 'Programma'), L('Entry', 'Ingresso'), L('To date', 'A oggi'), 'vs S&P 500'],
      tips: [0, 0, L('Size of the announced program, from the 8-K, and its share of market cap.', 'Importo del programma annunciato, dall\'8-K, e la sua quota della capitalizzazione.'), L('Closing price on the filing date.', 'Prezzo di chiusura del giorno del deposito.'), L('Price return from the filing date to today.', 'Rendimento dal giorno del deposito a oggi.'), L('Return minus the S&P 500 over the same period.', 'Rendimento meno l\'S&P 500 nello stesso periodo.')],
      row: a => `<td class="l d">${a.filed_date}</td>${tkCell(a.ticker)}<td>${money(a.amount_musd)}${a.pct_mktcap != null ? ` <span class="d" style="color:var(--muted)">${a.pct_mktcap}%</span>` : ''}</td><td>$${a.entry_price}</td>${pc(a.ret_now)}${pc(a.alpha_now)}`}},
  short: {json: 'short.json', tf: '3m', ev: 'spike', h1: L('Short interest spikes', 'Salti dello short interest'),
    what: L('spikes', 'salti'),
    tiles: o => [['avg', L('Average return', 'Rendimento medio'), L('Average price return of the stocks after a spike, over the window after the FINRA reading.', 'Rendimento medio dei titoli dopo un salto, nella finestra dopo la lettura FINRA.')],
      ['alpha', L('Extra vs S&P 500', 'Extra su S&P 500'), L('Return minus the S&P 500 over the same window. Below 0 = lagged the market.', 'Rendimento meno l\'S&P 500 nella stessa finestra. Sotto 0 = è rimasto indietro rispetto al mercato.')],
      ['effect', L('Effect', 'Effetto'), EFFECT_TIP('spike') + L(' Expected below 0: the spike cuts the run the stock was on.', ' Atteso sotto 0: il salto interrompe la corsa che il titolo stava facendo.')],
      ['beat', L('Beat the S&P 500', 'Battono l\'S&P 500'), L('Share of cases that beat the S&P 500. About 50% = a coin flip: the spike does not call the direction, it tilts the payoff.', 'Quota dei casi che hanno battuto l\'S&P 500. Circa 50% = testa o croce: il salto non indica la direzione, sposta il rendimento.'), 'share'],
      ['n', L('Spikes', 'Salti'), L('Short spikes (200% or more) old enough to measure this window.', 'Salti dello short (200% o più) abbastanza vecchi da misurare questa finestra.'), 'count']],
    rank: {minN: 0, by: 'effect', dir: 1, rows: (D, tf) => (D.tickers || []).map(r => ({ticker: r.ticker, spikes: r.n_spikes, ...(r[tf] || {})})),
      cols: [['ticker', L('Company', 'Società'), {l: 1, str: 1}], ['spikes', L('Spikes', 'Salti'), {tip: L('Short spikes (200% or more) recorded for this company.', 'Salti dello short (200% o più) registrati per questa società.')}],
        ['avg', L('Avg return', 'Rend. medio')], ['alpha', L('Extra vs S&P', 'Extra su S&P')], ['effect', L('Effect', 'Effetto'), {bar: 1, tip: EFFECT_TIP('spike')}]],
      note: L('Companies ranked by effect, worst first: extra after the spike minus extra before. The 3-month window is how long the ranking penalty lasts.', 'Società in classifica per effetto, dalla peggiore: extra dopo il salto meno extra prima. La finestra di 3 mesi è la durata della penalità nella classifica.')},
    recent: {h2: L('Recent spikes', 'Salti recenti'), sub: L('one by one, with the return 1 and 2 months after', 'uno per uno, col rendimento 1 e 2 mesi dopo'),
      head: [L('Date', 'Data'), L('Stock', 'Titolo'), L('Short change', 'Variazione short'), 'Days to cover', L('1 month after', '1 mese dopo'), L('2 months after', '2 mesi dopo')],
      tips: [0, 0, L('Short interest increase in one FINRA reading (every two weeks).', 'Aumento dello short interest in una lettura FINRA (ogni due settimane).'), L('Short shares divided by average daily volume: the days the shorts need to cover.', 'Azioni vendute allo scoperto diviso il volume medio giornaliero: i giorni che servono per ricoprirsi.'), L('Realized return 1 month after the spike.', 'Rendimento realizzato 1 mese dopo il salto.'), L('Realized return 2 months after the spike.', 'Rendimento realizzato 2 mesi dopo il salto.')],
      row: a => { const ip = `<td class="d" style="color:var(--muted)">${L('in progress', 'in corso')}</td>`;
        return `<td class="l d">${a.date}</td>${tkCell(a.ticker)}<td class="neg">+${a.change_pct}%</td><td>${a.days_to_cover ?? '–'}</td>${a.ret_1m == null ? ip : pc(a.ret_1m)}${a.ret_2m == null ? ip : pc(a.ret_2m)}`; }}},
  politicians: {json: 'politicians.json', tf: '3m', ev: 'buy', h1: L('Politicians\' trades', 'Le operazioni dei politici'),
    what: L('buys', 'acquisti'), basis: true,
    tiles: o => [['avg', L('Average return', 'Rendimento medio'), L('Average price return of all politician buys, over the window.', 'Rendimento medio di tutti gli acquisti dei politici, nella finestra.')],
      ['alpha', L('Extra vs S&P 500', 'Extra su S&P 500'), L('Return minus the S&P 500 over the same window. Above 0 = beat the market: the honest measure of skill.', 'Rendimento meno l\'S&P 500 nella stessa finestra. Sopra 0 = ha battuto il mercato: la misura onesta della bravura.')],
      ['beat', L('Beat the S&P 500', 'Battono l\'S&P 500'), L('Share of politician buys that beat the S&P 500 over this window.', 'Quota degli acquisti che hanno battuto l\'S&P 500 in questa finestra.'), 'share'],
      ['hit', L('Hit rate', 'Quota positivi'), L('Share of politician buys with a positive return over this window.', 'Quota degli acquisti con rendimento positivo in questa finestra.'), 'share'],
      ['n', L('Trades measured', 'Operazioni misurate'), L('Politician buys old enough to measure this window.', 'Acquisti abbastanza vecchi da misurare questa finestra.'), 'count']],
    rank: {minN: 0, by: 'alpha', dir: -1, rows: (D, tf) => D.filers.map(r => ({filer: r.filer, total: r.n_total, ...((BASIS === 'txn' ? (r.by_txn || {})[tf] : r[tf]) || {})})),
      cols: [['filer', L('Politician', 'Politico'), {l: 1, str: 1, fmt: r => { const sl = r.filer.replace(/[^A-Za-z0-9]/g, '');
          return (DATA.pages || []).includes(sl) ? `<a class="tk" href="politician.html?f=${sl}" title="${attr(L(`See ${r.filer}'s holdings`, `Vedi i titoli di ${r.filer}`))}">${esc(r.filer)} &rsaquo;</a>` : `<span class="tk" style="font-weight:500">${esc(r.filer)}</span>`; }}],
        ['n', L('Trades', 'Operazioni'), {tip: L('Buys old enough to measure this window.', 'Acquisti abbastanza vecchi da misurare questa finestra.')}], ['avg', L('Avg return', 'Rend. medio')],
        ['alpha', L('Extra vs S&P', 'Extra su S&P'), {bar: 1, tip: L('Return minus the S&P 500 over the same window: the real measure of skill.', 'Rendimento meno l\'S&P 500 nella stessa finestra: la vera misura della bravura.')}],
        ['hit', L('Positive', 'Positivi'), {fmt: r => r.hit != null ? r.hit + '%' : '–', tip: L('Share of this politician\'s buys with a positive return.', 'Quota degli acquisti di questo politico con rendimento positivo.')}],
        ['beat', L('Beat S&P', 'Battono S&P'), {fmt: r => r.beat != null ? r.beat + '%' : '–'}], ['total', L('Total buys', 'Acquisti totali'), {fmt: r => r.total}]],
      note: L('Politicians ranked by extra return over the S&P 500 over the chosen window. Click a name with › for their holdings.', 'Politici in classifica per extra rispetto all\'S&P 500 nella finestra scelta. Clicca un nome con › per i suoi titoli.')},
    recent: {h2: L('Recent trades', 'Operazioni recenti'), sub: L('one by one: who, which stock, when it was filed, entry price and return to date', 'una per una: chi, quale titolo, quando è stata dichiarata, prezzo d\'ingresso e rendimento a oggi'),
      head: [L('Politician', 'Politico'), L('Stock', 'Titolo'), L('Traded', 'Operazione'), L('Filed', 'Dichiarata'), L('Entry', 'Ingresso'), L('To date', 'A oggi')],
      tips: [0, 0, L('The day the politician actually traded, and how many days later it was made public.', 'Il giorno in cui il politico ha davvero operato, e quanti giorni dopo è stato reso pubblico.'), L('The day the buy was made public.', 'Il giorno in cui l\'acquisto è stato reso pubblico.'), L('Closing price on the date the returns are measured from.', 'Prezzo di chiusura del giorno da cui si misura il rendimento.'), L('Return from that date to today.', 'Rendimento da quel giorno a oggi.')],
      row: t => { const days = Math.round((Date.now() - new Date(t.filed_date)) / 864e5), lag = t.txn_date ? Math.round((new Date(t.filed_date) - new Date(t.txn_date)) / 864e5) : null;
        const tx = BASIS === 'txn', ep = tx ? t.entry_price_txn : t.entry_price, rn = tx ? t.ret_now_txn : t.ret_now;
        return `<td class="l">${esc(t.filer)}</td>${tkCell(t.ticker)}<td class="l">${t.txn_date || '–'}${lag != null ? ` <span class="d" style="color:var(--muted)">${L(`filed ${lag}d later`, `dichiarata ${lag} g dopo`)}</span>` : ''}</td>
          <td class="l">${t.filed_date} <span class="d" style="color:var(--muted)">${L(`${days}d ago`, `${days} g fa`)}</span></td><td>${ep != null ? '$' + ep : '–'}</td>${pc(rn)}`; }}}
};

const C = CFG[PAGE];
let DATA = {}, TF = C.tf, BASIS = 'filed', RLIM = 40, KLIM = 40;
function setTF(t){ TF = t; render(); }
function setBasis(b){ BASIS = b; render(); }
function tilesHtml(){
  const o = ((BASIS === 'txn' ? DATA.overall_txn : DATA.overall) || {})[TF];
  if(!o) return `<div class="none">${L('Not enough mature trades for this window.', 'Troppo poche operazioni mature per questa finestra.')}</div>`;
  return `<div class="tiles stiles">${C.tiles(o).map(([k, l, tip, kind]) => { const v = o[k];
    return `<div class="tile" data-tip="${attr(tip)}"><div class="eyebrow">${l}</div><div class="big ${kind ? '' : sgnc(v)}">${v == null ? '–' : (kind === 'count' ? v : kind === 'share' ? v + '%' : p1(v))}</div></div>`; }).join('')}</div>`;
}
function rankHtml(){
  const R = C.rank, K = 'rank', def = {k: R.by, dir: R.dir};
  const all = R.rows(DATA, TF), ok = r => r[R.by] != null && (r.n || 0) >= R.minN;
  const rows = sortRows(K, all.filter(ok), def).concat(all.filter(r => !ok(r)));
  const bc = R.cols.find(c => c[2] && c[2].bar), mx = Math.max(1, ...rows.filter(ok).map(r => Math.abs(r[bc[0]] || 0)));
  const s = SORTS[K] || def, ranked = s.k === R.by && s.dir === R.dir && R.dir < 0;
  const body = rows.slice(0, KLIM).map((r, i) => `<tr>${R.cols.map(([k, , o = {}]) => {
    if(k === 'ticker') return tkCell(r.ticker).replace('<td class="l">', `<td class="l">${ranked && ok(r) && i < 3 ? `<span class="medal">${i + 1}</span>` : ''}`);
    if(o.fmt) return `<td class="${o.l ? 'l' : ''}">${ranked && ok(r) && i < 3 && o.l ? `<span class="medal">${i + 1}</span>` : ''}${o.fmt(r)}</td>`;
    const v = r[k]; if(o.bar) return `<td class="${sgnc(v)}">${p1(v)}${v != null && ok(r) ? `<span class="hbar"><i style="width:${Math.abs(v) / mx * 100}%;background:var(${v >= 0 ? '--pos' : '--neg'})"></i></span>` : ''}</td>`;
    return k === 'n' || k === 'spikes' ? `<td>${v ?? '–'}</td>` : pc(v); }).join('')}</tr>`).join('');
  return `<div class="scroll"><table class="tbl"><thead><tr>${R.cols.map(([k, l, o = {}]) => th(K, k, l, {l: o.l, str: o.str, def, tip: o.tip})).join('')}</tr></thead><tbody>${body}</tbody></table></div>
    ${rows.length > KLIM ? `<div class="more"><span class="ibtn" onclick="KLIM+=60;render()">${L(`Show more (${rows.length - KLIM})`, `Mostra altri (${rows.length - KLIM})`)}</span></div>` : ''}
    <div class="note">${R.note}</div>`;
}
function recentHtml(){
  const R = C.recent, X = DATA.recent || DATA.trades || [];
  if(!X.length) return `<div class="none">${L('Nothing on record.', 'Niente in archivio.')}</div>`;
  return `<div class="scroll"><table class="tbl"><thead><tr>${R.head.map((h, i) => `<th class="${i < 2 || (PAGE === 'politicians' && i < 4) || (PAGE === 'insider' && i === 2) ? 'l' : ''}"${R.tips[i] ? ` data-tip="${attr(R.tips[i])}"` : ''}>${h}</th>`).join('')}</tr></thead>
    <tbody>${X.slice(0, RLIM).map(a => `<tr>${R.row(a)}</tr>`).join('')}</tbody></table></div>
    ${X.length > RLIM ? `<div class="more"><span class="ibtn" onclick="RLIM+=60;render()">${L(`Show more (${X.length - RLIM})`, `Mostra altre (${X.length - RLIM})`)}</span></div>` : ''}`;
}
function render(){
  const me = CATS.find(c => c[0] === PAGE), tfs = DATA.timeframes || ['1m', '2m', '3m', '6m'];
  $('pick').innerHTML = `<div class="mchips">${CATS.map(c => `<a class="mchip ${c[0] === PAGE ? 'on' : ''}" href="${c[1]}" title="${attr(c[3])}">${c[2]}</a>`).join('')}</div>`;
  const per = `<span class="seg" title="${attr(L(`How long after each ${C.ev} the returns are measured: the tiles and the ranking use this window.`, `Quanto tempo dopo ogni ${C.ev === 'buy' ? 'acquisto' : C.ev === 'spike' ? 'salto' : 'annuncio'} si misura il rendimento: riquadri e classifica usano questa finestra.`))}">${tfs.map(t => `<span class="${t === TF ? 'on' : ''}" onclick="setTF('${t}')" title="${attr(TFW(t))}">${t.toUpperCase()}</span>`).join('')}</span>`;
  const bas = C.basis ? `<span class="seg">${[['filed', L('From filing', 'Dalla dichiarazione'), L('Returns from the day the buy was made public: the entry you could actually copy. The smart-money signal uses this.', 'Rendimento dal giorno in cui l\'acquisto è diventato pubblico: l\'ingresso che si poteva davvero copiare. Il segnale smart money usa questo.')],
    ['txn', L('From the trade', 'Dall\'operazione'), L('Returns from the day the politician actually traded. Not replicable (the buy was not public yet), but it shows the politician\'s own skill.', 'Rendimento dal giorno in cui il politico ha davvero operato. Non replicabile (l\'acquisto non era ancora pubblico), ma mostra la bravura del politico.')]]
    .map(([k, l, tip]) => `<span class="${BASIS === k ? 'on' : ''}" onclick="setBasis('${k}')" title="${attr(tip)}">${l}</span>`).join('')}</span>` : '';
  const n = (DATA.recent || DATA.trades || []).length;
  // testata pulita (data nell'occhiello, sottotitolo su una riga); periodo e base nella barra fissa, allineati alle sezioni
  $('head').innerHTML = `<div class="hd"><div class="id"><div class="eyebrow">Smart money &middot; ${me[2]} &middot; ${L('updated', 'aggiornato')} ${esc(String(DATA.updated || '').slice(0, 10))}</div><h1>${C.h1}</h1><div class="tag">${me[3]}</div></div></div>`;
  $('bar').innerHTML = secnav([['s-avg', L('Average case', 'Caso medio')], ['s-rank', L('Ranking', 'Classifica')], ['s-recent', C.recent.h2]], `${bas}${per}`);
  $('content').innerHTML = `<section class="sx" id="s-avg"><div class="sxh"><h2>${L('Average case', 'Caso medio')}</h2><span class="sub">${L(`all ${C.what}, ${TFW(TF)} after`, `tutti gli ${C.what}, ${TFW(TF)} dopo`).replace('tutti gli salti', 'tutti i salti')}${C.basis ? ' · ' + (BASIS === 'txn' ? L('from the trade date', 'dal giorno dell\'operazione') : L('from the filing date', 'dal giorno della dichiarazione')) : ''}</span></div>${tilesHtml()}</section>
    <section class="sx" id="s-rank"><div class="sxh"><h2>${L('Ranking', 'Classifica')}</h2><span class="sub">${TFW(TF)} ${L('after', 'dopo')} &middot; ${L('click a column to sort', 'clicca una colonna per ordinare')}</span></div>${rankHtml()}</section>
    <section class="sx" id="s-recent"><div class="sxh"><h2>${C.recent.h2}</h2><span class="sub">${C.recent.sub} &middot; ${n}</span></div>${recentHtml()}</section>`;
  spy();
}
$('footer').innerHTML = L('Stock Arena &middot; disclosures from SEC EDGAR (Form 4, 8-K), US Congress filings and FINRA &middot; not financial advice', 'Stock Arena &middot; dichiarazioni da SEC EDGAR (Form 4, 8-K), dal Congresso USA e da FINRA &middot; non è una consulenza finanziaria');
fetch('ranking.json?v=' + Date.now()).then(r => r.json()).then(j => { (j.stocks || []).forEach(x => { NAMES[x.ticker] = x.name || ''; }); if(DATA.updated) render(); }).catch(() => {});
fetch(C.json + '?v=' + Date.now()).then(r => r.json()).then(j => { DATA = j; render(); })
  .catch(() => { $('content').innerHTML = `<div class="none">${L('Data not available right now.', 'Dati non disponibili in questo momento.')}</div>`; });
