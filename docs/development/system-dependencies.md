# System dependencies

CoachHUD is a Python application: everything it *imports* comes from the project's
virtual environment. What the virtual environment cannot provide are the C libraries Qt
and the capture backends load at runtime — on a minimal Linux install the GUI simply
does not start without them. This page lists them, says why each one is needed, and
describes the one supported way to install them.

## The rule

- Python packages live in `.venv` and only there (see
  [Contributing](../contributing.md)); nothing on this page is a Python package.
- System libraries come from **one manifest**, `scripts/system-deps.txt`.
- `scripts/system-deps.sh --check` **reports** what is missing and exits 1: it is the
  first step of every gate chain and it never installs anything.
- `make deps` (`scripts/system-deps.sh --install`) is the explicit, once-per-session
  action that installs the missing packages locally.
- `scripts/system-deps.sh --optional` reports the **optional** group — the system voice —
  and **always exits 0**: a gate must never fail over a package the app works without.
- Nothing here is installed on Windows: the venv is the whole dependency there. The CI
  Windows runner downloads the pinned Noto CJK Japanese and Simplified Chinese OTF faces
  (Korean and Thai are already on the image) into the system font folder so the locale
  visual gate can verify every shipped catalogue's glyphs there as well; a Windows desktop
  ships the same faces, and no font file is ever committed.

```console
$ scripts/system-deps.sh --check
system packages: all 22 present
$ scripts/system-deps.sh --list
PACKAGE                VERSION                    REASON
libgl1                 1.7.0-1+b2                 OpenGL entry point Qt links against, >=1.6
...
```

## What the manifest names, and why

| Package | Why it is needed |
| --- | --- |
| `libgl1`, `libegl1` | Qt's GL and EGL surfaces: the window, the overlay and the live preview. |
| `libfontconfig1` | Font discovery for every label, including the overlay. |
| `libdbus-1-3` | The session bus the keyring and the desktop portals live on. |
| `libxkbcommon-x11-0` | Keyboard mapping in Qt's `xcb` platform plugin. |
| `libxcb-cursor0` | A hard requirement of the `xcb` plugin since Qt 6.5. |
| `libxcb-icccm4`, `libxcb-image0`, `libxcb-keysyms1`, `libxcb-render-util0`, `libxcb-xkb1` | The rest of the `xcb` plugin's link-time dependencies. |
| `libxcb-randr0`, `libxcb-xinerama0` | Monitor geometry, used to place the panel on the right screen. |
| `libxcb-shape0` | Shaped and click-through overlay windows. |
| `libx11-6`, `libx11-xcb1`, `libxext6` | `XGetImage` through `mss` and `XGrabKey` for the optional hotkey (the X11 capture path), and the Xlib/XCB bridge. |
| `xdg-desktop-portal` | `org.freedesktop.portal.Screenshot` over D-Bus (the Wayland capture path) and `org.freedesktop.portal.GlobalShortcuts` (the Wayland hotkey, when your desktop backend implements it). |
| `fonts-noto-cjk`, `fonts-thai-tlwg` | Glyphs for the Japanese, Korean, Simplified Chinese and Thai interfaces and overlay. No font blob ships, so the tofu check needs the system fonts to cover every shipped locale. |
| `xvfb`, `x11-utils` | Gates only: a headless X server and `xmessage`, a real client the capture check attaches to. |

The Wayland **live** capture path (the `ScreenCast` portal, decoded with the optional
`[fast-capture]` extra) additionally needs the GStreamer runtime and its PipeWire plugin, which
every GNOME, KDE and wlroots desktop already ships: `gstreamer1.0-plugins-base`,
`gstreamer1.0-plugins-good` and `gstreamer1.0-pipewire` on Debian/Ubuntu
(`gstreamer1-plugins-base`, `gstreamer1-plugins-good`, `gstreamer1-plugin-libav` and
`pipewire-gstreamer` on Fedora, `gst-plugins-base`, `gst-plugins-good`, `gst-plugin-pipewire`
on Arch). They are declared in the manifest's **optional** group, next to `ffmpeg`, so
`scripts/system-deps.sh --optional` tells you which one your session is missing without ever
failing a gate; without them the grabber falls back to one screenshot per request and says so
in `--doctor`.

The desktop's own portal *backend* (`xdg-desktop-portal-gnome`,
`xdg-desktop-portal-kde`, `xdg-desktop-portal-wlr`, …) is installed by your desktop and
is deliberately not in the manifest: naming one backend would be wrong on every other
desktop. If `--doctor` reports that the portal is not reachable, install the backend that
matches your session.

## The optional group: the voice, footage and the live Wayland decoder

The manifest declares its packages in groups with a `# group: <name>` comment line;
everything without a marker is `required`, and that is what `--check` and `make deps` cover.
One block is marked `optional` and holds the packages the product can live without:

| Package | Why it is needed |
| --- | --- |
| `speech-dispatcher` | `spd-say`, the speech engine the `system` TTS backend calls on Linux. |
| `espeak-ng` | The synthesizer `speech-dispatcher` drives when no other voice is configured. |
| `ffmpeg` | Footage for the local `replay-corpus/`: a gameplay video is extracted to PNG frames with it. Harness only. |
| `gstreamer1.0-plugins-base` | `appsink` and `videoconvert`, the ends of the Wayland `ScreenCast` pipeline. |
| `gstreamer1.0-plugins-good` | The `video/x-raw,format=RGB` negotiation that pipeline ends with. |
| `gstreamer1.0-pipewire` | `pipewiresrc`, the element that reads the portal's PipeWire node. |

They are deliberately not part of the gate. The app works without them: the voice settings
report *system voice unavailable: install speech-dispatcher (spd-say)*, the status dot stays
grey, the Wayland grabber falls back to one screenshot per request, and every other channel
keeps working; only footage acquisition actually needs `ffmpeg`. Only `--optional` looks at
this group, and it never fails a build:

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

Install them with your package manager (`sudo apt install speech-dispatcher espeak-ng` on
Debian and Ubuntu); `make deps` installs the required group only, on purpose, so an explicit
gate action never drags in a package the product can live without.

## Installing

```console
$ make deps
system-deps: refreshing the apt cache (older than 24h)
system-deps: installing libxcb-cursor0
system-deps: installed libxcb-cursor0 0.1.5-1
system-deps: done
```

The install path is intentionally narrow:

- `sudo -n true` is probed first. If sudo would ask for a password, the script prints the
  missing packages, prints `PENDING`, and exits 3 — the project-wide code for "skipped,
  pending, reason on stderr". It never waits for input and never asks you for a password.
- `apt-get update` runs only when the local cache is older than 24 hours.
- Packages already present, at a new enough version, are skipped.
- It runs `apt-get install -y --no-install-recommends` for exactly the missing packages,
  then verifies each one and fails loudly if anything is still missing.
- It never runs `upgrade`, `dist-upgrade`, `autoremove`, `purge` or `remove`, never adds a
  PPA, never installs a Python package and never touches `/usr/lib/python3*`.

## If a package cannot be installed

Mark the affected checks PENDING rather than pretending: the gates report
`system-deps: N package(s) missing or too old`, and `--doctor` names the specific
subsystem that cannot start. The application still runs with the parts that do not need
the missing library — for example the capture path degrades to `fake` while the GUI is
unavailable over a plain SSH session.

## Fedora and Arch (untested guidance)

The manifest is written for Debian and Ubuntu, the distributions the project is developed
and tested on. The equivalents, from the same library names:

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

`scripts/system-deps.sh` exits 0 with a report on a machine without `dpkg`, so the gate
stays meaningful instead of failing for the distribution's package manager.
