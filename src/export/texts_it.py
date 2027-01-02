"""
texts_it.py — Testi in ITALIANO dei portafogli e dei blend per il sito bilingue (EN/IT).

I testi inglesi restano dove sono (PORTFOLIOS in export_portfolio.py, BLENDS in export_recap.py): qui c'e' solo la
traduzione, per id. Gli export la scrivono accanto all'inglese come "desc_it" e "tagline_it"; se una voce manca la
pagina usa l'inglese. "tagline" = la parte del nome dopo il trattino (il nome del portafoglio resta in inglese).
Stessi tag HTML, entita', numeri, date e ticker del testo inglese: se cambi un testo inglese, aggiorna anche questo.
"""

# Italiano di AI_ASPECTS (export_portfolio.py), concatenato negli stessi punti
AI_ASPECTS_IT = (" (aspetti letti: risultati rispetto alle stime, previsioni, margini, buyback e dividendi, operazioni "
                 "societarie, questioni legali, management; le notizie già annunciate prima non contano)")

PORTFOLIO_IT = {
    "core": {
        "tagline": "I punteggi migliori, nessun punto debole",
        "philosophy": "Il meglio del ranking Arena (per punteggio complessivo) tra i titoli <b>senza punti "
            "deboli</b>: ognuno dei 6 fattori (value, quality, momentum, risk, growth, upside) deve essere almeno "
            "30. Un punteggio alto può nascondere un fattore molto scarso; la soglia minima tiene solo i titoli "
            "davvero completi. Nel forward test la soglia ha trasformato -1.6% in +1.4% (2 ribilanci): con una "
            "soglia di 20 entrano titoli con punteggio alto ma un fattore debole (NVDA, AVGO, UBER: -8%), mentre "
            "da 50 in su si qualificano solo 4-5 titoli.",
        "entry": "A ogni inizio mese, compra i titoli nella <b>TOP 5 per punteggio complessivo</b> (tra quelli con "
            "<b>TUTTI i fattori &ge;30</b>) <b>non ancora in portafoglio</b> &mdash; un titolo della top 5 che hai "
            "già viene semplicemente tenuto, non ricomprato. Tutto il conto è diviso in parti uguali fra le posizioni.",
        "exit": "Banda di isteresi: vendi un titolo solo quando <b>esce dalla top-15</b> OPPURE smette di passare i "
            "filtri &mdash; un titolo tra il 6° e il 15° posto viene tenuto, non venduto per piccoli scivoloni in "
            "classifica (così restano bassi i ricambi e le tasse italiane sulle plusvalenze). Quindi il numero di "
            "titoli <b>varia (di solito 5-7), non è fisso a 5</b>.",
    },
    "balanced_dip": {
        "tagline": "Nessun punto debole, comprati su uno storno",
        "philosophy": "<b>Titoli solidi su tutti i fronti, comprati quando scendono</b>: titoli con <b>ogni fattore almeno "
            "40</b> (nessun punto debole), presi solo se <b>hanno stornato nell'ultimo mese</b>. Su un mese i "
            "titoli tendono a invertire il movimento recente, e un calo su un'azienda sana è un prezzo d'ingresso"
            " migliore. Nel forward test: +6.9% con un drawdown di -2.0% e beta ~0.4, contro +0.8% per gli stessi"
            " titoli senza lo storno; lo storno aiuta con ogni finestra provata (da 2 settimane a 3 mesi). Un "
            "filtro sul regime dei settori è stato provato e scartato: peggiorava ogni variante. Per stile è "
            "vicino ai portafogli DEFENSIVE (correlazione ~0.7 con CONTRARIAN). Dal 12 nov la top 5 sono i titoli"
            " <b>più scontati</b> (il calo maggiore a 1 mese) invece di quelli col punteggio più alto: +3.5% -> "
            "+12.0% nel forward test.",
        "entry": "A ogni inizio mese, tra i titoli con <b>TUTTI i fattori &ge;40</b> e un <b>rendimento a 1 mese "
            "&le;0</b>, compra la <b>TOP 5 dei più scontati</b> (il calo maggiore a 1 mese) non ancora in "
            "portafoglio. Tutto il conto è diviso in parti uguali fra le posizioni.",
        "exit": "Banda di isteresi: a ogni inizio mese, vendi un titolo che non è più nella top-15 dei qualificati "
            "&mdash; cioè ha recuperato il calo, oppure un fattore è sceso sotto 40.",
    },
    "multimom": {
        "tagline": "Azioni, obbligazioni, oro, petrolio: i 3 più forti, su uno storno",
        "philosophy": "<b>Segui il trend ovunque si trovi</b>, non solo nelle azioni USA: le regole di ETF MOMENTUM "
            "applicate a 17 ETF di diverse classi di attività. Era una <b>verifica fuori campione</b>: le regole "
            "erano state trovate sugli ETF di settore e hanno tenuto anche su questi ETF. Backtest di 6 anni (nov"
            " 2021-nov 2026, giornaliero, costo 0.1%): <b>+17.2% l'anno</b> con volatilità 14.4% e drawdown "
            "massimo -16.1% (SPY +11.7%, -24.5%; un 60/40 +6.6%); nel 2022 +1.6% mentre SPY perdeva il 18%.",
        "entry": "Ogni giorno, ordina <b>SPY, QQQ, IWM, DIA, RSP, SMH, EFA, EEM, FXI, GLD, SLV, USO, TLT, IEF, HYG, "
            "LQD, UUP</b> per <b>momentum 12-1</b>. Un <b>ETF nella top-3</b> non in portafoglio viene comprato "
            "all'apertura successiva appena il suo <b>RSI14 scende sotto 45</b> (uno storno), se c'è un posto "
            "libero (al massimo 3). Ogni ETF riceve una quota uguale di metà del conto.",
        "exit": "Un ETF che <b>scende sotto il 6° posto</b> per momentum 12-1 viene venduto all'apertura "
            "successiva, in qualsiasi giorno; a fine mese viene venduto anche quello che non è più nella top 3. La "
            "banda (si entra nella top 3, si esce sotto il 6° posto) libera un posto per un nuovo leader senza "
            "vendere su piccole oscillazioni: nel backtest +18.2% l'anno invece di +16.9% vendendo solo a fine "
            "mese, stesso drawdown.",
    },
    "aggressive": {
        "tagline": "Crescita veloce in un trend forte",
        "philosophy": "<b>Momentum/growth ad alta convinzione</b>: insegue i trend più forti del ranking, ma "
            "<b>senza i titoli più volatili</b> e con <b>al massimo 3 per settore</b> (dall'8 nov: nei primi 3 "
            "ribilanci questo ha ridotto la volatilità dal 38% al 24% e il drawdown massimo da -27% a -9%). Non è "
            "legato a un settore, quindi si confronta con il mercato nel suo insieme (SPY).",
        "entry": "A ogni inizio mese, compra la <b>TOP 5 per punteggio</b> (tra i titoli che superano "
            "<b>momentum&ge;70, quality&ge;70, growth&ge;60, upside&ge;30 e risk&ge;20</b>, al massimo <b>3 per "
            "settore</b>) <b>non ancora in portafoglio</b> &mdash; un titolo della top 5 già posseduto viene "
            "tenuto, non ricomprato. Tutto il conto è diviso in parti uguali fra le posizioni.",
        "exit": "Banda di isteresi: vendi solo quando un titolo <b>scende sotto la top-15</b> OPPURE smette di "
            "passare i filtri (un titolo dal 6° al 15° posto viene tenuto). Il numero di titoli <b>varia (di "
            "solito 5-7), non è fisso a 5</b>.",
    },
    "smartmoney": {
        "tagline": "Acquisti informati a un prezzo giusto",
        "philosophy": "<b>Segui chi è informato</b>: un segnale smart money forte (due segnali insieme, oppure un "
            "politico con uno storico tra i migliori) abbinato a fondamentali solidi.",
        "entry": "A ogni inizio mese, compra la <b>TOP 5 per punteggio</b> (tra i titoli con <b>SMART&ge;+7</b>, "
            "<b>value &ge;30</b> e <b>upside &ge;30</b>: non cari, con margine verso il prezzo obiettivo degli "
            "analisti; nessun filtro sul trend) <b>non ancora in portafoglio</b>. Tutto il conto è diviso in parti uguali fra le posizioni.",
        "exit": "Banda di isteresi (vendi sotto la top-15), ma il filtro <b>SMART&ge;+7</b> è così severo che "
            "pochissimi titoli lo passano, quindi in pratica una posizione viene venduta <b>quando il segnale "
            "smart money si spegne</b> (esce dal filtro) prima ancora che la banda della top-15 entri in gioco.",
    },
    "smartdip": {
        "tagline": "Segnale forte, comprato su uno storno",
        "philosophy": "<b>Segui chi è informato, ma compra quando il titolo scende</b>: titoli con un segnale smart money "
            "forte (insider, buyback, politici) presi solo quando il titolo <b>ha stornato nell'ultimo mese</b>. "
            "Acquisti informati su un calo danno un prezzo d'ingresso migliore, e su un mese i titoli tendono a "
            "invertire il movimento recente (i cali rimbalzano, i vincitori del mese scorso restituiscono parte "
            "del guadagno). <b>Nessun filtro sui fondamentali</b>: con lo storno, riducevano solo la lista. Nel "
            "forward test lo storno funziona con ogni ordinamento provato (da +10% a +19%), mentre senza quasi "
            "ogni versione perde &mdash; è lo storno che conta. <b>Beta molto basso (~0.2)</b>, drawdown "
            "contenuto, correlazione solo ~0.3 con SMART VALUE.",
        "entry": "A ogni inizio mese, tra i titoli con <b>SMART&ge;+7</b> e un <b>rendimento a 1 mese &le;0</b>, "
            "compra la <b>TOP 5 per punteggio</b> non ancora in portafoglio. Tutto il conto è diviso in parti uguali fra le posizioni.",
        "exit": "Banda di isteresi: a ogni inizio mese, vendi un titolo che non è più nella top-15 dei qualificati "
            "&mdash; cioè il segnale si è spento oppure ha recuperato il calo.",
    },
    "smartdef": {
        "tagline": "Insider su titoli tranquilli",
        "philosophy": "<b>Segui chi è informato, ma su aziende stabili</b>: lo stesso segnale di SMART VALUE, "
            "limitato ai titoli a bassa volatilità (utility, beni di prima necessità, banche solide, grandi nomi "
            "tech di riferimento come AEP/KO/CB/EQIX/JNJ/AAPL). Il filtro sulla volatilità ribalta il profilo verso "
            "un <b>beta vicino a zero / negativo</b> (si comporta come una copertura), scorrelato dal portafoglio "
            "smart money aggressivo.",
        "entry": "A ogni inizio mese, compra la <b>TOP 5 per punteggio</b> (tra i titoli con <b>SMART&ge;+6 E "
            "risk&ge;60</b>, il 40% più tranquillo dell'S&P 500) <b>non ancora in portafoglio</b>. Tutto il conto è diviso in parti uguali fra le posizioni.",
        "exit": "Banda di isteresi: vendi solo <b>sotto la top-15</b> OPPURE quando il <b>segnale smart money si "
            "spegne</b> (un titolo dal 6° al 15° posto viene tenuto). Il numero di titoli <b>varia (di solito "
            "5-7), non è fisso a 5</b>.",
    },
    "bigmovers": {
        "tagline": "Balzi del punteggio",
        "philosophy": "<b>Guidato dagli eventi</b>: cavalca i titoli il cui PUNTEGGIO è balzato per un motivo "
            "predittivo. I due motivi accettati si bilanciano a vicenda — i balzi del value sono rimbalzi "
            "volatili, i balzi del momentum verso il basso sono titoli difensivi — quindi il portafoglio ha un "
            "<b>beta vicino al mercato (~1)</b> con un drawdown contenuto, senza bisogno di filtri su trend o "
            "volatilità.",
        "entry": "Compra nella seduta in cui il punteggio di un titolo balza per <b>VALUE in salita</b> (un titolo "
            "molto sceso che rimbalza) <b>OPPURE MOMENTUM, in qualsiasi direzione</b> (NON smart money, NON upside "
            "— entrambi si sono rivelati rumorosi). Ingresso titolo per titolo, non ribilancio mensile.",
        "exit": "<b>Tieni ogni titolo 1 mese</b>, poi vendi. Timer per singolo titolo.",
    },
    "smartevent": {
        "tagline": "Segnale forte su uno storno, tenuto finché dura",
        "philosophy": "<b>Smart money guidato dagli eventi</b>: controllato a ogni seduta invece che una volta al "
            "mese. Entra come SMART DIP e SMART VALUE (segnale forte, uno storno, un prezzo giusto), poi resta "
            "finché gli acquirenti informati sono ancora presenti.",
        "entry": "Compra un titolo non ancora in portafoglio quando ha il <b>segnale smart money forte "
            "(SMART&ge;+7)</b>, <b>non è caro (value&ge;30)</b>, ha <b>margine verso il prezzo obiettivo degli "
            "analisti (upside&ge;30)</b> ed è <b>in storno a 1 mese</b>, per 2 sedute di fila, ed è nella <b>top 5 "
            "per punteggio</b> di quei titoli quel giorno. Nessun limite al numero di titoli. (Dal 12 nov.)",
        "exit": "<b>Tieni finché dura il segnale smart money</b>: vendi quando SMART scende sotto +7 per 2 sedute. "
            "Storno, value e upside contano solo all'ingresso.",
    },
    "postearning": {
        "tagline": "La reazione dello smart money",
        "philosophy": "<b>Segui chi è informato SUBITO DOPO i risultati</b>: un insider/buyback/politico che inizia "
            "a comprare nei giorni subito dopo una trimestrale sta reagendo a un numero che il mercato non ha "
            "ancora prezzato del tutto. Studio sugli eventi: questi titoli tendono a salire (71% positivi). Coglie "
            "la reazione immediata, scartando i segnali lenti.",
        "entry": "Compra quando il bonus smart money <b>BALZA da 0 a &ge;5</b> entro <b>3 sedute</b> dai risultati "
            "della società (la stessa finestra del badge JUST-REPORTED), <b>a meno che i documenti della società "
            "stessa mostrino un aspetto negativo</b>: niente acquisto se, da una settimana prima del segnale alla "
            "mattina dell'acquisto, un 8-K valutato dall'AI ha un <b>aspetto negativo</b> (es. EPS sotto le stime, "
            "previsioni tagliate, margini compressi) &mdash; acquirenti informati che entrano dopo un comunicato "
            "che il mercato ha venduto. Ingresso all'apertura della seduta successiva (senza sbirciare il futuro). "
            "Il filtro esiste dal 26 ott 2026; gli ingressi precedenti presumono nessun documento negativo.",
        "exit": "<b>Tieni finché dura il segnale</b>; vendi quando il bonus si spegne (sotto 5 per 2 sedute).",
    },
    "ainews": {
        "tagline": "Comunicati forti su titoli che abbiamo già",
        "philosophy": "<b>Fai leggere a un LLM quello che la società stessa deposita</b>: ogni giorno gpt-oss legge "
            "i documenti ufficiali (modulo SEC 8-K e il suo comunicato stampa) dei titoli che abbiamo in "
            "portafoglio, copia numeri e fatti, e il codice li valuta aspetto per aspetto &mdash; niente titoli "
            "dei giornali, niente prezzi, niente ranking, quindi è un segnale separato. <b>Live dal 26 ott 2026, "
            "nessun backtest</b>.",
        "entry": "Compra un titolo quando valgono <b>entrambe</b>: quel giorno è in uno dei nostri portafogli a "
            "fattori <b>in guadagno</b> (non quelli AI) &middot; deposita un 8-K <b>senza aspetti negativi</b> e "
            "con <b>almeno 2 positivi su 3</b> tra utili, previsioni e restituzione di capitale" + AI_ASPECTS_IT
            + ". Battere le stime da solo non basta. All'apertura della seduta successiva.",
        "exit": "<b>Tieni 10 sedute</b> (due settimane); un nuovo documento valido mentre è in portafoglio fa "
            "ripartire il timer.",
    },
    "aievents": {
        "tagline": "Buyback e aumenti del dividendo fuori dai risultati",
        "philosophy": "<b>Soldi restituiti agli azionisti, annunciati a parte</b>: fuori dal comunicato dei "
            "risultati una società deposita un 8-K con un <b>nuovo buyback</b> o un <b>aumento del dividendo</b> "
            "(o nuove previsioni). gpt-oss legge il documento e il codice lo valuta aspetto per aspetto. "
            "Acquisizioni, passaggi regolatori e cambi al vertice <b>non</b> sono un motivo per comprare (dall'8 "
            "nov): per chi compra, un'acquisizione è un lancio di moneta, e la società acquisita resta inchiodata "
            "al prezzo dell'offerta. <b>Live dal 26 ott 2026, nessun backtest</b>.",
        "entry": "Compra qualsiasi titolo dell'S&amp;P 500 che deposita un <b>8-K rilevante diverso dai "
            "risultati</b> (i risultati vanno ad AI POST EARNING) <b>senza aspetti negativi</b> e con un positivo "
            "su <b>restituzione di capitale, previsioni o utili</b>" + AI_ASPECTS_IT + ". All'apertura della "
            "seduta successiva.",
        "exit": "<b>Tieni 10 sedute</b> (due settimane); un nuovo documento valido mentre è in portafoglio fa "
            "ripartire il timer.",
    },
    "aimovers": {
        "tagline": "Grandi movimenti confermati da notizie forti",
        "philosophy": "<b>Verifica un balzo con il documento della società</b>: il punteggio dei fattori di un big "
            "mover è appena balzato, ma il balzo da solo non dice perché. Quando la società ha anche depositato un "
            "8-K, gpt-oss lo legge e il codice lo valuta aspetto per aspetto; un documento forte dietro il "
            "movimento è la conferma. Ogni motivo conta (growth, smart money, value, momentum...), in portafoglio "
            "o no. <b>Live dal 26 ott 2026, nessun backtest</b>.",
        "entry": "Compra un titolo quando valgono <b>entrambe</b>: nell'ultima seduta è stato un <b>big mover</b> "
            "con un <b>balzo del punteggio a 5 giorni</b> (in su o in giù, qualsiasi motivo; un balzo di 1 giorno "
            "che non si vede sulla settimana non conta) &middot; deposita un 8-K <b>senza aspetti negativi</b> e "
            "con <b>almeno 2 positivi su 3</b> tra utili, previsioni e restituzione di capitale" + AI_ASPECTS_IT
            + " (dall'8 nov: battere le stime da solo non basta). All'apertura della seduta successiva.",
        "exit": "<b>Tieni 10 sedute</b> (due settimane); un nuovo documento valido mentre è in portafoglio fa "
            "ripartire il timer.",
    },
    "aireported": {
        "tagline": "Risultati che l'AI legge come forti",
        "philosophy": "<b>Cavalca la deriva dopo i risultati, scelta dal comunicato ufficiale</b>: dopo una "
            "sorpresa positiva sugli utili un titolo tende a continuare a salire per settimane (uno degli effetti "
            "più documentati in finanza). Il giorno dopo ogni trimestrale gpt-oss legge il comunicato dei "
            "risultati della società (8-K) e copia i numeri; il codice confronta l'EPS con le stime degli analisti "
            "e le nuove previsioni con quelle precedenti. Un risultato sopra le stime con previsioni più deboli o "
            "margini compressi è escluso. <b>Live dal 26 ott 2026, nessun backtest</b>.",
        "entry": "Compra una società subito dopo il suo <b>comunicato dei risultati</b> (SEC 8-K) quando valgono "
            "<b>tutte e tre</b>: <b>nessun aspetto negativo</b> nel comunicato &middot; <b>previsioni alzate o "
            "confermate</b> rispetto alle precedenti &middot; <b>nuovo capitale restituito</b> (nuovo buyback o "
            "aumento del dividendo). Battere le stime da solo non basta. Qualsiasi titolo dell'S&amp;P 500, "
            "all'apertura della seduta successiva.",
        "exit": "<b>Tieni 20 sedute</b> (circa un mese): la deriva dopo i risultati dura settimane, più del "
            "semplice effetto di una notizia. Un nuovo comunicato valido mentre è in portafoglio fa ripartire il "
            "timer.",
    },
    "contrarian": {
        "tagline": "Compra il calo",
        "philosophy": "<b>Value contrarian con il tempismo del ritorno alla media</b>: compra aziende economiche, "
            "stabili e ancora in crescita che il mercato ha punito, e aspetta il rimbalzo. Solido su 6 anni di "
            "backtest (<b>64% di operazioni vincenti</b>), a differenza del contrarian sui titoli growth/tech, che "
            "invece seguono il trend.",
        "entry": "A ogni inizio mese, prendi la <b>TOP 5 dei più scontati</b> tra i titoli che superano "
            "<b>value&ge;60, risk&ge;60, growth&ge;40</b> con un <b>rendimento a 3 mesi &le; 0</b> (molto scesi).",
        "exit": "<b>Venduto al ribilancio 2 mesi dopo l'acquisto</b>, lo stesso giorno in cui si comprano i nuovi "
            "titoli, qualunque sia la sua posizione in classifica: il rimbalzo ha bisogno di tempo, quindi le "
            "uscite vanno a timer. Se quel giorno è ancora nella top 5, viene ricomprato.",
    },
    "momdrop": {
        "tagline": "Titoli che hanno perso il momentum, comprati quando il loro settore capitola",
        "philosophy": "<b>Un titolo che ha appena perso il momentum, comprato solo quando tutto il suo settore è stato "
            "venduto troppo</b>. Il calo del momentum da solo non rimbalza (2013-2026, momentum giornaliero "
            "ricostruito: -0.3% su SPY in 20 sedute); aspettare la capitolazione del settore lo ha reso "
            "leggermente positivo: <b>+1.4% su SPY in 20 sedute</b> (297 casi, 7 anni su 14; circa +0.6% prima "
            "del 2026). Aggiungere un filtro sulla qualità del business non aiutava in modo stabile.",
        "entry": "Un titolo diventa <b>BIG MOVER sul momentum, verso il basso</b> (1 o 5 sedute). Da quel giorno si "
            "aspettano fino a <b>10 sedute</b> che l'<b>ETF SPDR del suo settore</b> chiuda in <b>ipervenduto</b> "
            "(RSI14 sotto 30 o più di 2.5 deviazioni standard sotto la media a 20 giorni, la regola di ETF REBOUND); "
            "poi si compra all'apertura successiva. Se il settore non ci arriva, il segnale decade. Quota uguale di metà del conto per titolo, nessun limite di posizioni.",
        "exit": "Venduto all'apertura successiva quando l'<b>RSI14 dell'ETF del settore torna sopra 50</b> (il "
            "settore è rimbalzato, la regola di ETF REBOUND) oppure dopo <b>21 sedute</b>, quello che arriva prima. "
            "Sullo storico questa uscita ha tenuto quasi tutto il guadagno in circa metà del tempo (12 sedute in media).",
    },
    "contrarian_aggr": {
        "tagline": "Titoli in trend rialzista, comprati su un calo",
        "philosophy": "L'opposto del contrarian value: <b>compra il calo DENTRO un trend forte</b> &mdash; titoli "
            "ad alto momentum quando stornano, scommettendo che il trend riprenda. Scegliere i fondamentali più "
            "solidi invece dei titoli più crollati lo ha domato da scommessa estrema (beta ~2.2, drawdown -12%) a "
            "scommessa controllata (beta ~1.25, -3%). Sperimentale.",
        "entry": "A ogni inizio mese, tra i titoli con <b>momentum&ge;70 e risk&gt;10</b> che <b>hanno stornato "
            "(rendimento a 3 mesi &le;0)</b>, compra la <b>TOP 5 per VALUE+QUALITY</b> &mdash; i titoli sani "
            "puniti dal mercato, non i coltelli che cadono &mdash; <b>al massimo 1 per settore GICS</b> (due cali "
            "nello stesso settore tendono a scendere insieme). Tutto il conto è diviso in parti uguali fra le posizioni.",
        "exit": "<b>Venduto al ribilancio 2 mesi dopo l'acquisto</b>, lo stesso giorno in cui si comprano i nuovi "
            "titoli, qualunque sia la sua posizione in classifica. Se quel giorno è ancora nella top 5, viene "
            "ricomprato.",
    },
    "regime": {
        "tagline": "Titoli economici, top-3 settori",
        "philosophy": "<b>Cavalca i settori più forti, ma comprane i titoli economici</b>. I settori sono scelti per "
            "<b>momentum 12-1</b> (rendimento da 12 a 1 mese fa, saltando l'ultimo mese, che tende a invertirsi):"
            " sui prezzi 2022-2026 i top-3 hanno battuto la media dei settori di ~+1.9% nei 3 mesi successivi, "
            "mentre il vecchio filtro di regime 0-100 non aveva capacità predittiva. Dentro ogni settore, un "
            "titolo economico ha ancora spazio per salire, mentre i titoli in cima al ranking spesso si comprano "
            "sui massimi.",
        "entry": "A ogni inizio mese, prendi i <b>3 settori con il momentum 12-1 più alto</b> e compra i <b>2 "
            "titoli più economici (per VALUE) in ciascuno</b> &mdash; 6 titoli, sempre distribuiti sui 3 settori. "
            "Tutto il conto è diviso in parti uguali fra le posizioni.",
        "exit": "A ogni inizio mese, vendi un titolo che <b>non è più tra i selezionati</b> (il suo settore è "
            "uscito dai top-3 o titoli più economici lo hanno superato); i titoli ancora selezionati vengono "
            "tenuti.",
    },
    "quality": {
        "tagline": "Le aziende più solide",
        "philosophy": "<b>Possiedi le aziende di qualità più alta dell'S&P 500</b> (margini, rendimento sul capitale, "
            "solidità del bilancio) e dai loro tempo. È nato come variante sui settori deboli, ma il filtro sui "
            "settori non cambiava nulla: i titoli di qualità più alta (Visa, Mastercard, MSCI, Verisk, Yum, "
            "Altria) erano già fuori dai settori rialzisti, quindi uscivano gli stessi 6 titoli in ogni caso. "
            "<b>Beta vicino a zero</b>: i titoli di qualità si muovono sui propri fondamentali, non con il "
            "mercato.",
        "entry": "A ogni inizio mese, compra la <b>TOP 5 per QUALITY</b> in tutto l'S&P 500 non ancora in "
            "portafoglio, tra i titoli con un <b>punteggio LOW-RISK di almeno 50</b> (la metà più tranquilla "
            "dell'indice: niente titoli volatili), <b>con un massimo di 5 titoli per settore</b>. Tutto il conto è diviso in parti uguali fra le posizioni.",
        "exit": "Tenuto <b>2 mesi</b>, fino al ribilancio di due mesi dopo. Se a un ribilancio è ancora nella top "
            "5 viene <b>rinnovato</b> per altri 2 mesi; viene venduto quando i suoi 2 mesi finiscono e non è più "
            "nella top 5.",
    },
    "longterm": {
        "tagline": "Le aziende di qualità più scontate",
        "philosophy": "<b>Compra buone aziende quando non sono care, e tienile</b>. Non usa il punteggio: il segnale è il "
            "<b>BUSINESS CHECK</b> della pagina del titolo (10 controlli sugli ultimi 10 anni di bilanci annuali,"
            " e un valore stimato dalla cassa che l'azienda genera) più il fattore <b>QUALITY</b>. Ricostruito "
            "mese per mese sui membri storici dell'S&P 500 (2013-2025), i 10 titoli più scontati con QUALITY di "
            "almeno 70 hanno reso il 17.1% l'anno (anno peggiore -11.2%), contro il 12.5% (-16.7%) dell'indice a "
            "pesi uguali, cambiando circa 2 titoli l'anno.",
        "entry": "All'avvio, e poi alla <b>prima seduta di ogni mese</b> (ogni società deposita i bilanci in una "
            "data diversa): tra i titoli valutati <b>GOOD BUSINESS, FAIR PRICE</b> (qualità EXCELLENT o GOOD e un "
            "prezzo non sopra il valore stimato) con <b>QUALITY di almeno 70</b>, compra i <b>più scontati</b> "
            "rispetto al loro valore fino ad avere <b>10 titoli</b>. Tutto il conto è diviso in parti uguali fra le posizioni.",
        "exit": "Controllato al ribilancio mensile: un titolo viene venduto quando <b>non è più GOOD BUSINESS, FAIR "
            "PRICE</b> (i controlli di qualità falliscono o il prezzo sale sopra il valore stimato). Altrimenti "
            "viene tenuto, anche se il suo punteggio QUALITY scende o compaiono titoli più economici.",
    },
    "longterm_all": {
        "tagline": "Ogni buona azienda a un prezzo giusto",
        "philosophy": "<b>Possiedi ogni buona azienda che non è cara</b>: l'intera lista dei titoli valutati GOOD "
            "BUSINESS, FAIR PRICE dal <b>BUSINESS CHECK</b> della pagina del titolo, senza classifica e senza "
            "limiti. È il termine di paragone di SOLID AND FAIR 10: lo stesso segnale senza il filtro QUALITY e "
            "senza la scelta dei più scontati. Ricostruito mese per mese sui membri storici dell'S&P 500 "
            "(2013-2025) ha reso il 14.0% l'anno (anno peggiore -12.2%) contro il 12.5% (-16.7%) dell'indice a "
            "pesi uguali, tenendo circa 80 titoli e cambiandone circa 50 l'anno, man mano che i prezzi "
            "attraversano il valore stimato.",
        "entry": "All'avvio, e poi alla <b>prima seduta di ogni mese</b>: compra <b>ogni titolo valutato GOOD "
            "BUSINESS, FAIR PRICE</b> (qualità EXCELLENT o GOOD e un prezzo non sopra il valore stimato) non "
            "ancora in portafoglio. Tutto il conto è diviso in parti uguali fra le posizioni.",
        "exit": "Controllato al ribilancio mensile: un titolo viene venduto quando <b>non è più GOOD BUSINESS, FAIR "
            "PRICE</b> (i controlli di qualità falliscono o il prezzo sale sopra il valore stimato).",
    },
    "regime_dip": {
        "tagline": "Cali di qualità, top-3 settori",
        "philosophy": "<b>Compra il calo dentro i settori più forti</b>: i 3 settori con il <b>momentum 12-1</b> più alto "
            "(il segnale settoriale con capacità predittiva sui prezzi 2022-2026), e dentro ciascuno i titoli che"
            " <b>hanno stornato nell'ultimo mese</b>, tenendo i <b>più solidi per QUALITY</b>. Un titolo di "
            "qualità appena sceso dentro un settore in trend tende a riallinearsi al settore: su un mese i titoli"
            " tendono a invertire il movimento recente. I titoli <b>più volatili</b> sono esclusi (dal 7 nov: nei"
            " primi 3 ribilanci questo ha ridotto la volatilità dal 25% al 16% e dimezzato il drawdown massimo).",
        "entry": "A ogni inizio mese, prendi i <b>3 settori con il momentum 12-1 più alto</b> e, in ciascuno, tra "
            "i titoli con un <b>rendimento a 1 mese &le;0</b> e un <b>punteggio LOW-RISK di almeno 20</b> (non "
            "nel 20% più volatile), compra i <b>3 con la QUALITY più alta</b> &mdash; fino a 9 titoli, sempre "
            "distribuiti sui 3 settori. Tutto il conto è diviso in parti uguali fra le posizioni.",
        "exit": "A ogni inizio mese, vendi un titolo che <b>non è più tra i selezionati</b> &mdash; ha recuperato "
            "il calo, il suo settore è uscito dai top-3, oppure cali più solidi lo hanno superato.",
    },
    "sectoretf": {
        "tagline": "I top-3 ETF di settore, comprati su uno storno",
        "philosophy": "<b>Il segnale del momentum dei settori, comprato con gli ETF</b>: lo stesso momentum 12-1 "
            "di SECTOR MOMENTUM, ma tenuto con gli ETF di settore SPDR invece che con singoli titoli &mdash; 3 "
            "posizioni, facile da replicare, nessun rischio sul singolo titolo. Il momentum dei settori tende a "
            "persistere per 6-12 mesi, e un settore in testa che ha qualche giornata debole tende a rimbalzare: "
            "per questo un leader viene comprato <b>su uno storno</b>, non in un giorno fisso. Backtest di 6 anni "
            "(nov 2021-nov 2026, giornaliero, costo 0.1%, liquidità in SHY, nessun effetto sopravvivenza con gli "
            "ETF): <b>+18.3% l'anno</b> contro +13.6% comprando a ogni inizio mese e +11.7% per SPY, volatilità "
            "15.9%, drawdown massimo -15.0% (SPY -24.5%), <b>meglio in tutti e 6 gli anni</b>. I filtri di trend "
            "(vendere sotto una media mobile) lo peggioravano: vendono proprio prima del rimbalzo.",
        "entry": "Ogni giorno, ordina gli <b>11 ETF di settore SPDR</b> (XLB, XLC, XLE, XLF, XLI, XLK, XLP, XLRE, "
            "XLU, XLV, XLY) per <b>momentum 12-1</b> (rendimento da 12 mesi a 1 mese fa). Un <b>ETF nella top-3</b> "
            "non in portafoglio viene comprato all'apertura successiva appena il suo <b>RSI14 scende sotto 45</b> "
            "(uno storno), se c'è un posto libero (al massimo 3). Ogni ETF riceve una quota uguale di metà del conto.",
        "exit": "A fine mese, un ETF che <b>non è più nella top 3</b> viene venduto all'apertura successiva; un ETF "
            "nella top-3 viene tenuto.",
    },
    "etfrebound": {
        "tagline": "ETF di settore comprati dopo vendite pesanti",
        "philosophy": "<b>Compra il settore venduto troppo, vendi il rimbalzo</b>. Sui singoli titoli i classici segnali di"
            " ipervenduto non funzionavano (un titolo può continuare a scendere, o fallire); sugli ETF di settore"
            " sì. Per lo più in liquidità: entra dopo vendite pesanti ed esce quando la pressione è finita. "
            "Backtest di 6 anni (dic 2021-nov 2026, costo 0.1% per operazione): 31 operazioni l'anno, <b>87% "
            "positive</b>, +2.3% per operazione, investito il 48% del tempo; sul capitale al lavoro +19.8% l'anno"
            " con un drawdown massimo di -10.3%.",
        "entry": "Compra uno degli <b>11 ETF di settore</b> oppure <b>EFA, EEM, FXI</b> (paesi sviluppati, "
            "emergenti, Cina) oppure <b>USO</b> (petrolio) o <b>GLD</b> (oro) &mdash; dove la stessa regola ha funzionato, a "
            "differenza di obbligazioni e dollaro &mdash; non ancora in portafoglio, quando alla chiusura il suo "
            "<b>RSI14 è sotto 30</b> o il prezzo è <b>più di 2.5 deviazioni standard sotto la sua media a 20 "
            "giorni</b>. Eseguito all'apertura successiva. Ogni ETF riceve una quota uguale di metà del conto.",
        "exit": "Vendi all'apertura successiva quando l'<b>RSI14 torna sopra 50</b> (le vendite sono finite) "
            "oppure dopo <b>21 sedute</b>, quello che arriva prima.",
    },
    "sectorrebound": {
        "tagline": "Il margine maggiore verso il prezzo obiettivo, in un settore che rimbalza",
        "philosophy": "<b>L'ETF di settore dice quando, i prezzi obiettivo degli analisti dicono cosa</b>: quando un intero"
            " settore è stato venduto troppo (il segnale di ETF REBOUND), compra i titoli di quel settore con il "
            "<b>margine maggiore verso il prezzo obiettivo degli analisti</b> &mdash; di solito quelli scesi di "
            "più, che quindi rimbalzano di più. Nel forward test (8 segnali di settore dal 2 set) i 5 titoli con "
            "l'upside più alto hanno battuto il loro settore del +4.8% per operazione, 7 volte su 8.",
        "entry": "Quando un <b>ETF di settore</b> chiude con <b>RSI14 sotto 30</b> o più di <b>2.5 deviazioni "
            "standard sotto la sua media a 20 giorni</b>, compra all'apertura successiva i <b>3 titoli di quel "
            "settore con l'upside più alto</b> nel ranking di quel giorno. Quota uguale di metà del conto per titolo, al massimo <b>15 "
            "posizioni</b> (prima i settori più ipervenduti).",
        "exit": "I 3 titoli di un settore vengono venduti insieme all'apertura successiva quando l'<b>RSI14 "
            "dell'ETF torna sopra 50</b> oppure dopo <b>21 sedute</b>.",
    },
    "sectorreboundlr": {
        "tagline": "I titoli più tranquilli in un settore che rimbalza",
        "philosophy": "<b>Lo stesso tempismo di SECTOR REBOUND UPSIDE, il lato tranquillo del settore</b>: quando un intero"
            " settore è stato venduto troppo (il segnale di ETF REBOUND), compra i suoi titoli con il "
            "<b>punteggio LOW-RISK più alto</b> (bassa volatilità, cali contenuti) invece di quelli con più "
            "upside. Nel forward test (8 segnali di settore dal 2 set) ha reso circa un terzo della versione "
            "UPSIDE con un terzo della volatilità, e più dell'ETF di settore stesso, con meno rischio. Le due "
            "versioni comprano titoli diversi, quindi si completano a vicenda.",
        "entry": "Quando un <b>ETF di settore</b> chiude con <b>RSI14 sotto 30</b> o più di <b>2.5 deviazioni "
            "standard sotto la sua media a 20 giorni</b>, compra all'apertura successiva i <b>3 titoli di quel "
            "settore con il punteggio LOW-RISK più alto</b> nel ranking di quel giorno. Quota uguale di metà del conto per titolo, al massimo <b>15 posizioni</b> (prima i settori più ipervenduti).",
        "exit": "I 3 titoli di un settore vengono venduti insieme all'apertura successiva quando l'<b>RSI14 "
            "dell'ETF torna sopra 50</b> oppure dopo <b>21 sedute</b>.",
    },
    "cyberrebound": {
        "tagline": "I leader della cybersecurity comprati quando la tecnologia è in ipervenduto",
        "philosophy": "<b>Un portafoglio tematico che aspetta il suo momento</b>: la cybersecurity continua a crescere più "
            "del resto del software, ma i titoli sono volatili e tenerli vuol dire sopportare cali profondi (-48% al "
            "peggio dal 2016). Qui si comprano solo quando <b>tutta la tecnologia è stata venduta troppo</b>, e solo "
            "quelli <b>ancora nel loro trend di lungo periodo</b>, poi si tengono tre mesi. Ricostruito sui prezzi del "
            "2016-2026, lo stesso ingresso ha reso circa il 21% l'anno con un calo massimo del -19%, investito un terzo "
            "del tempo. L'ipervenduto degli ETF cyber (HACK, CIBR) non dava nessun vantaggio: una vendita di tutto il "
            "settore passa, una del solo tema spesso continua.",
        "entry": "Quando <b>XLK</b> chiude con <b>RSI14 sotto 30</b> o più di <b>2.5 deviazioni standard sotto la sua "
            "media a 20 giorni</b>, compra all'apertura successiva i titoli di cybersecurity dell'S&P 500 (PANW, CRWD, "
            "FTNT, OKTA, GEN, AKAM, FFIV) che chiudono <b>sopra la loro media a 200 giorni</b>, <b>prima quelli con più "
            "upside</b>, fino a <b>3 posizioni</b>. Quota uguale di metà del conto per titolo.",
        "exit": "Ogni titolo viene venduto all'apertura dopo <b>63 sedute</b> (circa tre mesi). Niente stop, niente "
            "uscita sull'RSI: sullo storico entrambi tagliavano il guadagno senza ridurre il calo.",
    },
    "sectorreboundclaude": {
        "tagline": "Gli stessi rimbalzi, ogni titolo controllato da Claude",
        "philosophy": "<b>Le scelte automatiche di SECTOR REBOUND UPSIDE, controllate una per una</b>: la regola compra i "
            "titoli più scesi e più volatili di un settore in ipervenduto, spesso per motivi che col settore c'entrano poco "
            "(un titolo dell'energia per l'AI fra le utility, una scommessa sul bitcoin fra le banche). Prima di ogni "
            "ingresso Claude legge una scheda coi fatti del giorno &mdash; il titolo segue il suo settore, quanto del calo è "
            "suo, gli analisti tagliano i target, fattori, bilanci, risultati in arrivo, macrotema, notizie &mdash; e dice "
            "COMPRA, ATTENDI o SCARTA col motivo. Ogni decisione resta qui sotto, con come è andato il titolo nel giro, "
            "anche se scartato: il confronto con SECTOR REBOUND UPSIDE dice se il giudizio aggiunge qualcosa.",
        "entry": "Stesso segnale e stessi candidati di SECTOR REBOUND UPSIDE (un <b>ETF di settore</b> con <b>RSI14 sotto "
            "30</b> o più di <b>2.5 deviazioni standard sotto la media a 20 giorni</b>, i suoi <b>3 titoli con più upside</b>). "
            "Un candidato si compra all'apertura successiva solo se Claude l'ha valutato <b>COMPRA prima di quell'apertura</b>; "
            "ATTENDI, SCARTA, nessuna valutazione o una valutazione scritta dopo l'apertura lasciano il posto vuoto. I giri dal 22 "
            "ottobre (da quando si raccolgono le notizie) al 15 dicembre sono stati valutati dopo, il 24 dicembre, e sono segnati come tali.",
        "exit": "I titoli di un giro escono insieme a quelli di SECTOR REBOUND UPSIDE: all'apertura successiva quando "
            "l'<b>RSI14 dell'ETF torna sopra 50</b> oppure dopo <b>21 sedute</b>.",
    },
    "momentumpullbackclaude": {
        "tagline": "Gli stessi storni nel trend, ogni titolo controllato da Claude",
        "philosophy": "<b>Le scelte mensili di MOMENTUM PULLBACK, controllate una per una</b>: la regola compra i 5 titoli più "
            "sani fra quelli in trend forte che negli ultimi 3 mesi non sono saliti. Alcuni sono veri storni nel trend; altri "
            "sono titoli fermi sui massimi, già sopra i target degli analisti, o rotti dai propri conti. Prima di ogni ribilancio "
            "Claude legge la scheda di ogni titolo &mdash; quanto è profondo lo storno e perché, target degli analisti, fattori, "
            "bilanci, risultati in arrivo, macrotema, notizie &mdash; e dice COMPRA, ATTENDI o SCARTA col motivo. Ogni decisione "
            "resta qui sotto con come è andato il titolo nei due mesi, anche se scartato.",
        "entry": "Stesso ribilancio e stessi candidati di MOMENTUM PULLBACK (a inizio mese, titoli con <b>momentum &ge; 70</b> e "
            "<b>rendimento a 3 mesi &le; 0</b>, i <b>5 più sani per value + quality</b>, al massimo 1 per settore). Un candidato si "
            "compra all'apertura del ribilancio solo se Claude l'ha valutato <b>COMPRA prima di quell'apertura</b>; gli altri posti "
            "restano vuoti. Parte dal ribilancio del 2 novembre, il primo da quando si raccolgono le notizie; i ribilanci di "
            "novembre e dicembre sono stati valutati dopo, il 24 dicembre, e sono segnati come tali.",
        "exit": "Escono insieme a quelli di MOMENTUM PULLBACK: al ribilancio <b>2 mesi dopo l'acquisto</b>. Un titolo ancora in portafoglio che la regola ripropone si rivaluta: se Claude lo valuta <b>SCARTA</b>, si vende prima, all'apertura di quel ribilancio.",
    },
    "qualityclaude": {
        "tagline": "Le aziende più solide, ognuna controllata da Claude",
        "philosophy": "<b>Le scelte mensili di QUALITY, controllate una per una</b>: la regola compra i 5 titoli tranquilli con la "
            "qualità misurata più alta. Alcuni sono aziende davvero solide; per altri il punteggio è gonfiato &mdash; rendimenti su "
            "un patrimonio negativo lasciato dai riacquisti a debito &mdash; oppure l'azienda sta già peggiorando mentre i bilanci "
            "sembrano ancora in ordine. Prima di ogni ribilancio Claude legge la scheda di ogni titolo nuovo &mdash; se la qualità è "
            "vera, risultati, target degli analisti, come si muove il prezzo, quanto si paga, macrotema, notizie &mdash; e dice "
            "COMPRA, ATTENDI o SCARTA col motivo. Ogni decisione resta qui sotto con come è andato il titolo.",
        "entry": "Stesso ribilancio e stessi candidati di QUALITY (a inizio mese, i <b>5 con la QUALITY più alta</b> fra i titoli "
            "con <b>LOW-RISK almeno 50</b>). Un titolo nuovo si compra all'apertura del ribilancio solo se Claude l'ha valutato "
            "<b>COMPRA prima di quell'apertura</b>; gli altri posti restano vuoti. Chi è già in portafoglio e resta nei 5 si rinnova "
            "senza nuova valutazione. Parte dal ribilancio del 2 novembre, il primo da quando si raccolgono le notizie; i ribilanci "
            "di novembre e dicembre sono stati valutati dopo, il 25 dicembre, e sono segnati come tali.",
        "exit": "Come QUALITY: tenuti <b>2 mesi</b>, rinnovati se al ribilancio sono ancora nei 5.",
    },
    "postearningclaude": {
        "tagline": "La reazione dello smart money, ogni segnale controllato da Claude",
        "philosophy": "<b>I segnali di SMART POST EARNING, controllati uno per uno</b>: la regola compra quando un segnale smart "
            "money compare subito dopo i risultati. Alcuni sono dirigenti che comprano con soldi propri o un buyback nuovo e "
            "grande; altri sono rinnovi di routine, importi letti male dal comunicato, o conti che il mercato ha venduto. Prima di "
            "ogni ingresso Claude legge la scheda &mdash; chi compra e quanto, come il mercato ha preso i conti, i comunicati, gli "
            "analisti, macrotema, notizie &mdash; e dice COMPRA, ATTENDI o SCARTA col motivo. Ogni decisione resta qui sotto con "
            "come è andato il titolo, anche gli scartati.",
        "entry": "Stessi segnali di SMART POST EARNING (il bonus smart money <b>passa da 0 a &ge;5</b> entro <b>3 sedute</b> dai "
            "risultati, senza aspetti negativi nei comunicati). Un segnale si compra all'apertura successiva solo se Claude l'ha "
            "valutato <b>COMPRA prima di quell'apertura</b>. Parte dal 19 ottobre, da quando si raccolgono le notizie; i segnali "
            "fino al 23 dicembre sono stati valutati dopo, il 25 dicembre, e sono segnati come tali.",
        "exit": "Come SMART POST EARNING: <b>tenuto finché dura il segnale</b>, venduto quando il bonus si spegne.",
    },
    "regimeclaude": {
        "tagline": "I titoli economici dei settori più forti, ognuno controllato da Claude",
        "philosophy": "<b>Le scelte mensili di SECTOR MOMENTUM VALUE, controllate una per una</b>: la regola compra i 2 titoli più "
            "economici di ognuno dei 3 settori col momentum 12-1 più forte. Alcuni sono economici per un motivo passeggero e "
            "seguono il settore; altri sono economici perché l'azienda si sta restringendo, o si muovono per conto loro e non col "
            "settore su cui si scommette. Prima di ogni ribilancio Claude legge la scheda di ogni titolo nuovo &mdash; quanto segue il "
            "settore, il calo tutto suo, prezzo o crescita in caduta (trappola del valore), analisti, bilanci, macrotema, notizie "
            "&mdash; e dice COMPRA, ATTENDI o SCARTA col motivo. Ogni decisione resta qui sotto con come è andato il titolo.",
        "entry": "Stesso ribilancio e stessi candidati di SECTOR MOMENTUM VALUE (a inizio mese, i <b>2 titoli più economici per "
            "VALUE</b> in ognuno dei <b>3 settori col momentum 12-1 più alto</b>). Un titolo nuovo si compra all'apertura del "
            "ribilancio solo se Claude l'ha valutato <b>COMPRA prima di quell'apertura</b>; gli altri posti restano vuoti, e uno "
            "scartato ancora scelto il mese dopo si rivaluta. Chi è già in portafoglio e resta scelto si tiene senza nuova "
            "valutazione. Parte dal ribilancio del 2 novembre, il primo da quando si raccolgono le notizie; i ribilanci di novembre "
            "e dicembre sono stati valutati dopo, il 25 dicembre, e sono segnati come tali.",
        "exit": "Come SECTOR MOMENTUM VALUE: venduto al ribilancio quando <b>non è più fra quelli scelti</b>.",
    },
    "contrarianclaude": {
        "tagline": "Titoli economici in calo, ognuno controllato da Claude",
        "philosophy": "<b>Le scelte mensili di CONTRARIAN, controllate una per una</b>: la regola compra aziende economiche, "
            "stabili e ancora in crescita che il mercato ha punito. Quasi sempre il calo ha un motivo passeggero (paura, settore "
            "fuori moda, un trimestre debole) e il titolo rimbalza; a volte è una trappola del valore, economica perché l'attività "
            "si restringe. Prima di ogni ribilancio Claude legge la scheda di ogni titolo &mdash; perché è sceso, conti e guidance, "
            "target degli analisti, patrimonio e bilanci, macrotema, notizie &mdash; e dice COMPRA, ATTENDI o SCARTA col motivo. "
            "Ogni decisione resta qui sotto con come è andato il titolo.",
        "entry": "Stesso ribilancio e stessi candidati di CONTRARIAN (a inizio mese, la <b>TOP 5 dei più scontati</b> tra i "
            "titoli con <b>value&ge;60, rischio&ge;60, crescita&ge;40</b> e <b>rendimento a 3 mesi &le; 0</b>). Un titolo si compra "
            "all'apertura del ribilancio solo se Claude l'ha valutato <b>COMPRA prima di quell'apertura</b>; gli altri posti restano "
            "vuoti. Parte dal ribilancio del 2 novembre, il primo da quando si raccolgono le notizie; i ribilanci di novembre e "
            "dicembre sono stati valutati dopo, il 25 dicembre, e sono segnati come tali.",
        "exit": "Come CONTRARIAN: <b>venduto al ribilancio 2 mesi dopo l'acquisto</b>. Un titolo ancora in portafoglio che la regola ripropone si rivaluta: se Claude lo valuta <b>SCARTA</b>, si vende prima, all'apertura di quel ribilancio.",
    },
    "aggressiveclaude": {
        "tagline": "I titoli in crescita veloce dentro un trend forte, ognuno controllato da Claude",
        "philosophy": "<b>Le scelte mensili di STRONG MOMENTUM, controllate una per una</b>: la regola compra i titoli col "
            "punteggio migliore fra quelli in crescita veloce dentro un trend forte. Alcuni continuano a correre; altri stanno già "
            "rompendo il trend, sono saliti in verticale e hanno tutto nel prezzo, o valgono più del target degli analisti. Prima "
            "di ogni ribilancio Claude legge la scheda di ogni titolo nuovo &mdash; quanto è sano il trend, quanto è tirata la "
            "corsa, target e stime, risultati, bilanci, macrotema, notizie &mdash; e dice COMPRA, ATTENDI o SCARTA col motivo. "
            "Ogni decisione resta qui sotto con come è andato il titolo.",
        "entry": "Stesso ribilancio e stessi candidati di STRONG MOMENTUM (a inizio mese, i <b>primi 5 per score</b> fra i titoli "
            "con <b>momentum&ge;70, qualità&ge;70, crescita&ge;60, upside&ge;30 e rischio&ge;20</b>, al massimo <b>3 per "
            "settore</b>). Un titolo nuovo si compra all'apertura del ribilancio solo se Claude l'ha valutato <b>COMPRA prima di "
            "quell'apertura</b>; gli altri posti restano vuoti, e uno scartato ancora nei primi 5 il mese dopo si rivaluta. Chi è "
            "già in portafoglio si tiene senza nuova valutazione. Parte dal ribilancio del 2 novembre, il primo da quando si "
            "raccolgono le notizie; i ribilanci di novembre e dicembre sono stati valutati dopo, il 25 dicembre, e sono segnati "
            "come tali.",
        "exit": "Come STRONG MOMENTUM: venduto quando <b>esce dai primi 15</b> o non passa più i filtri.",
    },
    "regimedipclaude": {
        "tagline": "Gli storni di qualità nei settori più forti, ognuno controllato da Claude",
        "philosophy": "<b>Le scelte mensili di SECTOR MOMENTUM DIP, controllate una per una</b>: la regola compra i titoli più "
            "solidi scesi nell'ultimo mese dentro i 3 settori col momentum 12-1 più forte. Alcuni sono storni passeggeri che il "
            "settore riporta su; altri sono scesi per una notizia che cambia l'azienda, non seguono il settore, o sono solidi solo "
            "sulla carta. Prima di ogni ribilancio Claude legge la scheda di ogni titolo nuovo &mdash; lo storno e la sua causa, quanto "
            "segue il settore, se la qualità è vera, risultati, analisti, macrotema, notizie &mdash; e dice COMPRA, ATTENDI o SCARTA "
            "col motivo. Ogni decisione resta qui sotto con come è andato il titolo.",
        "entry": "Stesso ribilancio e stessi candidati di SECTOR MOMENTUM DIP (a inizio mese, in ognuno dei <b>3 settori col "
            "momentum 12-1 più alto</b>, i <b>3 con la QUALITY più alta</b> fra i titoli con <b>rendimento a 1 mese &le;0</b> e "
            "LOW-RISK almeno 20). Un titolo nuovo si compra all'apertura del ribilancio solo se Claude l'ha valutato <b>COMPRA prima "
            "di quell'apertura</b>; gli altri posti restano vuoti, e uno scartato ancora scelto il mese dopo si rivaluta. Parte dal "
            "ribilancio del 2 novembre; i ribilanci di novembre e dicembre sono stati valutati dopo, il 25 dicembre, e sono segnati "
            "come tali.",
        "exit": "Come SECTOR MOMENTUM DIP: venduto al ribilancio quando <b>non è più fra quelli scelti</b>.",
    },
    "aieventsclaude": {
        "tagline": "Buyback e aumenti di dividendo, ogni comunicato controllato da Claude",
        "philosophy": "<b>I segnali di AI SHAREHOLDER, controllati uno per uno</b>: la regola compra quando una società deposita un "
            "8-K fuori dai risultati con soldi restituiti agli azionisti o una guidance migliore. Alcuni sono buyback nuovi e grandi; "
            "altri sono rinnovi di routine, l'aumento di dividendo di ogni anno, importi piccoli o notizie che il prezzo ha già preso. "
            "Prima di ogni ingresso Claude legge la scheda &mdash; cosa annuncia il comunicato, quanto pesa il buyback sulla "
            "capitalizzazione, quanto si è già mosso il prezzo, risultati nelle due settimane, analisti, macrotema, notizie &mdash; e "
            "dice COMPRA, ATTENDI o SCARTA col motivo. Ogni decisione resta qui sotto con come è andato il titolo.",
        "entry": "Stessi segnali di AI SHAREHOLDER (un <b>8-K rilevante che non sia di risultati</b>, senza aspetti negativi e con "
            "un positivo su <b>capitale restituito, guidance o utili</b>). Un segnale si compra all'apertura successiva solo se "
            "Claude l'ha valutato <b>COMPRA prima di quell'apertura</b>. Un nuovo comunicato su un titolo già in portafoglio lo "
            "rinnova senza nuova valutazione. I segnali fino al 24 dicembre sono stati valutati dopo, il 25 dicembre, e sono "
            "segnati come tali.",
        "exit": "Come AI SHAREHOLDER: <b>tenuto 10 sedute</b>, rinnovato da un nuovo comunicato che passa la regola.",
    },
    "etoroplan": {
        "tagline": "Un portafoglio replicato su eToro: cinque portafogli monitorati, titoli scelti con le analisi",
        "philosophy": "Nessuna regola fissa: si seguono i candidati di "
            "cinque portafogli (MOMENTUM PULLBACK, storni nel trend; SECTOR REBOUND UPSIDE, titoli di un settore venduto troppo; "
            "QUALITY, le aziende più solide; SMART POST EARNING, lo smart money subito dopo i risultati; CYBER REBOUND UPSIDE, "
            "i leader della cybersecurity comprati quando la tecnologia è in ipervenduto, al posto di STRONG MOMENTUM dal 2 "
            "gennaio 2027) e ogni titolo si sceglie caso per caso con la sua <b>analisi</b> (numeri, livelli "
            "tecnici, statistiche sui suoi eventi, notizie, macro). Il piano è dinamico: cambia man mano che le analisi e i "
            "risultati insegnano qualcosa.",
        "entry": "Un titolo si compra quando la sua analisi lo giustifica: quale, quanto e quando si decidono ogni volta, fra i "
            "candidati dei cinque portafogli. Acquisto all'apertura, frazioni di azione ammesse. Le prime scelte, META e "
            "MSCI, erano previste per il 4 gennaio 2027; il 2 gennaio sono state messe <b>in attesa</b> dei loro livelli "
            "d'ingresso.",
        "exit": "Decisa con l'analisi di ogni titolo: l'uscita che indica (una data, come il giorno prima dei risultati, un livello "
            "di prezzo o l'uscita del portafoglio da cui viene), rivista quando cambiano i fatti.",
    },
    "claudeblend": {
        "tagline": "I quattro portafogli Claude in un conto solo",
        "philosophy": "<b>I quattro portafogli CLAUDE gestiti come un unico conto vero</b>: SECTOR REBOUND CLAUDE (titoli di un "
            "settore venduto troppo), MOMENTUM PULLBACK CLAUDE (storni nel trend), QUALITY CLAUDE (le aziende più solide) e "
            "SMART POST EARNING CLAUDE (lo smart money subito dopo i risultati). Quattro segnali diversi, ogni titolo controllato "
            "da Claude prima di comprare: insieme tengono da 7 a 15 titoli presi da lati diversi, così nessun segnale da solo "
            "guida il conto. A differenza di ALL, BEST e degli altri blend, che fanno la media dei rendimenti dei loro "
            "portafogli, qui ogni operazione avviene nello stesso conto, come in BEST 4.",
        "entry": "Un titolo si compra all'apertura quando lo compra <b>uno qualsiasi dei quattro</b> (dopo la COMPRA di Claude). Un "
            "titolo tenuto da più d'uno è una posizione sola. <b>Tutto il capitale</b> ($100.000) viene diviso in parti uguali fra "
            "le posizioni aperte a ogni ingresso o uscita. Parte il <b>2 novembre</b>, il primo giorno con tutti e quattro attivi; "
            "i titoli già tenuti quel giorno sono comprati alla sua apertura.",
        "exit": "Venduto all'apertura quando lo vende <b>l'ultimo dei quattro</b> che lo teneva, con le regole di quel portafoglio.",
    },
    "best4": {
        "tagline": "Quattro dei portafogli più forti in un conto solo",
        "philosophy": "<b>Quattro dei portafogli più forti del sito gestiti come un unico conto vero</b>: SECTOR REBOUND UPSIDE "
            "(titoli di un settore venduto troppo), MOMENTUM PULLBACK (storni nel trend), QUALITY (le aziende più solide) e "
            "SMART POST EARNING (lo smart money subito dopo i risultati). Quattro segnali che si muovono in modo diverso: insieme "
            "tengono da 25 a 40 titoli, così nessuno da solo guida il conto e il conto sta più vicino al mercato. Si compra ogni "
            "segnale delle loro regole. Sono gli stessi quattro che controllano i portafogli CLAUDE: accanto al blend CLAUDE "
            "mostra cosa aggiunge il giudizio di Claude, con le stesse regole e gli stessi giorni.",
        "entry": "Un titolo si compra all'apertura quando lo compra <b>uno qualsiasi dei quattro</b>. Un titolo tenuto da più "
            "d'uno è una posizione sola. <b>Tutto il capitale</b> ($100.000) viene diviso in parti uguali fra le posizioni "
            "aperte a ogni ingresso o uscita. Parte il <b>2 novembre</b>, come il blend CLAUDE; i titoli già tenuti quel giorno "
            "sono comprati alla sua apertura.",
        "exit": "Venduto all'apertura quando lo vende <b>l'ultimo dei quattro</b> che lo teneva, con le regole di quel portafoglio.",
    },
    "trendfollow": {
        "tagline": "Ogni ETF in trend rialzista, pesato per rischio",
        "philosophy": "<b>La parte difensiva del paniere</b>: tieni tutto ciò che sale, e niente di ciò che non "
            "sale. Nessuna classifica: ognuno dei 28 ETF (11 settori, indici azionari USA ed esteri, oro, argento, "
            "petrolio, obbligazioni, il dollaro) è giudicato rispetto al proprio passato. Quanto è investito lo "
            "decide il mercato &mdash; 21-23 ETF nei rialzi del 2021 e del 2023, solo 4 alla fine del 2022 "
            "(energia, petrolio, il dollaro, utility) con il resto in liquidità. Backtest di 6 anni (nov 2021-nov "
            "2026): <b>+6.7% l'anno</b>, volatilità 8.6%, <b>drawdown massimo -10.8%</b> (SPY +11.7%, -24.5%); "
            "<b>2022 -6.6%</b> mentre SPY perdeva il 18% e un 60/40 il 16%. Batte SPY solo negli anni di ribasso: "
            "metà SPY e metà TREND FOLLOWING ha fatto +9.4% l'anno con un drawdown di -16.4%, meglio di un 60/40 "
            "(+6.6%, -21%).",
        "entry": "A fine mese, ogni ETF con <b>momentum 12-1 positivo</b> (rendimento da 12 mesi a 1 mese fa) "
            "viene tenuto, <b>pesato per rischio</b>: peso = 20% / la sua volatilità a 3 mesi / 28, al massimo 3 "
            "volte la quota uguale, senza leva (ridotto in proporzione se il totale supera il 100%). Il resto "
            "resta in liquidità. Ribilanciato all'apertura successiva: ogni posizione viene riportata al suo nuovo "
            "peso.",
        "exit": "Un ETF il cui momentum 12-1 <b>diventa negativo</b> a fine mese viene venduto all'apertura "
            "successiva. Nessuno stop: un portafoglio trend following rinuncia a una parte di ogni discesa per non "
            "vendere sulle oscillazioni brevi.",
    },
    "minvar": {
        "tagline": "Beta basso",
        "philosophy": "<b>Il diversificatore, non un motore di rendimento</b>: tiene i titoli più stabili "
            "dell'S&P 500 per fare da àncora al mix. <b>Beta vicino a zero</b> e correlazione solo ~0.3 con il "
            "contrarian, quindi si sgancia dal resto. Piatto da solo, ma abbassa beta e drawdown del mix e tiene "
            "quando il mercato scende — una polizza assicurativa.",
        "entry": "A ogni inizio mese, compra la <b>TOP 5 dei titoli PIÙ STABILI</b> (<b>risk&ge;85</b>) che "
            "superano anche una <b>soglia minima di buon senso (value, quality, growth e momentum &ge;20)</b> — "
            "così si scartano i titoli stabili ma marci, simili a obbligazioni (es. quality=2, value=13); l'upside "
            "è escluso, perché oscilla a ogni revisione dei prezzi obiettivo degli analisti — a pesi uguali, <b>al "
            "massimo 1 per settore GICS</b>, e <b>solo se non già in portafoglio</b> (un titolo della top 5 che "
            "hai già viene tenuto).",
        "exit": "Banda di isteresi: vendi un titolo solo quando <b>scende sotto la top-15</b> per stabilità (un "
            "titolo dal 6° al 15° posto viene tenuto, pochi ricambi). Quindi il numero di titoli <b>varia (di "
            "solito 5-7), non è fisso a 5</b>.",
    },
}

BLEND_IT = {
    "all": {
        "tagline": "ALL",
        "desc": "Tutti i forward test con lo stesso peso, tranne i CLAUDE (hanno il loro blend, CLAUDE): il paniere diversificato completo.",
    },
    "srb": {
        "tagline": "SECTOR REBOUND",
        "desc": "I due portafogli SECTOR REBOUND insieme: stesso tempismo (un ETF di settore venduto troppo), "
            "titoli diversi &mdash; quelli con l'upside più alto, che sono scesi di più e rimbalzano di più, e i "
            "più tranquilli, che scendono meno. Si muovono in modo diverso (correlazione ~0.4), quindi insieme "
            "hanno mantenuto gran parte del rendimento con un drawdown molto più piccolo di ciascuno da solo. "
            "ATTENZIONE: finora pochi segnali.",
    },
    "def": {
        "tagline": "DEFENSIVE",
        "desc": "Il mix più difensivo: CONTRARIAN value + MINIMUM VARIANCE (i titoli più stabili) + SMART "
            "DEFENSIVE (smart money su titoli tranquilli) + QUALITY (aziende di qualità). Quattro angolazioni "
            "diverse a beta basso &mdash; value, pura bassa volatilità, acquisti informati su titoli stabili, "
            "qualità &mdash; così beta e drawdown del mix sono fra i più bassi: un paniere per preservare il "
            "capitale, che segue appena il mercato, non un motore di rendimento.",
    },
    "best": {
        "tagline": "BEST",
        "desc": "Il portafoglio migliore di ogni categoria tranne CLAUDE (rendimento del conto più alto finora), riscelto a ogni "
            "aggiornamento. ATTENZIONE: "
            "scelti col senno di poi &mdash; la curva mostra com'è andato chi vince oggi, non quanto avresti "
            "guadagnato tenendo questo blend dall'inizio.",
    },
}
