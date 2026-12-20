# Strumenti MCP

CoachHUD può fare da client di un server [MCP](https://modelcontextprotocol.io) che già usi: il
modello chiede uno strumento, CoachHUD lo chiama, e il risultato torna come **dato**, mai come
istruzione. MCP è **disattivato per default**, ogni server si aggiunge **disabilitato** e ogni
strumento parte da `ask`.

Un server MCP è codice di terze parti che gira con i tuoi privilegi. CoachHUD non spedisce
nessun server e non può garantire per uno, quindi il client è costruito perché un server
sbagliato non diventi un modo per toccare il gioco.

## Cosa succede in una richiesta

```
mcp.enabled e "tools" attivo per questa domanda
  -> i server abilitati vengono scoperti (tools/list), risultato in cache
  -> la denylist fair-play scarta ciò che sembra input o controllo di processo
  -> l'allowlist, la lista exclude e una regola `deny` scartano il resto
  -> gli strumenti rimasti vengono offerti al modello, accanto a `web_search`
  -> il modello ne chiede uno -> policy -> approvazione -> budget -> timeout -> chiamata
  -> l'output è troncato e avvolto in <<<UNTRUSTED source=mcp-<server>>>
  -> una riga JSONL redatta in mcp-calls.jsonl
```

Uno strumento non riceve mai lo screenshot, e un suo output non viene mai mostrato come contenuto
cliccabile nell'overlay. Una chiamata parte solo dal ragionamento del modello sulla tua domanda,
non perché una pagina, uno screenshot o un altro output l'ha chiesto.

## Configurazione

Al primo avvio il passo **Strumenti** della configurazione offre **Aggiungi un server MCP**:
l'id, il trasporto, comando e argomenti oppure l'URL, la spunta di abilitazione e il pulsante
**Prova connessione**, che completa l'handshake prima di salvare il server. Un server aggiunto lì
viene salvato disabilitato, come ovunque, e la schermata delle impostazioni qui sotto è dove in
seguito lo modifichi, lo provi o lo rimuovi.

I server stanno in `mcp.servers`, una tabella `[[mcp.servers]]` ciascuno. Per i segreti usa
`${NAME}` invece di scriverli nel file:

```toml
[mcp]
enabled = true

# Un server stdio locale
[[mcp.servers]]
id = "local"
label = "Local notes"
transport = "stdio"
command = "python"
args = ["-m", "my_mcp_server", "--db", "${HOME}/notes.db"]
startup = "on_demand"
timeout_s = 30
enabled = true

[mcp.servers.tools.echo]
policy = "auto"

[mcp.servers.tools.store_note]
policy = "ask"
note = "scrive nel mio database di note locale"

# Un server HTTP streamable
[[mcp.servers]]
id = "gateway"
transport = "http"
url = "http://<mcp-gateway-url>:8080/mcp"
headers = { Authorization = "Bearer ${MCP_TOKEN}" }
enabled = false
```

`transport` è `stdio`, `http` (streamable HTTP) o `sse`. Un server stdio richiede `command`; uno
HTTP/SSE richiede un URL `http(s)://`. `startup = "manual"` significa che l'app non lo avvia mai
su richiesta: lo fai dalla scheda MCP o con `coachhud --mcp test <id>`.

Un server stdio viene avviato attraverso l'unico chokepoint di processo di CoachHUD, e può
partire solo un comando presente nella tabella `[[mcp.servers]]` validata; nessun altro percorso
del codice avvia un processo figlio.

`headers` è anche il modo in cui funziona l'autenticazione HTTP/SSE: scrivi l'header che il tuo
server si aspetta (`Authorization = "Bearer ${MCP_TOKEN}"`, o un header per la API key) e
`${NAME}` viene espanso dall'ambiente all'avvio della sessione, così il segreto non finisce mai
nel file di configurazione. Non c'è una chiave `auth` separata; una variabile d'ambiente mancante
lascia il segnaposto `${NAME}` letterale, così l'errore del server nomina ciò che manca.

## La matrice degli strumenti

Ogni strumento scoperto è elencato con la descrizione, se sembra sola lettura o mutante, e una
policy:

| Policy | Significato |
| --- | --- |
| `auto` | viene eseguito senza chiedere, sempre entro i guardrail |
| `ask` | il default: la chiamata richiede la tua approvazione, altrimenti viene rifiutata |
| `deny` | mai offerto al modello |

Uno strumento senza hint di sola lettura conta come **mutante**, e uno strumento mutante non può
essere messo su `auto` senza una finestra di conferma. La stessa tabella tiene gli override di
`description` e `note` per strumento (aggiunti alla dichiarazione che vede il modello), un
override `read_only` e un `max_output_chars` per strumento.

Altri due interruttori restringono cosa viene offerto:

- `allowlist_mode = true` — si offrono solo gli strumenti elencati sotto `[mcp.servers.tools]`.
- `exclude = ["tool_a", "tool_b"]` — vengono sempre scartati.

## Fair play: la denylist

Alcuni strumenti non si possono abilitare affatto. Il nome e i nomi delle proprietà dello schema
JSON vengono confrontati con la policy fair-play; una corrispondenza viene rifiutata qualunque
cosa dica la configurazione, e la schermata mostra la riga come `denied` con la policy fissata su
`deny`. I pattern coprono sintesi di input e gioco automatizzato (`send_input`, `send_key`,
`key_press`, `keystroke`, `keyboard`, `mouse`, `click`, `inject`, `autopilot`, `macro`,
`gamepad`, `virtual_key`), accesso a processi e memoria (`memory_read`, `read_memory`,
`process_*`) e controllo dello schermo (`window_*`, `screen_control`), più alcuni nomi riservati
che sono i punti di ingresso dell'input del sistema operativo stesso.

Esiste perché il prodotto è un secondo monitor con un modello linguistico dietro: un server MCP
non deve mai diventare la via per cui l'input arriva a un gioco. Vedi [Fair play](../fair-play.md).

## Guardrail

| Chiave | Default | Cosa limita |
| --- | --- | --- |
| `mcp.max_tool_iterations` | `3` | giri di strumenti per richiesta, massimo 8 |
| `mcp.max_calls_per_hour` | `60` | chiamate per ora scorrevole, tutti i server insieme |
| `mcp.call_timeout_s` | `30` | una chiamata; un timeout fa fallire la chiamata, non l'app |
| `mcp.output_char_cap` | `4000` | caratteri tenuti da un output |

Il timeout effettivo di una chiamata è il minore tra `mcp.call_timeout_s` e il `timeout_s` del
server: il limite globale è un tetto rigido e un server può solo chiedere meno. Un output più lungo
del limite viene troncato con un avviso visibile che dice quanti caratteri
c'erano e quanti sono stati tenuti. Un server che fallisce o va in timeout viene riportato come
nota sulla risposta: al modello viene detto che lo strumento ha fallito e risponde con ciò che ha.

## Schermata delle impostazioni

La scheda MCP è un editor vero, non una casella JSON: elenco dei server con badge di stato
(`running`, `stopped`, `error`), aggiungi/duplica/rimuovi, pulsante "test connessione", campi
specifici per trasporto con validazione inline, interruttore di abilitazione, modalità di avvio e
timeout, la matrice degli strumenti con il selettore di policy e i guardrail globali.

"Test connessione" e "Carica strumenti" passano dallo stesso manager che usano le risposte: la
sessione avviata da un test è quella che riusa la chiamata successiva, non una seconda copia dello
stesso server. Salvare la schermata rilegge la tabella dei server di quel manager, così la tabella
appena scritta è quella che risolve la richiesta successiva, senza riavviare l'app. Aprire la
schermata non avvia nulla: solo i due pulsanti lo fanno.

## Riga di comando

```sh
coachhud --mcp list                 # server configurati, trasporto, stato
coachhud --mcp tools local          # strumenti di un server con la loro policy
coachhud --mcp test local           # avvia, handshake, elenca gli strumenti, ferma
coachhud --doctor                   # offline: server, guardrail, strumenti negati
coachhud --doctor --live --mcp      # handshake di ogni server abilitato
```

`--mcp tools` e `--mcp test` prendono l'id del server come parola successiva (`--mcp tools local`),
oppure con `--mcp-server local`. `--doctor --live --mcp` è
l'unico controllo che avvia un server reale dal doctor, e riporta `SKIP` con uscita 0 quando MCP
è spento o nessun server è abilitato.

## Log

Ogni chiamata aggiunge una riga a `mcp-calls.jsonl` nella cartella dei log: ora, server,
strumento, policy, stato (`ok`, `error`, `timeout`, `denied`), le **chiavi** degli argomenti con
un breve digest — mai i valori — la durata, la dimensione del risultato e se è stato troncato.
L'intero record passa comunque dalla redazione a runtime, quindi una chiave o un indirizzo
privato finito in un campo viene rimosso prima di essere scritto. Lo stesso file è una sorgente del
pannello **Registro** nell'app: scegli **Log delle chiamate MCP** in **Origine** per leggere lì le
chiamate più recenti, già redatte com'è stato scritto, e **Svuota** svuota solo la sorgente
selezionata.

## Approvare una chiamata

Uno strumento con policy `ask` non parte mai da solo. La richiesta si ferma e una finestra dice il
server, lo strumento e gli argomenti che sta per ricevere — redatti con le stesse regole del log e
troncati a 1200 caratteri — con `Esegui una volta` e `Non eseguire`, il secondo impostato come
predefinito, così un Invio di troppo è un rifiuto. Non esiste un "consenti sempre" nella finestra:
uno strumento che non deve più chiedere è una policy `auto` scelta nella matrice, con la conferma
che comporta.

La risposta appartiene alla richiesta che l'ha formulata: una chiamata alla volta, e una finestra
che nessuno apre è un rifiuto dopo due minuti invece di una richiesta appesa. Un tick di coaching
non è il tuo turno — può cercare sul web e leggere la memoria, e uno strumento che richiede
approvazione semplicemente non parte, quindi il consiglio viene prodotto senza e le note dicono
`mcp: <server>/<tool> needs your approval before it runs`. Nulla viene approvato al posto tuo
mentre il coach parla.

## Limiti e controlli manuali

- La scoperta resta in cache finché non la aggiorni; un riavvio la azzera.
- Lo screenshot non viene mai inviato a uno strumento o a un motore di ricerca.
- Uno strumento che chiede approvazione e non la ottiene viene rifiutato, e al modello viene detto.
- I controlli live su un gateway reale sono manuali: punta `url` a `<mcp-gateway-url>`, esegui
  `coachhud --mcp test <id>`, poi `coachhud --doctor --live --mcp`. CI e test unitari restano
  offline, sul server stdio finto in `tests/fixtures/fake_mcp_server.py`.
