# Capture backends

CoachHUD reads pixels of **one** window or region, through the documented, user-mode API a
screen recorder uses. It never elevates, never hooks another process and never synthesises
input. Which API is used depends on the session:

| Session | Backend | How the pixels arrive |
| --- | --- | --- |
| Windows 10/11 | `windows_capture` | Windows Graphics Capture (WinRT), with `mss` as the fallback |
| Linux, X11 | `mss` | `XGetImage` on the client rectangle of the attached window |
| Linux, Wayland | `wayland_portal` | `org.freedesktop.portal.Screenshot` on the session bus |
| Tests, CI, `--self-test` | `fake` | A synthetic frame, nothing on screen is read |

`capture.backend = "auto"` chooses the row that matches the session; you can pin a backend
in the Window page or with `--set capture.backend=...`. `--doctor` prints which backend it
would use and why, and `--capture` grabs exactly one frame with it.

## Pages

- [Windows](windows.md) — Graphics Capture, `mss` fallback, exclusive fullscreen.
- [X11](x11.md) — `mss`, Xwayland detection, multi-monitor geometry.
- [Wayland](wayland.md) — the desktop portal, consent, region targeting, live-preview limits.
- [Live probe and consent](live-probe.md) — reading one real window to prove the path, and
  nothing else.

## What every backend has in common

- The target is attached **explicitly**, through the picker, and stored as process, window
  class, a title pattern when neither exists, and the native handle as a cache. Nothing is
  guessed and nothing falls back to "the whole screen" behind your back.
- Only the client area of the attached window is captured, never the title bar or borders.
- The frame is downscaled to `capture.max_width` (1920 by default) and encoded as JPEG at
  `capture.jpeg_quality` — never upscaled.
- Nothing is written to disk. No image is saved unless you pass `--capture-save`, or
  `--debug-capture` with the live probe; on Wayland the file the portal created for the request
  is removed as soon as it has been read.
- A frame leaves the machine only as the image of a request to the provider you selected.
  It is never sent to a search engine or to an MCP tool.

## Resolution, and what it costs

`capture.max_width` is the one setting that changes how much the coach can actually read. It is
a trade between image tokens and legibility, and legibility wins at the default: 1920 gives a
full 1080p frame, which is enough for a quest tracker, a subtitle line or an item name.

The measurement behind that default, on a 2560x1440 session with the bundled model: at
`max_width = 1280` (a 1280x720 frame) the same question got "check the screen for the current
objective", while at 1920 the model read the five quest names and their steps. Below roughly
1600 a dense HUD stops being text and becomes shapes.

Lower it when you coach a sparse scene and want to pay fewer tokens, or on a metered
connection; raise it to 2560 for 4K UI text. Nothing is ever upscaled, so a frame wider than
the window changes nothing, and on a 1080p window the default is already the whole window.
