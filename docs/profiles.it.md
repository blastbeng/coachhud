# Profili di gioco

Un profilo è uno strato di configurazione per un gioco: il nome, se è un gioco single-player o
online, la lingua delle risposte per quel gioco e — facoltativamente — il suo prompt di sistema.
Tutto il resto (provider, finestra allegata, canali, ricerca, memoria) resta condiviso, salvo
cambiarlo dopo aver cambiato profilo.

## Cosa contiene un profilo

| Chiave | Significato | Default |
| --- | --- | --- |
| `profiles.<name>.game` | il nome leggibile del gioco | vuoto, usa il nome del profilo |
| `profiles.<name>.answer_language` | la lingua in cui il modello scrive i consigli per questo gioco | vuoto, eredita `app.answer_language` |
| `profiles.<name>.context` | `singleplayer` o `online` | `singleplayer` |
| `profiles.<name>.prompt_override` | il prompt di sistema per questo gioco | vuoto, eredita lo strato globale |
| `profiles.<name>.prompt_override_version` | la versione che l'ha salvato | impostata automaticamente |
| `profiles.<name>.coach` | sovrascritture sparse di ritmo e limiti del coaching per questo gioco | vuoto, eredita `[coach]` |
| `profiles.<name>.tts` | sovrascritture sparse di voce e ritmo di parlato per questo gioco | vuoto, eredita `[delivery]` |

```toml
active_profile = "default"

[profiles.default]
game = ""
answer_language = ""
context = "singleplayer"
prompt_override = ""
prompt_override_version = ""

[profiles.arpg]
game = "Sample ARPG"
answer_language = "it"   # vuoto eredita app.answer_language
context = "online"
prompt_override = ""   # impostalo con --prompt-set --prompt-target profile
```

Puoi crearne o modificarne uno da riga di comando — il profilo viene creato al primo uso:

```sh
coachhud --set profiles.arpg.game="Sample ARPG"
coachhud --set profiles.arpg.answer_language=it
coachhud --set profiles.arpg.context=online
coachhud --profile arpg --ask "cosa faccio?"
```

`coachhud --profiles` li elenca con il gioco, il contesto di gioco, la lingua delle risposte quando un
profilo la sovrascrive, le eventuali sovrascritture di coaching o voce e il namespace di conoscenza che
ognuno possiede (`game:<id>`), e segna quello attivo. `coachhud --profiles rename <vecchio> <nuovo>`
è il modo supportato per rinominarne uno da terminale:

```sh
coachhud --profiles rename arpg arpg-season-2
```

Scrive la nuova chiave nel file e sposta memoria e fatti imparati del profilo sul nuovo id nello
stesso passaggio, perché il namespace *è* l'id del profilo. Modificare `[profiles.*]` a mano o usare
`--set` rinomina la chiave e lascia la conoscenza su un id che nessuno legge più: è per questo che il
comando esiste, e la schermata Profili fa lo stesso spostamento.

## La schermata Profili

Impostazioni → Profili è lo stesso strato sottile, con i widget al posto dell'editor di testo.
Elenca ogni profilo con il nome del gioco, il flag `context` e quale è attivo, e può:

- creare un profilo da un nome (`a-z`, `0-9`, `-`, `_`; il nome del gioco è facoltativo e segue il
  nome finché non lo cambi);
- rinominarne uno (il profilo `default` non si può rinominare — è il fallback in cui finisce ogni
  nome sconosciuto). La rinomina sposta memoria e fatti imparati del profilo sulla nuova chiave con
  una riga nel log, perché il namespace del gioco *è* l'id del profilo: vedi
  [Memoria](memory/index.md) e [Apprendimento](learning/index.md);
- rimuoverne uno (il profilo `default` e quello attivo non si possono rimuovere; eliminare un
  altro profilo non cambia mai cosa viene catturato);
- impostare `context` a `singleplayer` o `online` — scegliere `online` chiede prima conferma e
  solo dopo cambia il flag e mostra l'avviso;
- impostare la lingua delle risposte del profilo selezionato (`profiles.<name>.answer_language`),
  lasciando il campo vuoto per ereditare la `app.answer_language` globale;
- cambiare il profilo attivo, salvando prima la pagina corrente così le modifiche non salvate non
  vanno perse.

Anche il piè di pagina della finestra principale ha un selettore di profilo accanto allo stato:
scegliere un profilo segue lo stesso percorso salva-poi-cambia, quindi cambiare profilo non è mai
una modifica silenziosa del file. Passare a un profilo `online` dal piè di pagina chiede la stessa
conferma della schermata.

## Il flag `context`

`context` è un'impostazione di fair play, non un'etichetta:

- `singleplayer` — **il default**. Il loop del coach guarda la finestra e dà consigli, perché non
  c'è nessun altro nel gioco che possa trarne vantaggio.
- `online` — lo stesso loop è attivo e l'app mostra l'avviso: continua a leggere lo schermo
  durante una partita live. Non gioca mai al posto tuo, e le condizioni del gioco restano una tua
  responsabilità.

Cambiare il flag non disattiva mai la possibilità di chiedere e non cambia cosa viene catturato:
la pipeline è la stessa. Toglie solo la funzione che giocherebbe al posto tuo in background.

## Lingua delle risposte per profilo

Anche la lingua delle risposte può seguire il profilo di gioco oltre alla configurazione condivisa.
La risoluzione è una sola catena: `profiles.<name>.answer_language`, poi `app.answer_language`, poi
la lingua dell'interfaccia quando entrambe sono vuote. Un puzzle può quindi essere seguito in
italiano e uno sparatutto in russo dalla stessa finestra, con un'unica interfaccia e un unico
provider.

```sh
coachhud --set profiles.arpg.answer_language=it
```

Come il campo globale è testo libero — un codice (`it`, `ru-RU`) o un nome di lingua — e cambia
cosa scrive il modello senza toccare la lingua dell'interfaccia. L'istruzione `{{language}}` del
prompt, la domanda una-tantum di contraddizione, la scelta della voce TTS e l'esempio parlato
leggono la stessa catena, così voce e parole restano nella stessa lingua. Modificala dalla
schermata Profili o dal terminale; vedi [Lingue](i18n/index.md). Quando il profilo attivo la
sovrascrive, la schermata Lingue mostra una nota con il profilo e la lingua con cui risponde, e
`coachhud --doctor` stampa la lingua risolta con lo strato che l'ha scelta.

## Prompt per profilo

Lo strato del prompt si risolve così: personalizzazione del profilo, personalizzazione globale,
predefinito distribuito. `coachhud --prompt` stampa quale è in uso e `coachhud --prompt-diff`
mostra come differisce dal predefinito. Vedi la [pagina del prompt](prompt/index.md).

Una personalizzazione salvata da una versione precedente non viene mai sovrascritta quando una
nuova versione distribuisce un predefinito diverso: l'app scrive *default aggiornato* e ti lascia
rivedere il diff.

## Ritmo di coaching per profilo

Ogni profilo può sovrascrivere ritmo e limiti del coaching senza toccare i valori globali di
`[coach]`. La tabella è sparsa: una chiave assente eredita il valore globale, e `--dump-config`
stampa solo le chiavi davvero sovrascritte. Un puzzle e uno sparatutto possono quindi avere due ritmi
diversi con un'unica configurazione di provider, finestra e canali.

```toml
[profiles.arpg.coach]
tick_interval_s = 2
advice_min_gap_s = 30
advice_per_minute = 8
```

Le chiavi sovrascrivibili sono `tick_interval_s`, `change_threshold`, `debounce_ticks`, `advice_min_gap_s`,
`advice_per_minute`, `advice_per_hour`, `frames_per_minute`, `fingerprint_ttl_s`, `warmup_frames`,
`stuck_after_s`, `observation_window`, `ask_min_interval_s`, `max_asks` e `stop_on_error`.
`coach.enabled`, l'elenco delle pause, le scorciatoie, `coach.session_persist` e `coach.learning`
restano globali: descrivono il coach stesso, non un gioco.

Impostane una da riga di comando con il percorso completo della chiave, o dalla pagina Coaching
della finestra:

```sh
coachhud --set profiles.arpg.coach.tick_interval_s=2
```

## Voce e ritmo per profilo

Anche la voce e il ritmo di parlato possono seguire il profilo, perché il TTS è il percorso per
ipovedenti e la voce su cui un giocatore fa affidamento non dovrebbe andare riscelta a ogni cambio
di gioco. La tabella è sparsa e ha due chiavi, `voice` e `rate` (0.5–2.0):

```toml
[profiles.arpg.tts]
voice = "nova"
rate = 1.3
```

La voce del profilo vince sulla mappa delle voci per lingua, e il ritmo del profilo vince su
`delivery.tts_rate`; una chiave assente continua a ereditare il valore globale. Modificale dalla
pagina *Voce* (ogni riga è una casella: spunta per sovrascrivere, togli la spunta per ereditare) o
dal terminale:

```sh
coachhud --set profiles.arpg.tts.voice=nova
coachhud --set profiles.arpg.tts.rate=1.3
```

Vedi [Voce e parlato](tts/index.md) per la catena di fallback e per cosa si aspetta ogni backend
da un id.

## Note

- I profili non contengono chiavi: le credenziali stanno nel keyring del sistema o
  nell'ambiente, condivise da tutti i profili.
- Anche la finestra allegata è condivisa. Se due giochi richiedono due finestre diverse,
  ri-allegala con il picker dopo aver cambiato profilo — l'app non indovina mai quale finestra
  intendi.
- Nulla in un profilo può riattivare una funzione vietata: i limiti del fair play sono imposti
  dal codice e dal gate di hygiene, non dalla configurazione.
