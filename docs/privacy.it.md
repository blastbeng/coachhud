# Privacy

CoachHUD non ha telemetria, analitiche, account o crash reporting. Tutto ciò che conserva resta
sulla tua macchina, tranne la richiesta che fai esplicitamente al provider che hai configurato.

## Cosa esce dalla tua macchina, e quando

| Destinazione | Cosa viene inviato | Quando |
| --- | --- | --- |
| Il provider LLM selezionato | La tua domanda, lo screenshot della finestra agganciata, i blocchi di contesto che hai abilitato | Ogni richiesta |
| Il backend di ricerca configurato (SearXNG o un motore con chiave) | Solo il testo della query — mai lo screenshot | Solo con la ricerca attiva per quella richiesta |
| L'endpoint di sintesi del provider, quando `delivery.tts_backend = "openai"` | Il testo parlato della risposta — mai lo screenshot | Ogni risposta che la voce legge, e ogni esempio che provi |
| Un server Chroma che hai configurato | Testo di memoria che hai scelto di salvare, con backend Chroma | Solo con il backend Chroma |
| I server MCP che hai abilitato | Il nome del tool e gli argomenti richiesti dal modello | Solo quando la policy del tool consente la chiamata |

La voce è locale con `delivery.tts_backend = "system"` — il motore di sintesi del sistema
operativo — e solo il motore `openai` manda fuori il testo della risposta; è il compromesso
che [Voce e parlato](tts/index.it.md) sconsiglia per la privacy.

Nessun'altra destinazione viene contattata. L'app non chiama casa, non controlla aggiornamenti e non
segnala crash. `--doctor --live` contatta un provider o un backend solo quando glielo chiedi, e
`SKIP` significa che non ha contattato nulla.

## Cosa viene conservato localmente

| Dato | Windows | Linux |
| --- | --- | --- |
| Configurazione | `%APPDATA%\coachhud\config.toml` | `~/.config/coachhud/config.toml` |
| Database di memoria | `%LOCALAPPDATA%\coachhud\memory.db` | `~/.local/share/coachhud/memory.db` |
| Log di richieste e MCP (JSONL) | `%LOCALAPPDATA%\coachhud\logs\` | `~/.local/share/coachhud/logs/` |
| Cronologia ed esportazioni | `%LOCALAPPDATA%\coachhud\` | `~/.local/share/coachhud/` |

- Le **chiavi API vanno nel keyring di sistema** (Credential Manager su Windows, Secret Service su
  Linux). Una chiave in chiaro nella configurazione locale è possibile solo se lo scegli tu, con un
  avviso.
- Gli **screenshot non vengono mai scritti su disco**, a meno che tu non avvii l'app con
  `--debug-capture`. In condizioni normali un frame esiste in memoria per la durata della richiesta.
- **Puoi mascherare parti del frame.** `capture.redaction` copre dei rettangoli (una chat in
  overlay, una webcam, un name tag) prima che anteprima, rilevatore di cambi e richiesta vedano il
  frame, quindi i pixel mascherati sono gli unici che esistono in memoria e gli unici che il modello
  può ricevere. Si disegnano col mouse nella pagina *Cattura*: trascina un rettangolo sull'ultimo
  frame, lui lo elenca e lo salva come frazioni della finestra, così sopravvive a un
  ridimensionamento. `--doctor` stampa quante regioni sono attive e quante voci configurate sono
  state ignorate.
- La **memoria conserva solo testo**, mai immagini e mai frame grezzi. Il contenuto è deduplicato
  per hash e passa dalla redazione prima dell'inserimento.
- I **log sono redatti a runtime** prima che una riga sia scritta: pattern di chiavi API, indirizzi
  e-mail, IP privati, hostname interni e percorsi utente assoluti vengono rimossi. La stessa
  redazione gira sulla cronologia delle risposte, perché una risposta cita ciò che lo schermo
  mostrava e un HUD, una chat o un risultato web possono contenere uno di quei valori.

## Redazione

La stessa redazione gira prima delle scritture in memoria, nei log e su ogni risposta aggiunta alla
cronologia: pattern di chiavi dei
provider (compreso `HF_TOKEN` di HuggingFace, che il downloader dei modelli legge dall'ambiente),
indirizzi e-mail, intervalli IPv4/IPv6 privati, hostname interni, percorsi home assoluti (compreso
`/root`) e il valore di ogni assegnazione il cui nome dice che è un segreto (`api_key=…`,
`"auth_token": "…"`). La redazione è una rete di sicurezza, non una garanzia che un testo libero
scritto da te non contenga dettagli sensibili — non mettere segreti in una domanda o in una voce di
memoria.

## Controlli della memoria

La scheda **Memoria** mostra l'interruttore principale, i toggle per collezione, l'indicatore di
dimensione, una vista di ricerca e modifica, elimina e elimina-tutto, ed export/import JSON.
`forget` rimuove le voci; cancellare il file del database azzera l'archivio. La memoria non lascia
mai la macchina come dato archiviato: diventa testo di prompt solo quando viene richiamata in una
richiesta, e solo verso il provider che hai selezionato.

## Condivisione e backup

Configurazione, esportazioni di memoria e cronologia sono file di testo. Possono contenere domande,
risposte e testo memorizzato — redatti, ma pur sempre le tue parole e i tuoi giochi — quindi
trattali come un salvataggio: condividi solo ciò che intendi condividere. Una configurazione esportata non include mai una chiave conservata nel keyring; una
chiave in chiaro, se l'hai scelta, è nel file ed è tua responsabilità.

## Terze parti

Provider, backend di ricerca, server Chroma e server MCP sono servizi o programmi che scegli tu. I
loro termini sulla privacy si applicano a ciò che viene inviato loro. CoachHUD non fa da proxy, non
registra e non conserva copia di quelle richieste oltre al log locale redatto descritto sopra.

## Fair play

Privacy e fair play sono legati: l'app legge solo il tuo schermo e il testo di clipboard che hai
copiato tu, su richiesta esplicita. Non c'è monitoraggio in background, cattura di pacchetti o
ispezione del processo di gioco. Vedi [Fair play](fair-play.md).
