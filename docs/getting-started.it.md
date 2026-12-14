# Per iniziare

CoachHUD è una finestra sola: scegli la finestra che vuoi fargli leggere, fai una domanda, leggi
la risposta. Questa pagina ti porta da un checkout pulito alla prima risposta e dice cosa funziona
oggi.

## Apri l'app

```sh
coachhud            # la finestra dell'applicazione, e la procedura guidata al primo avvio
coachhud --doctor   # il resoconto della macchina, senza display
```

Il primo avvio passa per sei passi e non scrive nulla finché non li hai conclusi:

1. **Benvenuto** — lingua dell'interfaccia e delle risposte, e l'informativa fair play. La
   procedura non prosegue finché l'informativa non è accettata; l'accettazione viene registrata una
   volta sola (`app.fair_play_ack`).
2. **Provider** — una riga per voce di catalogo, con il tier e un avviso sul tier C.
3. **Chiave** — campo mascherato, *Prova connessione* e il nome della variabile d'ambiente che ha
   la precedenza quando è impostata. La chiave va nel keyring di sistema, mai nel file di
   configurazione.
4. **Finestra** — le finestre agganciabili, aggiornate su richiesta.
5. **Consegna** — almeno un canale: pannello overlay, toast, voce, cronologia, appunti.
6. **Sottosistemi opzionali** — ricerca web, memoria e strumenti MCP, tutti spenti per default e
   saltati in modalità sicura.

La finestra si apre sulla superficie di tutti i giorni: la finestra agganciata con anteprima dal
vivo e stato, una casella per la domanda, un pulsante **Ask now**, i tre interruttori validi per la
prossima domanda (ricerca, memoria, strumenti) e l'ultima risposta come pagina iniziale. Dietro ci
sono dodici pagine di impostazioni — **Modello**, **Finestra**, **Overlay**, **Popup**, **Voce**,
**Ricerca**, **Memoria**, **Strumenti**, **Prompt**, **Comandi**, **Tema**, **Avanzate**.
**Salva** scrive la configurazione; niente viene scritto alle tue spalle. La hotkey opzionale è un
acceleratore, mai un requisito.

## La pagina Modello: endpoint, modello, chiave

![La pagina Modello: l'elenco del catalogo e la scheda di connessione con endpoint, modello e chiave](assets/screenshots/app-model-tab.png)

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

- Windows 10/11, oppure Linux con sessione X11 (Wayland non è supportato per la
  cattura e l'app lo dirà chiaramente).
- Python 3.12 o superiore quando esegui dai sorgenti. La build pacchettizzata
  include il proprio interprete.

## Dai sorgenti

```sh
git clone https://github.com/blastbeng/coachhud
cd coachhud
scripts/dev-env.sh            # Windows: pwsh scripts/dev-env.ps1
```

`dev-env.sh` crea **un solo** ambiente virtuale in `.venv` e vi installa il
progetto con le dipendenze di sviluppo. Niente viene installato globalmente, mai.
Usa l'ambiente tramite `make` o direttamente:

```sh
make check                    # tutti i gate: lint, test, self-test, doctor, docs
.venv/bin/python -m coachhud --version
.venv/bin/python -m coachhud --self-test
```

Su Windows la stessa catena è `pwsh scripts/check.ps1`.

Per produrre l'albero autosufficiente invece di eseguire dai sorgenti, vedi
[compilare i binari](building.md): `scripts/build-linux.sh` e `scripts/build-exe.ps1` lo
costruiscono nello stesso `.venv` e verificano il risultato con `--self-test`.

## Controlla la macchina

```sh
coachhud --doctor
```

Output tipico su un checkout Linux pulito, prima che esista una configurazione:

```text
CoachHUD 1.0.0 doctor
PASS python: 3.13.5 on Linux x86_64
PASS runtime: source checkout in .../.venv
WARN config: no file at ~/.config/coachhud/config.toml: built-in defaults are in use
PASS config dir: ~/.config/coachhud
PASS data dir: ~/.local/share/coachhud
WARN keyring: no OS keyring backend available; keys fall back to the environment variable
PASS provider: echo/echo-1 — offline, no key required
SKIP capture: mss unavailable: no X11 display (DISPLAY is unset): headless session
SKIP windows: x11: no X11 display (DISPLAY is unset): headless session
PASS delivery: channels: panel
SKIP search: disabled
SKIP memory: disabled
SKIP mcp: disabled
doctor: 6 PASS, 2 WARN, 0 FAIL, 5 SKIP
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
chiave sconosciuta è un errore, non un no-op silenzioso. Vedi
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

Tieni host e chiave reali fuori dal repository: mettili in `config.local.toml`
(ignorato da git), nell'ambiente o nel keyring di sistema. Le chiavi vengono
risolte in quest'ordine: keyring, ambiente, e infine una chiave in chiaro nella
configurazione solo se scegli esplicitamente
`provider.api_key_storage = "plaintext"`.

Poi chiedi alla macchina di dimostrarlo:

```sh
coachhud --doctor --live            # /v1/models, il modello, una completion minima
coachhud --doctor --live --vision   # più un frame sintetico, per provare le immagini
```

Senza chiave entrambi i comandi riportano `SKIP` ed escono con 0, così la CI e un
checkout pulito restano verdi mentre dicono comunque la verità.

## Cosa funziona oggi e cosa no

| Area | Oggi | Poi |
| --- | --- | --- |
| Finestra e pagine | la pagina Chiedi, le pagine di impostazioni, Chiedi ora, gli interruttori, l'anteprima | — |
| Primo avvio | procedura in sei passi con l'informativa fair play | — |
| Temi | `visual-studio-dark` e `high-contrast`, editor dei token con anteprima | — |
| Prompt | modificabile per profilo o globale, anteprima, diff, ripristino | — |
| Provider | oltre 30 voci di catalogo, quattro famiglie di richiesta, chiavi nel keyring | — |
| Cattura, consegna, trigger | backend reale e sintetico, quattro canali, protezioni | — |
| Ricerca, memoria, MCP | opt-in, ognuna con la sua scheda e test offline | — |
| Packaging | `python -m coachhud` dal venv | installer firmati (M12) |

Niente qui è dichiarato funzionante prima di funzionare: ogni pagina dice la stessa verità di
`--doctor`.
