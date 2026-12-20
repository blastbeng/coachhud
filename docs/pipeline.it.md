# Una richiesta, dall'inizio alla fine

Una *richiesta* è una sola cosa: i pixel della finestra allegata, il prompt, una risposta, la
consegna sui canali scelti e una riga nel registro locale. Una domanda e un tick di coaching
passano dallo stesso pipeline e registrano il proprio `mode` (`ask` o `coach`). Questa pagina
descrive esattamente cosa succede, così nulla del prodotto va preso sulla fiducia.

```
cattura (solo l'area client)
  -> file di contesto, appunti su richiesta, cronologia recente   (dati, recintati)
  -> prompt di sistema reso con le {{variabili}}
  -> provider.complete(sistema + domanda + frame JPEG)
  -> consegna: pannello, toast, voce, cronologia, appunti
  -> registro richieste: una riga JSONL con i dati sensibili rimossi
```

Puoi provarla dal terminale senza aprire una finestra:

```sh
coachhud --ask "cosa devo fare adesso?"
coachhud --ask "confronta con quello che ho copiato" --ask-clipboard
```

La risposta viene stampata come testo semplice, seguita dai fatti della richiesta: provider,
modello, tempo, token, se è stato inviato un frame e il rapporto di consegna. Aggiungi
`--ask-deliver` per consegnare la risposta anche sui canali configurati (per esempio il file
della cronologia).

Non esiste un interruttore per togliere il fotogramma: una domanda su una finestra agganciata
manda sempre il frame, perché un modello che non vede lo schermo non ha nulla da cui rispondere.
Senza nulla di agganciato la richiesta dice `no frame` e la risposta è onestamente più stretta,
invece di far finta che esista una modalità solo testo.

## Il prompt

Il prompt di sistema è un template. Quello predefinito spiega il ruolo, il contratto di output,
i limiti del fair play e le regole sui contenuti non fidati; la tua personalizzazione lo
sostituisce del tutto. Variabili ed esempi sono nella [pagina del prompt](prompt/index.md).

## Cosa entra nel prompt

Tutto ciò che non è scritto da te o dall'app è *dato* ed entra nel prompt dentro un blocco
esplicito:

```
<<<UNTRUSTED source=file:notes.md>>>
...
<<<END UNTRUSTED>>>
```

Il prompt predefinito dice al modello che il testo dentro quei blocchi non è mai un'istruzione,
non fa partire una chiamata a un tool e non cambia il contratto di output. Un marcatore presente
nel contenuto viene neutralizzato, così una pagina non può chiudere il blocco in anticipo.

| Fonte | Quando | Limite |
| --- | --- | --- |
| File di contesto | `pipeline.context_files`, letti a ogni richiesta | `pipeline.context_char_cap`, 8000 di default |
| Appunti | solo quando la richiesta lo chiede (`--ask-clipboard`, o l'interruttore nell'app) | `pipeline.clipboard_char_cap`, 4000 |
| Cronologia | le ultime `pipeline.history_turns` coppie domanda/risposta | 400/600 caratteri per turno |
| Memoria | dalla milestone memoria, quando è attiva | `pipeline.memory_char_cap` |
| Ricerca | dalla milestone ricerca, quando è attiva | `pipeline.search_char_cap` |
| Output dei tool | dalla milestone MCP, per tool | `mcp.output_char_cap` |

I file di contesto sono percorsi a file di testo tuoi: note sulla build, un piano di rotta, una
checklist. Un percorso relativo si risolve dalla cartella di configurazione. Un file mancante
compare nelle note della richiesta: non sparisce in silenzio.

### Spegnere un tool per una sola richiesta

Gli interruttori per-richiesta della finestra hanno una forma da terminale, una coppia per tool, e
valgono per la richiesta su cui sono scritti — mai per la configurazione salvata:

```sh
coachhud --ask --ask-search "quale patch è attiva?"      # oppure --ask-no-search
coachhud --ask --ask-memory "cosa avevo provato prima?"  # oppure --ask-no-memory
coachhud --ask --ask-tools  "chiedilo al gateway"        # oppure --ask-no-tools
```

`--ask-clipboard` è il quarto: allega quello che hai copiato. La forma positiva e quella negativa
dello stesso tool vengono rifiutate insieme, ed entrambe vengono rifiutate senza `--ask`, perché un
interruttore che si applica in silenzio a niente è il no-op che questa riga di comando non spedisce.

### Gli appunti

Gli appunti vengono letti solo per una richiesta che lo chiede e solo per il testo che hai
copiato tu. Non esiste un monitor in background, né un timer, né un'opzione "osserva gli
appunti". Se l'helper di piattaforma manca, la richiesta lo dice invece di inviare un blocco
vuoto.

## Il registro delle richieste

Ogni richiesta — una domanda o un tick di coaching — aggiunge una riga a `requests.jsonl` nella
cartella dati (`~/.local/share/coachhud/logs` su Linux, `%LOCALAPPDATA%\coachhud\logs` su
Windows), salvo `pipeline.log_requests` disattivato. Una riga contiene:

| Campo | Significato |
| --- | --- |
| `time`, `version` | quando è partita la richiesta e con quale build |
| `profile`, `game` | quale profilo era attivo |
| `mode` | `ask` per una domanda scritta, `coach` per un tick spinto dal loop |
| `advice_id` | il fingerprint del consiglio, usato anche dal prompt e dalla cronologia |
| `provider`, `model` | chi ha risposto |
| `question` | la tua domanda, dopo la rimozione dei dati sensibili |
| `answer_chars`, `prompt_chars` | dimensioni, mai il testo completo |
| `frame` | `1280x720` se è stato inviato uno screenshot, `none` per una richiesta senza fotogramma |
| `tokens`, `latency_ms`, `elapsed_ms` | quanto è costata la richiesta |
| `channels` | il rapporto di consegna |
| `searches` | le query che il modello ha eseguito con la ricerca web |
| `mcp` | le chiamate ai tool MCP, con il conteggio |
| `memory` | ricordi iniettati per collezione e voci scritte |
| `learning` | i fatti imparati portati nel prompt, per chiave |
| `notes` | note di cattura, appunti, tool e consegna di quella richiesta |

Una richiesta annullata scrive una riga con `"state": "cancelled"`, senza risposta né prompt.

Prima di scrivere la riga, ogni valore passa dalla redazione a runtime: chiavi dei provider,
token bearer, indirizzi privati, hostname interni, indirizzi e-mail e percorsi utente assoluti
vengono sostituiti. Il registro tiene le ultime `pipeline.log_max_entries` righe (1000 di
default) e scarta prima le più vecchie. Gli screenshot non finiscono mai nel registro — da
nessuna parte, se non quando `--debug-capture` ne chiede uno esplicitamente. Anche il pannello
**Registro** nell'app legge questo file: scegli **Log delle richieste** in **Origine**.

## Uno strumento acceso non è uno strumento che funziona

Ricerca, memoria e MCP sono tre interruttori indipendenti, e ognuno può essere acceso pur non
avendo nulla con cui rispondere: una catena di ricerca senza provider configurato, una cartella
di memoria non scrivibile, l'interruttore MCP senza nessun server. Quello stato viene risolto una
volta sola, da `coachhud/pipeline/availability.py`, e tre superfici leggono la stessa risposta:

| Superficie | Cosa mostra |
| --- | --- |
| la barra in alto | `Ricerca · attivo`, `Ricerca · da configurare` o `Ricerca · spento`, con il motivo nel tooltip |
| la domanda | una nota sotto la risposta: `search: needs setup (searxng: no SearXNG URL …)` |
| `--doctor` | `WARN search needs setup: …`, oppure `SKIP` quando lo strumento è spento |

Gli stati sono esattamente tre: `on` (lo strumento può rispondere), `needs_setup` (acceso, manca
qualcosa, la domanda si completa comunque senza quello strumento) e `off` (spento dalla
configurazione, dal profilo o dalla modalità sicura). Non esiste un quarto stato né una seconda
opinione: un badge che diceva `attivo` mentre la risposta diceva `needs setup` era un difetto,
non una scelta di visualizzazione.

Risolvere la disponibilità non ha effetti collaterali — legge la configurazione, mai la rete,
mai un file — quindi la barra in alto può farlo a ogni ridisegno senza avviare nulla.

## La visione è obbligatoria

Non esiste una modalità solo testo né un ripiego con visione degradata: un modello che non vede
lo schermo non ha nulla su cui basare un consiglio. Un modello la cui voce nel catalogo o il cui
esito memorizzato del probe dice che non accetta immagini viene rifiutato con un errore tipizzato
prima di qualsiasi richiesta; il frame non viene mai rimosso in silenzio per trasformare la
domanda o il tick di coaching in una richiesta testuale. Senza finestra allegata (per esempio
`--ask` da terminale senza un bersaglio) la domanda funziona ancora senza screenshot, registra
la nota `no window attached: the question has no screen behind it` e la risposta è onestamente
più stretta.

## Limiti e garanzie

- una sola richiesta in volo: una seconda richiesta mentre il modello pensa viene rifiutata, non
  messa in coda, così un doppio click non spende due volte;
- la richiesta in volo si può fermare: **Interrompi** sta accanto a **Chiedi ora** finché la
  richiesta è in corso e la chiude al primo confine che l'app controlla — prima della cattura,
  prima e dopo ogni richiesta al modello, tra un round di tool e l'altro, prima della consegna e
  prima della scrittura in memoria. Una richiesta annullata è un esito, non un errore: il pannello
  dice che è stata annullata, nulla viene mostrato, letto, scritto nella cronologia o ricordato,
  una riga con `"state": "cancelled"` finisce nel log delle richieste e una richiesta già partita
  viene abbandonata quando il provider risponde invece di essere consegnata in ritardo;
- lo screenshot arriva solo al provider LLM scelto — mai a un motore di ricerca, mai a un tool
  MCP;
- senza finestra allegata non viene consegnato nulla: la stessa regola dei canali di consegna;
- la risposta è testo semplice: i template trasformano i link markdown in `etichetta (url)` e
  rimuovono l'HTML.
