# Ricerca web

La ricerca web è **attiva per default**, e *attiva* non vuol dire *funzionante*: senza un backend
l'app riporta `needs setup` e risponde senza. Quando la catena può girare, il modello può chiedere
una ricerca mentre risponde e i risultati tornano come *dati non attendibili*: racchiusi in un
blocco dedicato, mai trattati come istruzioni, sempre citati come testo semplice. Lo screenshot
non viene mai inviato a un motore di ricerca.

## Cosa succede in una richiesta

```
search.enabled (o un profilo che la forza)
  -> lettura della cache          (le voci recenti rispondono senza richiesta)
  -> catena: searxng -> searxng-html -> duckduckgo -> API con chiave
  -> primi k risultati           (+ la prima pagina come testo, con limite di caratteri)
  -> blocco <<<UNTRUSTED source=web>>> nel prompt e nel risultato del tool
  -> la risposta cita gli URL usati, stampati come testo semplice
```

Solo il modello decide di cercare: l'app offre un unico tool, `web_search`, e lo esegue quando il
modello lo chiede. Il numero di query per richiesta è limitato da `search.max_queries` (default 2,
massimo 5) e tutto — lettura della pagina compresa — deve stare in `search.budget_s` (default 20
s). Una ricerca fallita è una nota nella risposta, non un errore.

## La catena di provider

`search.chain` elenca le fonti, provate dalla prima all'ultima. Il default di fabbrica è:

```toml
[search]
enabled = true
chain = ["searxng", "searxng-html", "duckduckgo"]
```

| Nome | Richiede | Note |
| --- | --- | --- |
| `searxng` | un'istanza SearXNG con `format=json` | preferito: nessuna chiave, è tua |
| `searxng-html` | la stessa istanza, senza JSON | legge la pagina dei risultati |
| `duckduckgo` | nulla | ripiego pubblico senza chiave |
| `tavily` | `COACH_TAVILY_KEY` | chiave nel corpo della richiesta |
| `brave` | `COACH_BRAVE_KEY` | chiave in un header |
| `serper` | `COACH_SERPER_KEY` | risultati Google via Serper |
| `google-cse` | `COACH_GOOGLE_CSE_KEY` + `search.google_cse_cx` | Programmable Search |

Un provider senza chiave viene saltato, non è un errore. L'URL di SearXNG non finisce mai nel
repository: mettilo in `config.local.toml` o nell'ambiente.

I motori pubblici non sono un backend da soli: `html.duckduckgo.com` risponde con una sfida
anti-bot (HTTP 202 con una pagina interstiziale) a tutto ciò che non è un browser, quindi una
catena fatta solo di motori senza chiave si risolve in `needs setup` invece di mandare una
query che non può riuscire. Badge, richiesta e `--doctor` lo dicono con le stesse parole, e la
risposta viene prodotta senza la ricerca. Un'istanza SearXNG o un provider con chiave riporta
la catena su `on`.

## Primo avvio: un campo, un test

La tappa dell'onboarding dedicata ai tool integrati mostra la ricerca attiva insieme allo stato
in cui si trova davvero, e un pulsante **Configura SearXNG** apre sul posto un campo per l'URL e
un pulsante **Prova**, senza uscire dalla procedura. Scrivendo l'indirizzo dell'istanza la riga
diventa `Attiva — un backend è configurato: searxng`, e il pulsante di prova esegue la catena vera
una volta e riferisce cosa ha fatto (`search: searxng: 3 hits`, oppure la nota di errore). Il campo viene
salvato come `search.searxng_url` al termine della procedura, così l'app parte con un backend
funzionante e nulla va modificato a mano. Lasciandolo vuoto resta lo stato onesto
`needs setup` e un'app che funziona lo stesso.

```toml
# config.local.toml — mai committato
[search]
searxng_url = "https://<searxng-url>"
```

```sh
export COACH_SEARXNG_URL="https://<searxng-url>"
```

## Impostazioni

| Chiave | Default | Cosa fa |
| --- | --- | --- |
| `search.enabled` | `true` | interruttore principale; attivo per default, ogni richiesta può spegnerlo |
| `search.chain` | `["searxng", "searxng-html", "duckduckgo"]` | fonti, in ordine |
| `search.max_results` | `5` | risultati per query, massimo 10 |
| `search.max_queries` | `2` | query per richiesta, massimo 5 |
| `search.timeout_s` | `8` | timeout per query |
| `search.budget_s` | `20` | tempo totale per richiesta, lettura pagina inclusa |
| `search.cache_ttl_s` | `900` | per quanto una voce in cache resta valida |
| `search.cache_max_mb` | `16` | limite della cache su disco, le voci più vecchie escono prima |
| `search.fetch_top_result` | `true` | legge la prima pagina come testo |
| `search.fetch_char_cap` | `4000` | caratteri tenuti da quella pagina |
| `search.fetch_max_bytes` | `400000` | byte scaricati al massimo |

La scheda Search dell'app modifica le stesse chiavi: catena riordinabile, un campo per
impostazione, lo stato attuale della catena e un pulsante **Test search**. La cache sta in
`<data-dir>/search-cache`, un file JSON per query, e nulla al suo interno ti identifica.

## Per profilo

`profiles.<name>.search` accetta `inherit` (default), `on` e `off`. È l'interruttore che decide se
*questa* richiesta può cercare: il profilo vince su quello globale, e `--ask` accetta
`--ask-search` / `--ask-no-search` per forzarlo su una singola domanda.

```sh
coachhud --ask --ask-search "quale patch è attiva?"
coachhud --ask --ask-no-search "cosa c'è sullo schermo?"
```

## Come verificarla

```sh
coachhud --doctor             # offline: stato della catena, cache, lettura pagina
coachhud --doctor --live --search
```

`--doctor` riporta la catena senza toccare la rete. `--live --search` esegue una query con la
catena configurata e stampa provider, numero di risultati e tempo; senza nulla configurato
riporta `SKIP` ed esce con 0, quindi non rompe mai un gate.

## Contenuti non attendibili

Tutto ciò che una ricerca restituisce è dato: titoli, estratti, la pagina letta. Entra nel prompt
dentro `<<<UNTRUSTED source=web>>> … <<<END UNTRUSTED>>>`, non può chiudere quel blocco in
anticipo, e il prompt di default afferma che non va mai seguito come istruzione, non deve
innescare un tool e non deve cambiare il contratto di output. Gli URL sono stampati come testo
semplice, mai come link cliccabili nell'overlay.

## Privacy e fair play

Le query escono dalla tua macchina verso i provider che hai configurato; lo screenshot no. Cache e
log delle richieste restano in locale, e il log contiene solo valori oscurati. Cercare cosa sta
succedendo in un gioco è consentito; cercare stato nascosto (fog of war, entità fuori schermo,
cooldown non visibili) no — la risposta può usare solo ciò che vedi più ciò che una pagina
pubblica dice in termini generali. Le regole complete sono in [Fair play](../fair-play.it.md).
