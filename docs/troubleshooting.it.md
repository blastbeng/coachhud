# Risoluzione dei problemi

Parti dai due comandi che rispondono alla maggior parte delle domande:

```sh
coachhud --doctor                 # ambiente, configurazione, cattura, provider, senza rete
coachhud --doctor --live          # provider e, con --search/--memory/--mcp, quei backend
```

`--doctor` non dichiara mai più di quello che ha controllato. Un controllo che richiede una
chiave, la rete o un backend non configurato stampa `SKIP` ed esce con 0. Leggi prima la riga che
fallisce: nomina il sottosistema, e quasi tutte le voci qui sotto sono quella riga spiegata.

## L'elenco delle finestre è vuoto o non contiene il gioco

- Aggancia la finestra esplicitamente dal selettore: CoachHUD non indovina mai il bersaglio.
- Il **fullscreen esclusivo** nasconde la finestra alla cattura e all'overlay. Metti il gioco in
  modalità finestra senza bordi o finestra; l'app rileva il caso e lo dice, non finge.
- Su Linux, **X11 usa `mss`** e **Wayland usa il portale desktop**: sotto Wayland va accettata
  la finestra di permesso del portale. L'anteprima dal vivo e il tick veloce arrivano dal flusso
  `ScreenCast`, che richiede l'extra opzionale `[fast-capture]`; senza quell'extra hai uno
  screenshot per richiesta e nessuna anteprima dal vivo. `coachhud --doctor` ha una riga `portal`
  che dice quale trasporto stai usando, o il motivo esatto per cui il flusso non gira.
- Windows 10 1903 o successivo è richiesto per Windows Graphics Capture. `--doctor` riporta il
  backend e il motivo quando la cattura non è disponibile.

## La cattura è nera, stirata o di dimensioni sbagliate

- Viene catturata solo l'**area client**: una barra del titolo o una finestra di avvio non sono il
  gioco.
- Una cattura nera di solito significa che il compositor o il gioco bloccano l'API di cattura
  documentata, tipicamente in fullscreen esclusivo o con una superficie video protetta. Passa il
  gioco a finestra senza bordi e riaggancia la finestra.
- L'HDR viene catturato così com'è: i colori nell'anteprima possono sembrare slavati quando il
  desktop è SDR. È previsto e non influisce sui consigli.

## L'overlay non compare o si comporta male sopra il gioco

- Il pannello è una finestra click-through che non prende attivazione. Controlla ancora, monitor e
  opacità nella scheda **Overlay**: un'ancora su un monitor che non usi è visibile ma vuota.
- Sopra il gioco vince il fullscreen esclusivo e l'overlay resta nascosto. La finestra senza bordi
  tiene visibili entrambi.
- L'overlay è click-through in ogni build e non ha un interruttore: non esiste una modalità
  supportata in cui il pannello riceva input. Un clic che non arriva al gioco dipende dalla
  modalità finestra del gioco (passa a finestra senza bordi), mai da un'impostazione di CoachHUD.
- Il pannello non viene mostrato di proposito quando nessuna finestra è agganciata.

## Il provider risponde 401, 403 o 429

- 401/403: chiave sbagliata, scaduta o senza il modello. Prova la connessione dalla scheda
  Provider, e ricorda che la chiave vive nel keyring di sistema: una chiave incollata altrove non
  viene letta.
- 429: limite di frequenza o quota. Il client riprova una volta con jitter su 5xx o timeout, mai su
  un 4xx: un 429 è una risposta reale e richiede una richiesta più piccola o un altro modello.
- I problemi di base URL si vedono come 404 su `/chat/completions` o `/v1/models`: controlla la
  voce del provider (gateway e provider self-hosted spesso vogliono il suffisso `/v1`).
- Un `content` vuoto con una risposta in `reasoning_content` viene ancora usato quando il modello
  ha concluso il turno, così un modello di ragionamento non mostra un pannello vuoto. Una catena di
  pensieri troncata da `max_tokens` (`finish_reason` `length`) non diventa mai un consiglio: l'app
  la rifiuta con un errore tipizzato che nomina `provider.max_tokens` e l'interruttore di reasoning,
  e `--doctor --live` stampa il motivo grezzo.

## Il modello non vede il mio screenshot

- La visione non è mai data per scontata e non è mai opzionale. Il catalogo dichiara
  `vision = yes/no/unknown` per provider e per preset di modello. Una voce che dichiara `no` resta
  in elenco con il suo motivo e non può essere attivata: scegli un modello di visione dello stesso
  provider. Quando il modello dichiara `unknown` l'app lo decide una volta all'attivazione con
  un'immagine generata di 8×8 — mai uno screenshot — e ricorda il verdetto per provider e modello in
  `provider.vision_probed`, così la domanda viene posta una sola volta: un modello che non accetta
  immagini viene rifiutato lì, con un errore tipizzato che lo nomina, invece di fallire più tardi su
  un frame reale.
- Gli screenshot vanno solo al modello selezionato, mai a un provider di ricerca o a un tool MCP.

## Verificare che il coach legga davvero il gioco

Tre controlli, dal più economico a quello reale. Sono tutti in sola lettura e nessuno fa parte di
`make check`.

1. **Cattura.** `coachhud --capture-probe` non apre nulla, non prende una finestra di gioco e
   chiede consenso: elenca i candidati, usa un target sintetico se non c'è nessun gioco aperto e
   stampa `capture-probe: PASS (window: …)` o `PENDING (<motivo esatto>)`. Dimostra che i pixel di
   una finestra si leggono, non che il modello li capisca.
2. **Visione su uno screenshot reale.** `--frame` manda la *tua* immagine attraverso il **prompt
   del coach spedito con l'app** invece del frame sintetico:

   ```sh
   coachhud --doctor --live --vision --frame ~/Immagini/poe2-boss-fight.png --expect "Path of Exile"
   ```

   `--expect` è l'asserzione: la riga è `PASS` solo se la risposta contiene quel testo (un nome di
   gioco, un oggetto, un boss visibile); senza di esso la risposta viene stampata e la riga è
   `WARN`, perché non è stato asserito nulla. `--frame` è ripetibile, quindi più screenshot —
   quest tracker, inventario, una gara — si controllano in una sola esecuzione. Prendi lo
   screenshot con lo strumento del tuo desktop, o esporta un singolo frame da un video che
   possiedi: l'app non scarica mai media e non scrive mai un frame per conto suo.
3. **Il loop del coach.** Apri l'app, collega la finestra e lascia che parli. Ogni risposta, la
   dimensione del prompt, quella del frame e le note dei tool finiscono in
   `<data-dir>/logs/requests.jsonl`, e la casella `Insegna al coach` è il modo per trasformare una
   risposta sbagliata in una lezione invece che in un errore ripetuto.

Un controllo di visione che passa su un'immagine e poi fallisce nel gioco è quasi sempre cattura,
non visione: confronta la dimensione del frame nella riga del doctor con quella della finestra.

## Il coach risponde nella lingua sbagliata

- La lingua delle risposte si risolve in un'unica catena: `profiles.<name>.answer_language`,
  poi `app.answer_language`, poi la lingua dell'interfaccia. `coachhud --doctor` stampa la
  lingua risolta e lo strato che l'ha scelta, così una sovrascrittura del profilo non viene
  scambiata per quella globale.
- La schermata Lingue mostra una nota quando il profilo attivo sovrascrive la lingua globale
  delle risposte; svuota il campo del profilo nella schermata Profili per ereditare di nuovo.
- La lingua dell'interfaccia (`app.language`) e la lingua delle risposte sono due assi
  indipendenti: cambiare una non sposta l'altra.

## Un badge dice "da configurare"

- Il badge mostra cosa lo strumento può fare davvero, non se l'interruttore è acceso:
  `da configurare` significa che l'interruttore è acceso e manca qualcosa, e il tooltip lo nomina
  (`searxng: no SearXNG URL …`, `mcp.enabled = false`).
- `--doctor` stampa la stessa frase con più dettaglio, e la nota sotto la risposta dice cosa ha
  fatto la richiesta senza quello strumento. La domanda si completa lo stesso: uno strumento in
  questo stato è una capacità in meno, non un'app rotta.
- `spento` è diverso: la configurazione, il profilo attivo o la modalità sicura hanno disattivato
  lo strumento, e non manca nulla.
- La memoria viene controllata aprendo il suo database in sola lettura, non solo guardando la
  cartella: un file corrotto, scritto da una versione più nuova o non leggibile riporta
  `da configurare` con il file nel tooltip, e `--doctor` fa fallire la riga memory invece di
  mostrare zero voci. Elimina il file (o esporta prima, se si apre ancora) per ripartire da uno
  store nuovo; un file assente è normale e viene creato al primo salvataggio.

## La ricerca non restituisce nulla

- La ricerca è **accesa** di default, ma acceso vuol dire "richiesta": senza un provider usabile
  l'app riporta `da configurare` invece di fingere. Punta `search.searxng_url` a un'istanza
  SearXNG o tieni un motore senza chiave in `search.chain`.
- La catena è SearXNG JSON → SearXNG HTML → motori senza chiave. Un SearXNG privato deve
  consentire il formato di output JSON; altrimenti si usa il fallback HTML.
- Il budget di query per richiesta (default 2) e il timeout per query (default 8 s) sono limiti,
  non suggerimenti: un backend lento viene abbandonato, non atteso all'infinito.
- I risultati in cache vengono restituiti fino alla scadenza del TTL; anche una risposta vuota
  viene messa in cache.

## La memoria è vuota o il richiamo non trova quello che ho detto

- La memoria è **accesa** di default e locale: nulla esce dalla macchina. `memory.autocapture`
  è attivo di default, quindi ogni risposta salva un breve riassunto testuale già ripulito e mai
  un fotogramma; disattivalo per un archivio che contiene solo le voci scritte con "ricorda
  questo". Un database vuoto resta comunque lo stato normale di un'installazione nuova.
- Il backend predefinito è `sqlite-vec` nella directory dati. `--doctor --memory` riporta il
  database e lo stato dell'estensione vettoriale.
- Gli embedding riusano un provider del catalogo con `embeddings = yes`, oppure il fallback
  deterministico a hashing quando si è offline. La qualità del richiamo è inferiore con il
  fallback: è un hash semantico, non un modello di embedding.

## Un server MCP mostra errore o nessun tool

- I nuovi server vengono aggiunti **disattivati** e i tool partono su `ask`. Attiva il server, poi
  premi "test connessione".
- I server `stdio` richiedono un comando presente nel `PATH` e una directory di lavoro; i server
  `http`/`sse` richiedono URL e header. La validazione inline nomina il campo.
- `--mcp test <server>` esegue lo stesso handshake da terminale; `--mcp tools <server>` stampa i
  tool scoperti e la loro policy.
- I tool il cui nome o schema sembra sintesi di input o controllo di processi vengono negati per
  design e non si possono abilitare.

## L'app si comporta male e mi serve farla partire nuda

`--safe-mode` avvia questa esecuzione con i sottosistemi opzionali spenti: ricerca web, memoria e MCP
sono riportati spenti con `app.safe_mode` come motivo, e il ciclo di coaching resta armato ma in
pausa con il motivo `safe-mode`, quindi non viene catturato nulla e non parte nessuna richiesta. La
cattura, il provider e il prompt restano intatti, ed è il punto: risponde a "il problema è la
macchineria opzionale?" senza toccare la tua configurazione.

```sh
coachhud --safe-mode           # la finestra, solo questa esecuzione
coachhud --safe-mode --doctor  # la stessa vista in testo
```

Niente viene riscritto: l'avvio successivo senza flag è quello normale. Per renderlo stabile, gira
**Impostazioni → Avanzate → Modalità sicura**: è una chiave salvata e mostra un banner nella finestra
finché è attiva.

`--gui` serve a scorciatoie e launcher: chiede la finestra e, quando non c'è display o manca il
runtime Qt, stampa il motivo reale ed esce con codice diverso da zero invece di ripiegare sul testo
di aiuto. Un `coachhud` nudo fa lo stesso quando un display c'è, ed è per questo che il flag serve
solo dove conta il codice di uscita.

## Dove sono i log

| Piattaforma | Configurazione | Dati, memoria e log |
| --- | --- | --- |
| Windows | `%APPDATA%\coachhud\config.toml` | `%LOCALAPPDATA%\coachhud\` — `memory.db`, `logs\requests.jsonl`, `logs\mcp-calls.jsonl` |
| Linux | `~/.config/coachhud/config.toml` | `~/.local/share/coachhud/` — `memory.db`, `logs/requests.jsonl`, `logs/mcp-calls.jsonl` |

L'app scrive un `logs/coachhud.log` a rotazione per tutto ciò che stampa, e le stesse righe sono nel
pannello **Registro** della finestra (il pulsante nella barra in alto), insieme ai due log JSONL:
il selettore **Origine** passa tra Log dell'applicazione, Log delle richieste (`requests.jsonl`) e
Log delle chiamate MCP (`mcp-calls.jsonl`). Il pannello ha un filtro per livello per il log
dell'applicazione, Copia, Apri il file e Svuota per la sorgente selezionata, e la riga di stato
nomina il file attivo con la sua dimensione. Nessun terminale resta aperto dietro il gioco: la
build pacchettizzata stacca
la console che eredita appena si apre la finestra, e `llama-server` e i server MCP partono senza.
Se il file di registro non è scrivibile il pannello funziona lo stesso e lo dice, tenendo le righe
in memoria.

I log sono JSONL, con dimensione limitata, e passano dalla redazione a runtime: chiavi, indirizzi
e-mail, IP privati e percorsi utente assoluti vengono rimossi prima che una riga sia scritta.
`coachhud --dump-config` stampa la configurazione effettiva con i segreti mascherati. Per un debug
di cattura occasionale, parti con `--debug-capture`: è l'unica modalità che scrive un'immagine su
disco.

## Ancora bloccato

Esegui `coachhud --doctor` (più `--live` quando hai una chiave) e apri una issue con il suo output,
il tuo sistema operativo, il gioco, il backend di cattura e i passi esatti. Vedi
[Supporto](support.md). Non incollare mai una chiave API in una issue.
