# Trigger

I trigger decidono *quando* CoachHUD chiede al modello. Non decidono cosa risponde e non
toccano mai il gioco: nessun tasto viene premuto, nessun click viene simulato, nulla viene
osservato.

I trigger sono tre:

| Trigger | Cos'è | Default |
| --- | --- | --- |
| *Chiedi ora* | Un pulsante nella finestra dell'app. Un click, una richiesta. | Sempre disponibile |
| Hotkey | Acceleratore globale opzionale che fa lo stesso del pulsante. | Spento |
| Modalità continua | Richiede di nuovo a intervalli, dentro guardie fisse. | Spenta |

Nessuna funzione richiede una hotkey: il pulsante e l'overlay funzionano senza acceleratore.

## Chiedi ora

Un click su *Chiedi ora* pone una domanda sulla finestra allegata e manda la risposta ai canali
di consegna attivi. Due regole evitano che un doppio click spenda due volte:

- una sola richiesta in volo: un secondo click mentre il modello sta pensando viene ignorato,
  non messo in coda;
- una distanza minima fra due richieste, `triggers.ask_min_interval_s` (2 secondi di default):
  click e tasti in più dentro quella finestra vengono ignorati.

Senza finestra allegata non si chiede nulla e non si mostra nulla: la stessa regola dei canali
di consegna.

## La hotkey opzionale

```toml
[triggers]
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

Il binding dipende dalla piattaforma:

| Piattaforma | Come | Stato |
| --- | --- | --- |
| Windows | `RegisterHotKey`, la chiamata documentata e non elevata che usano tutti gli overlay | Funziona oggi |
| Linux (X11 e Wayland) | Nessuna scorciatoia globale in questa build | Il trigger è *Chiedi ora*; il portale GlobalShortcuts è tracciato |

Su Windows l'acceleratore è catturato mentre l'app gira ed è registrato: finché è attivo il
gioco non riceve quella combinazione. Scegline una che il gioco non usa e lascia `ask_hotkey`
vuoto nel dubbio. Dietro non c'è nessun hook della tastiera e nessuna osservazione di ciò che
digitì: CoachHUD registra una combinazione e riceve solo quella.

Se Windows rifiuta la combinazione perché un altro programma la possiede, l'app lo dice e
continua a funzionare con il pulsante: la hotkey non è mai obbligatoria.

### Cosa ha davvero fatto l'app

La pagina *Trigger* mostra lo stato vivo sotto le due impostazioni, perché un valore salvato e un
acceleratore registrato non sono lo stesso fatto:

| Riga | Significato |
| --- | --- |
| *La scorciatoia … è registrata tramite …* | La combinazione è registrata in questo processo, adesso. |
| *La scorciatoia … è configurata per …; viene registrata all'apertura della finestra* | La piattaforma sa registrarla, la finestra non è ancora aperta (`--triggers` stampa questo). |
| *La scorciatoia … è stata rifiutata: …* | Il sistema l'ha rifiutata — di solito perché un altro programma possiede la combinazione. |
| *La scorciatoia … è configurata ma qui non è disponibile: …* | Questa piattaforma non ha acceleratori globali; *Chiedi ora* funziona lo stesso. |

Salvare le impostazioni registra subito l'acceleratore: la vecchia combinazione viene rilasciata e
la nuova registrata, così la pagina non descrive un processo che non esiste più. Chiudere la
finestra la rilascia, e il gioco riottiene la combinazione.

## Modalità continua

La modalità continua richiede di nuovo la stessa domanda a intervalli. È una comodità per giochi
lenti, a turni o in singolo — mai un autopilota: non preme tasti, non gioca, e la risposta del
modello arriva comunque dai canali che hai scelto.

```toml
[triggers]
continuous_enabled = false       # spenta di default
continuous_interval_s = 30       # minimo 5, massimo 600
continuous_max_asks = 20         # una esecuzione si ferma dopo tante richieste
continuous_stop_on_error = true  # si ferma al primo errore
```

Le guardie sono nel codice, non nella documentazione:

| Guardia | Comportamento |
| --- | --- |
| Spenta di default | Nulla avvia un timer se non lo abiliti. |
| Profili online | Un profilo con `context = "online"` ha la modalità continua forzata spenta, con un avviso: chiedere a timer durante una partita live non è un pattern che questo prodotto supporta. |
| Finestra allegata | Senza finestra allegata il timer si ferma e dice perché. |
| Intervallo minimo | Sotto i 5 secondi l'intervallo viene alzato a 5. |
| Limite di richieste | L'esecuzione si ferma dopo `continuous_max_asks` richieste. |
| Errori | La prima richiesta fallita ferma l'esecuzione, così una chiave rotta non brucia il budget. |
| Una alla volta | Un tick mentre una richiesta è ancora in volo viene saltato, non accodato. |

Pausa e ripresa mantengono il conteggio; fermarsi riparte da zero la volta successiva. La
modalità continua vale per la singola esecuzione: chiudere l'app la termina.

La pagina *Trigger* possiede l'esecuzione: *Avvia la modalità continua* la arma con la
domanda scritta nella casella, lo stesso pulsante poi legge *Ferma la modalità continua*, e la
riga sotto riporta il conteggio (`{asks}` su `{max}`), una pausa o il motivo esatto per cui non
è partita — compreso il rifiuto su un profilo `online`.

## Ispezionare la configurazione

```sh
coachhud --triggers
```

```
ask         Ask now button (always available)
hotkey      Ctrl+Alt+H configured, unavailable on this platform
continuous  off (profile online)
profile     default (online)
interval    30s, max 20 asks
```

`--doctor` stampa gli stessi fatti su una riga e `--self-test` prova il parser, il debounce, il
limite di richieste e il rifiuto per i profili online senza display, senza rete e senza tasti
veri.

## Fair play

Una hotkey è un acceleratore per una persona, non un modo per l'app di agire: CoachHUD non
sintetizza input, non aggancia la tastiera e non gioca al posto tuo. La modalità continua ripete
una *domanda*, non un'azione. Leggi [fair play](fair-play.md) per i confini e per i rischi
residui che restano tuoi secondo i termini di ogni gioco.

## Impostazioni correlate

| Chiave | Significato |
| --- | --- |
| `triggers.ask_hotkey` | Acceleratore opzionale; vuoto significa nessuna hotkey. |
| `triggers.ask_min_interval_s` | Distanza minima fra due richieste; 2 secondi di default. |
| `triggers.continuous_enabled` | Se il timer può partire. |
| `triggers.continuous_interval_s` | Secondi fra due richieste; limitato a 5–600. |
| `triggers.continuous_max_asks` | Richieste in una esecuzione continua. |
| `triggers.continuous_stop_on_error` | Ferma l'esecuzione alla prima richiesta fallita. |
| `profiles.<name>.context` | `singleplayer` (default) o `online`, che forza la modalità continua spenta. |
