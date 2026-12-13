# Profili di gioco

Un profilo è uno strato di configurazione per un gioco: il nome, se è un gioco single-player o
online e — facoltativamente — il suo prompt di sistema. Tutto il resto (provider, finestra
allegata, canali, ricerca, memoria) resta condiviso, salvo cambiarlo dopo aver cambiato profilo.

## Cosa contiene un profilo

| Chiave | Significato | Default |
| --- | --- | --- |
| `profiles.<name>.game` | il nome leggibile del gioco | vuoto, usa il nome del profilo |
| `profiles.<name>.context` | `singleplayer` o `online` | `singleplayer` |
| `profiles.<name>.prompt_override` | il prompt di sistema per questo gioco | vuoto, eredita lo strato globale |
| `profiles.<name>.prompt_override_version` | la versione che l'ha salvato | impostata automaticamente |

```toml
active_profile = "default"

[profiles.default]
game = ""
context = "singleplayer"
prompt_override = ""
prompt_override_version = ""

[profiles.arpg]
game = "Sample ARPG"
context = "online"
prompt_override = ""   # impostalo con --prompt-set --prompt-target profile
```

Puoi crearne o modificarne uno da riga di comando — il profilo viene creato al primo uso:

```sh
coachhud --set profiles.arpg.game="Sample ARPG"
coachhud --set profiles.arpg.context=online
coachhud --profile arpg --ask "cosa faccio?"
```

## Il flag `context`

`context` è un'impostazione di fair play, non un'etichetta:

- `singleplayer` — **il default**. La modalità continua è disponibile, perché non c'è nessun
  altro nel gioco che possa trarne vantaggio.
- `online` — la modalità continua è forzata **spenta** e l'app mostra l'avviso: richiedere a
  intervalli in un gioco competitivo è il tipo di automazione che CoachHUD non fa. Puoi comunque
  chiedere quando vuoi, con il pulsante, la hotkey opzionale o `--ask`.

Cambiare il flag non disattiva mai la possibilità di chiedere e non cambia cosa viene catturato:
la pipeline è la stessa. Toglie solo la funzione che giocherebbe al posto tuo in background.

## Prompt per profilo

Lo strato del prompt si risolve così: personalizzazione del profilo, personalizzazione globale,
predefinito distribuito. `coachhud --prompt` stampa quale è in uso e `coachhud --prompt-diff`
mostra come differisce dal predefinito. Vedi la [pagina del prompt](prompt/index.md).

Una personalizzazione salvata da una versione precedente non viene mai sovrascritta quando una
nuova versione distribuisce un predefinito diverso: l'app scrive *default aggiornato* e ti lascia
rivedere il diff.

## Note

- I profili non contengono chiavi: le credenziali stanno nel keyring del sistema o
  nell'ambiente, condivise da tutti i profili.
- Anche la finestra allegata è condivisa. Se due giochi richiedono due finestre diverse,
  ri-allegala con il picker dopo aver cambiato profilo — l'app non indovina mai quale finestra
  intendi.
- Nulla in un profilo può riattivare una funzione vietata: i limiti del fair play sono imposti
  dal codice e dal gate di hygiene, non dalla configurazione.
