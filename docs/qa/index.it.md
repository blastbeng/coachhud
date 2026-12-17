# Controllo qualità: cosa è dimostrato, e come si legge

CoachHUD è dimostrato a strati, e ogni strato risponde a una domanda diversa. Questa pagina è
la mappa: quale gate risponde a cosa, dove vive la sua evidenza, e quale parte del prodotto
nessuna macchina qui può dimostrare.

In breve: i gate automatici girano in GitHub Actions a ogni push, il passaggio manuale gira su
un desktop vero, e il report di sessione cita una riga da ciascuno.

## Gli strati

| Strato | A che domanda risponde | Dove gira |
| --- | --- | --- |
| Catena di `run_steps.py` | Il progetto si costruisce, si linta, si traduce, si auto-testa, si diagnostica, si renderizza e si documenta da solo? | GitHub Actions, `ci.yml` |
| `tests/qa/capabilities.yaml` | Ogni capacità visibile all'utente è dimostrata da un test che esiste? | `ci.yml`, job `test` e `qa` |
| `tests/qa/test_qa_reachability.py` | Ogni schermata è raggiungibile da tastiera, e qualche pulsante abilitato non fa nulla? | `ci.yml`, job `test` e `qa` |
| `tests/qa/test_qa_strings.py` | Ogni stringa visibile viene da una chiave tradotta, e quella chiave esiste? | `ci.yml`, job `test` e `qa` |
| `scripts/visual-check.py` | Le superfici si dipingono, con contrasto e senza tofu, in ogni lingua spedita? | `ci.yml`, job `app` e `test` su Windows (offscreen) più `test-x11` (livello 2 sotto Xvfb); livello 3 su un desktop vero |
| `scripts/qa-walk.py` | L'intero flusso utente funziona quando i widget vengono davvero pilotati? | `ci.yml`, job `qa` (offscreen) e `test-x11` (livello 2 sotto Xvfb); livello 3 su un desktop vero |
| `tests/qa/manual.yaml` | Cosa richiede un desktop vero, uno screen reader o delle casse? | Un desktop vero, una volta per sessione |

## L'inventario delle capacità

`tests/qa/capabilities.yaml` è il registro del prodotto. Ogni voce è una capacità osservabile
dall'utente, con la milestone che l'ha spedita, i test che la dimostrano e uno stato:

- `works` — un test la nomina e quel test passa;
- `partial` — una parte funziona, e una issue GitHub nomina quella mancante;
- `broken` — esiste e non funziona, tracciata da una issue;
- `missing` — non esiste, tracciata da una issue.

Il gate fallisce quando una voce non ha un test che la dimostra, quando un test nominato non
esiste, quando uno step della passeggiata è stato rinominato, o quando uno stato diverso da
`works` non ha un numero di issue. Così l'inventario non può scivolare in una lista dei
desideri: o è vero, o è rosso.

La riga di report è contata dallo stesso file:

```
qa: <n> capacità, <w> works, <p> partial, <b> broken, <m> missing
```

`scripts/qa-walk.py` scrive la sua evidenza accanto — un PNG per step e `artifacts/qa/walk.json`
— e `artifacts/` non viene mai committata.

## Il gate delle stringhe

Renderizzare correttamente non è tradurre. Un'etichetta costruita da un letterale è perfetta in
inglese e spedisce quella frase inglese in ogni lingua, e un confronto di pixel per lingua la
chiamerebbe coerente. Il gate chiude quel buco dal sorgente: nessun testo di widget, tooltip,
titolo, etichetta di scheda o segnaposto può essere un letterale in prosa, e ogni chiave che il
codice chiede deve esistere nel catalogo inglese. Entrambe le direzioni sono lette dall'AST,
quindi un letterale in un commento o in una docstring non è un falso positivo.

## Il passaggio manuale

Alcune cose un runner non può dimostrarle e questa pagina non può simularle: il DPI reale, un
overlay sopra un gioco in esecuzione, l'audio, la finestra di consenso del portale, uno screen
reader, la dimensione minima della finestra e la cadenza dei consigli su un titolo live. Sono
registrate in `tests/qa/manual.yaml`, una voce per elemento:

| Voce | Cosa controlla |
| --- | --- |
| `dpi_scaling` | 100%, 125% e 150%: testo non tagliato, overlay allineato alla finestra, picker leggibile |
| `overlay_over_a_window` | Leggibile sopra una scena chiara, nessuno sfarfallio, i clic arrivano alla finestra sotto |
| `audible_tts` | Voce nella lingua dell'interfaccia, e muto istantaneo |
| `portal_consent` | La finestra del portale accettata una volta e ricordata, il rifiuto spiegato in parole semplici |
| `screen_reader` | Navigazione della finestra principale e delle impostazioni senza puntatore |
| `minimum_size` | Ridimensionamento alla dimensione minima e ritorno: nessun controllo tagliato, nessuna etichetta sovrapposta |
| `real_gameplay_cadence` | Consigli quando la scena cambia, silenzio quando non cambia, leggibili e utili |

Ogni voce ha uno di tre stati:

- `pass` — verificato sull'host avviato nella sua sessione interattiva, e funziona;
- `fail` — verificato e rotto: un difetto, corretto con un test di regressione;
- `pending` — non verificato in questa sessione, e `reason` cita alla lettera una delle
  stringhe PENDING condivise: `no game available`, `other-os: down`, `no model installed` o
  `no footage available`.

Il report di sessione cita `manual: <k>/7 pass`. Una voce che non è `pass` resta visibile come
non `pass`: non viene mai tolta in silenzio, e `tests/qa/test_qa_manual.py` fallisce quando un
motivo pending è prosa inventata invece di una di quelle quattro stringhe.

`scripts/manual-pass.py` raccoglie la prova verificabile a macchina per queste voci dentro la
sessione connessa — `scripts/visual-remote-win.sh --manual` e
`scripts/visual-remote-linux.sh --manual` lo pianificano nello stesso giro interattivo di renderer
e walk — e scrive `manual-pass.json` più le sue prove nella cartella riportata
`artifacts/manual/remote-<os>-<timestamp>/`. Su Windows le prove sono gli screenshot, i file WAV
SAPI e il dump UI Automation; su Linux sono l'albero AT-SPI (`atspi-tree.json`), i file WAV di
espeak-ng, il giro di andata e ritorno del portale screenshot e, su X11, la forma di input XShape
dell'overlay che dimostra che i clic passano oltre (su Wayland si misura il rendering del pannello
e il posizionamento resta al compositor). Il giro Linux apre un solo `xterm` sintetico quando è
installato e lo chiude su ogni percorso di uscita. Il record YAML viene aggiornato da quella run,
mai a memoria.

## Il gate del layout

`minimum_size` era manuale per intero. La metà che si rompe per prima non richiede un
display: una dimensione minima più piccola di quella che le pagine chiedono fa scorrere ogni
pagina in orizzontale, e una minima più larga dello schermo mette i controlli di destra fuori
portata. `tests/qa/test_qa_layout.py` renderizza l'intera finestra delle impostazioni
offscreen, alla sua dimensione minima, in ogni lingua spedita, e fallisce quando una misura
dice che l'utente non può vedere i controlli — una pagina che scorre in orizzontale nella
lingua di riferimento, un'etichetta o un pulsante più stretto del testo che disegna, o una
minima più larga di uno schermo da 1024. Resta manuale la parte che un runner non può
rispondere: DPI reale, font reali e compositor.

## Leggere un'esecuzione

1. Apri la run `ci.yml` del commit che ti interessa e guarda l'esito per job — `quality`,
   `i18n`, `test` (ubuntu e windows), `test-x11`, `deps-drift`, `docs`, `hygiene`, `app`,
   `qa`, `security` e `all-green`. Un `make check` locale è una guardia contro un refuso su una
   macchina di sviluppo, mai la prova: la catena è il workflow.
2. Negli artefatti della run, `artifacts/qa/walk.json` elenca ogni step della passeggiata con
   il suo esito e il nome della sua schermata, e il render visivo e la passeggiata di livello 2
   stanno nell'artefatto `display-x11` (`artifacts/visual/display` e `artifacts/qa/display`).
3. I conteggi delle capacità e la riga manuale vengono dai due file YAML qui sopra; il report
   li cita, e ogni voce `partial`, `broken` o `missing` è citata con il numero di issue.

Tutto ciò che non è in uno di questi strati non è dimostrato, e il report lo dice invece di
lasciarlo intendere.
