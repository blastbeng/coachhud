# Wayland

Wayland è la sessione predefinita sui desktop GNOME, KDE e wlroots attuali, ed è un
bersaglio **supportato**: CoachHUD cattura tramite il portale desktop, la stessa interfaccia
documentata che usa un registratore schermo. Quello che non può fare è leggere direttamente
la finestra di un'altra applicazione — nessun compositor lo consente a un client ordinario, e
provarci significherebbe forzare il compositor. Quindi il percorso è diverso, non più debole.

## Come viene preso un frame

1. `capture.backend = "auto"` diventa `wayland_portal` quando la sessione ha un display
   Wayland (`WAYLAND_DISPLAY`, oppure `XDG_SESSION_TYPE=wayland`).
2. Su "Ask now" l'app chiama `org.freedesktop.portal.Screenshot` sul bus di sessione con
   `interactive = false` e un `handle_token`, attende il segnale `Response` del portale (fino
   a `capture.portal_timeout`, 20 secondi per default) e legge il file che indica.
3. Il desktop può mostrare una **finestra di permesso**. CoachHUD la spiega nella UI e non la
   aggira mai: un rifiuto è un errore tipizzato e leggibile, non un crash. Una volta
   consentito, il desktop ricorda il permesso per l'app.
4. Il file viene letto, la regione configurata viene ritagliata, il frame ridotto, e il file
   che il portale ha restituito per quella richiesta viene cancellato. GNOME lo scrive nella
   cartella Immagini; lasciarlo lì vorrebbe dire uno screenshot salvato a ogni domanda,
   quindi viene rimosso esattamente quel file e nulla altro nella cartella. CoachHUD non
   scrive nessuna immagine se non passi `--capture-save`.

## La regione è il bersaglio

Un compositor non dice a un client ordinario quale finestra sta dove, quindi su Wayland il
selettore mostra **una sola sorgente: lo schermo**. Scegli cosa deve vedere il modello con un
ritaglio:

```toml
[capture]
backend = "wayland_portal"
region = "640,360,1280,720"   # x,y,larghezza,altezza in pixel dell'uscita; vuoto = tutta l'uscita
portal_timeout = 20
```

La pagina Window ha lo stesso campo accanto alle impostazioni del frame, con il suggerimento
che ne spiega il formato. I compositor che espongono le sorgenti finestra tramite il portale
potranno essere aggiunti senza cambiare questo contratto; fino ad allora il ritaglio è il
modo documentato e onesto di puntare a un gioco su Wayland, e `--doctor` lo dice
esplicitamente.

## Cosa cambia rispetto a X11, e perché

- **Nessuna anteprima dal vivo.** Ogni frame di anteprima sarebbe una nuova richiesta al
  portale — un prompt di permesso e un round trip ogni due secondi. La pagina Ask lo dice
  invece di mostrare un'immagine ferma o vuota; il modello riceve comunque un frame nuovo a
  ogni domanda.
- **Un frame per richiesta.** Questo è il portale `Screenshot`, non uno stream. Il percorso
  preferito `ScreenCast` richiede un decoder PipeWire (`[fast-capture]`,
  GStreamer/PyGObject) e viene usato solo quando quell'extra opzionale è importabile; il
  percorso screenshot in puro Python è il fallback che il prodotto garantisce.
- **La posizione dell'overlay dipende dal compositor.** Senza `wlr-layer-shell` il pannello è
  una normale finestra senza bordi, no-activate e click-through, e il compositor decide dove
  finisce. Vedi [delivery](../delivery/index.md) e [limitations](../limitations.md).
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

L'intero percorso è testato offline: `tests/test_portal.py` copre il percorso della
richiesta, l'`handle_token`, la mappatura di `Response`, gli errori di rifiuto e timeout, il
ritaglio della regione e la pulizia del file temporaneo contro un bus sostitutivo iniettato,
e un client portale finto restituisce un frame fisso così il grabber gira anche su una
macchina senza bus di sessione. Il job CI `xvfb` tiene intanto vivo il percorso X11.
