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
`triggers.continuous_interval_s`.

La stessa esecuzione è raggiungibile dal binario, cioè da una build pacchettizzata senza
checkout:

```console
coachhud --replay ./replay-corpus/arpg/poe2 --fps 2
coachhud --coach --ticks 5
```

`--coach` fa scattare il ciclo sul grabber sintetico `fake`, così lo scheduler viene esercitato
anche senza alcun filmato.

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
cosa il coach dovrebbe notare. `coach-replay.py` stampa la voce che sta per riprodurre quando quel
file c'è.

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
