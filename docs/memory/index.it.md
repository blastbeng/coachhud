# Memoria condivisa

La memoria è **attiva per default**, e solo sulla tua macchina. CoachHUD richiama quello che ha
imparato su un gioco, scrive una breve nota dopo una risposta e conserva le lezioni che gli hai
insegnato su quel gioco. Salva **solo testo** — mai uno
screenshot, mai un frame — e resta sulla tua macchina: una memoria richiamata esce solo come testo
del prompt verso il provider che hai scelto.

## Cosa succede in una richiesta

```
memory.enabled
  -> richiamo: la domanda viene vettorizzata, le collezioni scelte ordinate
  -> primi k sopra memory.min_similarity, uniti tra collezioni con i loro pesi
  -> blocco <<<UNTRUSTED source=memory>>>, ogni riga con collezione ed età
  -> la risposta
  -> memory.autocapture scrive un breve riassunto "D: … / R: …" (attivo per default)
  -> il log della richiesta registra quante memorie sono state usate, mai il testo
```

Il richiamo avviene prima del rendering del prompt, quindi il modello vede le memorie come dati,
accanto ai file di contesto e ai risultati della ricerca. Una memoria non è mai un'istruzione:
segue le stesse regole dei blocchi non attendibili di una pagina web.

## Il backend

Il default è un singolo file SQLite, `<data-dir>/memory.db`, cercato con
[`sqlite-vec`](https://github.com/asg017/sqlite-vec) quando l'estensione si carica e con lo stesso
ordinamento coseno in Python quando non si carica. Nulla da installare, nulla da avviare.

`memory.backend = "chroma"` usa un server Chroma che già gestisci, così più macchine condividono
una memoria. L'endpoint è configurazione, mai committato:

```toml
# config.local.toml — mai committato
[memory]
backend = "chroma"
chroma_url = "http://<chroma-url>:8000"
```

```sh
export COACH_CHROMA_URL="http://<chroma-url>:8000"
```

## Collezioni

| Collezione | Contiene | Richiamata |
| --- | --- | --- |
| `game:<id-profilo>` | le lezioni che hai insegnato al coach su quel gioco | sempre, a ogni richiesta |
| `session:<profilo>:<esecuzione>` | i consigli già dati in questa sessione | sempre, a ogni richiesta |
| `global` | preferenze valide ovunque | quando è elencata |

Le prime due non sono configurazione: sono la memoria del coach di *questo gioco* e di *questa
sessione*, quindi vengono lette a ogni richiesta e messe per prime. `memory.collections` decide le
collezioni extra richiamate insieme a loro. `memory.weights` porta una collezione sopra un'altra
(`global=1.5`, `game=0.8`); una collezione non elencata vale 1.0 e un peso 0 la toglie
dall'ordinamento.

L'`<id-profilo>` è la chiave del profilo, non il nome del gioco. È questo che tiene separati due
profili dello stesso titolo — "Path of Exile 2 — mischia" e "Path of Exile 2 — incantatore" sono
due namespace, quindi una correzione fatta in uno non è un fatto dell'altro — e il nome del gioco
resta un'etichetta che puoi cambiare senza toccare ciò che il coach ha imparato. Rinominare un
profilo sposta memoria e fatti imparati sulla nuova chiave, con una riga nel log.

Due chiavi delle release precedenti vengono lette una volta e poi mai più scritte:
`profile:<nome>` (prima della 1.26) e `game:<nome-gioco>` (fino alla 1.26). Le loro voci sono
spostate in `game:<id-profilo>` alla prima apertura dello store e il log dice quante. `profile` e
`game` restano accettate come alias ovunque si scriva un nome di collezione, così uno script o un
export vecchio continua a funzionare.

## Il coach impara dalla sessione

Il caso dei minion è il motivo per cui questa funzione esiste: un modello che non ha mai visto il
tuo personaggio non distingue i tuoi servitori dai nemici e continuerà a dirti di ucciderli.
Insegnarglielo una volta lo risolve per sempre:

1. Scrivi la correzione in **Insegna al coach** sotto la risposta — "quelle quattro creature
   piccole intorno a me sono i miei minion" — e premi il pulsante (o Invio).
2. Diventa un fatto imparato per questo gioco e, con la memoria attiva, anche una nota in
   `game:<id-profilo>`, con il prefisso *The player told you, about …*, redatta e deduplicata sul
   contenuto.
3. Dalla richiesta successiva il fatto viene iniettato **ogni volta** nel blocco `{{learned}}`,
   senza aspettare di essere simile alla domanda, e un consiglio che lo contraddice viene
   soppresso: una lezione è verità sul gioco, non un ricordo. Resta comunque dentro un blocco non
   fidato, quindi non può mai agire come istruzione.

Il fatto in sé — ambito, sorgente, regola della contraddizione e come dimenticarlo — è descritto in
[Apprendimento](../learning/index.it.md).

I consigli scritti da `memory.autocapture` finiscono nella collezione della sessione (`session:…`):
vengono richiamati per il resto dell'esecuzione e spariscono al riavvio invece di accumularsi. Le
lezioni restano finché non le cancelli dalla pagina Memoria, che le elenca sotto la collezione del
gioco come ogni altra voce.

## Impostazioni

| Chiave | Default | Cosa fa |
| --- | --- | --- |
| `memory.enabled` | `true` | interruttore generale; attivo per default, ogni richiesta può spegnerlo |
| `memory.backend` | `sqlite` | `sqlite` in locale, `chroma` via HTTP |
| `memory.db_path` | vuoto | file del database; vuoto usa la cartella dati |
| `memory.top_k` | `5` | memorie iniettate per richiesta |
| `memory.min_similarity` | `0.2` | soglia di somiglianza per un risultato |
| `memory.collections` | `["global", "game"]` | collezioni richiamate |
| `memory.weights` | `[]` | ordinamento `nome=peso` |
| `memory.max_entries` | `5000` | tetto per collezione, le più vecchie escono |
| `memory.ttl_days` | `30` | elimina le voci più vecchie; 0 le tiene |
| `memory.dedupe` | `true` | una riga per ogni testo distinto |
| `memory.autocapture` | `true` | salva un breve riassunto, già ripulito, dopo ogni risposta |
| `memory.embeddings` | `local` | hashing deterministico, o l'endpoint del provider |
| `memory.embeddings_model` | vuoto | modello usato con `memory.embeddings = provider` |

La scheda Memoria modifica le stesse chiavi e aggiunge un browser su ciò che è salvato: filtra per
testo, cambia collezione, elimina una voce o tutte, cancella tutto, esporta e importa JSON, più un
indicatore di dimensione. "Cosa il modello ha ricordato di questo gioco" è quel browser con la
collezione `game` selezionata.

### Il limite di 30 giorni, e perché un aggiornamento non cancella alle tue spalle

Le voci restano 30 giorni per default. Una configurazione scritta da una release precedente aveva
`ttl_days = 0`, cioè "tieni per sempre", e ogni file di quel tipo porta quel valore che tu l'abbia
mai scelto o no. Portarlo a 30 giorni cancellerebbe i riassunti alla prima scrittura, quindi
l'aggiornamento scrive `30` insieme a `memory.ttl_confirmed = false`: non viene tolto nulla, la
scheda Memoria dice quante voci sono più vecchie del limite e `--doctor` riporta lo stesso numero
come avviso. La cancellazione avviene quando accetti, con il pulsante nella scheda Memoria o con
`coachhud --set memory.ttl_confirmed=true`: è l'unico momento in cui qualcosa viene eliminato, ed
elimina esattamente il numero che ti è stato mostrato. Un'installazione nuova non ha nulla da
confermare, e un file che aveva già un `ttl_days` finito non ha bisogno di cerimonie. Impostare
`ttl_days = 0` continua a significare "tieni per sempre", per tutti.

## Scrivere memorie

- Esplicitamente, dalla UI o con `--ask --ask-memory`: la risposta può segnalare qualcosa da
  tenere.
- Automaticamente, solo con `memory.autocapture` attivo: un breve riassunto `D: … / R: …` nella
  collezione del profilo, massimo 600 caratteri. Mentre lo store viene chiamato la finestra mostra
  una pillola "registrazione", poi "memorizzata" (o il motivo del fallimento) per qualche secondo,
  guidata dallo stesso esito che porta con sé la risposta.
- Mai da uno screenshot, mai un'immagine, mai un frame grezzo. Il percorso di scrittura non ha
  proprio un parametro per le immagini.

Prima della scrittura il testo viene normalizzato, redatto (forme di chiave, indirizzi privati,
hostname interni, indirizzi e-mail, percorsi utente assoluti) e hashato. La ripetizione dello
stesso testo nella stessa collezione aggiorna la riga esistente invece di aggiungerne una seconda.

Le voci sono salvate così come sono state scritte: non viene applicata alcuna traduzione, e
cambiare `app.answer_language` non riscrive ciò che è già salvato. Una voce richiamata può
quindi essere in una lingua diversa dalla risposta; il prompt predefinito lo dice e chiede
comunque al modello di rispondere nella lingua configurata.

## Embedding

`memory.embeddings = "local"` usa un vettorizzatore a hashing deterministico: offline, identico su
ogni macchina, sufficiente per "cosa avevo annotato su questo boss". `"provider"` manda il testo a
un provider del catalogo che dichiara `embeddings: yes` e riusa il suo endpoint; il doctor fa
fallire la riga memoria quando il provider scelto non sa produrre embedding, invece di mescolare
in silenzio due spazi vettoriali.

## Esportazione e importazione

L'esportazione scrive un file JSON con testo, collezione, metadati e timestamp — niente vettori,
niente segreti che la redazione ha rimosso. L'importazione lo unisce al database, elimina le
ripetizioni e riporta i conteggi `imported` e `skipped`.

## Come verificarla

```sh
coachhud --doctor                 # offline: backend, voci, dimensione, embedder, limiti
coachhud --doctor --live --memory # scrive, richiama e rimuove una voce di prova
```

`--live --memory` è l'unico controllo che scrive nel vero archivio: usa la collezione `session`,
cancella subito la voce di prova e riporta `SKIP` con uscita 0 quando la memoria è disattivata.

## Privacy e fair play

La memoria non lascia la macchina se non come testo del prompt verso il provider scelto. Una
memoria descrive cosa hai visto e cosa hai deciso: non deve diventare un modo per conservare stato
nascosto che il gioco non mostra — la stessa regola del resto dell'app, scritta in
[Fair play](../fair-play.md).
