# Backend di cattura

CoachHUD legge i pixel di **una** finestra o regione, tramite l'API documentata e in spazio
utente che usa un registratore schermo. Non eleva mai i privilegi, non aggancia altri
processi e non genera input. Quale API viene usata dipende dalla sessione:

| Sessione | Backend | Come arrivano i pixel |
| --- | --- | --- |
| Windows 10/11 | `windows_capture` | Windows Graphics Capture (WinRT), con `mss` come fallback |
| Linux, X11 | `mss` | `XGetImage` sul rettangolo client della finestra allegata |
| Linux, Wayland | `wayland_portal` | `org.freedesktop.portal.Screenshot` sul bus di sessione |
| Test, CI, `--self-test` | `fake` | Un frame sintetico, nulla viene letto dallo schermo |

`capture.backend = "auto"` sceglie la riga che corrisponde alla sessione; puoi fissare un
backend nella pagina Window o con `--set capture.backend=...`. `--doctor` stampa quale
backend userebbe e perché, e `--capture` cattura esattamente un frame con quello.

## Pagine

- [Windows](windows.md) — Graphics Capture, fallback `mss`, fullscreen esclusivo.
- [X11](x11.md) — `mss`, riconoscimento di Xwayland, geometria multi-monitor.
- [Wayland](wayland.md) — il portale desktop, il consenso, la regione, i limiti dell'anteprima.
- [Prova dal vivo e consenso](live-probe.md) — leggere una finestra vera per dimostrare il
  percorso, e nient'altro.

## Cosa hanno in comune tutti i backend

- Il bersaglio viene allegato **esplicitamente**, dal selettore, e memorizzato come processo,
  classe della finestra, un pattern sul titolo quando nessuno dei due esiste, e l'handle
  nativo come cache. Nulla viene indovinato e nulla ricade su "tutto lo schermo" alle tue
  spalle.
- Viene catturata **solo l'area client** della finestra allegata, mai la barra del titolo o i
  bordi.
- Il frame viene ridotto a `capture.max_width` (1920 per default) e codificato in JPEG alla
  qualità `capture.jpeg_quality` — mai ingrandito.
- Nulla viene scritto su disco. Nessuna immagine viene salvata se non passi `--debug-capture`
  con `--capture` o con la prova dal vivo, e solo dentro la cartella `artifacts/`, ignota a git
  e svuotata all'inizio di ogni esecuzione; su Wayland il file che il portale ha creato per la
  richiesta viene rimosso appena letto.
- Un frame lascia la macchina solo come immagine di una richiesta al provider che hai scelto.
  Non viene mai inviato a un motore di ricerca o a un tool MCP.
- Le parti del frame che indichi in `capture.redaction` vengono coperte prima che qualcosa veda
  il frame — anteprima, rilevatore di cambi e richiesta allo stesso modo — così una chat in
  overlay, una webcam o un name tag non raggiungono mai il modello. La maschera vive in memoria
  e non viene mai scritta su disco.

## Mascherare parte del frame

Un overlay di streaming, una bolla della webcam o un name tag non sono il gioco, e non devono
far parte di ciò su cui il coach ragiona. `capture.redaction` è una lista di rettangoli, ognuno
scritto come `left,top,width,height` in frazioni del frame da 0 a 1:

```toml
[capture]
redaction = ["0.72,0.00,0.28,0.20", "0.00,0.80,0.25,0.20"]
```

Il primo copre l'angolo in alto a destra (una chat), il secondo quello in basso a sinistra (una
webcam). Il rettangolo viene riempito di nero sul frame nel momento in cui viene catturato, così
l'anteprima dal vivo, il rilevatore di cambi e la richiesta vedono tutti i pixel mascherati e
l'originale non lascia mai il grabber. Le frazioni invece dei pixel mantengono la maschera al suo
posto quando la finestra viene ridimensionata, il DPI cambia o il grabber riduce il frame. Una
voce malformata viene ignorata e registrata, mai indovinata.

## Risoluzione, e quanto costa

`capture.max_width` è l'unica impostazione che cambia quanto il coach riesce davvero a leggere.
È un compromesso fra token dell'immagine e leggibilità, e al default vince la leggibilità: 1920
dà un frame 1080p pieno, sufficiente per un quest tracker, una riga di sottotitoli o il nome di
un oggetto.

La misura dietro quel default, su una sessione 2560x1440 con il modello incluso: con
`max_width = 1280` (frame 1280x720) la stessa domanda riceveva "controlla lo schermo per
l'obiettivo attuale", mentre a 1920 il modello leggeva i cinque nomi delle quest e i loro
passaggi. Sotto circa 1600 un HUD denso smette di essere testo e diventa forme.

Abbassalo quando alleni una scena scarna e vuoi spendere meno token, o su una connessione a
consumo; alzalo a 2560 per il testo delle interfacce in 4K. Nulla viene mai ingrandito, quindi un
frame più largo della finestra non cambia niente, e su una finestra 1080p il default è già tutta
la finestra.
