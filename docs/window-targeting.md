# Window targeting

CoachHUD looks at exactly one window: the one you attach, with the mouse, from the picker.
Nothing is guessed, nothing falls back to the whole screen, and nothing is captured until you
attach a window explicitly.

## What is captured

- **The client area only** — no title bar, no borders, no other windows on top of it in the
  frame: the rectangle handed to the capture backend is the attached window's client area.
- **Pixels, in memory.** A frame exists for the duration of one request (or one preview tick)
  and is then discarded. It is never written to disk unless you ask for it with
  `--capture --debug-capture`, which keeps one PNG under `artifacts/capture/`.
- **Through documented, user-mode APIs.** On Windows the default backend is Windows Graphics
  Capture (`windows-capture`); `mss` reads the same region through the documented desktop APIs.
  On Linux the backend is `mss`, which needs an X11 session. No elevation, no hooking, no
  driver, no interaction with anti-cheat software.

A frame is sent to **your language model provider only**. It is never sent to a search engine,
a memory backend or an MCP tool.

## The picker

The picker follows the OBS source-picker flow:

1. A list of candidate windows (title, process, class, size) with a filter box.
2. A live preview of the **selected** window, refreshed a couple of times per second, in memory.
3. A highlight border drawn around the window's client area on screen.

The highlight is a drawing surface only: transparent to mouse and keyboard input, never
activated, never accepting focus. The picker itself is an ordinary dialog you close before
playing; after attachment the app never takes focus from the game.

CoachHUD's own windows are never candidates: the app is never attached to itself, so the
overlay is never fed back into the model. The status line says how many were hidden ("1 window
hidden: this app") instead of dropping them silently.

Selecting **Attach** stores the window identity in the configuration. That is all: the app does
not start capturing in the background.

## Window identity

Attachment is stored as data, not as a live handle:

| Key | Meaning |
| --- | --- |
| `capture.target_process` | Executable name of the window's process, compared case-insensitively and without `.exe`. |
| `capture.target_class` | Window class, compared exactly, case-insensitively. |
| `capture.target_title_regex` | Optional title pattern, case-insensitive search. |
| `capture.target_hwnd` | Native handle, used as a **cache**: tried first, and ignored when the window was recreated with a new handle. |

Every stored constraint must match. When the attached window is not open, the app says so and
captures nothing — it never substitutes another window.

## Command line

Enumeration and a single capture are available without a GUI, which is also how the gates
verify the subsystem offline with the `fake` backend:

```sh
coachhud --list-windows                      # handle, process, class, size, title
coachhud --capture                           # one frame of the attached window
coachhud --capture --debug-capture           # one frame kept under artifacts/capture/
coachhud --set capture.backend=fake          # synthetic window, nothing on screen is read
```

`--capture` reports the frame size, its backend and the encoded size at the configured quality.
It fails with an actionable message when nothing is attached.

## Limits and honest failures

- **Exclusive fullscreen** can prevent both capture and overlay. The app says so instead of
  returning black frames: switch the game to borderless window.
- **Wayland** captures through the desktop portal, with the desktop's permission dialog and
  a region of the output as the target; there is no live preview on that session. See
  [Wayland](capture/wayland.md).
- **Xwayland** (an X11 server inside a Wayland session) is detected through its server
  extension and reported the same way: the window list works, the pixels do not, because the
  server only reads back its own windows. `--capture` says "Xwayland display" instead of
  surfacing a raw X protocol error.
- **Minimized and tiny windows** are filtered out of the list; minimizing the attached window
  after attachment makes the next capture fail with a message.
- **A target that is gone is reported, never assumed.** The stored window is looked for in the
  list of attachable windows, so closing the game does not leave a green line behind:
  `--doctor` answers `WARN windows: …; attached: class Foo is not one of them, so the coach is
  paused (target lost or minimised)`, which is the same typed pause the indicator shows. Reopen
  the window during the same run and the next tick resumes on its own. A new application start
  always begins with no window attached: choose the window again in the picker, like OBS.
- **Elevated windows** are not captured differently: the app runs unelevated, by design.

## What window targeting never does

- It never generates input, never moves or resizes the game window, never sends messages to it.
- It never reads process memory, game files, logs or caches.
- It never infers what you cannot see on screen: no fog of war, no off-screen entities, no
  hidden cooldowns.
- It never inspects network traffic.

See [Fair play](fair-play.md) for the full contract and the residual risks.
