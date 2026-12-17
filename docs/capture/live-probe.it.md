# Prova di cattura dal vivo e consenso

I gate non toccano mai il tuo schermo: ogni verifica automatica usa il backend `fake` e frame di
fixture, così la CI è deterministica e nessun test dipende da un gioco aperto. La prova dal vivo
è l'altra metà della promessa — l'unico modo per dimostrare che una finestra **vera**, su un
desktop **vero**, passa davvero dal percorso di cattura, senza trasformare quella prova in un
blocco.

È opportunistica per progetto. Quando non può girare dice perché e non succede altro: non è mai
rossa, non viene ritentata in loop e non è mai il motivo per cui una build fallisce.

## Senza la tua scelta non si cattura nulla

Una prova lanciata senza una finestra esplicita non cattura niente:

- da riga di comando, `--capture-probe` elenca le finestre che potrebbe leggere e si ferma;
- con `--probe-window <sottostringa>` sei tu a nominare la finestra — un handle nativo, oppure
  una sottostringa del titolo, del processo o della classe;
- nella pagina Finestra, **Prova la cattura…** ti chiede di sceglierne una dallo stesso elenco.

Scegliere la finestra *è* il consenso. Niente viene selezionato in automatico, e l'app non
ripiega mai su "tutto lo schermo" quando il nome non corrisponde.

## L'elenco dei candidati

Non ogni finestra sul desktop è un candidato. L'elenco tiene le finestre visibili e non
minimizzate, e scarta:

- desktop, pannelli, dock e helper della shell (`explorer`, `gnome-shell`, `plasmashell`,
  `kwin_*`, `xfce4-panel`, `waybar`, …);
- le finestre di CoachHUD stesso, per nome del processo e per titolo;
- le finestre di un processo noto di **anti-cheat a livello kernel** (`EasyAntiCheat.exe`,
  `BEService.exe`, `vgc.exe`, `GameMon64.des`, `xhunter1.sys`, `FACEIT`, `ESEA`, `PunkBuster`,
  `mhyprot`, …) — scartate con una sola riga di log, perché una prova non deve mai essere il
  motivo per cui qualcuno si ritrova a discutere un ban;
- le finestre che appartengono a un profilo `online` — riconosciute dal nome del gioco, oppure
  dall'identità di cattura salvata quando il profilo attivo è `online` — perché un profilo
  `online` è escluso da ogni verifica automatica, allowlist o no.

`capture.probe_allowlist` restringe ulteriormente: metti nomi di processo o sottostringhe di
titolo e vengono offerte solo le finestre corrispondenti. Lasciandola vuota vengono offerte
tutte le finestre applicative ordinarie che hanno passato i filtri qui sopra, e la scelta resta
tua.

La pagina Finestra tiene quella lista come elenco a cui aggiungi e da cui togli con il mouse, e
rifiuta una voce che è un percorso (`/usr/bin/xterm`, `C:\Windows\notepad.exe`) o un carattere
jolly (`note*`): verrebbero salvate e poi non corrisponderebbero a nulla per tutta la vita del
profilo. Una voce con i due punti va bene — i titoli dei giochi li usano. Un `config.toml`
scritto a mano passa dalla stessa regola, e una lista che resta senza voci utilizzabili resta un
filtro che non offre nulla invece di allargarsi da sola a ogni finestra.

`probe.synthetic_targets` è l'altro lato dello stesso filtro: le finestre sintetiche dichiarate
che l'harness di test può aprire per validare la cattura senza nessun gioco in esecuzione. Il
default è `notepad` su Windows e `xterm` su Linux — quei due nomi sono tutta la lista che
l'harness può creare — e la prova offre una finestra di uno di loro, con o senza allowlist.
Il confronto è sul nome del processo, mai sul titolo, e ogni filtro di sicurezza qui sopra
vince ancora: una finestra di anti-cheat, di un profilo `online`, di CoachHUD stesso o della
shell non viene mai offerta, dichiarata o no.

Limite onesto: la prova vede il proprietario di una finestra, non un driver caricato. Un gioco
che non mostra mai un processo di anti-cheat non è distinguibile a questo livello da un gioco
che non ne ha, quindi le regole del fair play valgono comunque per te: prova un gioco
single-player, e leggi [Fair play](../fair-play.md).

## Cosa fa la prova

1. Elenca le finestre e costruisce l'elenco dei candidati descritto sopra.
2. Legge esattamente un frame della finestra che hai nominato, con il backend della sessione —
   `windows_capture` su Windows, `mss` su X11, il portale del desktop su Wayland.
3. Verifica quel frame:
   - non è vuoto (un colore piatto significa una finestra esclusiva a schermo intero, protetta
     da DRM o bloccata, e il referto lo dice);
   - la larghezza rispetta `capture.max_width`;
   - corrisponde all'area client della finestra, per larghezza e proporzioni.
4. Spinge il frame nella pipeline vera con il provider **`echo`**, su una copia della
   configurazione con consegna, ricerca, memoria e MCP spenti. Il frame arriva al livello del
   modello, la risposta è generata in locale e niente lascia la macchina.
5. Butta il frame.

Nessun avvio, nessun passaggio in primo piano, nessuna attivazione di finestra: la prova si
aggancia solo a una finestra che c'è già. Nell'app non esiste codice di avvio, e il gate di
hygiene fa fallire la build se ne compare uno.

## Dove finisce il frame, e come viene cancellato

Di norma da nessuna parte. Il frame vive in memoria per la durata della prova e viene scartato.
L'unica modalità che scrive un'immagine è `--debug-capture`, che la tiene in
`artifacts/capture-probe/` — ignorata da git, svuotata all'inizio di ogni prova, mai allegata a
una release:

```sh
coachhud --capture-probe --probe-window Arena --debug-capture
```

## Il referto

Una riga, sempre della stessa forma:

```
capture-probe: PASS (window: game.exe)
capture-probe: PENDING (no candidate window (nothing visible matches; see --list-windows))
capture-probe: PENDING (no window confirmed — pass --probe-window <title-substring> or use the probe button in the Window page; nothing was captured)
capture-probe: PENDING (blank frame: the window-capture API returned one flat colour …)
capture-probe: PENDING (no candidate matches 'Arena' (candidates: …))
```

`PASS` significa che un frame vero è stato letto da una finestra vera, corrispondeva alla
finestra che dichiara e ha attraversato la pipeline locale. `PENDING` porta il motivo esatto,
che è la parte utile di una segnalazione.

## La stessa prova su un host Windows, via SSH

Una macchina Windows raggiunta via SSH non è un desktop: `sshd` lancia i suoi figli nella
**sessione 0**, che non ha una window station interattiva, quindi un processo avviato così non
vede finestre e la prova può solo riportare `PENDING (no candidate window)`. Per questo il
repository porta lo script che lo fa come si deve:

```sh
BUILD_HOST_WIN=<utente>@<host-windows> scripts/probe-remote-win.sh
scripts/probe-remote-win.sh --host <utente>@<host-windows> --window mspaint.exe --match Paint
scripts/probe-remote-win.sh  # --dry-run subito dopo la riga dell'host
```

Cosa fa, in ordine: verifica che l'host risponda, verifica che ci sia un checkout con `.venv`
sotto `WIN_BUILD_DIR` (`G:\coachhud-build` per default), copia lì un `.cmd` usa-e-getta, crea
un task con `/it` così gira **dentro la tua sessione desktop**, lo esegue, aspetta il referto,
lo stampa e poi cancella il task, il `.cmd` e la finestra di test su ogni percorso di uscita.

La finestra di test è `notepad.exe` per default; `--window`/`--match` cambiano il processo da
aprire e la sottostringa con cui la prova lo cerca. Non installa nulla, non eleva nulla e non
avvia mai un gioco: apre una normale finestra applicativa, prova quella e la chiude.

Codici di uscita: `0` PASS, `3` PENDING (host giù, nessun referto, o prova essa stessa in
pending), `1` errore di preparazione con il motivo esatto. Host e utente **non** stanno mai nel
repository: arrivano da `--host`, da `BUILD_HOST_WIN`/`BUILD_HOST`, da `./.build.env` o da
`~/.config/coachhud/build.env`, tutti ignorati da git — la stessa convenzione di
`scripts/build-remote.sh`.

Imposta `COACHHUD_BUILD_ENV` per indicare agli script un solo dotenv invece delle due posizioni
predefinite, oppure alla stringa vuota per non leggerne nessuno: un'esecuzione automatica lo usa
perché un `.build.env` locale dello sviluppatore non ne cambi il risultato.

L'ultima esecuzione su un desktop Windows 11 reale, alla lettera — quella macchina aveva
ancora il vecchio `capture.max_width = 1280` (il default di oggi è 1920, che tiene
leggibile il testo piccolo dell'HUD):

```
  frame: 1280x682 from windows_capture
  not blank: pixel deviation 13.1
  width 1280 <= 1280 cap
  client area matches the window (1908x1017)
  pipeline: frame accepted, echo answer returned
capture-probe: PASS (window: Notepad.exe)
```

## La stessa prova su un host Linux, via SSH

Anche un login SSH su Linux non è un desktop: non c'è `DBUS_SESSION_BUS_ADDRESS`, non c'è
`XDG_RUNTIME_DIR` e non c'è `DISPLAY`/`WAYLAND_DISPLAY`, quindi il processo non vede finestre e
non raggiunge i portali. `scripts/probe-remote-linux.sh` entra nella sessione invece di
arrendersi:

```sh
BUILD_HOST_LINUX=<utente>@<host-linux> scripts/probe-remote-linux.sh
scripts/probe-remote-linux.sh --host <utente>@<host-linux> --window xterm --match xterm
scripts/probe-remote-linux.sh --dry-run   # mostra i due payload, non esegue nulla
```

Cosa fa, in ordine: verifica che l'host risponda, verifica che ci siano il checkout e il suo
`.venv` sotto `LINUX_BUILD_DIR` (`$HOME/coachhud-build` per default, risolto sull'host stesso),
chiede a logind la tua sessione grafica (`loginctl show-session … -p Active -p Type -p Display
-p WaylandDisplay`), copia lì due payload ed esegue la prova dentro il tuo scope utente con
`systemd-run --user --scope`, che è dove il display vive davvero.

La finestra sintetica segue la sessione. Su **X11** apre esattamente un `xterm`, aspetta che
l'enumerazione dell'app lo veda, prova quella finestra e la chiude su ogni percorso di uscita,
errori compresi. Su **Wayland** non apre nessuna finestra e non ne ha bisogno: il compositor non
espone le finestre delle altre applicazioni, quindi il bersaglio è la sorgente schermo del
portale (`portal:screen`) e la regione è quella già scelta nella configurazione. È un terminale,
mai un gioco; non installa nulla, non eleva nulla, non usa URI di launcher.

Codici di uscita: `0` PASS, `3` PENDING, `1` errore di preparazione. Il PENDING è stampato alla
lettera come `probe-remote-linux: PENDING (<motivo>)`, con uno fra `other-os: down`,
`no interactive session`, `no venv at BUILD_DIR`, `portal denied`, `probe pending` — e sopra
compare il referto della prova, così il motivo che serve a una persona non va perso. Un host
senza `xterm` è un errore di preparazione con il suggerimento, non un PENDING.

Su un host senza desktop connesso — lo stato normale di una macchina di build — la risposta
onesta è una riga, e i payload vengono rimossi all'uscita:

```
probe-remote-linux: PENDING (no interactive session)
```

## Attivala una volta

La prima esecuzione stampa un avviso di un paragrafo, perché leggere una finestra è un'azione
reale. Registra che l'hai letto con:

```sh
coachhud --set capture.probe_consent=true
```

La pagina Finestra salva lo stesso flag quando confermi lì una prova, e lo scrive subito invece
che al prossimo Salva: l'esecuzione che ha dato il consenso è quella che lo registra. La stessa
pagina mostra lo stato a parole, offre **Revoca il consenso** con un clic e scrive la revoca
allo stesso modo — la prova successiva mostra di nuovo l'avviso. Il consenso è una presa d'atto,
non una licenza a catturare da sola: ogni esecuzione richiede comunque una finestra che hai
nominato. `coachhud --doctor` riporta la presa d'atto e l'allowlist che applicherebbe, così una
domanda di supporto su una prova parte dalla stessa riga che hai già.
