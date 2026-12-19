# Configurazione

CoachHUD si configura con un solo file TOML. Ogni chiave ha un default, quindi il
file contiene solo ciò che decidi di cambiare, e le chiavi sconosciute vengono
rifiutate: un refuso fallisce in modo esplicito invece di essere ignorato.

## Dove vive il file

| Piattaforma | Configurazione | Dati, log, memoria |
| --- | --- | --- |
| Linux | `$XDG_CONFIG_HOME/coachhud/config.toml` (default `~/.config/coachhud/`) | `$XDG_DATA_HOME/coachhud` (default `~/.local/share/coachhud`) |
| Windows | `%APPDATA%\coachhud\config.toml` | `%LOCALAPPDATA%\coachhud` |

Precedenza, dalla più alta: `--config PATH`, poi `COACHHUD_CONFIG`, poi la
cartella della piattaforma. Un file assente non è un errore — stai semplicemente
usando i default, e `--doctor` lo dice con un `WARN`.

Due file diversi, da non confondere: la configurazione utente qui sopra è ciò che l'app
legge a ogni avvio, mentre un `config.local.toml` locale al repository (ignorato da git) è
un overlay di sviluppo solo per questa macchina. Indicalo esplicitamente con
`--config config.local.toml` (o `COACHHUD_CONFIG=config.local.toml`): non viene mai letto
in modo implicito e non è mai la fonte di verità per un utente.

## Ispezionare e modificare senza editor

```sh
coachhud --dump-config                  # configurazione effettiva completa in TOML
coachhud --set provider.max_tokens=900  # valida, poi scrive in modo atomico
coachhud --set delivery.channels='["panel", "toast"]'
coachhud --dump-config > my-config.toml
```

`--set` interpreta il valore come TOML quando possibile (`900` è un intero, `true`
un booleano, `["a", "b"]` una lista) e altrimenti come stringa semplice, così
`app.language=it` funziona senza virgolette. Il file viene scritto su un file
temporaneo e spostato in posizione: una scrittura interrotta non lascia mai una
configurazione a metà.

Qualche impostazione è ancora descritta in note vecchie con un nome che lo schema non ha mai
avuto. Il nome per ogni impostazione è uno, e il rifiuto dice quello vero invece di un semplice
"sezione sconosciuta": la lingua dell'interfaccia è `app.language`, il tema è `app.theme`,
l'uscita vocale è `delivery.tts_enabled` (on/off) insieme a `delivery.tts_backend`
(`system` o `openai`), le voci per lingua sono `delivery.tts_voices`, e il richiamo fa parte di
`memory.enabled` — cattura e richiamo sono le due metà di quell'unico interruttore. Un refuso
riceve la stessa risposta, con il nome della chiave che intendevi.

## Struttura

```toml
schema_version = 8
active_profile = "default"

[app]
language = "en"          # locale dell'interfaccia; quelle disponibili le elenca --i18n-status
safe_mode = false        # forza ricerca, memoria e MCP su off

[provider]
id = "echo"              # id del catalogo provider
model = "echo-1"
max_tokens = 700

[capture]
backend = "auto"         # auto | windows_capture | mss | wayland_portal | fake
max_width = 1920

[delivery]
channels = ["panel"]

[search]
enabled = true           # attiva per default; dice "needs setup" finché non c'è un provider

[memory]
enabled = true           # attiva per default, sqlite-vec locale

[mcp]
enabled = false          # spenta finché non configuri un server

[profiles.default]
game = ""
context = "singleplayer"  # singleplayer | online
```

Un server MCP è una tabella per server, aggiunta allo stesso file; parte disabilitato e la
configurazione esportata non scrive mai `servers = []`, quindi il blocco può seguire qualunque
altra sezione:

```toml
[mcp]
enabled = true

[[mcp.servers]]
id = "local"
transport = "stdio"
command = "mcp-server"
args = ["--stdio"]
enabled = true

[mcp.servers.tools.echo]
policy = "auto"
```

Il [riferimento](reference.md) elenca ogni chiave, tipo, default e intervallo: è
generato dallo schema, quindi non può divergere dal codice.

## Profili

Un profilo è un gioco. `active_profile` ne seleziona uno, `--profile NOME` lo
sovrascrive per una singola esecuzione, e un profilo si crea con un comando:

```sh
coachhud --set profiles.ranked.context=online
```

`context` è un interruttore di fair play:

- `singleplayer` (predefinito) — tutto l'opzionale è disponibile e il loop del
  coach è attivo.
- `online` — lo stesso loop è attivo, con un avviso che continua a leggere lo
  schermo durante una partita live. L'app non diventa più sicura da sola: legge
  comunque solo pixel, e i termini di servizio del gioco vengono comunque prima.

## Versione dello schema e migrazioni

`schema_version` registra la forma del file. Un file scritto da una release
precedente viene migrato al caricamento, un passo alla volta; un file scritto da
una release *successiva* viene rifiutato con un messaggio chiaro invece di essere
interpretato a metà. Tornare indietro con l'app non degrada mai la configurazione
in silenzio.

## Segreti

Le chiavi API non appartengono a questo file per impostazione predefinita.
L'ordine di ricerca è:

1. il keyring di sistema (`provider.api_key_storage = "keyring"`, il default),
2. la variabile d'ambiente indicata da `provider.api_key_env` (default
   `COACH_API_KEY`),
3. un valore in chiaro nella configurazione locale, solo se scegli esplicitamente
   `api_key_storage = "plaintext"` — l'app avverte del rischio.

Credenziali ed endpoint di test vanno nel `config.local.toml` locale al repository
(ignorato da git, da passare con `--config config.local.toml`) o nell'ambiente, mai nel
repository.

## Ricarica a caldo e validazione

Il loader valida l'intero albero a ogni caricamento e riporta tutti i problemi
insieme, ognuno con il proprio percorso puntato. La GUI ricarica il file quando
cambia su disco; niente viene applicato a metà. `coachhud --doctor` stampa il file
in uso, la sua versione di schema, il profilo attivo e il suo contesto di gioco:
uno screenshot del doctor racconta tutta la storia.

## Budget di sessione

`provider.budget_tokens_per_session` (default 200.000) e
`provider.budget_requests_per_session` (default `0`, illimitato) sono un limite netto,
non un avviso. Ogni richiesta inviata viene contata per id di provider, e raggiunto un
tetto la richiesta successiva viene rifiutata con un messaggio che nomina il tetto,
quanto ha speso la sessione e le due chiavi da alzare. `0` disattiva un tetto.

I contatori appartengono a una sessione — la finestra, un `--ask`, un giro dei trigger —
e ripartono da zero quando riparte l'app. Salvare un tetto nuovo lo applica subito e
conserva quanto la sessione ha già speso, quindi alzarlo fa passare la richiesta
successiva. La spesa compare nella riga di stato sotto la risposta e nella riga `budget`
di `coachhud --doctor`.
