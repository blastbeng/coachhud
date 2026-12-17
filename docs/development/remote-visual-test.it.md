# Test visivo remoto (livello 3)

Il gate visivo offscreen disegna i widget in CI, ed è quello che blocca un merge. Non è la
stessa cosa che *vedere l'applicazione su un desktop vero*: compositore, scala DPI, font
installati e hinting sono della macchina, non del codice. Il livello 3 è l'unico controllo
che li esercita, quindi gira su una macchina reale, nella sessione dell'utente, con lo
stesso renderer del gate.

Questa pagina descrive come si fa. Fa parte del lavoro: un referto PENDING deve indicare uno
dei motivi elencati sotto, e "non riuscivo a raggiungere un display via SSH" non è uno di
questi.

## Perché un semplice SSH non disegna niente

- **Windows.** `sshd` avvia i figli nella sessione 0, che non ha una window station
  interattiva: un processo Qt lì crea finestre che nessuno vede e cattura una superficie
  vuota. Non è l'applicazione a essere rotta, è la sessione a essere sbagliata.
- **Linux.** Un login SSH non ha `DBUS_SESSION_BUS_ADDRESS`, né `XDG_RUNTIME_DIR`, né
  `DISPLAY`/`WAYLAND_DISPLAY`. Qt non raggiunge il compositore e senza il bus di sessione i
  portali del desktop non rispondono.

In entrambi i casi si risolve **entrando nella sessione dell'utente**, mai dichiarando il
sistema non supportato.

## Windows: un task interattivo una tantum

`scripts/visual-remote-win.sh` si lancia dalla macchina di sviluppo:

1. legge l'host da `--host`, `BUILD_HOST_WIN` (o `BUILD_HOST`), `./.build.env` o
   `~/.config/coachhud/build.env` — tutti in `.gitignore`, così nessun host entra nel repo;
2. verifica che il checkout e il suo `.venv` esistano nella build directory; l'ambiente
   virtuale deve essere Python 3.12 o superiore, perché `pip` rifiuta il progetto su versioni
   precedenti e lo script riporta `no venv at BUILD_DIR` invece di indovinare;
3. verifica che un desktop sia davvero connesso (un `explorer.exe` fuori dalla sessione 0);
4. copia un payload `.cmd` nella build directory e lo pianifica con
   `schtasks /create /tn <name> /tr <cmd> /sc once /st 23:59 /it /f`, poi `schtasks /run`;
5. attende il codice di uscita che il payload ha scritto su disco — il messaggio di
   `schtasks` è localizzato, il codice no;
6. cancella task, payload e file temporanei a ogni uscita, e riporta i PNG in
   `artifacts/visual/remote-win-<timestamp>/` (in `.gitignore`).

Imposta `COACHHUD_BUILD_ENV` per indicare agli script un solo dotenv invece delle due posizioni
predefinite, oppure alla stringa vuota per non leggerne nessuno: un'esecuzione automatica lo usa
perché un `.build.env` locale dello sviluppatore non ne cambi il risultato.

## Anche il build impacchettato rende

Un livello 3 che gira solo dal checkout dimostra che disegna bene il *checkout*. L'artefatto che
l'utente scarica è un albero congelato senza cartella `scripts/`, quindi il renderer vive nel
pacchetto come `coachhud/visual/gate.py`: `scripts/visual-check.py` è uno shim sopra di esso e
`coachhud --visual-check` è lo stesso entry point dal binario. Un renderer, due porte d'ingresso.

Per questo entrambi gli helper accettano `--binary`:

```console
# il venv del checkout: l'esecuzione di routine
$ BUILD_HOST_LINUX=<linux-host> scripts/visual-remote-linux.sh

# l'artefatto che l'utente scarica: quello su cui si fa lo smoke test della release
$ BUILD_HOST_LINUX=<linux-host> scripts/visual-remote-linux.sh \
      --binary '$HOME/coachhud-build/dist/coachhud/coachhud'
$ scripts/visual-remote-win.sh --host <user>@<windows-host> \
      --binary 'D:\builds\dist\CoachHUD\CoachHUD.exe'
```

Con `--binary` il payload esegue `<binario> --visual-check --display --out <cartella>` invece
dell'interprete del venv, e il preflight controlla che esista l'eseguibile invece del venv. Il
resto non cambia: stesso meccanismo di sessione, stessi codici di uscita, stesso recupero degli
artefatti, e `--update-baseline` non viene mai passato a un build impacchettato — rende e
controlla, non riscrive mai le immagini di riferimento.

## Linux: lo scope dell'utente

`scripts/visual-remote-linux.sh` fa lo stesso con il meccanismo che Linux ha:

1. legge l'host come sopra, da `BUILD_HOST_LINUX` o dagli stessi file;
2. risolve `$HOME` remoto **sull'host**, invece di indovinare un percorso;
3. chiede a logind la sessione grafica dell'utente (`loginctl list-sessions`,
   `loginctl show-session … -p Active -p Type -p Display -p WaylandDisplay`), così Wayland e
   X11 sono gestiti per quello che la sessione è davvero. Un utente ha più sessioni — quella
   di manager creata da `systemd --user` non ha né seat né display — quindi lo script sceglie
   la sessione che possiede un seat, ripiega sull'oggetto utente per `Display` (GNOME su
   Wayland lo pubblica solo lì, come numero nudo che vuole i due punti) e prende `wayland-0`
   dalla runtime directory quando logind non riporta `WaylandDisplay`;
4. esegue il renderer con `systemd-run --user --scope`, con `XDG_RUNTIME_DIR` e
   `DBUS_SESSION_BUS_ADDRESS` impostati per quell'utente: è questo che rende raggiungibile il
   compositore da SSH;
5. riporta la cartella in `artifacts/visual/remote-linux-<timestamp>/` e rimuove payload e
   cartella temporanea sull'host.

## Cosa è un gate e cosa è un referto

I PNG di baseline sono disegnati **offscreen**. Su un desktop reale il pannello è più alto,
il toast differisce, i numeri si muovono: sono i font e il DPI della macchina, ed è per
questo che il livello 3 è un referto e mai un gate. `scripts/visual-check.py --display`
stampa quindi una differenza di dimensione e una differenza di pixel come *riportata, non
fallita*, e continua a fallire solo sui controlli intrinseci: superficie vuota, dimensione
impossibile, glifo assente dal font.

Solo il livello 1 (offscreen, in CI) può bloccare un merge.

## Da dove viene una baseline

Una baseline ha nome `{surface}-{locale}-{platform_tag}.png`, dove il tag è
`{sys.platform}-{machine}` (`linux-aarch64`, `win32-AMD64`, `linux-x86_64`). Font, DPI e hinting
appartengono all'architettura, quindi un render viene confrontato solo sull'host che ha prodotto il
riferimento: un host senza baseline per il proprio tag non confronta nulla e passa sui soli controlli
intrinseci. È corretto, e ora la run lo dice in una riga invece di nasconderlo:

```console
visual-check: diffed 30 of 30 image(s) against linux-aarch64
visual-check: OK
```

```console
visual-check: 30 of 30 image(s) have no win32-AMD64 baseline, so they were checked for
blankness, contrast and tofu only — no diff ran
visual-check: this host has no win32-AMD64 baseline yet: render one with --update-baseline on the
reference desktop and commit it (docs/development/remote-visual-test.md)
```

Le regole della cartella:

- solo `en`, `it` e la pseudo-locale `en-XA` vengono confrontate — una traduzione spedita è verificata,
  mai confrontata, quindi aggiungere una lingua non costa nessuna immagine;
- l'insieme si produce con `scripts/visual-check.py --update-baseline` **offscreen** sul desktop di
  riferimento a 1920×1080 e scala 100%, poi si committa in `tests/visual/baseline/`;
- un host che possiede un proprio platform tag produce il suo insieme attraverso l'helper, che è il
  percorso di refresh documentato: `scripts/visual-remote-win.sh --update-baseline` e
  `scripts/visual-remote-linux.sh --update-baseline` eseguono il renderer del checkout **offscreen**
  con `--update-baseline` sull'host che possiede il tag, riportano indietro solo i file che
  corrispondono a quel tag in `tests/visual/baseline/`, e poi ripristinano il checkout remoto così
  che il suo prossimo `--pull` resti fast-forwardabile. È volutamente offscreen: l'insieme di
  riferimento è il render offscreen che il gate confronta, e un riferimento disegnato sul display
  romperebbe ogni run offscreen sullo stesso platform tag. Un run impacchettato con `--binary` rende
  e confronta, non riscrive mai i riferimenti: con esso il flag è rifiutato. Su Linux quel render
  offscreen fissa `DejaVu Sans` attraverso un file fontconfig temporaneo, che è il sans-serif del
  runner ubuntu: un desktop più nuovo il cui default è Noto Sans scriverebbe altrimenti un
  riferimento che nessuna run offscreen sul runner può uguagliare;
- la cartella è controllata, non guardata a occhio: solo le tre locale confrontate, solo PNG messi
  direttamente lì, e l'insieme sotto 12 MiB. Un dump casuale copiato dentro è rosso;
- rigenerare un'immagine richiede una giustificazione nel messaggio di commit, perché cambiare un
  riferimento ritira in silenzio la regressione che proteggeva;
- una run che scrive baseline stampa `wrote N baseline image(s) for <tag>` e va rivista come diff di
  immagini, mai mergiata alla cieca.

Una sessione di livello 3 su un host che ha le proprie baseline riporta quindi numeri veri, e gli
helper stampano il riepilogo del renderer invece del solo salto:

```console
$ scripts/visual-remote-linux.sh --update-baseline
visual-remote-linux: 30 baseline image(s) pulled into tests/visual/baseline (linux-x86_64)
visual-check: wrote 30 baseline image(s) for linux-x86_64
visual-remote-linux: 90 PNGs in artifacts/visual/remote-linux-<timestamp>
visual-remote-linux: PASS
```

```console
$ scripts/visual-remote-linux.sh
visual-check: diffed 30 of 30 image(s) against linux-x86_64
visual-remote-linux: 90 PNGs in artifacts/visual/remote-linux-<timestamp>
visual-remote-linux: PASS
```

Un tag nasce allo stesso modo sull'host che lo possiede: l'insieme Windows si produce al prossimo
boot di quell'OS, e finché non c'è un run di livello 3 su Windows dice chiaramente che non ha
confrontato nulla.

## Una lingua alla volta

La run predefinita disegna tutta la matrice: ogni locale spedita, poi la pseudo-locale. È la cosa
giusta per una sessione che ha toccato il layout, ma è sette volte il lavoro quando la domanda
riguarda una sola lingua — un'etichetta tedesca che sborda, un plurale russo che suona male.
Entrambi gli helper accettano `--locale`, e il valore arriva al renderer sull'host:

```console
$ BUILD_HOST_LINUX=<linux-host> scripts/visual-remote-linux.sh --locale de-DE
$ scripts/visual-remote-win.sh --host <user>@<windows-host> --locale ru-RU
```

Il codice è controllato in locale prima di caricare qualsiasi cosa, contro i cataloghi spediti
tramite `coachhud.i18n` stesso invece di una lista ripetuta in uno script di shell: un refuso è
`unknown locale 'xx-XX' (shipped: …)`, exit 1, e mai un `dump failed` sull'host. Senza `--locale`
la run stampa `locale: (whole matrix)` e disegna tutto.

## La walk scriptata viaggia nello stesso giro

Il livello 3 dimostra i pixel. Non dimostra che i widget dietro funzionino ancora: il renderer
disegna contenuti di esempio fissi, quindi un pulsante che ha perso il suo handler o una scheda che
non si costruisce più rende perfettamente. È `scripts/qa-walk.py` a chiudere quel buco, e raggiungere
due volte un host dual-boot per due domande è spreco: entrambi gli helper accettano `--walk`.

```console
$ BUILD_HOST_LINUX=<linux-host> scripts/visual-remote-linux.sh --walk
$ scripts/visual-remote-win.sh --host <user>@<windows-host> --walk
```

La walk gira dentro la stessa sessione, dopo il renderer, sullo stesso display: lì `--display`
significa il compositor vero, quindi i widget li costruisce il plugin di piattaforma reale e non
quello offscreen. Sull'host arriva come una riga in più del payload — `systemd-run --user --scope` su
Linux, il task `schtasks` una tantum su Windows — e i suoi artefatti (`walk.json` più uno screenshot
per passo) tornano in `artifacts/qa/remote-<os>-<timestamp>/`.

Due regole rendono il giro leggibile invece che ambiguo:

- il codice di uscita del renderer viene catturato **prima** che parta la walk e resta il contratto
  del payload, così un renderer rosso non viene mai riportato come walk verde e viceversa. Linux lo
  tiene in `visual` ed esce con quello; Windows mette `%ERRORLEVEL%` in `VISUAL_RC` e scrive quello
  nel file `.rc`;
- una walk che non esce `0` fa fallire il giro con `walk FAILED (exit N: <detail>)` ed exit 1,
  nominando il passo che si è rotto. Gli artefatti vengono comunque scaricati, perché lo screenshot
  del passo fallito è la prova.

`--walk` richiede il checkout — un build impacchettato non porta nessun albero `scripts/` — quindi
`--walk --binary` viene rifiutato in locale con exit 1 prima di caricare qualsiasi cosa. Un render
di routine non paga mai la walk: senza il flag il payload non nomina affatto `qa-walk.py`.

## Il passaggio manuale viaggia nello stesso giro

I pixel e i widget possono essere entrambi verdi mentre le cose che un runner strutturalmente non
può vedere sono ancora rotte: il DPI reale, un overlay sopra una finestra vera, la voce, uno screen
reader, la dimensione minima del compositor. `scripts/manual-pass.py` è il driver di quelle voci di
`tests/qa/manual.yaml`, e sia `scripts/visual-remote-win.sh --manual` sia
`scripts/visual-remote-linux.sh --manual` lo pianificano nello stesso giro interattivo del renderer
e della walk:

```console
$ scripts/visual-remote-win.sh --host <user>@<windows-host> --manual
$ scripts/visual-remote-linux.sh --host <user>@<linux-host> --manual
```

Nella sessione connessa costruisce i widget veri sul display vero e scrive un record JSON più le
sue prove — su Windows in `<BUILD_DIR>\manual-remote`, su Linux in `<REPO>/manual-pass-remote`
dentro lo scope utente — e il giro Linux lo riporta in
`artifacts/manual/remote-linux-<timestamp>/`. Ogni voce è `pass`, `fail` o `pending` con un motivo
dal vocabolario condiviso — `portal consent` è `other-os: down` su Windows e su Linux esercita il
portale screenshot vero, mentre `real gameplay cadence` è sempre `no game available` — e il giro
esce `0` quando nessuna voce è fallita, `1` quando una fallisce, `3` quando non c'è display reale o
runtime Qt.

Su Windows il controllo dell'overlay porta in cima il bersaglio Notepad sintetico senza attivarlo,
mostra il pannello e verifica che la finestra in primo piano non sia cambiata, misura contrasto
sopra una scena chiara, sfarfallio e lo stile click-through del pannello, poi chiude la finestra e
ripristina il desktop. Su Linux lo stesso giro apre un solo `xterm` sintetico quando è installato e
lo chiude su ogni percorso di uscita: su X11 il driver verifica il focus di input, i flag della
finestra e la forma di input XShape dell'overlay (zero rettangoli di input significa che i clic
arrivano alla finestra sotto), mentre su Wayland misura il rendering del pannello e lascia il
posizionamento al compositor. Le prove Linux sono l'albero AT-SPI (`atspi-tree.json`), i file WAV di
espeak-ng, il giro del portale screenshot e gli scatti dell'overlay. Il driver richiede il checkout
(un build impacchettato non porta l'albero `scripts/`), quindi `--manual --binary` viene rifiutato
in locale come `--walk --binary` su entrambi i sistemi. I suoi artefatti tornano in
`artifacts/manual/remote-<os>-<timestamp>/`; una voce manuale fallita fa fallire il giro con
`manual FAILED (exit N)` e il log torna come prova.

## Codici di uscita e motivi PENDING

Entrambi gli script seguono la convenzione del progetto: `0` PASS, `3` PENDING, `1` errore
di setup.

PENDING è ammesso solo per questi motivi, stampati alla lettera:

| Motivo | Significato |
| --- | --- |
| `other-os: down` | Dual boot: su quell'host non è in esecuzione questo sistema |
| `no interactive session` | Nessuno è connesso, la sessione è bloccata, o il task non parte |
| `no venv at BUILD_DIR` | Il checkout c'è ma non è installato: prima la build remota |
| `portal denied` | Il compositore ha negato la sessione, il renderer non è partito |
| `dump failed` | Il renderer è partito e ha fallito: le ultime 20 righe su stderr |

Un host mancante, una copia fallita o un checkout che non si aggiorna sono errori di setup
(`1`), mai PENDING.

## La prova di cattura passa dalla stessa porta

`scripts/probe-remote-win.sh` e `scripts/probe-remote-linux.sh` fanno parte dello stesso gruppo
di harness e risolvono lo stesso problema: la prova di cattura live deve girare nella sessione,
non nel login SSH. Su Windows è il task interattivo una tantum; su Linux è la lettura da logind
più `systemd-run --user --scope`. Su Linux la prova apre un solo `xterm` come bersaglio
sintetico su X11 (la voce Linux di `probe.synthetic_targets`) e usa la sorgente schermo del
portale su Wayland, chiude la finestra su ogni
percorso di uscita e rimuove i payload dall'host. Motivi PENDING e codici di uscita sono in
[la prova live](../capture/live-probe.it.md#la-stessa-prova-su-un-host-linux-via-ssh).

## Cosa gli script non fanno mai

Non installano niente, non cambiano DPI o risoluzione, non bloccano né sbloccano la
sessione, non avviano né portano in primo piano un gioco, e non lasciano dietro task,
payload o finestre. Il desktop resta esattamente come è stato trovato.
