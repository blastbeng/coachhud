# Per iniziare

CoachHUD è una finestra sola: scegli la finestra che vuoi fargli leggere e il coach inizia a
guardarla, dandoti la prossima mossa mentre lo schermo cambia; una casella per le domande sta
accanto, per quando vuoi chiedere qualcosa di preciso. Questa pagina ti porta da un checkout pulito
al primo consiglio e dice cosa funziona oggi.

## Apri l'app

```sh
coachhud            # la finestra dell'applicazione, e la procedura guidata al primo avvio
coachhud --doctor   # il resoconto della macchina, senza display
```

Il primo avvio è una procedura breve fatta di schede grandi, e non scrive nulla finché non la
concludi:

1. **Fair play** — la posizione dell'app, una volta sola. La procedura non prosegue finché
   l'informativa non è accettata (`app.fair_play_ack`).
2. **Lingua** — un pulsante per ogni lingua distribuita (i consigli la seguono; entrambe si
   cambiano dopo).
3. **Dove gira il modello?** — due schede, con il modello locale già selezionato: *locale* vuol
   dire che niente esce dalla macchina, serve una GPU potente e sono consigliate **due GPU** (il
   gioco su una, il modello sull'altra); con una sola GPU aspettati cali di fotogrammi mentre il
   consiglio viene prodotto, e una macchina senza GPU funziona ma è lenta. *Provider esterno* non
   richiede GPU e manda la schermata e la domanda al provider che scegli.
4. **Il modello** — con il ramo locale, un solo download del modello predefinito
   (`Ornith-1.5-9B`, GGUF, con il suo proiettore) nella cartella utente, con la licenza scritta
   sulla scheda;
   **Scarica dopo** lascia la procedura utilizzabile. Con il ramo esterno, l'elenco dei provider, la
   chiave mascherata, *Prova connessione* e la variabile d'ambiente che ha la precedenza. La chiave
   va nel keyring di sistema, mai nel file di configurazione.
5. **Finestra** — le finestre agganciabili, aggiornate su richiesta. Niente è preselezionato:
   clicca la finestra che vuoi agganciare.
6. **Consegna** — almeno un canale: pannello overlay, toast, voce, cronologia, appunti, e la
   **cadenza**: quanti secondi fra due sguardi alla finestra (4 per default) e i secondi
   minimi fra due consigli (45 per default). Sono entrambi un minimo, non un orario: il
   coach tace comunque finché lo schermo non cambia.
7. **Strumenti integrati** — ricerca web e memoria, entrambe **attive** per default, con quello che
   fanno e cosa esce dalla macchina, e un clic per spegnere l'una o l'altra; gli strumenti MCP
   restano spenti finché non aggiungi un server, perché eseguono codice di terzi. La riga sotto
   l'interruttore dice cosa significa adesso: attivando l'interruttore MCP si apre **Aggiungi un
   server MCP** — id, trasporto (`stdio`, `http`, `sse`), comando e argomenti oppure URL, la spunta
   **Abilita questo server** e il pulsante **Prova connessione**. Un server nuovo viene salvato
   disabilitato e la riga resta su «richiede configurazione» finché non ne abiliti uno; la
   schermata completa è sempre in Impostazioni → Strumenti.

La finestra si apre sulla superficie di tutti i giorni: una barra in alto con cosa è agganciato e
chi risponde, la finestra agganciata con anteprima dal vivo e stato, l'ultima risposta con il
pulsante **Copia**, una casella per la domanda con **Chiedi adesso** e i tre interruttori validi per
la prossima domanda (ricerca, memoria, strumenti). 15 schermate di impostazioni stanno dietro
un pulsante **Impostazioni**, raggruppate ed elencate a sinistra — **Profili**, **Lingua**, **Tema**,
**Finestra**, **Modello**, **Modello locale**, **Prompt**, **Coach**, **Overlay**, **Popup**,
**Voce**, **Ricerca**, **Memoria**, **Strumenti**, **Avanzate** — e **Salva** scrive la
configurazione; niente viene scritto alle tue spalle. Il pulsante **Registro** apre il log dentro l'app: niente di quello che l'app stampa ha
bisogno di un terminale. La hotkey opzionale è un acceleratore, mai un requisito.

## La pagina Modello locale: motore, pesi, GPU

Impostazioni → Modello → **Modello locale** è la schermata dedicata al modello incapsulato, in
cinque passi: il motore `llama-server` (un pulsante, digest verificato dai metadati della
release), i modelli su disco (*Usa questo modello*, *Elimina i file*), la ricerca su Hugging
Face con il costo del download e la licenza come spunta esplicita, le GPU rilevate con
automatico/manuale/diviso, e il server con le ultime righe di log. Chiedere lo avvia da solo.
Vedi [la pagina del modello locale](local-models/index.md).

## La pagina Modello: endpoint, modello, chiave

![La pagina Modello: l'elenco del catalogo e la scheda di connessione con endpoint e modello](assets/screenshots/settings-model.png)

La pagina **Modello** è da dove arriva la risposta. Scegli un provider a sinistra; la scheda a
destra mostra tutto ciò che quel provider richiede:

- **Endpoint** — sempre visibile e modificabile, precompilato con l'URL che l'app userebbe. I
  provider self-hosted (Ollama, LiteLLM, llama.cpp, vLLM, un server compatibile OpenAI) funzionano
  solo con l'indirizzo che esegui *tu*: scrivilo qui, senza slash finale, e l'app lo salva in
  `provider.base_url`. Se riscrivi l'URL del catalogo, **Usa predefinito** toglie la sovrascrittura,
  così un aggiornamento del catalogo arriva comunque. Un endpoint che non inizia con `http://` o
  `https://` blocca il salvataggio con il motivo, invece di fallire alla prima domanda.
- **Modello** — i preset del catalogo per quel provider, modificabili: un server con modelli che il
  catalogo non conosce richiede il suo id scritto a mano.
- **Chiave API** — mascherata, salvata nel keyring di sistema per default; la riga di origine dice
  da dove l'app la legge e quale variabile d'ambiente vince quando è impostata. I provider senza
  chiave (Ollama, llama.cpp, vLLM) nascondono il campo.
- **Prova connessione** — chiede all'endpoint l'elenco dei modelli su un thread separato, riempie
  l'elenco quando riesce e mostra l'errore reale quando non riesce. La prova non salva nulla.

**Limiti e capacità** sotto la scheda è il resto di `provider.*`: visione, token, temperatura,
timeout e tentativi.

## Requisiti

- Windows 10/11, oppure Linux con sessione X11 o una sessione Wayland che espone il
  portale desktop (vedi [Cattura](capture/index.md)).
- Python 3.12 o superiore quando esegui dai sorgenti. La build pacchettizzata
  include il proprio interprete.

## Dai sorgenti

```sh
git clone https://github.com/blastbeng/coachhud
cd coachhud
scripts/dev-env.sh            # Windows: pwsh scripts/dev-env.ps1
```

`dev-env.sh` crea **un solo** ambiente virtuale in `.venv` e vi installa il
progetto con le dipendenze di sviluppo. Nessun pacchetto Python viene installato globalmente, mai.
Usa l'ambiente tramite `make` o direttamente:

```sh
make deps                     # Linux: le librerie di sistema in scripts/system-deps.txt
make check                    # deps → i18n → lint → test → selftest → doctor → config → gendocs → hygiene → qa → visual → docs
.venv/bin/python -m coachhud --version
.venv/bin/python -m coachhud --self-test
```

Su Windows la stessa catena è `pwsh scripts/check.ps1`, e il venv è l'intera dipendenza.
`make deps` installa esattamente i pacchetti elencati in `scripts/system-deps.txt` — niente
aggiornato, rimosso o installato globalmente, e nessun pacchetto Python — così il primo passo del
gate è un controllo che riporta cosa manca. Vedi [dipendenze di sistema](development/system-dependencies.md).

Per produrre l'albero autosufficiente invece di eseguire dai sorgenti, vedi
[compilare i binari](building.md): `scripts/build-linux.sh` e `scripts/build-exe.ps1` lo
costruiscono nello stesso `.venv` e verificano il risultato con `--self-test`.

## Controlla la macchina

```sh
coachhud --doctor
```

Output tipico su un checkout Linux pulito e senza display, prima che esista una configurazione (`<version>` è la build che parla, i percorsi sono i tuoi):

```text
CoachHUD <version> doctor
PASS python: 3.13.5 on Linux x86_64
PASS runtime: source checkout in .../.venv
WARN config: no file at ~/.config/coachhud/config.toml: built-in defaults are in use
PASS config dir: ~/.config/coachhud
PASS data dir: ~/.local/share/coachhud
WARN keyring: no OS keyring backend available; keys fall back to the environment variable
PASS provider: echo/echo-1 — offline, no key required
PASS budget: 200,000 tokens, unlimited requests per session (per provider, reset when the app starts)
SKIP capture: mss region, no window attached, downscaled to 1920px wide at most; unavailable: no X11 display (DISPLAY is unset): headless session; privacy: 0 redaction region(s)
WARN portal: Wayland screenshot portal unavailable: the session bus could not be reached: no session bus (DBUS_SESSION_BUS_ADDRESS is unset): the portal needs the graphical session, not a bare SSH login; live stream unavailable: the [fast-capture] extra (PyGObject + GStreamer) is not installed: pip install -e '.[fast-capture]' (ModuleNotFoundError) — Wayland capture uses this portal; on a session without it use the X11 backend or the fake backend
SKIP windows: x11: no X11 display (DISPLAY is unset): headless session
SKIP probe: not acknowledged: one real frame is only read on request — run --capture-probe --probe-window <substring>
PASS coach: Ask now button; hotkey: none configured (Ask now button only); stop hotkey: none configured (Stop control only); continuous: on (coaching loop), waits for an attached window (4s, no ask cap, change threshold 0.02, min gap 45s, 6/min and 60/h advice caps, 6 frame(s)/min to the model, stuck after 90s, profile singleplayer)
WARN ocr: needs setup: the [ocr] extra (pytesseract) is not installed; install it with pip install -e ".[ocr]"; the model still reports what it reads on screen
PASS delivery: channels: panel; theme: coachhud-dark; panel top-right at 1456,24; panel theme follows the app; toast theme follows the app; overlay: frameless click-through window
PASS prompt: shipped default (<version>)
PASS language: English (en) from interface language (app.language); interface: en
WARN search: needs setup: only keyless engines are configured, and they answer a bot challenge instead of results: set search.searxng_url or a keyed provider; asks continue without search
PASS memory: backend sqlite at .../memory.db, 0 entries, 0.0 KB, top 5 at >= 0.20, local hashing (256 dimensions); collections global, game; autocapture on; ttl 30 d
PASS learning: nothing learned yet for default; a correction is stored in .../learning.db; carry at most 12 per request
SKIP mcp: disabled: MCP is opt-in
doctor: 12 PASS, 5 WARN, 0 FAIL, 4 SKIP
```

Leggilo come una promessa: `PASS` è osservato, `WARN` è degradato ma utilizzabile,
`SKIP` è un sottosistema che non fa parte di questa build o è disattivato, `FAIL`
è l'unico stato che fa uscire il comando con codice diverso da zero.

`--self-test` è l'altra metà: esegue controlli deterministici e headless della
configurazione, del provider echo, del grabber fake e del modello del selettore,
così una build pacchettizzata può dimostrare di essere sana senza display e senza
chiavi.

## Configurare l'app

Tutto ha un default; il file deve contenere solo le chiavi che cambi. Creane uno
con un comando invece di scriverlo a mano:

```sh
coachhud --set app.language=it
coachhud --set provider.max_tokens=900
coachhud --dump-config          # stampa la configurazione effettiva completa
```

`--set` valida prima di scrivere, scrive in modo atomico e rifiuta i refusi: una
chiave sconosciuta è un errore, non un no-op silenzioso. Aggiungi `--dump-config`
(o `--dump-theme`) allo stesso comando per vedere l'albero appena scritto. Vedi
[Configurazione](configuration/index.md) per formato e profili, e il
[riferimento dello schema](configuration/reference.md) per ogni chiave.

## Puntalo a un modello

I provider sono file di dati in `coachhud/catalog/providers/`, raggruppati in
quattro famiglie di richiesta. Questa build include:

| Id provider | Famiglia | Vision | Note |
| --- | --- | --- | --- |
| `echo` | echo | no | Offline, deterministico, default di fabbrica |
| `openai` | openai_compatible | sì | Bearer token, `/chat/completions` |
| `anthropic` | anthropic | sì | Messages API, system prompt come campo |
| `gemini` | gemini | sì | `:generateContent`, parti immagine inline |
| `bedrock` | bedrock | sì | InvokeModel firmato con AWS SigV4 |
| `litellm-hybrid` | openai_compatible | sì | Il gateway usato per i controlli live |

```toml
[provider]
id = "litellm-hybrid"
model = "hybrid-model"
base_url = "http://<litellm-host>:4000/v1"
api_key_env = "COACH_API_KEY"
```

Tieni host e chiave reali fuori dal repository: mettili in un `config.local.toml` locale
al repository (ignorato da git) e passalo con `--config config.local.toml`, oppure
nell'ambiente, oppure nel keyring di sistema. Le chiavi vengono risolte in quest'ordine:
keyring, ambiente, e infine una chiave in chiaro nella configurazione solo se scegli
esplicitamente `provider.api_key_storage = "plaintext"`.

Poi chiedi alla macchina di dimostrarlo:

```sh
coachhud --doctor --live            # /v1/models, il modello, una completion minima
coachhud --doctor --live --vision   # più un frame sintetico, per provare le immagini
coachhud --doctor --live --vision --frame shot.png --expect "Path of Exile"   # il prompt reale del coach sul tuo screenshot
```

Senza chiave entrambi i comandi riportano `SKIP` ed escono con 0, così la CI e un
checkout pulito restano verdi mentre dicono comunque la verità.

## Cosa funziona oggi e cosa no

| Area | Oggi | Poi |
| --- | --- | --- |
| Finestra e pagine | la pagina Chiedi con l'anteprima agganciata, lo stato del coach e il suo pulsante di pausa, la riga per insegnare; 15 schermate di impostazioni; Cronologia, Appreso, registro | — |
| Primo avvio | procedura guidata in sette passi con l'informativa fair play, il modello locale predefinito, la cadenza e l'informativa sugli strumenti integrati | — |
| Temi | `coachhud-dark` e `high-contrast`, editor dei token con anteprima | — |
| Prompt | modificabile per profilo o globale, anteprima, diff, ripristino | — |
| Provider | 45 voci di catalogo, quattro famiglie di richiesta, chiavi nel keyring, endpoint modificabili | — |
| Cattura, consegna, trigger | backend reale e sintetico, cinque canali, protezioni | — |
| Ricerca e memoria | attive per default, ognuna con la sua scheda e test offline; MCP resta spento finché non lo configuri | — |
| Packaging | archivi onedir per Windows e Linux, verificati con `--self-test` | installer firmati |

Niente qui è dichiarato funzionante prima di funzionare: ogni pagina dice la stessa verità di
`--doctor`.
