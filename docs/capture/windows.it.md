# Windows

Windows 10 e 11 sono il bersaglio principale: `windows_capture` usa Windows Graphics Capture
(WinRT), l'API documentata in spazio utente che usa un registratore, e ricade su `mss`
quando la libreria di cattura non si carica.

## Quale backend gira

```console
> CoachHUD.exe --doctor
PASS capture: windows-capture (Windows Graphics Capture), Fake Game — Practice Arena, downscaled to 1920px wide at most
PASS windows: 3 attachable window(s) via win32
```

- `capture.backend = "windows_capture"` — Graphics Capture. Una sessione di cattura viene
  avviata per ogni grab, il frame viene copiato in un'immagine mentre la sessione è ancora
  viva e la sessione viene fermata subito dopo, quindi nulla resta attivo tra una domanda e
  l'altra e il buffer nativo non viene mai letto dopo la chiusura.
- `capture.backend = "mss"` — un grab a rettangolo con `BitBlt`/`GetWindowRect`. È il
  fallback automatico quando manca la libreria di cattura, e la scelta da fare se un driver
  si comporta male con Graphics Capture.
- `capture.backend = "auto"` — Graphics Capture, con il fallback qui sopra.

L'identità della finestra allegata è `process`, `window_class`, un pattern sul titolo quando
nessuno dei due esiste, e `hwnd` come cache. Li scrive tutti il selettore; non digiti mai un
handle.

## Fullscreen esclusivo

Un gioco in fullscreen esclusivo può rifiutare sia la cattura sia l'overlay: il desktop non è
composto, quindi non c'è nulla che un'API in spazio utente possa leggere. CoachHUD riconosce
il frame vuoto o nero e dice "passa il gioco a finestra senza bordi" — non finge che abbia
funzionato.

## Contenuti protetti

Le superfici video DRM e alcune finestre protette dall'anti-cheat restituiscono un frame nero
dall'API documentata. Non esiste bypass, per design: le regole di fair play di questo
progetto vietano hooking, injection e ispezione dei processi, e qualsiasi tentativo di
aggirare la cattura protetta sarebbe esattamente questo.

## Build ed esecuzione

`coachhud-win64.zip` dall'[ultima release](https://github.com/blastbeng/coachhud/releases)
contiene la build onedir (`CoachHUD.exe` nella radice). Estraila dove vuoi fuori da
`Program Files`; non c'è installer, né prompt di elevazione, né scrittura nel registro.
Compilala tu con `scripts/build-exe.ps1` dentro il `.venv` del progetto — vedi
[building](../building.md).
