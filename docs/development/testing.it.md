# Testare l'applicazione

Tre livelli dimostrano tre cose diverse, e nessuno sostituisce l'altro:

| Livello | Cosa dimostra | Dove gira |
| --- | --- | --- |
| `pytest` | una unità, un widget, un contratto alla volta | `make test`, matrice CI |
| `scripts/visual-check.py` | i pixel: superfici non vuote, contrasto, niente tofu, baseline | `make visual`, CI |
| `scripts/qa-walk.py` | il prodotto: un flusso guidato dai widget veri | `make qa`, CI |

## Il gate visivo

`scripts/visual-check.py` è l'unico renderer del progetto, e rende i widget veri — finestra
principale, dialogo impostazioni, pagina del modello locale, onboarding, picker, pannello e
toast — una volta per ogni locale spedita e una per la pseudo-locale.

Il codice che disegna vive nel pacchetto, in `coachhud/visual/gate.py`: lo script è uno shim
sopra `coachhud.visual`, e `coachhud --visual-check` esegue lo stesso entry point. È questo che
permette al binario impacchettato di rendere le superfici che deve disegnare, senza una seconda
implementazione che possa divergere da quella che la CI verifica.

```sh
python scripts/visual-check.py                            # il gate: offscreen, ogni locale
python scripts/visual-check.py --locale de-DE             # una sola lingua, controllo impaginazione
python scripts/visual-check.py --display                  # livello 2, sul display attivo
python scripts/visual-check.py --out /tmp/visual          # una cartella di artefatti diversa
python scripts/visual-check.py --update-baseline          # riscrive le immagini di riferimento
python scripts/visual-check.py --screenshots DIR           # rifà le immagini della documentazione

coachhud --visual-check                                   # lo stesso render, dal binario
coachhud --visual-check --visual-display --visual-out DIR  # su una sessione vera, in DIR
coachhud --visual-check --visual-locale de-DE              # una sola lingua
```

`--screenshots DIR` è l'altra metà della stessa idea: le immagini curate sotto
`docs/assets/screenshots/` escono da questo renderer, mai da un secondo script e mai da un
mockup. Rende le pagine delle impostazioni — la scheda del provider e il selettore del tema con
l'editor dei token — e la finestra quotidiana con una finestra agganciata di esempio, un consiglio
e la barra del coach, con la configurazione predefinita spedita, così una pagina non può mostrare
una tavolozza, un'impaginazione o un comando che l'app non spedisce più. La finestra quotidiana è
disegnata sopra un fotogramma sintetico, mai sopra una sessione vera; l'overlay resta una
fotografia di una sessione vera, perché il pannello sopra un gioco in esecuzione non si può mettere
in scena.

`--update-baseline` resta un'azione da checkout: un build impacchettato non riscrive mai le
immagini di riferimento, le rende e le controlla soltanto. Fuori da un checkout il renderer
ancora gli artefatti alla directory di lavoro, perché un albero congelato non ha un
`pyproject.toml` da cui ricavare il repository.

Fallisce una superficie vuota o di dimensione sbagliata, un carattere di un catalogo
spedito che dipinge il riquadro del glifo mancante, un render pseudo identico all'inglese e
un render che si allontana dalla sua immagine di riferimento. Le immagini di riferimento
sono `tests/visual/baseline/{superficie}-{locale}-{piattaforma}.png` ed esistono solo per
`en`, `it` e `en-XA`: ogni altra locale viene verificata e mai confrontata, così la cartella
resta piccola. `--update-baseline` richiede una giustificazione nel messaggio di commit, e
mai da un render che il display ha ridotto.

La finestra principale viene resa due volte: ferma e mentre la voce parla. La superficie
"che parla" usa il vero `TtsChannel` sopra uno speaker che resta occupato e chiede alla
finestra di dipingere il proprio `refresh_speech`, così la pillola "sta parlando" e il
pulsante Stop vengono confrontati con un'immagine di riferimento invece di fidarsi del
timer.

Un'immagine di riferimento ha senso solo per la macchina e la build di Qt che l'hanno
prodotta, quindi il repository tiene il set offscreen Linux con cui il progetto viene
sviluppato. Windows non ha un'immagine di riferimento: quella che c'era era stata prodotta
da un runner CI il cui plugin offscreen non aveva font, quindi registrava un render senza
testo e non il prodotto. Windows si verifica con la corsa di livello 3 su una sessione
vera, che controlla ogni superficie, ne riporta la dimensione e non confronta mai con
un'immagine vecchia.

## La passeggiata scriptata

`scripts/qa-walk.py` avvia l'applicazione vera — onboarding, finestra principale, picker,
dialogo impostazioni — con i falsi di confine offline: provider `echo`, backend di cattura
`fake`, catena di ricerca vuota e una `COACHHUD_HOME` temporanea. Poi esegue il flusso
utente come lo esegue una persona:

- ogni azione è un evento sintetizzato sul widget che la possiede: `QTest.mouseClick`
  sull'indicatore della casella, sulla card, sulla riga dell'albero, sul pulsante;
  `QTest.keyClicks` e `QTest.keyClick` per digitare, navigare con le frecce, Invio ed Esc;
- ogni asserzione riguarda ciò che l'utente ottiene: la pagina raggiunta dalla procedura
  guidata, la risposta nella finestra, il testo sul pannello, le righe nel browser della
  memoria, il foglio di stile dopo un cambio tema, il file di configurazione dopo un salvataggio;
- nessun passo chiama un servizio per produrre lo stato che poi verifica.

Il ciclo di coaching non viene spento per la passeggiata: attaccare una finestra lo arma
davvero, come per il giocatore. La passeggiata scripta invece i *frame* — il grabber è un
confine di processo come il provider — e tiene ferma l'immagine finché i passi di coaching
non chiedono un cambio, così "nessun cambio visivo, nessun consiglio" è vero per costruzione
mentre il consiglio che arriva è prodotto dal ciclo vero, attraverso l'unica pipeline, sul
pannello. I tre passi che seguono dimostrano ciò che il prodotto promette:
`shell.coach_armed` (l'attacco ha armato il coach e non ha ancora chiesto nulla),
`shell.coach_advice` (un frame cambiato dà un consiglio, e il prompt del secondo tick porta
il primo consiglio) e `shell.coach_pause` (un click sospende con la sua ragione tipizzata,
mentre è in pausa non si cattura e non si chiede nulla, un click riprende e cancella la
pausa memorizzata). Altri due passi dimostrano la metà automatica:
`shell.coach_provider_pause` rende il modello irraggiungibile al confine — la passeggiata non
clicca nulla — e verifica che il coach si sospenda con la propria ragione tipizzata invece di
rompere il ciclo, e `shell.coach_provider_resume` verifica che dopo il backoff il ciclo stia
di nuovo guardando da solo, senza click e senza una ragione stantia sulla barra.

```sh
make qa                                  # offscreen, artifacts/qa/
python scripts/qa-walk.py --display      # livello 2, sul display attivo
python scripts/qa-walk.py --out /tmp/qa  # una cartella artefatti diversa
```

Ogni passo scrive `artifacts/qa/walk/<passo>.png` e un record in `artifacts/qa/walk.json`
con il nome del passo, cosa ha dimostrato e se è stato guidato dal mouse o dalla tastiera:
è così che "l'app è usabile senza puntatore" viene dimostrato invece che dichiarato. I
codici di uscita seguono il resto del progetto: `0` pass, `3` saltato perché manca una
dipendenza reale (runtime Qt assente), `1` un passo nominato è fallito.

La passeggiata non raggiunge la rete (il passo del motore integrato parla allo stub
stdlib di `llama-server` su una porta di loopback), non cattura una finestra vera e non
tocca `~/.config/coachhud` né `~/.local/share/coachhud`.

## L'inventario delle capacità

`tests/qa/capabilities.yaml` è il registro delle capacità visibili all'utente: una voce per
capacità con milestone, stato (`works`, `partial`, `broken`, `missing`) e i test che la
dimostrano. `tests/qa/test_qa_capabilities.py` lo tiene onesto:

- ogni voce è ben formata e il suo id è unico;
- ogni test citato esiste — un nodo pytest viene risolto sull'albero sintattico del file e
  un passo della passeggiata sui nomi che `scripts/qa-walk.py` registra, così rinominare un
  test rende rosso l'inventario invece di lasciare una dichiarazione stantia;
- tutto ciò che non è `works` nomina la issue GitHub che lo traccia.

Il gate stampa `qa: <n> capacità, <w> funzionanti, <p> parziali, <b> rotte, <m> mancanti`,
la riga che il report di sessione cita.

## Raggiungibilità e controlli morti

`tests/qa/test_qa_reachability.py` copre ciò che un solo flusso non copre:

- ogni sezione annunciata dalla navigazione è costruibile e raggiungibile con le sole frecce;
- nessun pulsante abilitato è un no-op: ha un receiver su `clicked`/`toggled`, oppure è uno
  dei tre switch per-richiesta il cui *stato* viene letto al momento della domanda;
- i pulsanti della finestra vengono cliccati e verificati sull'effetto: appunti, pannello
  del log, anteprima della configurazione.

## Cosa l'automazione non può dimostrare

Una breve verifica manuale gira almeno una volta per sessione sul sistema avviato: scala DPI
al 100/125/150 %, pannello leggibile su una scena chiara, TTS udibile e mute immediato,
dialogo di consenso del portale, navigazione con screen reader e dimensione minima della
finestra. Ogni voce è riportata `pass`, `fail` o `PENDING (<motivo>)`; un `fail` è un
difetto, non una nota.

## Il ciclo su materiale reale

`scripts/coach-replay.py --frames <dir>` (oppure `coachhud --replay <dir>`, `coachhud --coach
--ticks N`) riproduce una registrazione attraverso il ciclo di coaching reale e scrive il log dei
consigli con i prompt, i tempi e le impronte. Non fa parte della catena bloccante: è il modo in
cui si misura una modifica al prompt, alla politica di coaching o alla cattura. Vedi
[Replay e validazione su gameplay reale](replay-and-real-gameplay-validation.md).

Quando non c'è un gioco da aprire, `scripts/footage-live-linux.sh` / `footage-live-win.ps1`
mettono una sola finestra video sullo schermo e lasciano che il coach la guardi: vedi
[Footage su un desktop reale](replay-and-real-gameplay-validation.md).
