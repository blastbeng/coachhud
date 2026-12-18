# Dipendenze di sistema

CoachHUD è un'applicazione Python: tutto ciò che *importa* arriva dall'ambiente virtuale
del progetto. Quello che l'ambiente virtuale non può fornire sono le librerie C che Qt e i
backend di cattura caricano a runtime: su un'installazione Linux minimale la finestra non
parte senza di esse. Questa pagina le elenca, spiega perché servono e descrive l'unico
modo supportato per installarle.

## La regola

- I pacchetti Python vivono in `.venv` e solo lì (vedi [Contributing](../contributing.md)):
  nulla di questa pagina è un pacchetto Python.
- Le librerie di sistema vengono da **un solo manifest**, `scripts/system-deps.txt`.
- `scripts/system-deps.sh --check` **riporta** cosa manca ed esce con 1: è il primo passo
  di ogni catena di gate e non installa mai niente.
- `make deps` (`scripts/system-deps.sh --install`) è l'azione esplicita, una volta per
  sessione, che installa in locale i pacchetti mancanti.
- `scripts/system-deps.sh --optional` riporta il gruppo **optional** — la voce di sistema —
  ed **esce sempre con 0**: un gate non deve mai fallire per un pacchetto di cui l'app può
  fare a meno.
- Su Windows non si installa nulla di tutto questo: lì l'ambiente virtuale basta. Il runner
  CI Windows scarica i font Noto CJK giapponese e cinese semplificato (coreano e thai sono
  già nell'immagine) dalla revisione fissata nella cartella dei font di sistema, così il
  gate visivo per locale verifica i glifi di ogni catalogo spedito anche lì; un desktop
  Windows ha le stesse famiglie e nessun file di font viene mai committato.

```console
$ scripts/system-deps.sh --check
system packages: all 22 present
$ scripts/system-deps.sh --list
PACKAGE                VERSION                    REASON
libgl1                 1.7.0-1+b2                 OpenGL entry point Qt links against, >=1.6
...
```

## Cosa contiene il manifest, e perché

| Pacchetto | Perché serve |
| --- | --- |
| `libgl1`, `libegl1` | Superfici GL ed EGL di Qt: finestra, overlay e anteprima dal vivo. |
| `libfontconfig1` | Ricerca dei font per ogni etichetta, overlay compreso. |
| `libdbus-1-3` | Il bus di sessione su cui vivono il keyring e i portali desktop. |
| `libxkbcommon-x11-0` | Mappatura della tastiera nel plugin `xcb` di Qt. |
| `libxcb-cursor0` | Requisito rigido del plugin `xcb` da Qt 6.5. |
| `libxcb-icccm4`, `libxcb-image0`, `libxcb-keysyms1`, `libxcb-render-util0`, `libxcb-xkb1` | Il resto delle dipendenze del plugin `xcb`. |
| `libxcb-randr0`, `libxcb-xinerama0` | Geometria dei monitor, per posizionare il pannello sullo schermo giusto. |
| `libxcb-shape0` | Finestre overlay sagomate e click-through. |
| `libx11-6`, `libx11-xcb1`, `libxext6` | `XGetImage` tramite `mss`, il percorso di cattura X11, e il ponte Xlib/XCB. |
| `xdg-desktop-portal` | `org.freedesktop.portal.Screenshot` su D-Bus, il percorso di cattura Wayland. |
| `fonts-noto-cjk`, `fonts-thai-tlwg` | Glifi per le interfacce giapponese, coreana, cinese semplificata e thai e per l'overlay. Nessun blob di font viene distribuito, quindi il controllo tofu richiede i font di sistema per ogni locale spedita. |
| `xvfb`, `x11-utils` | Solo per i gate: un server X headless e `xmessage`, un client reale a cui il test di cattura si aggancia. |

Il *backend* del portale del desktop (`xdg-desktop-portal-gnome`,
`xdg-desktop-portal-kde`, `xdg-desktop-portal-wlr`, …) è installato dal desktop e non è
deliberatamente nel manifest: nominare un backend sarebbe sbagliato su ogni altro desktop.
Se `--doctor` segnala che il portale non è raggiungibile, installa il backend della tua
sessione.

## Il gruppo optional: la voce, il girato e il decoder Wayland live

Il manifest dichiara i pacchetti in gruppi con una riga di commento `# group: <nome>`;
tutto ciò che non ha un marcatore è `required`, ed è quello che coprono `--check` e
`make deps`. Un blocco è marcato `optional` e contiene i pacchetti di cui il prodotto può fare
a meno:

| Pacchetto | Perché serve |
| --- | --- |
| `speech-dispatcher` | `spd-say`, il motore vocale che il backend TTS `system` chiama su Linux. |
| `espeak-ng` | Il sintetizzatore che `speech-dispatcher` usa quando non c'è un'altra voce. |
| `ffmpeg` | Il girato per il `replay-corpus/` locale: un video di gioco viene estratto in frame PNG. Solo harness. |
| `gstreamer1.0-plugins-base` | `appsink` e `videoconvert`, gli estremi della pipeline Wayland `ScreenCast`. |
| `gstreamer1.0-plugins-good` | La negoziazione `video/x-raw,format=RGB` con cui quella pipeline finisce. |
| `gstreamer1.0-pipewire` | `pipewiresrc`, l'elemento che legge il nodo PipeWire del portale. |

Sono volutamente fuori dal gate. L'app funziona senza: la scheda Voice riporta *system voice
unavailable: install speech-dispatcher (spd-say)*, il pallino di stato resta grigio, il
grabber Wayland ricade su uno screenshot per richiesta e ogni altro canale continua a
funzionare; solo l'acquisizione del girato richiede davvero `ffmpeg`. Solo `--optional` guarda
questo gruppo, e non fallisce mai una build:

```console
$ scripts/system-deps.sh --optional
optional: speech-dispatcher (needs >=0.9) — spd-say: the Linux system TTS engine the voice settings call, >=0.9
optional: espeak-ng (needs >=1.49) — the synthesizer speech-dispatcher drives by default, >=1.49
optional: gstreamer1.0-pipewire (needs >=0.3) — pipewiresrc: the element that reads the portal's PipeWire node, >=0.3
optional system packages: 3 not installed — the app works without them: the voice
  settings name the system voice, the picker stays on one screenshot per request without
  the PipeWire elements, and footage acquisition needs ffmpeg. Install what you want with
  your package manager; no gate and no release depends on this group.
$ echo $?
0
```

Installali con il tuo gestore di pacchetti (`sudo apt install speech-dispatcher espeak-ng` su
Debian e Ubuntu); `make deps` installa di proposito solo il gruppo required, così un'azione
esplicita del gate non trascina dentro un pacchetto di cui il prodotto può fare a meno.

## Installare

```console
$ make deps
system-deps: refreshing the apt cache (older than 24h)
system-deps: installing libxcb-cursor0
system-deps: installed libxcb-cursor0 0.1.5-1
system-deps: done
```

Il percorso di installazione è volutamente stretto:

- Prima si prova `sudo -n true`. Se sudo chiederebbe una password, lo script stampa i
  pacchetti mancanti, stampa `PENDING` ed esce con 3 — il codice del progetto per
  "saltato, in sospeso, motivo su stderr". Non attende mai input e non chiede mai una
  password.
- `apt-get update` gira solo se la cache locale ha più di 24 ore.
- I pacchetti già presenti, a una versione sufficiente, vengono saltati.
- Esegue `apt-get install -y --no-install-recommends` solo per i pacchetti mancanti, poi
  verifica ognuno e falla in modo rumoroso se qualcosa manca ancora.
- Non esegue mai `upgrade`, `dist-upgrade`, `autoremove`, `purge` o `remove`, non aggiunge
  PPA, non installa pacchetti Python e non tocca `/usr/lib/python3*`.

## Se un pacchetto non si può installare

Segna i controlli coinvolti come PENDING invece di fingere: i gate riportano
`system-deps: N package(s) missing or too old`, e `--doctor` nomina il sottosistema che
non può partire. L'applicazione resta usabile per le parti che non richiedono la libreria
mancante — per esempio la cattura degrada a `fake` quando la GUI non è disponibile via SSH.

## Fedora e Arch (indicazioni non testate)

Il manifest è scritto per Debian e Ubuntu, le distribuzioni su cui il progetto è
sviluppato e testato. Gli equivalenti, dagli stessi nomi di libreria:

| Debian/Ubuntu | Fedora | Arch |
| --- | --- | --- |
| `libgl1`, `libegl1` | `mesa-libGL`, `mesa-libEGL` | `mesa` |
| `libfontconfig1` | `fontconfig` | `fontconfig` |
| `libdbus-1-3` | `dbus-libs` | `dbus` |
| `libxkbcommon-x11-0` | `libxkbcommon-x11` | `libxkbcommon-x11` |
| `libxcb-cursor0` | `xcb-util-cursor` | `xcb-util-cursor` |
| `libxcb-icccm4` | `xcb-util-wm` | `xcb-util-wm` |
| `libxcb-image0` | `xcb-util-image` | `xcb-util-image` |
| `libxcb-keysyms1` | `xcb-util-keysyms` | `xcb-util-keysyms` |
| `libxcb-randr0` | `libxcb` | `libxcb` |
| `libxcb-render-util0` | `xcb-util-renderutil` | `xcb-util-renderutil` |
| `libxcb-shape0`, `libxcb-xinerama0`, `libxcb-xkb1` | `libxcb` | `libxcb` |
| `libx11-6`, `libx11-xcb1`, `libxext6` | `libX11`, `libXext` | `libx11`, `libxext` |
| `xdg-desktop-portal` | `xdg-desktop-portal` | `xdg-desktop-portal` |
| `fonts-noto-cjk`, `fonts-thai-tlwg` | `google-noto-sans-cjk-fonts`, `google-noto-sans-thai-fonts` | `noto-fonts-cjk`, `noto-fonts` |
| `xvfb`, `x11-utils` | `xorg-x11-server-Xvfb`, `xorg-x11-utils` | `xorg-server-xvfb`, `xorg-x11-utils` |

`scripts/system-deps.sh` esce con 0 e un messaggio su una macchina senza `dpkg`, così il
gate resta significativo invece di fallire per il package manager della distribuzione.
