# Theme and appearance

Every surface — the main window, the tabs, the dialogs, the overlay panel and the toasts — is
painted from one small set of colour tokens. There is no hardcoded colour in the application:
change a token and every surface changes with it. A test scans the Python sources and fails on a
hex literal, so this stays true.

![The Theme page in Settings: the picker reading CoachHUD Dark (coachhud-dark), the token editor with swatches and the live preview](../assets/screenshots/settings-theme.png)

*The Theme page of the current build: the picker, one editor and one swatch per token, and the
preview painted from the same tokens. The Reset and Apply actions sit under the token list, one
scroll below what the picture shows.*

## The two shipped themes

| Id | Label | When to use it |
| --- | --- | --- |
| `coachhud-dark` | CoachHUD Dark | the default; the dark Visual Studio blue palette |
| `high-contrast` | High Contrast | black background, white text, an amber focus ring |

The theme id `visual-studio-dark` shipped up to 1.19 as a second dark set. Its palette is the one
`coachhud-dark` carries now, and the id is not a theme file any more: a configuration written by an
older release is migrated to `coachhud-dark` when it loads, and a file the migration never saw (a
hand-edited one, a repository-local overlay) is answered with a one-line notice instead of a silent
fallback.

`coachhud-dark` is what a fresh configuration uses. The overlay inherits the same tokens but can be
themed independently, so the in-game panel can stay readable over a bright scene while the window
keeps the default palette:

| Key | Paints | Empty means |
| --- | --- | --- |
| `app.theme` | the window, the tabs, the dialogs | — |
| `delivery.panel_theme` | the in-game overlay panel | follow `app.theme` |
| `delivery.toast_theme` | the transient popups | follow `app.theme` |

Both surface keys are pickers on the **Overlay** and **Popup** tabs, listing the shipped themes, any
user theme, and one *Same as the app* row that clears the choice. The two surfaces are independent:
an overlay in `high-contrast` over a bright scene with the window left on `coachhud-dark` is a valid
combination, and so are toasts in a third theme.

## The token set

A theme is a JSON object with `id`, `label` and exactly these seventeen tokens. Each value is
`#RRGGBB` or `#RRGGBBAA`.

| Token | Default | Paints |
| --- | --- | --- |
| `background` | `#1E1E1E` | the window behind everything |
| `surface` | `#252526` | panels, groups, the tab body |
| `elevated` | `#2D2D30` | rows lifted above the surface |
| `activity_bar` | `#333333` | the header strip and the status bar |
| `border` | `#3C3C3C` | separators and frames |
| `focus` | `#007FD4` | the keyboard focus ring |
| `accent` | `#007ACC` | the default button and the selection accent |
| `accent_hover` | `#1177BB` | that button under the pointer |
| `selection` | `#094771` | selected rows and selected text |
| `text` | `#CCCCCC` | body text |
| `text_strong` | `#FFFFFF` | titles |
| `text_muted` | `#9D9D9D` | hints, state lines, secondary notes |
| `link` | `#3794FF` | links printed as text |
| `error` | `#F48771` | errors |
| `warning` | `#CCA700` | warnings, the fair-play notice |
| `success` | `#89D185` | a confirmed action |
| `shadow` | `#00000033` | the shadow behind the overlay |

Status is never colour alone: every state also has an icon and a word next to it, so the
interface stays usable for colour-blind users, and the contrast of the status colours against the
surface is asserted in the test suite.

## Changing the theme

In the application: **Theme** tab → pick a theme → edit a token → the preview repaints
immediately → **Use this theme**.

Picking a theme repaints the whole application, not only the preview: the window, the
settings dialog and every surface that inherits the stylesheet take the new tokens before
anything is saved, so a theme is never evaluated from a small rectangle. **Use this theme**
(and **Save**) is what stores the choice in the configuration.

- Editing a token and applying saves it as the user theme `custom`, in
  `<config-dir>/themes/custom.json`. The shipped files in `coachhud/themes/` are never modified.
- *Reset to the shipped tokens* reads the selected theme from disk again.
- An invalid token is reported on the spot (`accent: expected #RRGGBB or #RRGGBBAA`) and is never
  written: the preview keeps the last valid value.

From the command line:

```sh
coachhud --dump-theme            # the active theme, its source and every token,
                                 # then the theme each surface resolves to
coachhud --set app.theme=high-contrast
coachhud --set delivery.panel_theme=high-contrast
```

A user theme with the same id as a shipped one shadows it, which is how you keep the name
`coachhud-dark` with your own values. Deleting the file in `<config-dir>/themes/` brings the
shipped theme back.

`coachhud --doctor` prints the same resolution on its `delivery` line — `panel theme: …`,
`toast theme: …`, or `follows the app` — so an overlay that is unreadable over a bright scene can
be diagnosed without opening the window.

## Writing a theme by hand

```json
{
  "id": "night-shift",
  "label": "Night Shift",
  "tokens": {
    "background": "#101418",
    "surface": "#161B21",
    "elevated": "#1D242C",
    "activity_bar": "#0C1014",
    "border": "#2A343E",
    "focus": "#4FC3F7",
    "accent": "#0288D1",
    "accent_hover": "#039BE5",
    "selection": "#123A52",
    "text": "#D7DEE5",
    "text_strong": "#FFFFFF",
    "text_muted": "#9AA7B2",
    "link": "#4FC3F7",
    "error": "#EF9A9A",
    "warning": "#E6C15A",
    "success": "#A5D6A7",
    "shadow": "#00000040"
  }
}
```

Save it as `<config-dir>/themes/night-shift.json` and select it with
`--set app.theme=night-shift`. A missing token, an unknown token or a malformed colour makes the
file invalid: the app then falls back to `coachhud-dark` and says why, rather than starting
with half a palette.

## Fonts, motion and the overlay

- The font family and size are per surface: `delivery.panel_font_family` and
  `delivery.panel_font_size` draw the overlay panel, and `delivery.toast_font_family` and
  `delivery.toast_font_size` draw the toasts. An empty toast family follows the panel family
  and a `0` toast size follows the panel size, so the two surfaces can share one font or
  diverge without a restart. TTS has no visual surface: its voice, rate and volume live on
  the Voice page.
- `app.reduced_motion` turns off fade-ins everywhere, the overlay and the toasts included.
- The overlay has its own opacity, border and shadow (`delivery.panel_opacity`,
  `delivery.panel_border`, `delivery.panel_shadow`), and the toasts have their own background
  opacity (`delivery.toast_opacity`), so each stays legible over a moving image; that is a
  separate control from the theme, and the theme still supplies the colours.
