// AVVIO PUNTUALE DEL GIRO GIORNALIERO (01/12/2026). I cron di GitHub partono con 7-9 ore di ritardo (01:15 UTC partito
// alle 08:53-09:49 dal 25/11 al 30/11, il 01/12 alle 11:50 non ancora) e a volte vengono saltati: questa funzione
// pianificata di Netlify avvia "daily refresh" con l'API di GitHub (workflow_dispatch) all'orario giusto.
//   04:00 UTC -> mode=main      giro principale (salta da solo se il giro di oggi c'e' gia' stato)
// 01/01/2027 (deciso con l'utente, troppi giri): tolto l'avvio delle 07:00 UTC (mode=recovery). Il recupero lo fa il
// solo cron di riserva di GitHub ("17 5" UTC, in pratica parte ore dopo): rifa' il giro se il principale non
// c'e' stato o mancano prezzi, altrimenti esce in un minuto.
// 02/12: prima era alle 01:15, ma EDGAR pubblica l'indice dei depositi del giorno alle ~22:02 di New York (03:02 UTC
// d'inverno, 02:02 d'estate; nel 2026 il piu' tardi dei giorni normali alle 03:31 UTC): il giro dell'1/12 l'aveva
// mancato (0 Form 4, 0 8-K, voti degli 8-K falliti).
// I cron di GitHub restano come riserva: se arrivano dopo un giro gia' fatto trovano i dati a posto ed escono.
// Serve GITHUB_KEY nelle variabili di Netlify: token fine-grained con Actions read and write sul repo del codice (hfold/stockarena).
// Le funzioni pianificate non hanno un indirizzo pubblico: non si possono chiamare da fuori.
// repo dove gira il workflow (26/12: il codice pubblico; i dati restano nel repo privato): GITHUB_REPO su Netlify
const REPO = process.env.GITHUB_REPO || "hfold/stockarena";
const WORKFLOW = "daily.yml";

export default async () => {
  const mode = new Date().getUTCHours() < 6 ? "main" : "recovery";
  const token = process.env.GITHUB_KEY;
  if (!token) {
    console.log("GITHUB_KEY mancante: nessun avvio");
    return new Response("missing GITHUB_KEY", { status: 500 });
  }
  const r = await fetch(`https://api.github.com/repos/${REPO}/actions/workflows/${WORKFLOW}/dispatches`, {
    method: "POST",
    headers: { Authorization: `Bearer ${token}`, Accept: "application/vnd.github+json",
               "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "stockarena-dispatch" },
    body: JSON.stringify({ ref: "main", inputs: { mode } }),
  });
  const txt = r.status === 204 ? "" : await r.text();
  console.log(`dispatch ${mode}: HTTP ${r.status} ${txt.slice(0, 300)}`);
  return new Response(`dispatch ${mode}: ${r.status}`, { status: r.status === 204 ? 200 : 502 });
};

export const config = { schedule: "0 4 * * 1-6" };
