# Wayland

Wayland is the default session on current GNOME, KDE and wlroots desktops, and it is a
**supported target**: CoachHUD captures through the desktop portal, the same documented
interface a screen recorder uses. What it cannot do is read another application's window
directly — no compositor lets an ordinary client do that, and trying would mean hacking the
compositor. So the path is different, not weaker.

## How a frame is taken

1. `capture.backend = "auto"` resolves to `wayland_portal` when the session has a Wayland
   display (`WAYLAND_DISPLAY`, or `XDG_SESSION_TYPE=wayland`).
2. There are two transports behind that one backend, and the app reports which one you get:

   - **Live stream — `org.freedesktop.portal.ScreenCast`.** When the optional
     `[fast-capture]` extra is installed, the app opens a portal session
     (`CreateSession` → `SelectSources` → `Start`), takes the PipeWire socket from
     `OpenPipeWireRemote` and decodes frames with GStreamer (`pipewiresrc`). One consent
     dialog, then a live preview and a coaching tick at the configured cadence. The
     pipeline drops stale buffers, so a slow model never replays an old frame.
   - **One screenshot per request — `org.freedesktop.portal.Screenshot`.** Without the
     extra, the app calls the screenshot portal with `interactive = false` and a
     `handle_token`, waits for the portal's `Response` signal (up to
     `capture.portal_timeout`, 20 seconds by default) and reads the file it names.
3. Both transports may show a **permission dialog**. CoachHUD explains it in the UI and
   never bypasses it: a denial is a typed, readable error, not a crash. Once allowed, the
   desktop remembers the permission for the app.
4. The file is read, the configured region is cropped, the frame is downscaled, and the
   file the portal returned for that request is deleted. GNOME writes it into your Pictures
   folder; leaving it there would mean one screenshot saved on every ask, so exactly that
   file is removed and nothing else in the folder is touched. CoachHUD itself writes no
   image unless you pass `--debug-capture` with `--capture` or `--capture-probe`, and then
   only inside `artifacts/`.

## The region is the target

A compositor does not tell an ordinary client which window is where, so on Wayland the
picker shows **one source: the screen**. You choose what the model should see with a crop:

```toml
[capture]
backend = "wayland_portal"
region = "640,360,1280,720"   # x,y,width,height in output pixels; empty means the whole output
portal_timeout = 20
stream = true                 # use the ScreenCast stream when the [fast-capture] extra exists
```

The Window page has the same field next to the frame settings, with the hint that explains
the form. Composites that expose window sources through the portal can be added later
without changing this contract; until then the crop is the documented, honest way to
target a game on Wayland, and `--doctor` says exactly that.

## What is different from X11, and why

- **The preview depends on the transport.** With the `[fast-capture]` extra the preview is
  live, because the stream is already open; without it every preview frame would be a new
  portal request, so the picker and the Ask page say exactly that instead of showing a
  frozen or blank image. The model still receives a fresh frame for every ask, either way.
- **One frame per request without the extra.** That is the `Screenshot` portal, not a
  stream. `--doctor` names the transport: the `portal` line either reports the ScreenCast
  stream or the screenshot portal plus the reason the stream is not running (the extra is
  missing, no PipeWire plugin, or the desktop exposes no `ScreenCast`). The pure-Python
  screenshot path is the fallback the product guarantees and never depends on a system
  Python binding.
- **Installing the extra.** `pip install -e ".[fast-capture]"` inside the project venv
  brings PyGObject; the GStreamer runtime and its PipeWire plugin come from the
  distribution (`gstreamer1.0-pipewire` on Debian/Ubuntu). Nothing is mandatory: the app
  works without both, one screenshot at a time.
- **The panel is anchored when the compositor lets it.** With the optional
  `[layer-shell]` extra (pywayland) and a compositor that advertises `zwlr_layer_shell_v1`,
  the panel opens its own layer surface on the top layer, anchored to the configured corner
  with the configured margins, and input stays suppressed — click-through and no-activate are
  the contract, not options. Without the extra, or on a compositor that does not advertise the
  global, the panel is a normal frameless, no-activate, click-through window and the
  compositor decides where it lands. The `delivery` line of `--doctor` names the path in use,
  so this is a printed answer and not something you have to infer from a misplaced panel:
  `overlay: frameless click-through window, anchored to the compositor's layer shell` or
  `overlay: frameless click-through window, placement decided by the compositor (no
  [layer-shell] binding installed)`. See [delivery](../delivery/index.md) and
  [limitations](../limitations.md).
- **Global hotkeys** exist only through the GlobalShortcuts portal. The GUI and continuous
  mode are always available, so no feature needs a hotkey.

## When it does not work

`--doctor` has a `portal` line that names the exact reason:

```console
$ coachhud --doctor | grep portal
WARN portal: Wayland screenshot portal unavailable: no session bus (DBUS_SESSION_BUS_ADDRESS is unset)
$ coachhud --doctor | grep portal
WARN portal: Wayland screenshot portal unavailable: this desktop exposes no
  org.freedesktop.portal.Screenshot: install the portal backend of your desktop
```

- **A bare SSH login** has no session bus: run the app from the graphical session.
- **A desktop without a portal backend** needs one package
  (`xdg-desktop-portal-gnome`, `xdg-desktop-portal-kde`, `xdg-desktop-portal-wlr`, …). The
  service itself is in the [system dependencies](../development/system-dependencies.md).
- **A denied or unanswered dialog** is reported as `PortalDenied` / `PortalTimeout` with
  the action to take, and the rest of the app keeps working.

## Xwayland

On a Wayland session with Xwayland you also have `DISPLAY` set, and the window list works —
but `mss` can only read back Xwayland's own windows, so the pixels come back black or fail.
CoachHUD detects the `XWAYLAND` extension and says so, pointing here, instead of surfacing
a raw X protocol error. Pin `capture.backend = "wayland_portal"` if the detection is not
what you want.

## Tests

The whole path is tested offline, with no compositor, no PipeWire and no GStreamer:
`tests/test_portal.py` covers the screenshot request path, the `handle_token`, the
`Response` mapping, the denial and timeout errors, the region crop and the temporary-file
cleanup against an injected stand-in bus; `tests/test_portal_stream.py` covers the
ScreenCast negotiation (`CreateSession` → `SelectSources` → `Start` →
`OpenPipeWireRemote`), the stream source geometry, a cancelled dialog, a desktop without
the interface, a stalled stream, the decoder-missing fallback, and the grabber preferring
the stream and never touching the screenshot portal while it runs. A fake portal client and
a fake stream return fixed frames, so the grabber runs on a machine with no session bus at
all. The `test-x11` CI job keeps the X11 path from rotting meanwhile.
