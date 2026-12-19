# Coach

Il ciclo del coach decide *quando* CoachHUD chiede al modello. Non decide cosa risponde e non
tocca mai il gioco: nessun tasto viene premuto, nessun click viene simulato, nulla viene
osservato.

Ci sono tre modi per farlo partire:

| Modo | Cos'è | Default |
| --- | --- | --- |
| Il loop del coach | Guarda la finestra allegata a intervalli e dice la prossima cosa da fare, dentro guardie fisse. | Attivo |
| *Chiedi ora* | Un pulsante nella finestra dell'app. Un click, una richiesta, in qualsiasi momento. | Sempre disponibile |
| Hotkey | Acceleratore globale opzionale che fa lo stesso del pulsante. | Spento |

Nessuna funzione richiede una hotkey: il pulsante e l'overlay funzionano senza acceleratore.

## Chiedi ora

Un click su *Chiedi ora* pone una domanda sulla finestra allegata e manda la risposta ai canali
di consegna attivi. Due regole evitano che un doppio click spenda due volte:

- una sola richiesta in volo: un secondo click mentre il modello sta pensando viene ignorato,
  non messo in coda;
- una distanza minima fra due richieste, `coach.ask_min_interval_s` (2 secondi di default):
  click e tasti in più dentro quella finestra vengono ignorati.

Senza finestra allegata non si chiede nulla e non si mostra nulla: la stessa regola dei canali
di consegna.

## La hotkey opzionale

```toml
[coach]
ask_hotkey = "Ctrl+Alt+H"   # vuoto significa nessuna hotkey
```

Un acceleratore si scrive come uno o più modificatori e un tasto:

| Parte | Valori accettati |
| --- | --- |
| Modificatori | `Ctrl` (o `Control`), `Alt` (o `Option`), `Shift`, `Win` (o `Meta`, `Super`, `Cmd`) |
| Tasti | `A`–`Z`, `0`–`9`, `F1`–`F24`, `Space`, `Tab`, `Enter`, `Escape`, `Backspace`, `Insert`, `Delete`, `Home`, `End`, `Page Up`, `Page Down`, `Left`, `Up`, `Right`, `Down` |

La grafia è tollerante (`ctrl + alt + h` equivale a `Ctrl+Alt+H`) e `--triggers` stampa la forma
canonica. Due limiti esistono di proposito:

- una lettera o una cifra da sola viene rifiutata: sarebbe catturata a livello di sistema
  mentre l'app gira e il gioco smetterebbe di riceverla. Aggiungi un modificatore o usa un
  tasto funzione;
- un modificatore o un tasto sconosciuto, un modificatore ripetuto o una parte vuota attorno a
  `+` sono errori di configurazione, riportati con la correzione.

Il binding dipende dalla piattaforma, e ogni piattaforma usa la chiamata documentata in
user-mode che le compete:

| Piattaforma | Come | Note |
| --- | --- | --- |
| Windows | `RegisterHotKey`, la chiamata non elevata che usano tutti gli overlay | Funziona oggi |
| Linux, X11 | `XGrabKey` sulla finestra root del display | Preso anche nelle varianti con Bloc Maiusc e Bloc Num, così un tasto di blocco non lo disarma |
| Linux, Wayland | `org.freedesktop.portal.GlobalShortcuts` | La combinazione è del desktop, che chiede una volta sola; senza quel portale l'app dice quale pacchetto lo fornisce |

Su Windows e su X11 l'acceleratore è catturato mentre l'app gira: finché è attivo il gioco non
riceve quella combinazione. Scegline una che il gioco non usa e lascia `ask_hotkey` vuoto nel
dubbio. Dietro non c'è nessun hook della tastiera e nessuna osservazione di ciò che digiti:
CoachHUD registra una combinazione e riceve solo quella.

Su un desktop Wayland l'app non ripiega mai sulla presa X11: una presa su XWayland vede i tasti
solo mentre un client X11 ha il focus, quindi non sarebbe una scorciatoia globale. La
scorciatoia compare nelle impostazioni del desktop con l'etichetta *CoachHUD: Ask now*, il
desktop chiede conferma una volta, e un desktop che non espone il portale `GlobalShortcuts` è
riportato nella pagina *Coach* e in `--triggers` con il pacchetto che lo fornisce.

Se il sistema rifiuta la combinazione — un altro programma la possiede su Windows o X11, o la
finestra di permesso viene annullata su Wayland — l'app lo dice e continua a funzionare con il
pulsante: la hotkey non è mai obbligatoria.

I percorsi Linux sono provati senza tastiera: `tests/test_triggers_linux.py` guida una libX11
sostituta e un bus di sessione iniettato, e `tests/test_triggers_x11_live.py` prende una presa
`XGrabKey` vera su un server vero (job `test-x11`, sotto Xvfb) — compreso il caso `BadAccess`, che
senza la trappola sugli errori abortirebbe il processo. Niente sintetizza una pressione di tasto,
né nei test né nell'app.

### Cosa ha davvero fatto l'app

La pagina *Coach* mostra lo stato vivo sotto le due impostazioni, perché un valore salvato e un
acceleratore registrato non sono lo stesso fatto:

| Riga | Significato |
| --- | --- |
| *La scorciatoia … è registrata tramite …* | La combinazione è registrata in questo processo, adesso. |
| *La scorciatoia … è configurata per …; viene registrata all'apertura della finestra* | La piattaforma sa registrarla, la finestra non è ancora aperta (`--triggers` stampa questo). |
| *La scorciatoia … è stata rifiutata: …* | Il sistema l'ha rifiutata — di solito perché un altro programma possiede la combinazione. |
| *La scorciatoia … è configurata ma qui non è disponibile: …* | In questa sessione niente può registrarla (nessuna sessione grafica, o un desktop Wayland senza il portale GlobalShortcuts); *Chiedi ora* funziona lo stesso. |

Salvare le impostazioni registra subito l'acceleratore: la vecchia combinazione viene rilasciata e
la nuova registrata, così la pagina non descrive un processo che non esiste più. Chiudere la
finestra la rilascia, e il gioco riottiene la combinazione.

### Zittire la voce senza cambiare finestra

```toml
[coach]
stop_hotkey = "Ctrl+Alt+S"   # vuoto significa nessuna hotkey; il controllo Stop funziona sempre
```

La voce è un canale di consegna, e chi tiene la finestra dietro al gioco non arriva al controllo
*Stop*. `coach.stop_hotkey` è un secondo acceleratore, registrato per conto suo, che taglia la
risposta in corso di lettura e nient'altro: non apre richieste, non consuma token e non tocca il
gioco. Valgono le stesse regole di `ask_hotkey` — un modificatore più un tasto, forma canonica
stampata da `--triggers`, combinazioni rifiutate riportate e non fatali — e la pagina *Coach*
mostra le due registrazioni separatamente, così una hotkey di stop rifiutata da Windows si vede
invece di mancare in silenzio.

Una riga *Ferma la voce* senza acceleratore (`coach.stop_hotkey` vuoto) è il caso normale: il
pulsante nell'intestazione della risposta è il controllo, la hotkey è un acceleratore in più.

## Il loop del coach

Il coach è il motivo per cui esiste CoachHUD. Finché una finestra è allegata osserva lo schermo
con la sua cadenza e ti dice la prossima cosa da fare — un passo di quest, un percorso, un
oggetto, dove mettersi, quale bersaglio colpire — sulla base di ciò che vede *adesso* e dei
consigli che ha già dato in questa sessione. Scrivere una domanda è opzionale: diventa un focus
aggiuntivo, mai la cosa che avvia il coach.

```toml
[coach]
enabled = true                   # attiva di default, su ogni profilo, online compreso
tick_interval_s = 4              # ogni quanto si guarda lo schermo; 1-600
max_asks = 0                     # 0 significa che il coach non si ferma da solo
stop_on_error = false            # un provider irraggiungibile mette in pausa e riprova
change_threshold = 0.02          # quota del frame che deve cambiare per essere una scena nuova
debounce_ticks = 2               # osservazioni in cui un cambiamento deve persistere
advice_min_gap_s = 45            # distanza minima fra due consigli
advice_per_minute = 6
advice_per_hour = 60
frames_per_minute = 6            # tetto massimo di frame inviati a un modello remoto
fingerprint_ttl_s = 900          # per quanto un consiglio identico resta soppresso
warmup_frames = 2                # nessun consiglio finché la finestra non si è stabilizzata
stuck_after_s = 90               # uno schermo fermo viene segnalato come bloccato, non narrato
ocr_enabled = true               # passaggio OCR locale opzionale (extra [ocr])
ocr_languages = "eng"            # codici lingua tesseract, es. "eng ita"
```

Queste chiavi sono i default globali. Ogni gioco può avere un ritmo diverso con la tabella sparsa
`profiles.<name>.coach` — per esempio `profiles.<name>.coach.tick_interval_s = 2` per un gioco a
turni — e ogni chiave assente eredita il valore di `[coach]`. La scheda *Coaching* scrive quella
tabella per il profilo attivo; vedi [Profili](../profiles.it.md).

Un tick è `osserva → decidi → consiglia → cooldown`:

1. **Osserva** — un frame della finestra allegata viene catturato, ridotto e confrontato con il
   precedente. Nessuna immagine viene scritta da nessuna parte e il frame viene rilasciato. La
   lettura del frame — una breve etichetta di scena e il testo visibile — arriva con la risposta
   del modello e resta legata a quel frame, così ogni tick confronta «adesso» con «prima».
2. **Decidi** — il segnale di cambiamento sui pixel viene confrontato con `change_threshold`,
   e un cambiamento del testo visibile o dell'etichetta di scena letto dal passaggio OCR locale
   conta anche sotto la soglia dei pixel; uno schermo fermo significa silenzio. Un cambiamento
   deve poi persistere per `debounce_ticks` osservazioni, così un lampo di un solo frame che
   torna alla schermata precedente viene ignorato. Il cooldown e i tetti per minuto, per ora e
   per frame al minuto vengono controllati prima di chiedere qualcosa al modello. Il tetto di frame al minuto conta
   gli **invii**, non le frasi: un consiglio che il fingerprint scarta dopo è già costato una
   richiesta e uno screenshot, quindi contare i consigli lascerebbe che uno schermo che non si
   ferma mai spenda tutto il budget in risposte che nessuno ascolta.
3. **Consiglia** — una richiesta parte con il frame appena giudicato e i consigli già dati; un
   messaggio breve raggiunge i canali attivi.
4. **Cooldown** — la distanza minima fra due consigli parte quando un consiglio viene prodotto.

Il tick che arriva al modello non parte da zero. Il prompt porta tre blocchi che l'app riempie dal
loop stesso: `{{observation}}` (questo frame — dimensioni, segnale di cambiamento, da quanto lo
schermo è fermo, l'etichetta di scena e il testo leggibile (letto localmente su questo frame quando
il passaggio OCR opzionale è installato, altrimenti ripreso dalla risposta precedente), e al massimo tre regioni
che il tracker ha tenuto in vista, descritte per identità e posizione e mai per nome — vedi
[Apprendimento](../learning/index.it.md)), `{{recent}}` (la
finestra limitata delle osservazioni precedenti di questa sessione, ciascuna con la scena che era e
il testo leggibile) e `{{advice_history}}` (i consigli già dati, con età e fingerprint).

Quello che il coach sta guardando arriva dal modello che lo sta già guardando. Il prompt chiede una
riga leggibile dalla macchina prima del consiglio:

```
<<<SEEN scene="quest log" text="Find the smith; 0/3 wolves killed">>>
Svolta a sinistra sotto l'arco, poi para.
```

L'app toglie quella riga prima che il consiglio venga mostrato, letto, registrato o memorizzato —
così fingerprint, deduplica e cronologia delle correzioni descrivono il consiglio che il giocatore
legge davvero — e la salva sullo slot di quel frame nella finestra di osservazione. Il tick
successivo sa quindi che il registro delle quest è lo stesso, che il boss è ancora al 40%, che il
menu è aperto. Nulla esce dalla macchina per ottenere quella lettura. L'extra opzionale `[ocr]`
installa un passaggio locale (`pytesseract` più il binario `tesseract` di sistema) che legge il
frame *prima* della richiesta, così `{{observation}}` può portare testo ed etichetta di scena già
prima che il modello risponda; senza l'extra `--doctor` segnala `needs setup` e il modello che
legge i pixel è l'unica fonte. Quando esistono entrambi vince il modello: la sua riga sostituisce
la lettura locale, e un modello che dimentica la riga produce comunque consigli mentre la finestra
dice apertamente cosa è stato letto in locale invece di inventare una lettura. È questo che rende «riconosce il primo consiglio, non
ripeterlo» un'asserzione invece di una speranza: `--replay` stampa quanti consigli hanno ripreso
un consiglio precedente. Quando il modello non trova nulla che valga la pena dire risponde con la
sola parola `SKIP`, e il tick diventa silenzio: niente viene mostrato, detto, registrato o
ricordato.

Le guardie sono nel codice, non nella documentazione:

| Guardia | Comportamento |
| --- | --- |
| Attiva di default | Il coach si arma appena colleghi una finestra, sui profili `singleplayer` e `online`, con motore cloud o incluso. |
| Un solo comando | La barra del coach in evidenza nella prima schermata — e *Coach* — ha l'interruttore *Ferma il coach* / *Avvia il coach*: mette subito in pausa o riprende, e la pausa è ricordata per profilo e sopravvive al riavvio. |
| Riscaldamento | Una schermata di caricamento, una dissolvenza o l'istante in cui la finestra appare non ricevono consigli: i primi frame scaldano solo la finestra. |
| Cambiamento | Sotto `change_threshold` e senza cambiamenti del testo visibile lo schermo conta come fermo e non si dice nulla. |
| Debounce | Un cambiamento deve persistere per `debounce_ticks` osservazioni; un lampo che torna alla schermata precedente viene ignorato. |
| Cooldown | Almeno `advice_min_gap_s` fra due consigli, più i tetti per minuto, per ora e per frame al minuto. Una scena di menu, tutorial, pausa o caricamento abbassa la cadenza: la distanza diventa tre volte il valore configurato, con un minimo di due minuti. |
| Deduplica | Un consiglio identico a uno dato entro `fingerprint_ttl_s` viene soppresso: non viene mostrato, letto, registrato né memorizzato. |
| Una alla volta | Un tick mentre una richiesta è in volo viene scartato e contato, mai accodato, così un modello lento non accumula consigli vecchi. |
| Pausa tipizzata | Ogni pausa è uno stato con un motivo visibile, mai un "sto pensando" stantio. |
| Finestra allegata | Senza finestra allegata non si cattura nulla e il coach aspetta. |
| Profili online | `context = "online"` tiene il coach armato, con un avviso una volta sola che legge lo schermo durante una partita live. |

### Lo stato che mostra l'indicatore

| Stato | Significato |
| --- | --- |
| `armed` | In esecuzione, nessun frame osservato. |
| `observing` | I frame vengono confrontati; nessun consiglio era dovuto. |
| `thinking` | Una richiesta è in volo. |
| `advising` | L'ultima richiesta ha prodotto un consiglio. |
| `paused` | Una pausa tipizzata, con il motivo a schermo e in `--doctor`. |

I motivi di pausa sono fissi, perché una pausa non deve mai sembrare un crash:

| Motivo mostrato | Causa | Come finisce |
| --- | --- | --- |
| `user paused` | È stato premuto il comando di stop. | Start, o il profilo viene ripreso più tardi. |
| `target lost or minimised` | La finestra allegata è sparita o ridotta a icona. | Riallega la finestra. |
| `exclusive fullscreen` | Il grabber non ha prodotto frame e la finestra copre tutto il monitor, letto dalla geometria della finestra. | Metti il gioco senza bordi: il coach riprova da solo. |
| `provider unreachable (retrying in Ns)` | Un errore tipizzato del provider. | Il loop riprova da solo dopo l'attesa. |
| `budget exhausted` | Raggiunto il tetto di spesa della sessione. | Alza il tetto o avvia una nuova sessione. |
| `safe-mode` | La modalità sicura spegne ogni sottosistema opzionale. Il loop entra in questa pausa prima del primo tick, quindi non cattura nulla, e l'interruttore non può toglierla. | Esci dalla modalità sicura. |
| `model unloaded` | Il gestore del server ha scaricato il modello incluso per liberare memoria, e il loop lo sa subito invece di aspettare una richiesta fallita. | Il retry torna in osservazione e la richiesta successiva riavvia il server. |
| `needs setup` | Nessun modello utilizzabile è configurato. | Completa la configurazione del modello. |

Una pausa appartiene al profilo su cui è stata fatta: finisce in `coach.paused_profiles`, quindi
chiudere l'app e riallacciare lo stesso gioco tiene il coach zitto finché non premi Start, e
`--triggers` e `--doctor` riportano `paused: user paused` invece di dire che è armato.

Non è mai un autopilota: non preme tasti, non gioca, e la risposta arriva dai canali che hai
scelto. La prima schermata mostra il loop e il suo interruttore; la pagina *Coach* mostra lo
stesso stato con la riga della scorciatoia, il conteggio dei consigli, i contatori di soppressi e
scartati e il motivo esatto della pausa.

Il loop è provato su footage registrato: `scripts/coach-replay.py` lo esegue su una cartella di
frame con un orologio finto, e `coachhud --coach [--ticks N]` guida lo stesso loop sul grabber
sintetico. `--ticks N` conta i **consigli**, non i tick dello scheduler: il loop continua a
scattare finché non ne ha raccolti N, e si ferma prima quando finiscono i fotogrammi o il budget
della sessione — per questo un'esecuzione con `--ticks 9` può stampare sette consigli e il motivo
della pausa che l'ha chiusa. `--self-test` verifica riscaldamento, debounce, soglia di
cambiamento, cooldown, deduplica e pausa tipizzata senza display, senza rete e senza tasti veri.

## Ispezionare la configurazione

```sh
coachhud --triggers
```

```
ask          Ask now button (always available)
hotkey       none configured
stop_hotkey  none configured (Stop control only)
continuous   armed, waits for an attached window (profile singleplayer)
profile      default (singleplayer)
interval     4s, no ask cap
guards       change threshold 0.02, debounce 2 tick(s), 6/min and 60/h advice caps, 6 frame(s)/min to the model, stuck after 90s
```

La riga `guards` è la clausola sul ritmo in un posto solo: la quota di fotogramma che deve
cambiare, i due tetti sugli avvisi, il tetto sui fotogrammi inviati al modello e la quiete che
conta come "bloccato". `--doctor` stampa gli stessi numeri sulla riga `coach:`.

La riga `continuous` riporta la configurazione, non un'esecuzione: il coach è *armato* su ogni
profilo e parte da solo appena una finestra è agganciata. Mentre gira la stessa riga dice
`observing every 4s, N advice given, no ask cap, profile singleplayer`, e una pausa tipizzata
aggiunge `, paused: <reason>`. `--doctor` stampa gli stessi fatti su una riga e `--self-test`
prova il parser, il debounce, la politica del coach e l'avviso per i profili online senza
display, senza rete e senza tasti veri.

## Fair play

Una hotkey è un acceleratore per una persona, non un modo per l'app di agire: CoachHUD non
sintetizza input, non aggancia la tastiera e non gioca al posto tuo. La modalità continua ripete
una *domanda*, non un'azione. Leggi [fair play](../fair-play.md) per i confini e per i rischi
residui che restano tuoi secondo i termini di ogni gioco.

## Impostazioni correlate

| Chiave | Significato |
| --- | --- |
| `coach.ask_hotkey` | Acceleratore opzionale; vuoto significa nessuna hotkey. |
| `coach.ask_min_interval_s` | Distanza minima fra due richieste; 2 secondi di default. |
| `coach.enabled` | Se il coach può partire. |
| `coach.tick_interval_s` | Secondi fra due sguardi allo schermo; limitato a 1–600. |
| `coach.max_asks` | Consigli in una esecuzione; `0` significa che il coach non si ferma da solo. |
| `coach.stop_on_error` | Ferma alla prima richiesta fallita invece di una pausa tipizzata con attesa. |
| `coach.paused_profiles` | I profili in cui hai messo in pausa il coach, ricordati al riavvio. |
| `coach.change_threshold` | Quota del frame che deve cambiare, o testo visibile che deve differire, per contare come scena nuova. |
| `coach.debounce_ticks` | Osservazioni in cui un cambiamento deve persistere prima di un consiglio; `1` disattiva il debounce. |
| `coach.advice_min_gap_s` | Distanza minima fra due consigli. |
| `coach.fingerprint_ttl_s` | Per quanto un consiglio identico resta soppresso; `0` disattiva la deduplica. |
| `profiles.<name>.context` | `singleplayer` (default) o `online`; entrambi tengono il coach armato, con avviso su `online`. |
