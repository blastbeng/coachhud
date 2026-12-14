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
- Il frame viene ridotto a `capture.max_width` (1280 per default) e codificato in JPEG alla
  qualità `capture.jpeg_quality` — mai ingrandito.
- Nulla viene scritto su disco. Nessuna immagine viene salvata se non passi `--capture-save`,
  oppure `--debug-capture` con la prova dal vivo; su Wayland il file che il portale ha creato
  per la richiesta viene rimosso appena letto.
- Un frame lascia la macchina solo come immagine di una richiesta al provider che hai scelto.
  Non viene mai inviato a un motore di ricerca o a un tool MCP.
