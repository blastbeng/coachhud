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

La stessa lista è una checklist nella pagina *Trigger*, accanto all'interruttore del continuo,
perché il coach vive lì. Vuota significa "il coach può parlare ovunque", quindi un canale che
attivi dopo non resta mai fuori per sbaglio.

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
(`coachhud-dark` per default, `high-contrast` come alternativa). Un tema sconosciuto ripiega sul
predefinito e il doctor dice perché.

## Toast

I toast crescono dall'angolo `toast_corner` sul monitor `toast_monitor` (stessa numerazione
zero-based di `panel_monitor`; un indice che non esiste più ricade sul primo schermo), si impilano
con un piccolo spazio (o sostituiscono il precedente con `toast_stack = false`), restano al massimo
`toast_max_queue` sullo schermo e spariscono dopo `toast_duration_ms`. `toast_sound` aggiunge un breve suono di sistema. Quando sul
monitor non c'è più spazio un toast viene scartato, non disegnato oltre il bordo.

## Voce

Due backend, entrambi fire-and-forget: l'app non si blocca mai.

- `system` — la voce che il sistema operativo ha già (Windows `SpeechSynthesizer`, `spd-say` su
  Linux). Nessuna rete, nessuna chiave.
- `openai` — una `POST {base_url}/audio/speech` compatibile OpenAI sul provider configurato, con
  `tts_model`, `tts_voice` e `tts_rate` nella richiesta. Il WAV viene scritto in un file
  temporaneo, riprodotto in modo asincrono e cancellato. Il catalogo dichiara la voce per ogni
  provider (`yes`, `no`, `unknown`, visibile in `coachhud --providers`): un provider che riporta
  `no` viene rifiutato con il suo id e la correzione prima di qualsiasi richiesta, invece di
  fallire con un HTTP 404 a metà frase.

La richiesta di sintesi non è di delivery: è `speak(text, voice, locale)` nel contratto dei
provider, accanto a `complete()` e `embed()`, e la famiglia OpenAI-compatible possiede il filo
— URL, header di autenticazione, payload e il testo d'errore con la correzione. L'endpoint
viene dalla voce di catalogo (`speech_path`, `/audio/speech` quando il TOML non dice altro),
quindi un gateway che serve la voce altrove è un file di dati e nessuna modifica al codice, e la
storia della chiave è la stessa di una richiesta di chat. Un server locale senza chiave può
comunque parlare: una chiave assente su quell'endpoint è una decisione del server, non un errore
di configurazione.

`tts_rate` e `tts_volume` vengono mappati sulla scala di ogni backend. Il mute è immediato:
svuota la coda e ferma la frase in corso. Se non c'è una voce o un lettore audio disponibile, il
canale dice esattamente cosa installare invece di fallire in silenzio.

Mentre una risposta viene letta, la finestra mostra **Sto parlando…** sopra la risposta e attiva
**Interrompi la voce** accanto: un clic chiude questa frase e la risposta successiva parla di
nuovo, per questo non è l'interruttore del mute — il mute è `tts_enabled` nella scheda Voce e
resta fra le sessioni. L'indicatore legge lo stato del canale (in coda, in sintesi, o un lettore
il cui processo è ancora vivo) e si spegne da solo quando la risposta finisce; un backend che non
può saperlo, come un lettore fire-and-forget senza handle, non dice nulla invece di indovinare.
Il pulsante è raggiungibile da tastiera come ogni altro controllo.

### Una voce per lingua

Una voce sola legge il russo con l'accento inglese, quindi la voce segue la lingua della
risposta — `app.answer_language`, o la lingua dell'interfaccia quando è vuota:

```toml
[delivery]
tts_voice = "alloy"          # la predefinita, e l'ultimo passo della catena
[delivery.tts_voices]
"ru-RU" = "Milena"           # lingua esatta
"ru" = "Irina"               # tutto il resto del russo
```

La catena è fissa e visibile nella finestra, che mostra a cosa si risolve la lingua corrente
mentre scrivi:

1. la lingua esatta (`ru-RU`);
2. la sua lingua base (`ru`);
3. la voce predefinita (`tts_voice`);
4. niente — la risposta non viene letta, e il motivo è una riga nella scheda Voce e nel report
   di consegna, mai un fallimento silenzioso.

Cosa significhi un id dipende dal backend, e il backend lo dice invece di indovinare:

| Backend | Un id voce è | Se non esiste |
| --- | --- | --- |
| `openai` | il campo `voice` di `/audio/speech` (`alloy`, `nova`, una voce clonata) | l'endpoint rifiuta la richiesta e il canale lo riporta |
| `system` su Windows | un nome di voce SAPI (`Microsoft Katja`) | la lingua viene comunque selezionata e la voce predefinita legge la risposta |
| `system` su Linux | un voice type di speech-dispatcher (`male1`, `female2`, `child_female`) | la lingua (`-l`) vale lo stesso, l'id viene ignorato e la scheda lo dice |

La lingua viene sempre passata alla voce di sistema, quindi anche un id che la piattaforma non
conosce produce una risposta letta nella lingua giusta invece che in quella sbagliata.

### Sentire la voce prima di fidartene

Un id di voce è un'ipotesi finché non la senti, quindi la scheda Voce ha **Pronuncia questa
frase**: legge una frase di esempio attraverso lo stesso canale delle risposte — stesso backend,
stessa voce risolta, stesso rate e volume, stessa coda — e dice se è stata messa in coda o
perché non è stato possibile. Annullarla è l'ordinario **Interrompi lettura**, perché è lo stesso
worker e non un secondo lettore, e una risposta vera sostituisce l'esempio esattamente come una
seconda risposta sostituisce la prima.

L'esempio è scritto nella lingua che la voce leggerà (`app.answer_language`, o la lingua
dell'interfaccia), così una voce provata per il russo viene provata in russo invece che in
inglese. Nulla viene registrato, nulla viene mandato dove le risposte non vanno già, e il
pulsante funziona sia con il backend `system` sia con `needs setup`: una sintesi rifiutata dice
il motivo in una riga invece di lasciare il pulsante come se fosse rotto.

### Cosa legge la voce

Il testo parlato è un render suo, mai il testo del pannello: viene reso `tts_template` e poi il
risultato viene appiattito in qualcosa che una voce può leggere senza compitare la punteggiatura.

```toml
[delivery]
tts_template = "{{answer}}"
tts_sentences = 2          # la risposta viene tagliata qui
tts_spell_numbers = false  # leggi 450 come "quattro cinque zero"
```

Prima della sintesi:

- i blocchi di codice spariscono, e il codice in linea perde gli apici inversi;
- gli URL spariscono, e un link markdown tiene solo l'etichetta;
- i marcatori markdown, i titoli, gli elenchi e le barre delle tabelle diventano parole normali;
- le emoji vengono rimosse;
- gli avvisi di troncamento degli altri canali (`… (truncated)`) non vengono mai letti;
- le abbreviazioni note della lingua della risposta vengono espanse — `e.g.` diventa
  `for example`, `es.` diventa `per esempio`;
- il testo viene tagliato alle prime `tts_sentences` frasi, così la voce parte con il consiglio
  invece di finire un paragrafo a combattimento finito;
- con `tts_spell_numbers = true` ogni cifra viene letta una per una, che è quello che serve a un
  id, a un livello o a un cooldown.

Le tabelle di abbreviazioni e cifre esistono per `en`, `it`, `de`, `fr`, `es`, `pt` e `ru`; in
qualsiasi altra lingua il testo viene letto come l'ha scritto il modello, mai storpiato da
un'ipotesi. Una nuova risposta annulla la frase in corso e la sostituisce: la coda non tiene mai
più di una frase, quindi chiedere due volte non lascia la voce un minuto indietro rispetto allo
schermo.

La voce riceve la forma parlata **una frase alla volta**, non come un blocco unico: la prima
frase parte appena è pronta, mentre il resto è ancora in attesa, così un consiglio di due frasi
comincia a parlare subito invece che dopo l'ultima parola. Il testo è lo stesso — i pezzi
ricompongono esattamente la forma parlata tagliata — e una nuova risposta, uno stop o un mute
abbandonano le frasi rimanenti di quella vecchia fra due frasi, ed è per questo che lo stop resta
istantaneo come lo era con un blocco unico.

## Cronologia

Ogni risposta viene aggiunta a `history.jsonl` nella directory dati dell'utente come
`{time, profile, game, mode, provider, model, question, answer}`: solo testo, mai uno screenshot,
mai un percorso di un frame. `mode` è `ask` quando hai scritto tu la domanda e `coach` quando il
loop ha spinto il consiglio, così la voce dice chi l'ha avviata. Il file tiene le `history_max_entries` voci più recenti, viene ridotto in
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
