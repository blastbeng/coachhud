# Per iniziare

Questa build contiene le **fondamenta, il nucleo della configurazione, il catalogo
provider e la cattura**: una vera interfaccia a riga di comando, un file di
configurazione validato, `--doctor`, `--self-test`, un provider `echo` offline, il
catalogo provider completo e la scelta della finestra con un backend di cattura
reale più quello sintetico `fake`. Il selettore grafico e l'overlay arrivano nei
milestone successivi, e questa pagina dice con onestà cosa puoi fare oggi.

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

## Primo avvio: controlla la macchina

```sh
coachhud --doctor
```

Output tipico su un checkout Linux pulito, prima che esista una configurazione:

```text
CoachHUD 0.1.0 doctor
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
| CLI, config, profili | utilizzabili | — |
| Provider | 4 famiglie, chiavi keyring/env/plaintext, doctor live | catalogo completo e interfaccia di scelta (M3) |
| `--doctor`, `--self-test` | utilizzabili | i controlli live crescono per milestone |
| Provider | `echo` + 4 famiglie, 5 voci di catalogo | catalogo completo di oltre 30 provider (M3) |
| Cattura | frame sintetici `fake` | backend reali e selettore (M4) |
| Overlay, toast, voce | configurabili, non disegnati | milestone della consegna (M5) |
| Ricerca, memoria, MCP | solo chiavi di configurazione | M8, M9, M10 |

Niente qui è dichiarato funzionante prima di funzionare: ogni pagina dice la
stessa verità di `--doctor`.
