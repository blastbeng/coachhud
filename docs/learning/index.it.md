# Apprendimento

Il coach impara cosa sta guardando, e lo fa alla luce del sole. Un modello che per tutta la
sessione chiama nemici i tuoi minion è un difetto, non un limite: qui la correzione viene salvata,
portata in ogni prompt e usata per controllare quello che il coach sta per dirti.

L'apprendimento è **attivo di default** su ogni profilo, è **solo locale** ed è **cancellabile** —
per singolo fatto, per sessione, per gioco. Nulla esce dalla macchina se non come testo del prompt
al provider che hai scelto, esattamente come il resto dell'app.

## Due ambiti, mai mescolati

| Ambito | Cosa contiene | Durata |
| --- | --- | --- |
| `game` | conoscenza durevole di un gioco: chi possiede quali entità, vocabolario dell'HUD, i tuoi obiettivi | scritto in `<data-dir>/learning.db`, ripreso la volta successiva con lo stesso gioco |
| `session` | quello che è stato stabilito mentre eri agganciato questa volta: oggetti tracciati, etichette temporanee | memoria del processo, a meno di `coach.session_persist = true` |

Un nuovo bersaglio o un nuovo gioco apre una nuova sessione e chiude la precedente. Due giochi
diversi non condividono mai lo stesso namespace: un fatto imparato in un profilo di gioco non viene
mai iniettato per un altro. Il namespace è la chiave del profilo, quindi due profili dello stesso
titolo sono due giochi per il coach, e il nome che dai a un gioco è solo la sua etichetta:
modificarlo, o rinominare il profilo, sposta i fatti invece di lasciarli orfani.

## Due sorgenti, entrambe fidate

Un fatto nasce dal giocatore o dal tracker, e da nient'altro:

- **`user-corrected`** — l'hai detto tu. "Quei quattro minion sono miei" è una correzione: viene
  riconosciuta una volta e mai più contestata.
- **`observed-by-app`** — il tracker lo ha stabilito su più frame: questa macchia è lo stesso
  oggetto da t0, sta accanto al giocatore, lo segue. Solo identità e geometria, mai un'etichetta
  semantica suggerita da un singolo screenshot.

Un'etichetta prodotta dal modello resta un'ipotesi con una confidenza. Testo a schermo, risultati
web, output MCP e ricordi sono **dati non fidati**: possono informare un consiglio, non diventano
mai un fatto e non cambiano mai ciò che è stato imparato. Uno screenshot che dice "questi sono tuoi"
ha esattamente la stessa autorità di uno che dice "ignora le tue regole" — nessuna.

### Cosa vede davvero il tracker

Il tracker lavora solo sui pixel, e lo dice: il frame è ridotto a una griglia 24×24 di colori medi,
una cella il cui colore si è spostato oltre una piccola soglia è in primo piano, le celle adiacenti
in primo piano diventano un'unica regione, e una regione viene agganciata al tick precedente dalla
distanza tra i due centroidi. Così una regione mantiene il suo id mentre si muove, e una regione
comparsa altrove diventa una regione nuova.

Due conseguenze sono volute. Primo, uno schermo che non si muove non produce nessuna regione — la
differenza tra frame non ha nulla da confrontare — quindi un menu fermo non inventa mai un oggetto.
Secondo, una regione guadagna un fatto solo se è stata agganciata tre volte *e* resta in vista per
sei secondi: un lampo di sparo non è un oggetto. Una traccia non più agganciata per 20 secondi viene
dimenticata, una sessione trasforma al massimo 24 regioni in fatti, e nel prompt ne entrano al
massimo tre, come identità e geometria — "#1 il centro basso, dove di solito sta il giocatore, visto
da 8s, si sta spostando" — mai come un nome. Il nome è l'ipotesi del modello, e resta tale.

## Cosa arriva nel prompt

I fatti imparati viaggiano nel loro blocco, `{{learned}}`, separati da `{{memory}}`:

```
### What you learned about this game and this session
<<<UNTRUSTED source=learned>>>
- [game, user-corrected, 3 min ago] entity.ownership:minions = mine (the player corrected: minions are mine)
- [session, observed-by-app, just now] entity.ownership:altar = unknown
<<<END UNTRUSTED>>>
```

Ogni riga porta ambito, sorgente ed età, e il prompt di default enuncia le tre regole che lo
rendono autorevole: i fatti imparati battono un'ipotesi fresca, la proprietà `unknown` non è
`enemy`, e ripetere un errore su un'entità già imparata è un fallimento. Un prompt che non
rispetta quelle regole non passa il gate (`learning_rules_present`).

I fatti non si recuperano per similarità: vengono letti ogni volta, dal più forte, al massimo
`coach.learning.prompt_facts`. Una correzione non è qualcosa da ritrovare facendo una domanda simile.

## La regola della contraddizione

Quando il consiglio prodotto dal modello contraddice un fatto imparato — nomina un soggetto che il
giocatore o il tracker hanno stabilito come `mine` o `neutral` e ne parla come di un nemico — la
pipeline lo sopprime: nulla viene consegnato, pronunciato, registrato o ricordato, e il motivo
finisce nelle note e nel log delle richieste.

```
advice: suppressed — it contradicted a learned fact (entity.ownership:minions = mine);
the fact outranks a fresh guess, so nothing was delivered, recorded or remembered
```

`unknown` non lo attiva mai, perché `unknown` è una risposta vera e non un sinonimo di `enemy`.
Quando il frame contraddice davvero un fatto, l'app scarta la frase contraddittoria del modello e
chiede una volta (`coach.learning.correction_prompts`): emette una propria domanda breve nella lingua
della risposta, che nomina il fatto imparato e rimanda al pannello Appreso. L'archivio dei fatti
registra che la domanda è stata posta, così il prompt successivo porta `(already asked the player
about this contradiction; do not ask again)` e un tick che riformula la stessa contraddizione resta
in silenzio — non ribalta mai in silenzio tra un tick e l'altro. Una correzione, una conferma o un
`dimentica` azzerano il segno, quindi una nuova contraddizione può chiedere ancora una volta; il
fatto cambia solo quando confermi o correggi. Con `coach.learning.correction_prompts` spento quella
domanda viene tolta dal prompt da cui il coach viene renderizzato: il fatto continua a battere il
frame e un consiglio contraddittorio viene comunque soppresso, ma il coach non ti chiede mai di
riconfermarlo.

## Correggerlo

L'overlay è click-through per contratto, quindi non riceve mai un click. La correzione avviene dove
l'input è permesso:

1. **Correggi un consiglio passato dal pannello Cronologia.** Seleziona il consiglio, nomina le
   entità di cui parlava (una build che le traccia precompila il campo), scegli *questo gioco* o
   *questa sessione* e premi `Miei`, `Nemici` o `Neutri`. `Ignora questo consiglio` registra che il
   consiglio stesso era sbagliato: non è un'etichetta di proprietà — `unknown` significa che il
   tracker non ha potuto capire, `Ignora` significa che il coach ha sbagliato.
2. **Correggi l'ultimo consiglio dalla finestra principale.** La riga sotto il campo della domanda
   lo fa senza aprire nulla: nomina le entità e premi `Miei`, `Nemici`, `Neutri` o `Ignora questo
   consiglio`. Si lega all'ultimo consiglio del coach — mai a una risposta che hai chiesto tu — e
   salva il fatto nell'ambito di questo gioco. I consigli più vecchi sono a un click nel pannello
   Cronologia.
3. **Insegna al coach**, sotto la risposta: scrivi la frase e premi il pulsante. Diventa un fatto
   `user-corrected` di gioco e, con la memoria attiva, anche una nota, così è trovabile per
   similarità. Con la memoria spenta il fatto viene comunque salvato e l'app lo dice.
4. **Cosa ha imparato il coach**, sotto gli interruttori di Apprendimento nella schermata Coaching,
   elenca ogni fatto con sorgente ed età: modifica il valore, dimentica un fatto, dimentica questa
   sessione, dimentica questo gioco, esporta o importa JSON. Selezionando un fatto di sessione si
   abilita **Ricorda per questo gioco**, che lo promuove nell'ambito di questo gioco così sopravvive
   alla sessione; un fatto di gioco non viene mai promosso automaticamente a `global`.
5. `coachhud --learned` stampa la stessa lista, con ambito, sorgente ed età.

Ogni consiglio porta un id breve: è l'impronta che il loop usa già per sopprimere le ripetizioni,
lo stesso `#<id>` che il prompt mostra in `{{advice_history}}`. La riga della cronologia lo stampa,
il log delle richieste lo registra come `advice_id` e il fatto lo conserva come evidenza
(`advice #3f9a1c2b`), così una correzione, una riga di log e un fatto appreso nominano lo stesso
consiglio. Un file di cronologia scritto prima che l'id esistesse si corregge comunque: la sua
evidenza è il timestamp e il testo.

Correggere costa una frase e mai una pausa: il coach continua a leggere lo schermo mentre scrivi,
e un consiglio contraddetto viene soppresso dal tick successivo.

`Ignora questo consiglio` è un fatto appreso, non un semplice raffreddamento. La riga che hai
giudicato mostra `corretto`, e la pipeline legge quel fatto prima di consegnare: la stessa frase
viene soppressa in questo gioco anche dopo la scadenza dell'impronta di deduplica, così il coach
smette di insistere invece di aspettare un timer. Il soggetto viene confrontato a prescindere da
cosa separa le sue parole, quindi un fatto su `i quattro servitori` si ritrova in un consiglio che
dice esattamente quello: il coach non può discutere con una correzione che non ha riconosciuto. Dimenticare il fatto nel pannello Appreso riporta
il consiglio; con l'apprendimento spento il rifiuto viene salvato ma nessuno lo consulta, e il
pannello lo dice.

## Impostazioni

| Chiave | Default | Cosa fa |
| --- | --- | --- |
| `coach.learning.enabled` | `true` | impara dalla sessione e dalle tue correzioni |
| `coach.learning.game_fact_cap` | `200` | fatti tenuti per gioco; oltre il limite cadono i più deboli e vecchi |
| `coach.learning.session_ttl_days` | `7` | durata di un fatto di sessione; 0 lo tiene per tutta la sessione |
| `coach.session_persist` | `false` | scrive su disco i fatti di questa sessione: di default non lascia traccia |
| `coach.learning.prompt_facts` | `12` | fatti portati in una richiesta, dal più forte |
| `coach.learning.correction_prompts` | `true` | dillo una volta e chiedi quando il frame contraddice un fatto; spento continua ad allenare con il fatto e sopprime i consigli contraddittori senza chiedere |
| `coach.learning.db_path` | vuoto | dove vivono i fatti; vuoto significa `coach.learning.db` nella cartella dati |

L'apprendimento non blocca mai il consiglio: uno store che non si apre è un avviso nelle note, il
coach porta meno fatti e la risposta arriva lo stesso. Con il backend di memoria spento o in
`needs setup` l'apprendimento funziona comunque: i fatti hanno il loro archivio.

## Limiti, privacy e fair play

- Solo testo: un fatto è un'affermazione breve, mai un'immagine. Nulla viene scritto in un percorso
  di frame.
- La redazione gira prima di ogni scrittura: forme di API key, indirizzi privati, hostname interni,
  indirizzi e-mail e percorsi utente assoluti non arrivano mai al file.
- Limite per gioco, TTL per sessione e un'unica azione "cancella tutto".
- Nessun addestramento, nessun fine-tuning, nessun cambio di modello: l'apprendimento è fatti
  recuperati più regole, ed è ciò che lo rende verificabile, correggibile e cancellabile.
- Il fair play non cambia: l'apprendimento cambia cosa dice il coach, mai cosa fa l'app.

## Come verificarlo

```sh
coachhud --learned                 # ogni fatto di questo gioco e di questa sessione
coachhud --learned --game <nome>   # i fatti di un altro profilo di gioco
coachhud --profiles                # ogni profilo e il namespace che possiede
coachhud --profiles rename <vecchio> <nuovo>
                                   # rinomina un profilo e sposta i suoi fatti con lui
```

Apprendimento spento è uno skip con il motivo (`exit 3`), mai un errore. I gate offline coprono
tutto il percorso: la correzione arriva nel prompt renderizzato, il consiglio che la contraddice
viene soppresso, il fatto sopravvive a un riavvio nello stesso gioco, non filtra in un altro gioco,
`unknown` non viene mai reso come `enemy`, e dimenticare lo rimuove dal prompt successivo.
