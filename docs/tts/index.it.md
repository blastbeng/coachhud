# Voce e parlato

La voce legge la risposta ad alta voce mentre gli occhi restano sul gioco: lo stesso consiglio del
pannello, la stessa continuità, nella lingua della risposta. È un canale come gli altri — non
mostra nulla con il target staccato, non prende mai il fuoco e non blocca il pannello, perché la
sintesi avviene fuori dal percorso di disegno.

Resta spenta finché non la accendi (`delivery.tts_enabled`), e aggiungere `tts` a
`delivery.channels` è ciò che la mette sulle risposte. `delivery.coach_muted` la tiene per le
domande che scrivi mentre il coach resta zitto su di essa, che è come la usa la maggior parte dei
giocatori. Il contratto completo dei canali è in [Consegna](../delivery/index.it.md); questa
pagina è la voce stessa.

## Motori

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
nuovo, per questo non è l'interruttore del mute — il mute è `tts_enabled` nella pagina *Voce* e
resta fra le sessioni. L'indicatore legge lo stato del canale (in coda, in sintesi, o un lettore
il cui processo è ancora vivo) e si spegne da solo quando la risposta finisce; un backend che non
può saperlo, come un lettore fire-and-forget senza handle, non dice nulla invece di indovinare.
Il pulsante è raggiungibile da tastiera come ogni altro controllo.

## Una voce per lingua

Una voce sola legge il russo con l'accento inglese, quindi la voce segue la lingua della
risposta — `profiles.<name>.answer_language` del profilo attivo, poi `app.answer_language`, o la
lingua dell'interfaccia quando entrambe sono vuote:

```toml
[delivery]
tts_voice = "alloy"          # la predefinita, e l'ultimo passo della catena
[delivery.tts_voices]
"ru-RU" = "Milena"           # lingua esatta
"ru" = "Irina"               # tutto il resto del russo
```

La catena è fissa e visibile nella finestra, che mostra a cosa si risolve la lingua corrente
mentre scrivi:

1. la voce del profilo attivo (`profiles.<name>.tts.voice`);
2. la lingua esatta (`ru-RU`);
3. la sua lingua base (`ru`);
4. la voce predefinita (`tts_voice`);
5. niente — la risposta non viene letta, e il motivo è una riga nella pagina *Voce* e nel report
   di consegna, mai un fallimento silenzioso.

## Voce e ritmo per profilo

Il TTS è il percorso per ipovedenti, quindi la voce e il ritmo di parlato che servono a un
giocatore restano salvati per profilo, come il ritmo del coaching: la stessa app può leggere un
puzzle con una voce e uno sparatutto con un'altra senza toccare la mappa condivisa delle lingue.
Entrambe le chiavi stanno nella tabella sparsa `[profiles.<name>.tts]`; una chiave assente eredita
il valore globale di `[delivery]`.

```toml
[profiles.arpg.tts]
voice = "nova"   # vince sulla mappa per lingua per questo profilo
rate = 1.3       # 0.5-2.0, vince su delivery.tts_rate per questo profilo
```

La pagina *Voce* mostra le righe con una casella: spuntane una per sovrascriverla, togli la spunta
per ereditare di nuovo il valore globale; ogni controllo è raggiungibile da tastiera. Ogni modifica
— o un cambio di profilo — ricarica le righe e ricostruisce il lettore alla frase successiva, così
un cambio di voce, ritmo, volume o backend non resta in coda dietro a quello vecchio. Impostane una
dal terminale con il percorso completo:

```sh
coachhud --set profiles.arpg.tts.voice=nova
coachhud --set profiles.arpg.tts.rate=1.3
```

Cosa significhi un id dipende dal backend, e il backend lo dice invece di indovinare:

| Backend | Un id voce è | Se non esiste |
| --- | --- | --- |
| `openai` | il campo `voice` di `/audio/speech` (`alloy`, `nova`, una voce clonata) | l'endpoint rifiuta la richiesta e il canale lo riporta |
| `system` su Windows | un nome di voce SAPI (`Microsoft Katja`) | la lingua viene comunque selezionata e la voce predefinita legge la risposta |
| `system` su Linux | un voice type di speech-dispatcher (`male1`, `female2`, `child_female`) | la lingua (`-l`) vale lo stesso, l'id viene ignorato e la scheda lo dice |

La lingua viene sempre passata alla voce di sistema, quindi anche un id che la piattaforma non
conosce produce una risposta letta nella lingua giusta invece che in quella sbagliata.

## Sentire la voce prima di fidartene

Un id di voce è un'ipotesi finché non la senti, quindi la pagina *Voce* ha **Pronuncia questa
frase**: legge una frase di esempio attraverso lo stesso canale delle risposte — stesso backend,
stessa voce risolta, stesso rate e volume, stessa coda — e dice se è stata messa in coda o
perché non è stato possibile. Annullarla è l'ordinario **Interrompi lettura**, perché è lo stesso
worker e non un secondo lettore, e una risposta vera sostituisce l'esempio esattamente come una
seconda risposta sostituisce la prima.

L'esempio è scritto nella lingua che la voce leggerà (la `answer_language` del profilo, poi
`app.answer_language`, poi la lingua dell'interfaccia), così una voce provata per il russo viene
provata in russo invece che in inglese. Nulla viene registrato, nulla viene mandato dove le risposte non vanno già, e il
pulsante funziona sia con il backend `system` sia con `needs setup`: una sintesi rifiutata dice
il motivo in una riga invece di lasciare il pulsante come se fosse rotto.

## Cosa legge la voce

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

Le tabelle di abbreviazioni e cifre esistono per ogni lingua spedita: `en`, `it`, `de`, `fr`,
`es`, `pt`, `ru`, `pl`, `tr`, `ja`, `ko`, `zh` e `th`; in qualsiasi altra lingua il testo viene
letto come l'ha scritto il modello, mai storpiato da
un'ipotesi. Una nuova risposta annulla la frase in corso e la sostituisce: la coda non tiene mai
più di una frase, quindi chiedere due volte non lascia la voce un minuto indietro rispetto allo
schermo.

La voce riceve la forma parlata **una frase alla volta**, non come un blocco unico: la prima
frase parte appena è pronta, mentre il resto è ancora in attesa, così un consiglio di due frasi
comincia a parlare subito invece che dopo l'ultima parola. Il testo è lo stesso — i pezzi
ricompongono esattamente la forma parlata tagliata — e una nuova risposta, uno stop o un mute
abbandonano le frasi rimanenti di quella vecchia fra due frasi, ed è per questo che lo stop resta
istantaneo come lo era con un blocco unico.


## Cosa esce dalla macchina

Il motore `system` è del tutto locale: `SpeechSynthesizer` su Windows e speech-dispatcher tengono
il testo sulla tua macchina, ed è la raccomandazione di [Privacy](../privacy.it.md) — stessa
macchina, stessa privacy del pannello.

Il motore `openai` manda il testo parlato all'endpoint `/audio/speech` del provider, quindi la
risposta esce dalla macchina una seconda volta, nella stessa famiglia di richieste della chat e
verso lo stesso provider che hai già configurato. Non si aggiunge nulla — nessuno screenshot
arriva mai all'endpoint di sintesi, e il WAV che torna esiste in un file temporaneo per la durata
di una frase.

## Provare la voce senza altoparlante

I gate non hanno mai bisogno di una scheda audio: il motore finto registra quello che sarebbe
stato letto, quindi il template della forma parlata, la catena di fallback delle voci e
l'annullamento sono verificati offline.

```sh
coachhud --self-test    # instrada una risposta in ogni canale, voce compresa
coachhud --doctor       # con tts fra i canali attivi: che voce ha risolto, e da dove
```

`--doctor` resta zitto sulla voce finché `tts` non è in `delivery.channels`, perché allora non
verrebbe letto nulla: la riga di una voce attiva nomina la voce e il passo della catena che l'ha
prodotta (`delivery.tts_voices.ru-RU`, una lingua base, o `delivery.tts_voice`), e aggiunge
l'interruttore che manca ancora quando `delivery.tts_enabled` è spento.
