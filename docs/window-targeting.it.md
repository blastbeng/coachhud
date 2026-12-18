# Scelta della finestra

CoachHUD guarda una sola finestra: quella che alleghi, con il mouse, dal selettore. Nulla viene
indovinato, non esiste un ripiego sull'intero schermo e nulla viene catturato finché non alleghi
una finestra esplicitamente.

## Cosa viene catturato

- **Solo l'area client** — niente barra del titolo, niente bordi, niente altre finestre sopra:
  il rettangolo passato al backend di cattura è l'area client della finestra allegata.
- **Pixel, in memoria.** Un frame esiste per la durata di una richiesta (o di un aggiornamento
  dell'anteprima) e poi viene scartato. Non viene mai scritto su disco se non lo chiedi tu con
  `--capture --debug-capture`, che conserva un PNG in `artifacts/capture/`.
- **Tramite API documentate e in user-mode.** Su Windows il backend predefinito è Windows
  Graphics Capture (`windows-capture`); `mss` legge la stessa regione con le API documentate del
  desktop. Su Linux il backend è `mss`, che richiede una sessione X11. Nessuna elevazione,
  nessun hook, nessun driver, nessuna interazione con gli anti-cheat.

Un frame viene inviato **solo al provider del modello che hai scelto**. Non viene mai mandato a
un motore di ricerca, a un backend di memoria o a un tool MCP.

## Il selettore

Il selettore segue il flusso del source picker di OBS:

1. Un elenco delle finestre candidate (titolo, processo, classe, dimensione) con filtro.
2. Un'anteprima dal vivo della finestra **selezionata**, aggiornata un paio di volte al secondo,
   in memoria.
3. Un bordo evidenziato disegnato attorno all'area client della finestra sullo schermo.

L'evidenziazione è solo una superficie di disegno: trasparente a mouse e tastiera, mai attivata,
mai in grado di prendere il focus. Il selettore è una normale finestra di dialogo da chiudere
prima di giocare; dopo l'allegamento l'app non toglie mai il focus al gioco.

Le finestre di CoachHUD stesso non sono mai candidate: l'app non si aggancia mai a se stessa,
così l'overlay non viene mai rimandato al modello. La riga di stato dice quante sono state
nascoste («1 finestra nascosta: questa app») invece di ometterle in silenzio.

Premendo **Allega** l'identità della finestra viene salvata nella configurazione. Tutto qui: la
cattura non parte in background.

## Identità della finestra

L'allegamento è salvato come dati, non come handle vivo:

| Chiave | Significato |
| --- | --- |
| `capture.target_process` | Nome dell'eseguibile del processo, confrontato senza distinzione di maiuscole e senza `.exe`. |
| `capture.target_class` | Classe della finestra, confrontata esattamente, senza distinzione di maiuscole. |
| `capture.target_title_regex` | Pattern opzionale sul titolo, ricerca senza distinzione di maiuscole. |
| `capture.target_hwnd` | Handle nativo, usato come **cache**: provato per primo, ignorato quando la finestra è stata ricreata con un handle nuovo. |

Ogni vincolo salvato deve corrispondere. Se la finestra allegata non è aperta l'app lo dice e
non cattura nulla — non sostituisce mai un'altra finestra.

## Riga di comando

Enumerazione e cattura singola esistono anche senza GUI, ed è così che i gate verificano il
sottosistema offline con il backend `fake`:

```sh
coachhud --list-windows                      # handle, processo, classe, dimensione, titolo
coachhud --capture                           # un frame della finestra allegata
coachhud --capture --debug-capture           # un frame conservato in artifacts/capture/
coachhud --set capture.backend=fake          # finestra sintetica, nulla viene letto dallo schermo
```

`--capture` riporta dimensione del frame, backend e dimensione codificata alla qualità
configurata. Fallisce con un messaggio utile quando nulla è allegato.

## Limiti e fallimenti onesti

- **Fullscreen esclusivo** può impedire sia la cattura sia l'overlay. L'app lo dice invece di
  restituire frame neri: passa il gioco a finestra senza bordi.
- **Wayland** cattura tramite il portale desktop, con la finestra di permesso del desktop e
  una regione dell'uscita come bersaglio; su quella sessione non c'è anteprima dal vivo. Vedi
  [Wayland](capture/wayland.md).
- **Xwayland** (un server X11 dentro una sessione Wayland) viene riconosciuto dalla sua
  estensione e segnalato allo stesso modo: l'elenco delle finestre funziona, i pixel no, perché
  il server rilegge solo le proprie finestre. `--capture` dice "Xwayland display" invece di
  mostrare un errore di protocollo X grezzo.
- **Finestre minimizzate e minuscole** sono filtrate dall'elenco; minimizzare la finestra
  allegata dopo l'allegamento fa fallire la cattura successiva con un messaggio.
- **Un bersaglio che non c'è viene segnalato, mai dato per scontato.** La finestra memorizzata
  viene cercata nell'elenco delle finestre allegabili, quindi chiudere il gioco non lascia
  dietro di sé una riga verde: `--doctor` risponde `WARN windows: …; attached: class Foo is not
  one of them, so the coach is paused (target lost or minimised)`, cioè la stessa pausa tipizzata
  che mostra l'indicatore. Riapri la finestra nella stessa esecuzione e il tick successivo riprende
  da solo. Ogni nuovo avvio dell'app parte sempre senza finestra allegata: scegli di nuovo la
  finestra dal selettore, come in OBS.
- **Finestre elevate** non vengono catturate in modo diverso: l'app gira senza elevazione, per
  scelta.

## Cosa la scelta della finestra non fa mai

- Non genera input, non sposta o ridimensiona la finestra del gioco, non le invia messaggi.
- Non legge la memoria dei processi, i file di gioco, i log o le cache.
- Non deduce ciò che non puoi vedere sullo schermo: niente fog of war, entità fuori schermo,
  cooldown nascosti.
- Non ispeziona il traffico di rete.

Vedi [Fair play](fair-play.md) per il contratto completo e i rischi residui.
