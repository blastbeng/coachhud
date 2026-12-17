# Wayland

Wayland è la sessione predefinita sui desktop GNOME, KDE e wlroots attuali, ed è un
bersaglio **supportato**: CoachHUD cattura tramite il portale desktop, la stessa interfaccia
documentata che usa un registratore schermo. Quello che non può fare è leggere direttamente
la finestra di un'altra applicazione — nessun compositor lo consente a un client ordinario, e
provarci significherebbe forzare il compositor. Quindi il percorso è diverso, non più debole.

## Come viene preso un frame

1. `capture.backend = "auto"` diventa `wayland_portal` quando la sessione ha un display
   Wayland (`WAYLAND_DISPLAY`, oppure `XDG_SESSION_TYPE=wayland`).
2. Dietro quell'unico backend ci sono due trasporti, e l'app dice quale ottieni:

   - **Flusso dal vivo — `org.freedesktop.portal.ScreenCast`.** Quando è installato l'extra
     opzionale `[fast-capture]`, l'app apre una sessione del portale (`CreateSession` →
     `SelectSources` → `Start`), prende il socket PipeWire da `OpenPipeWireRemote` e decodifica
     i frame con GStreamer (`pipewiresrc`). Una finestra di permesso, poi anteprima dal vivo e
     tick di coaching alla cadenza configurata. La pipeline scarta i buffer vecchi, quindi un
     modello lento non riproduce mai un frame superato.
   - **Uno screenshot per richiesta — `org.freedesktop.portal.Screenshot`.** Senza l'extra
     l'app chiama il portale screenshot con `interactive = false` e un `handle_token`, attende
     il segnale `Response` del portale (fino a `capture.portal_timeout`, 20 secondi per
     default) e legge il file che indica.
3. Entrambi i trasporti possono mostrare una **finestra di permesso**. CoachHUD la spiega
   nella UI e non la aggira mai: un rifiuto è un errore tipizzato e leggibile, non un crash.
   Una volta consentito, il desktop ricorda il permesso per l'app.
4. Il file viene letto, la regione configurata viene ritagliata, il frame ridotto, e il file
   che il portale ha restituito per quella richiesta viene cancellato. GNOME lo scrive nella
   cartella Immagini; lasciarlo lì vorrebbe dire uno screenshot salvato a ogni domanda,
   quindi viene rimosso esattamente quel file e nulla altro nella cartella. CoachHUD non
   scrive nessuna immagine se non passi `--debug-capture` con `--capture` o
   `--capture-probe`, e solo dentro `artifacts/`.

## La regione è il bersaglio

Un compositor non dice a un client ordinario quale finestra sta dove, quindi su Wayland il
selettore mostra **una sola sorgente: lo schermo**. Scegli cosa deve vedere il modello con un
ritaglio:

```toml
[capture]
backend = "wayland_portal"
region = "640,360,1280,720"   # x,y,larghezza,altezza in pixel dell'uscita; vuoto = tutta l'uscita
portal_timeout = 20
stream = true                 # usa il flusso ScreenCast quando esiste l'extra [fast-capture]
```

La pagina Window ha lo stesso campo accanto alle impostazioni del frame, con il suggerimento
che ne spiega il formato. I compositor che espongono le sorgenti finestra tramite il portale
potranno essere aggiunti senza cambiare questo contratto; fino ad allora il ritaglio è il
modo documentato e onesto di puntare a un gioco su Wayland, e `--doctor` lo dice
esplicitamente.

## Cosa cambia rispetto a X11, e perché

- **L'anteprima dipende dal trasporto.** Con l'extra `[fast-capture]` l'anteprima è dal vivo,
  perché il flusso è già aperto; senza, ogni frame di anteprima sarebbe una nuova richiesta al
  portale, quindi il selettore e la pagina Ask lo dicono esplicitamente invece di mostrare
  un'immagine ferma o vuota. Il modello riceve comunque un frame nuovo a ogni domanda.
- **Un frame per richiesta senza l'extra.** Quello è il portale `Screenshot`, non uno stream.
  `--doctor` dice quale trasporto hai: la riga `portal` riporta il flusso ScreenCast oppure il
  portale screenshot con il motivo per cui il flusso non gira (manca l'extra, manca il plugin
  PipeWire, oppure il desktop non espone `ScreenCast`). Il percorso screenshot in puro Python è
  il fallback garantito e non dipende mai da un binding Python di sistema.
- **Installare l'extra.** `pip install -e ".[fast-capture]"` dentro il venv del progetto porta
  PyGObject; il runtime GStreamer e il suo plugin PipeWire arrivano dalla distribuzione
  (`gstreamer1.0-pipewire` su Debian/Ubuntu). Nulla è obbligatorio: senza entrambi l'app
  funziona, uno screenshot alla volta.
- **Il pannello si ancora quando il compositor lo consente.** Con l'extra opzionale
  `[layer-shell]` (pywayland) e un compositor che espone `zwlr_layer_shell_v1`, il pannello
  apre una propria layer surface sul layer top, ancorata all'angolo configurato con i margini
  configurati, e l'input resta sospeso: click-through e no-activate sono il contratto, non
  un'opzione. Senza l'extra, o su un compositor che non espone il global, il pannello è una
  normale finestra senza bordi, no-activate e click-through, e il compositor decide dove
  finisce. La riga `delivery` di `--doctor` dice quale percorso è in uso, così il limite è una
  risposta stampata e non qualcosa da dedurre da un pannello fuori posto:
  `overlay: frameless click-through window, anchored to the compositor's layer shell` oppure
  `overlay: frameless click-through window, placement decided by the compositor (no
  [layer-shell] binding installed)`. Vedi [delivery](../delivery/index.md) e
  [limitations](../limitations.md).
- **Le hotkey globali** esistono solo tramite il portale GlobalShortcuts. La GUI e la
  modalità continua sono sempre disponibili, quindi nessuna funzione richiede una hotkey.

## Quando non funziona

`--doctor` ha una riga `portal` che nomina il motivo esatto:

```console
$ coachhud --doctor | grep portal
WARN portal: Wayland screenshot portal unavailable: no session bus (DBUS_SESSION_BUS_ADDRESS is unset)
$ coachhud --doctor | grep portal
WARN portal: Wayland screenshot portal unavailable: this desktop exposes no
  org.freedesktop.portal.Screenshot: install the portal backend of your desktop
```

- **Un login SSH nudo** non ha bus di sessione: avvia l'app dalla sessione grafica.
- **Un desktop senza backend del portale** ha bisogno di un pacchetto
  (`xdg-desktop-portal-gnome`, `xdg-desktop-portal-kde`, `xdg-desktop-portal-wlr`, …). Il
  servizio è nelle [dipendenze di sistema](../development/system-dependencies.md).
- **Una finestra negata o senza risposta** viene riportata come `PortalDenied` /
  `PortalTimeout` con l'azione da fare, e il resto dell'app continua a funzionare.

## Xwayland

Su una sessione Wayland con Xwayland hai anche `DISPLAY` impostato, e l'elenco finestre
funziona — ma `mss` rilegge solo le finestre di Xwayland, quindi i pixel tornano neri o
falliscono. CoachHUD riconosce l'estensione `XWAYLAND` e lo dice, rimandando qui, invece di
mostrare un errore di protocollo X grezzo. Fissa `capture.backend = "wayland_portal"` se il
riconoscimento non è quello che vuoi.

## Test

L'intero percorso è testato offline, senza compositor, senza PipeWire e senza GStreamer:
`tests/test_portal.py` copre il percorso della richiesta screenshot, l'`handle_token`, la
mappatura di `Response`, gli errori di rifiuto e timeout, il ritaglio della regione e la
pulizia del file temporaneo contro un bus sostitutivo iniettato; `tests/test_portal_stream.py`
copre la negoziazione ScreenCast (`CreateSession` → `SelectSources` → `Start` →
`OpenPipeWireRemote`), la geometria della sorgente, la finestra annullata, il desktop senza
l'interfaccia, il flusso fermo, il fallback quando manca il decoder, e il grabber che preferisce
il flusso senza mai toccare il portale screenshot mentre gira. Un client portale finto e un
flusso finto restituiscono frame fissi, così il grabber gira anche su una macchina senza bus di
sessione. Il job CI `test-x11` tiene intanto vivo il percorso X11.
