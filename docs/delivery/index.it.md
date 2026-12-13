# Consegna

La consegna risponde a una domanda: *come parla il modello al giocatore senza interferire con il
gioco?* Cinque canali condividono lo stesso contratto. Ogni risposta è testo semplice, ogni canale
non mostra nulla quando non c'è una finestra allegata e nessun canale toglie mai il focus al gioco
né intercetta un click destinato a lui.

![Pannello in alto a destra e toast in basso a destra sopra una finestra segnaposto sintetica](../assets/screenshots/overlay-panel.png)

*Il pannello e un toast della build pubblicata, catturati su un display headless. La finestra
dietro è un segnaposto sintetico, non un gioco.*

## Canali

| Canale | Cosa fa | Impostazioni principali |
| --- | --- | --- |
| `panel` | Pannello overlay persistente che resta fino alla risposta successiva. | `panel_anchor`, `panel_monitor`, `panel_width`, `panel_opacity`, `panel_max_lines`, `panel_auto_hide_s` |
| `toast` | Popup breve che sparisce da solo. | `toast_corner`, `toast_duration_ms`, `toast_max_queue`, `toast_stack`, `toast_max_lines` |
| `tts` | Legge la risposta a voce; non blocca mai. | `tts_enabled`, `tts_backend`, `tts_voice`, `tts_rate`, `tts_volume`, `tts_max_chars` |
| `history` | Aggiunge ogni risposta a un file locale ricercabile. | `history_max_entries`, `history_template` |
| `clipboard` | Tiene l'ultima risposta negli appunti. | `clipboard_copy`, `clipboard_template` |

`delivery.channels` elenca quelli attivi, per esempio:

```toml
[delivery]
channels = ["panel", "toast"]
```

Il canale appunti è permesso solo con `delivery.clipboard_copy = true`, la voce solo con
`delivery.tts_enabled = true`: mettere un canale nella lista non lo fa copiare o parlare a
sorpresa.

## Template e brevità

Ogni canale ha il proprio template e il proprio limite: il pannello può mostrare sei righe, un
toast quattro e la voce legge qualche centinaio di caratteri.

```toml
[delivery]
panel_template = "{{game}} — {{answer}}"
toast_template = "{{answer}}"
panel_max_lines = 6
toast_max_lines = 4
tts_max_chars = 600
```

Variabili disponibili in ogni template:

| Variabile | Significato |
| --- | --- |
| `{{answer}}` | La risposta del modello. |
| `{{question}}` | La domanda. |
| `{{game}}` | Il nome del gioco del profilo attivo. |
| `{{profile}}` | Il nome del profilo. |
| `{{provider}}`, `{{model}}` | Chi ha risposto. |
| `{{channel}}` | Il canale che sta mostrando il testo. |
| `{{max_lines}}` | Il limite di righe applicato a questo canale. |
| `{{time}}` | Quando è stata prodotta la risposta. |

Una variabile sconosciuta è un errore, non una stringa vuota silenziosa. Tutto ciò che viene
tagliato lo dice: il pannello chiude con `… (3 more lines not shown)`, un testo limitato con
`… (truncated)`.

La risposta è dato non fidato. Prima di arrivare a un canale viene appiattita a testo semplice:
i tag HTML vengono rimossi, i link markdown diventano `etichetta (url)` e gli URL restano testo.
Nulla viene mai reso cliccabile e un link in una risposta non può avviare niente.

## Il pannello overlay

Il pannello è una finestra senza cornice, traslucida e sempre in primo piano, con quattro
proprietà che la tengono fuori dai piedi del gioco:

- **click-through** — ogni click va al gioco;
- **nessuna attivazione** — comparire non porta mai in primo piano;
- **solo testo semplice** — niente HTML, niente link cliccabili;
- **nulla senza finestra** — senza una finestra allegata il pannello si nasconde invece di
  mostrare una risposta orfana.

Dove compare:

| Chiave | Significato |
| --- | --- |
| `panel_anchor` | `top-left`, `top-center`, `top-right`, `bottom-left`, `bottom-center`, `bottom-right` |
| `panel_monitor` | Indice del monitor, da zero. |
| `panel_offset_x`, `panel_offset_y` | Posizione esplicita in pixel; `-1` segue l'ancora. |
| `panel_safe_margin` | Distanza dai bordi dello schermo (taskbar compresa). |
| `panel_width` | Larghezza in pixel logici; l'altezza segue il testo. |
| `panel_opacity` | Leggibilità sopra il gameplay, `0.2`–`1.0`. |
| `panel_border`, `panel_shadow` | Bordo e ombra morbida, accesi o spenti a scelta. |
| `panel_fade_in_ms`, `panel_auto_hide_s` | Dissolvenza in ingresso e auto-nascondimento; `0` li disattiva. |

Posizioni e margini sono in pixel logici: Qt li moltiplica per il device pixel ratio del monitor,
quindi lo stesso margine di 24 px appare uguale su uno schermo al 100% e uno al 150%, e la
dimensione del font è in punti così scala con l'impostazione di sistema. Il pannello è sempre
dentro il monitor, mai metà fuori.

I colori non sono mai scritti nel codice: il pannello dipinge con i token del tema attivo
(`visual-studio-dark` per default, `high-contrast` come alternativa). Un tema sconosciuto ripiega
sul predefinito e il doctor dice perché.

## Toast

I toast crescono dall'angolo `toast_corner`, si impilano con un piccolo spazio (o sostituiscono il
precedente con `toast_stack = false`), restano al massimo `toast_max_queue` sullo schermo e
spariscono dopo `toast_duration_ms`. `toast_sound` aggiunge un breve suono di sistema. Quando sul
monitor non c'è più spazio un toast viene scartato, non disegnato oltre il bordo.

## Voce

Due backend, entrambi fire-and-forget: l'app non si blocca mai.

- `system` — la voce che il sistema operativo ha già (Windows `SpeechSynthesizer`, `spd-say` su
  Linux). Nessuna rete, nessuna chiave.
- `openai` — una `POST {base_url}/audio/speech` compatibile OpenAI sul provider configurato, con
  `tts_model`, `tts_voice` e `tts_rate` nella richiesta. Il WAV viene scritto in un file
  temporaneo, riprodotto in modo asincrono e cancellato.

`tts_rate` e `tts_volume` vengono mappati sulla scala di ogni backend. Il mute è immediato:
svuota la coda e ferma la frase in corso. Se non c'è una voce o un lettore audio disponibile, il
canale dice esattamente cosa installare invece di fallire in silenzio.

## Cronologia

Ogni risposta viene aggiunta a `history.jsonl` nella directory dati dell'utente come
`{time, profile, game, provider, model, question, answer}`: solo testo, mai uno screenshot, mai un
percorso di un frame. Il file tiene le `history_max_entries` voci più recenti, viene ridotto in
modo atomico e sopravvive a una riga corrotta. Lo store cerca su domanda, risposta, gioco e
profilo ed esporta tutta la cronologia in JSON o Markdown; la schermata di consultazione arriva
con la GUI completa.

## Appunti

Il canale appunti copia la risposta renderizzata con gli appunti di sistema: Qt quando l'app è in
esecuzione, `clip` su Windows, `wl-copy`, `xclip` o `xsel` su Linux. Scrive e non legge mai:
CoachHUD non è un monitor degli appunti, e il testo degli appunti viene letto solo quando lo
chiedi esplicitamente in una richiesta.

## Provare offline

Il sottosistema è deterministico e nei gate non richiede un display:

```sh
coachhud --self-test    # include il controllo della consegna
coachhud --doctor       # stampa canali, tema e posizione del pannello
```

`--self-test` fa passare una risposta attraverso canali finti (pannello, toast, voce, cronologia,
appunti), verifica che il testo non fidato sia stato appiattito, che l'ancora in basso a sinistra
sia finita dove deve e che un target non allegato non mostri nulla. La pipeline che produce le
risposte vere collega questi canali al prossimo milestone; qui non viene presentato nulla di più
di quello che è.
