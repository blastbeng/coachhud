# Replay e validazione su gameplay reale

Le fixture dimostrano che il ciclo gira. Non dimostrano che il consiglio valga la pena di essere
letto. Questa pagina è come il coach viene giudicato su filmati che esistono già — un video di
gameplay, una registrazione dello schermo, una cartella di immagini — in modo deterministico, in
pochi secondi, senza alcun gioco aperto.

Due livelli, che rispondono a domande diverse:

| Livello | Dove gira | A cosa risponde |
| --- | --- | --- |
| Replay di una sequenza registrata | ovunque, CI e questa macchina comprese | il ciclo, il prompt e la cattura producono ancora lo stesso consiglio su un filmato che una volta ha dimostrato il prodotto? |
| Sessione live su gioco reale | l'host LAN acceso, nella sua sessione interattiva | il consiglio è pertinente, corretto, continuo, attuabile e calmo? |

## L'harness di replay

`scripts/coach-replay.py` riproduce una registrazione attraverso il ciclo di coaching **reale**:
la stessa pipeline, lo stesso prompt, lo stesso scheduler e la stessa decisione di consegna.
Cambia solo il confine di processo — una registrazione al posto della finestra, un contatore al
posto del timer, il provider offline `echo` al posto di un modello a pagamento.

```console
.venv/bin/python scripts/coach-replay.py --frames ./replay-corpus/arpg/poe2
.venv/bin/python scripts/coach-replay.py --frames ./frames --fps 30 --out artifacts/replay/poe2
.venv/bin/python scripts/coach-replay.py --frames ./frames --provider profile
```

`--frames` accetta una voce del corpus (`<genere>/<slug>/` con le immagini in `frames/`) o
qualsiasi cartella di PNG/JPEG, che è anche il modo in cui si esegue uno smoke test di visione su
poche immagini. `--fps` è la velocità di riproduzione: una registrazione di cinque minuti a 30 fps
sono 9000 fotogrammi da `1/30` s, e il ciclo chiede con la cadenza di
`coach.tick_interval_s`.

Per rivedere l'intero corpus in un colpo solo si punta `--corpus` alla sua radice:

```console
.venv/bin/python scripts/coach-replay.py --corpus ./replay-corpus
```

Ogni voce viene riprodotta una volta, ciascuna nel proprio log, e l'ultima riga è quella di
revisione — `replay: corpus ./replay-corpus — 7 entr(ies), 6 genre(s) covered (…), 7 advisor(ies)
total`. L'elenco lo costruisce l'harness e non un ciclo di shell: una voce che smettesse di essere
riprodotta resterebbe sul disco senza che nessuno la veda, mentre il numero nel report resterebbe
identico. Una radice senza fotogrammi è `replay: PENDING (no footage available — …)` con codice
di uscita `3`.

La stessa esecuzione è raggiungibile dal binario, cioè da una build pacchettizzata senza
checkout:

```console
coachhud --replay ./replay-corpus/arpg/poe2 --fps 2
coachhud --coach --ticks 5
```

`--coach` fa scattare il ciclo sul grabber sintetico `fake`, così lo scheduler viene esercitato
anche senza alcun filmato. `--ticks N` è il numero di **consigli** da raccogliere, sia con
`--coach` sia con `--replay`: il ciclo continua a scattare finché non ne ha N, e si ferma prima —
stampando il motivo della pausa — quando finiscono i fotogrammi o il budget della sessione, quindi
il conteggio dei tick in `report.json` è normalmente molto più grande di N. Entrambi accettano `--replay-out <dir>` per scegliere dove finisce il
log invece di `artifacts/replay/<registrazione>/`: una cartella per tentativo, niente sovrascritto.

### Cosa scrive un'esecuzione

Tutto finisce in `artifacts/replay/<registrazione>/` (in `.gitignore`, mai pubblicata):

| File | Contenuto |
| --- | --- |
| `advice.jsonl` | una riga per consiglio: il fotogramma, il consiglio, la sua impronta, l'impronta del consiglio che ripete quando ne ripete uno, la latenza, le note e il **prompt completo** che il modello ha visto |
| `report.json` | fotogrammi, fps, durata del filmato, tick, consigli, riferimenti di continuità, ripetizioni, stato del ciclo |
| `history.jsonl` | l'archivio di continuità di questa sola esecuzione, così due esecuzioni dello stesso filmato non si contaminano |
| `requests.jsonl` | il log delle richieste della pipeline per questa esecuzione |

Il prompt completo è nel log di proposito: «il secondo consiglio si è appoggiato al primo»
diventa così un'asserzione — la prima risposta compare dentro il secondo prompt — e non
un'impressione.

Un replay è offline e riproducibile. Ricerca, memoria e MCP sono spenti per ogni richiesta,
l'archivio di continuità è vuoto all'inizio e i timestamp dei fotogrammi sono `n / fps`, mai
l'orologio di sistema. `repeats` e `continuity_references` in `report.json` sono i due numeri che
una modifica al prompt o alla politica di coaching deve muovere.

Riproducibile comprende anche la configurazione: la run di default con `echo` è misurata sui
**default di fabbrica**, non sul file di configurazione di chi possiede il checkout, e lo dice
nella prima riga. Due persone che rigiocano la stessa registrazione ottengono così gli stessi
consigli, che è ciò che rende i numeri confrontabili tra sessioni. L'eccezione è `--provider
profile`: lì l'oggetto è il coach configurato dall'utente, quindi il file su disco è esattamente
ciò che va caricato.

### Codici di uscita

`0` il ciclo ha girato e ha prodotto consigli, `3` PENDING con un motivo del vocabolario del
report (`no footage available`, `no model installed`), `1` errore con il motivo su stderr.
Un'esecuzione che non ha prodotto alcun consiglio non è un errore — il silenzio è un esito
legittimo di questo ciclo — e lo dice.

## Il corpus di replay

Il materiale reale si raccoglie una volta e si riusa per sempre, nella radice del repository, in
`.gitignore` e mai cancellato da un'esecuzione:

```text
replay-corpus/
  arpg/
    poe2/
      frames/
        0001.png
        0002.png
      meta.json
```

`meta.json` contiene `title`, `genre`, `slug`, `source_url`, una nota su licenza o termini, la
data di cattura, la risoluzione, gli fps, lo SHA256 della sorgente e della sequenza estratta, e
cosa il coach dovrebbe notare.

Quel file non è decorazione: `coach-replay.py` lo verifica prima di riprodurre qualsiasi cosa, e la
riga che stampa lo dice (`replay: corpus fps/duel — … (60 frame(s), sequence verified)`). Ogni campo
dichiarato deve esserci, `frame_count` deve coincidere con i fotogrammi realmente presenti nella
cartella, e `sequence_sha256` con il digest di quei fotogrammi — nomi e byte, in ordine di
riproduzione, la stessa definizione scritta al momento dell'acquisizione. Una registrazione i cui
fotogrammi sono stati sostituiti o riestratti in modo diverso non è più quella che è stata valutata:
l'esecuzione si ferma con `corpus metadata: …` ed exit code `1` invece di citare materiale non
tracciabile. Una semplice cartella di immagini non ha `meta.json` e non ne ha bisogno: è uno smoke
test di visione, non una voce del corpus.

Regole che non si muovono:

- elenca il corpus prima di acquisire qualsiasi cosa e riusa ciò che c'è;
- acquisisci nuovo materiale solo per un genere o uno scenario che non copre;
- l'app non scarica nulla: lo fa una persona o l'harness, e solo da una fonte i cui termini lo
  permettono (gameplay pubblico, press kit del gioco, permesso esplicito dell'autore), mai da una
  fonte a pagamento o con DRM;
- nessun fotogramma, clip o log con fotogrammi del corpus viene committato, allegato a una issue o
  a una pull request, pubblicato sul sito, incluso in una release o usato come baseline visiva;
- le registrazioni vengono cancellate su richiesta e mai ridistribuite;
- il materiale del corpus è sempre trattato come `singleplayer`: un fotogramma di un profilo
  `online` non va mai a un modello remoto senza l'opt-in esplicito.

La copertura dei generi si accumula tra le sessioni: ARPG/HUD denso, sparatutto in prima persona,
racing, tattico a turni o scacchiera/puzzle, GDR con dialoghi e diario delle missioni, platform o
avventura d'azione. Un HUD denso, una scena d'azione veloce, un dialogo pieno di testo e una
scacchiera statica sono i quattro casi che rompono un coach, quindi ognuno deve esistere. Un
genere senza materiale viene riportato come lacuna, mai saltato in silenzio.

## Footage su un desktop reale

Il replay dimostra il loop. Non dimostra che il percorso di cattura, l'overlay e il motore si
comportino insieme su un desktop reale. Quando non c'è un gioco da aprire — l'host non ne ha
nessuno installato, il gioco è sull'altro OS, o la sessione deve solo ricontrollare una clip
che ha già dimostrato il prodotto — i due helper del footage mettono **una finestra video**
sullo schermo e la lasciano lì mentre il coach la guarda:

```console
scripts/footage-live-linux.sh --file ./replay-corpus/arpg/poe2/source.mp4 --seconds 600
scripts/footage-live-win.ps1  -File .\replay-corpus\arpg\poe2\source.mp4 -Seconds 600
```

Sono l'ultima coppia della [deroga dell'harness](testing.md): uno dei sei script autorizzati
ad aprire una finestra, e ciò che aprono è un player (`mpv`, `vlc` o `ffplay`) su un file o su
un URL `http(s)` fornito dall'operatore. Non un gioco, non uno URI di store o launcher, non un
browser, e niente viene scaricato — gli helper non contengono alcuno strumento di download. La
clip va in loop così lo schermo continua a muoversi, perché un frame fermo produce silenzio
onesto e non è quello che questa prova misura.

Cosa succede, in ordine:

1. l'helper valida la sorgente (file o URL, il file esiste, lo schema è `http`/`https`) e
   risolve il player tra i tre dichiarati, oppure dice quale installare;
2. avvia il player con una lista di argomenti fissa e un titolo di finestra riconoscibile
   (`Gameplay footage` per default, mai il nome dell'app — un titolo che cita CoachHUD
   viene letto come finestra dell'app stessa e il picker lo rifiuta);
3. chiede all'enumerazione del prodotto stesso (`coachhud --list-windows`) se la finestra è
   agganciabile, e lo riporta — su una sessione Wayland che non espone le finestre altrui è
   best effort, e si usa il percorso a regione del picker;
4. avvia CoachHUD (`--no-app` lo salta) così l'operatore aggancia la finestra dal picker —
   l'app non si aggancia mai da sola e non lancia nulla;
5. aspetta `--seconds`, poi `Ctrl-C` o la fine della finestra fermano **tutto** ciò che ha
   avviato, su ogni percorso: fine normale, errore e segnale. Il desktop resta com'era e
   nessun file temporaneo sopravvive alla run.

Exit code: `0` PASS, `3` PENDING con `no footage available` o `no interactive session` (il
vocabolario del brief per questo meccanismo), `1` errore di setup — nessun player installato,
file illeggibile, URL non `http(s)`, o un player che termina prima della sessione. `--out DIR`
scrive `footage.json` con player, sorgente, titolo, secondi, se la finestra è stata enumerata e
se l'app è stata avviata.

### Avviare la run da una shell senza sessione

Lanciati via SSH, entrambi gli helper dicono `no interactive session` ed è corretto: su Linux il
login non ha `DISPLAY` né bus di sessione, su Windows `sshd` parte nella sessione 0, che non ha
window station. Per rendere la run avviabile **senza che qualcuno digiti nella sessione grafica**,
ogni helper può passarsi al desktop dell'utente connesso e rileggere il verdetto:

```console
scripts/footage-live-linux.sh --file ./replay-corpus/racing/<slug>/source.webm --seconds 600 --session
scripts/footage-live-win.ps1  -File .\replay-corpus\racing\<slug>\source.webm -Seconds 600 -Session
```

Il meccanismo è quello che gli script visual e probe usano già: `loginctl` dice dov'è il desktop e
la run passa per `systemd-run --user --scope` su Linux, mentre su Windows fa lo stesso un
`scheduled task` one-shot creato con `/it`. Due proprietà contano:

- `<out>/session.rc` e `<out>/session.log` sono il contratto, non il terminale: chi chiama legge un
  file e un exit code, e i codici sono gli stessi `0` / `3` / `1` di sopra. Un PENDING lascia il suo
  `3` su disco, così uno skip non sembra mai un crash.
- viene aperta una sola finestra. La run rilanciata porta `COACHHUD_FOOTAGE_IN_SESSION=1`
  nell'ambiente, quindi non si passa al desktop una seconda volta; su Windows il task e il suo
  payload vengono cancellati su ogni percorso.

Chi è già dentro il desktop esegue direttamente: `--session` / `-Session` ha effetto solo quando
manca il display. `--dry-run` descrive il passaggio e non avvia nulla.

La sessione valutata poi gira esattamente come con un titolo reale: l'operatore guarda il
coach, corregge un errore di ownership, e il report porta le righe della rubrica qui sotto.
L'unica differenza è la sorgente dei pixel, e la riga del report lo dice.

## Valutare una sessione live

Il passaggio live gira sull'host LAN acceso, dentro la sua sessione interattiva: un titolo
single-player viene aperto **dall'operatore**, agganciato dal selettore (l'app non lo lancia mai) e
giocato per almeno dieci minuti con il motore reale — un profilo cloud o il `llama.cpp` integrato.
Ogni consiglio è registrato con il fotogramma, la latenza, l'impronta e la continuità usata.

Una riga per voce, nel report:

| Voce | Obiettivo |
| --- | --- |
| pertinenza: il consiglio riguarda ciò che è a schermo | almeno 4 consigli su 5 |
| correttezza: nessuna proprietà sbagliata, nessuna UI o passo di missione inventato | zero difetti |
| continuità: i consigli successivi si appoggiano ai precedenti | zero ripetizioni letterali |
| apprendimento: dopo una correzione l'errore non torna | zero ricorrenze |
| attuabilità: una a tre azioni concrete successive | almeno 4 su 5 |
| calma: silenzio su schermata statica, menu o pausa | zero consigli non richiesti |
| latenza: da tick a consiglio, e da cambiamento a primo consiglio | misurata e riportata |
| niente spoiler, niente conoscenza generale oltre la scena visibile | zero |

Ogni voce fallita diventa un difetto con un test di regressione. Un passaggio live può essere
PENDING solo per `no game available`, `other-os: down`, `no model installed` o
`no footage available` — la stessa lista ovunque in questo progetto.

## Acquisizione

Estrarre un video in fotogrammi usa `ffmpeg` dal gruppo opzionale di `scripts/system-deps.txt`:

```console
ffmpeg -i session.mp4 -vf fps=1 replay-corpus/arpg/poe2/frames/%04d.png
```

Scaricare materiale, quando la fonte lo permette, usa `yt-dlp` dall'extra `[media]` di
`pyproject.toml`, installato dentro l'ambiente del progetto come ogni altra dipendenza dichiarata —
mai globalmente, mai come pacchetto di distro.

Una registrazione pubblicata con licenza libera si scarica invece con `curl`, che non richiede alcun
extra ed è la strada più corta: si interroga l'API MediaWiki della wiki che la ospita per i derivati del
file, poi si prende il transcode più piccolo che resta leggibile. È così che è nata la voce `racing`:

```console
curl -sG 'https://commons.wikimedia.org/w/api.php' \
  --data-urlencode 'action=query' --data-urlencode 'format=json' \
  --data-urlencode 'prop=videoinfo' --data-urlencode 'viprop=derivatives|extmetadata' \
  --data-urlencode 'titles=File:<nome>.webm'
curl -o replay-corpus/racing/<slug>/source.webm '<url-del-derivato>'
ffmpeg -ss 60 -t 120 -i replay-corpus/racing/<slug>/source.webm -vf fps=0.5 \
  replay-corpus/racing/<slug>/frames/%04d.png
```

`meta.json` riporta la riga di licenza così com'è nella risposta dell'API, quindi una clip riusata dice
sempre chi l'ha fatta e a quali condizioni può essere tenuta. La sequenza estratta porta il proprio
SHA256 accanto a quello della fonte, perché riestrarre lo stesso intervallo con una build di `ffmpeg`
diversa è una voce di corpus diversa e il report deve poter dire quale è stata riprodotta.
