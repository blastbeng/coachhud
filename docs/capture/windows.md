# Windows

Windows 10 and 11 are the primary target: `windows_capture` uses Windows Graphics Capture
(WinRT), the documented user-mode API a recorder uses, and falls back to `mss` when the
capture library cannot be loaded.

## Which backend runs

```console
> CoachHUD.exe --doctor
PASS capture: windows-capture (Windows Graphics Capture), Fake Game — Practice Arena, downscaled to 1920px wide at most
PASS windows: 3 attachable window(s) via win32
```

- `capture.backend = "windows_capture"` — Graphics Capture. A capture session is started per
  grab, the frame is copied to an image while the session is still alive, and it is stopped
  immediately afterwards, so nothing keeps running between asks and the native buffer is
  never read after teardown.
- `capture.backend = "mss"` — a plain `BitBlt`/`GetWindowRect` rectangle grab. It is the
  automatic fallback when the capture library is missing, and the choice to make if a
  driver misbehaves with Graphics Capture.
- `capture.backend = "auto"` — Graphics Capture, with the fallback above.

The identity of the attached window is `process`, `window_class`, a title pattern when
neither exists, and `hwnd` as a cache. The picker writes all of it; you never type a
handle.

## Exclusive fullscreen

A game in exclusive fullscreen can refuse both capture and overlay: the desktop is not
composited, so there is nothing a user-mode API can read. CoachHUD detects the empty or
black frame and says "switch the game to borderless window" — it does not pretend it worked.

## Protected content

DRM video surfaces and some anti-cheat protected windows return a black frame from the
documented API. There is no bypass, by design: the fair-play rules of this project forbid
hooking, injection and process inspection, and any attempt to defeat protected capture would
be exactly that.

## Build and run

`coachhud-win64.zip` from the [latest release](https://github.com/blastbeng/coachhud/releases)
contains the onedir build (`CoachHUD.exe` at its root). Extract it anywhere outside
`Program Files`; there is no installer, no elevation prompt and no registry write. Build it
yourself with `scripts/build-exe.ps1` inside the project `.venv` — see
[building](../building.md).
