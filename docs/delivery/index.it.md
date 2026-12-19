# Consegna

La consegna risponde a una domanda: *come parla il modello al giocatore senza interferire con il
gioco?* Cinque canali condividono lo stesso contratto. Ogni risposta è testo semplice, ogni canale
non mostra nulla quando non c'è una finestra allegata e nessun canale toglie mai il focus al gioco
né intercetta un click destinato a lui.

![Pannello in alto a destra e toast in basso a destra sopra Path of Exile 2](../assets/screenshots/overlay-panel.png)

*Il pannello e un toast della build pubblicata, sopra una sessione reale in single player: il
consiglio risponde al quest tracker visibile a destra, e il gioco ha mantenuto tastiera e mouse.*

## Canali

| Canale | Cosa fa | Impostazioni principali |
| --- | --- | --- |
| `panel` | Pannello overlay persistente che resta fino alla risposta successiva. | `panel_anchor`, `panel_monitor`, `panel_width`, `panel_opacity`, `panel_max_lines`, `panel_auto_hide_s` |
| `toast` | Popup breve che sparisce da solo. | `toast_monitor`, `toast_corner`, `toast_duration_ms`, `toast_max_queue`, `toast_stack`, `toast_max_lines` |
| `tts` | Legge la risposta a voce; non blocca mai. | `tts_enabled`, `tts_backend`, `tts_voice`, `tts_voices`, `tts_rate`, `tts_volume`, `tts_max_chars`, `tts_sentences`, `tts_spell_numbers` |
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

## Tenere zitto il coach su un canale

Il coach spinge i suoi consigli da solo, e alcuni canali è meglio lasciarli alle domande che
scrivi tu. `delivery.coach_muted` li elenca: il canale resta attivo — una domanda lo usa ancora —
e solo il consiglio prodotto dal ciclo lo salta.

```toml
[delivery]
channels = ["panel", "tts"]
coach_muted = ["tts"]   # la voce parla solo quando chiedi tu
```

La stessa lista è una checklist nella pagina *Coach*, accanto all'interruttore del continuo,
perché il coach vive lì. Vuota significa "il coach può parlare ovunque", quindi un canale che
attivi dopo non resta mai fuori per sbaglio.

## Template e brevità

Ogni canale ha il proprio template e il proprio limite: il pannello può mostrare sei righe, un
toast una o due e la voce legge qualche centinaio di caratteri.

```toml
[delivery]
panel_template = "{{game}} — {{answer}}"
toast_template = "{{answer}}"
panel_max_lines = 6
toast_max_lines = 2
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

Su Wayland il pannello è ancorato nel layer shell del compositor quando è installato l'extra
opzionale `[layer-shell]` (pywayland) e il compositor espone `zwlr_layer_shell_v1`; altrimenti
è la stessa finestra senza cornice e il compositor decide dove finisce. `--doctor` dice quale
percorso è in uso. Vedi [Wayland](../capture/wayland.md).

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
(`coachhud-dark` per default, `high-contrast` come alternativa). Un tema sconosciuto ripiega sul
predefinito e il doctor dice perché.

## Toast

I toast crescono dall'angolo `toast_corner` sul monitor `toast_monitor` (stessa numerazione
zero-based di `panel_monitor`; un indice che non esiste più ricade sul primo schermo), si impilano
con un piccolo spazio (o sostituiscono il precedente con `toast_stack = false`), restano al massimo
`toast_max_queue` sullo schermo e spariscono dopo `toast_duration_ms`. `toast_opacity` regola
l'opacità del fondo del messaggio (`0.2`–`1.0`, `0.95` per default) come il pannello ha la sua;
`toast_sound` aggiunge un breve suono di sistema. Quando sul
monitor non c'è più spazio un toast viene scartato, non disegnato oltre il bordo.

## Voce

La voce è un canale a sé con una pagina sua: motori, catena delle voci per lingua, forma parlata,
annullamento e cosa esce dalla macchina sono documentati in
[Voce e parlato](../tts/index.it.md). Due cose valgono solo qui: `tts` deve comparire in
`delivery.channels`, e `delivery.tts_enabled` deve essere acceso, altrimenti la voce è un canale
senza nulla da riprodurre.

## Cronologia

Ogni risposta viene aggiunta a `history.jsonl` nella directory dati dell'utente come
`{time, profile, game, mode, provider, model, question, answer}`: solo testo, mai uno screenshot,
mai un percorso di un frame, e redatto all'ingresso come il log dei request — una chiave, un
indirizzo e-mail, un IP privato o un percorso utente che la risposta citava dallo schermo viene
salvato mascherato, così il file che esporti e alleghi a una issue contiene il consiglio e non il
segreto. `mode` è `ask` quando hai scritto tu la domanda e `coach` quando il
loop ha spinto il consiglio, così il record dice chi l'ha avviata. Il file tiene le `history_max_entries` voci più recenti, viene ridotto in
modo atomico e sopravvive a una riga corrotta.

**Cronologia** nella barra in alto apre il visore su quel file, dentro la finestra: la risposta
più recente per prima, un campo di ricerca che filtra su domanda, risposta o gioco mentre digiti, e
sotto la risposta selezionata come testo semplice — stampata, mai interpretata, quindi un link in
una vecchia risposta resta testo e non qualcosa da cliccare. La riga dice anche *Consiglio del
coach* o *Hai chiesto*; un consiglio spinto dal loop non ripete la domanda interna del loop, che
affollerebbe solo la lista. **Copia** mette la selezione negli
appunti, **Esporta JSON** ed **Esporta Markdown** scrivono tutta la cronologia, la riga di stato
dice quante risposte ci sono e quanto spazio occupano, ed **Elimina tutto** richiede un secondo
clic prima di rimuovere il file, così un clic per sbaglio non distrugge il resoconto di una
sessione. Una risposta consegnata mentre il pannello è aperto compare subito, senza un secondo clic
e senza timer. Il pannello legge il file solo quando viene mostrato o aggiornato, quindi una
cronologia chiusa non costa nulla.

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
sia finita dove deve e che un target non allegato non mostri nulla. La pipeline della domanda fa
passare ogni risposta reale attraverso i canali abilitati in `delivery.channels`, ognuno con il
proprio template.
