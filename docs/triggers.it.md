# Trigger

I trigger decidono *quando* CoachHUD chiede al modello. Non decidono cosa risponde e non
toccano mai il gioco: nessun tasto viene premuto, nessun click viene simulato, nulla viene
osservato.

I trigger sono tre:

| Trigger | Cos'è | Default |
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

## Il loop del coach

Il coach è il motivo per cui esiste CoachHUD. Finché una finestra è allegata guarda lo schermo a
intervalli e ti dice la prossima cosa da fare — un passo di quest, un percorso, un oggetto, dove
mettersi, quale bersaglio colpire — sulla base di ciò che vede *adesso* e dei consigli che ha già
dato in questa sessione. Scrivere una domanda è opzionale: diventa un focus aggiuntivo, mai la
cosa che avvia il coach.

```toml
[triggers]
continuous_enabled = true        # attiva di default, su ogni profilo
continuous_interval_s = 30       # minimo 5, massimo 600
continuous_max_asks = 20         # una esecuzione si ferma dopo tante richieste
continuous_stop_on_error = true  # si ferma al primo errore
```

Ogni tick fa una domanda da coach ("guarda lo schermo ora, dammi la prossima cosa da fare,
costruisci sui consigli già dati"), non la domanda che hai scritto tu, così due tick non
producono due copie della stessa frase. I consigli già dati tornano nel blocco della storia; se
lo schermo non è cambiato, la risposta dice quale checkpoint è ancora aperto invece di ripetere
il piano.

Le guardie sono nel codice, non nella documentazione:

| Guardia | Comportamento |
| --- | --- |
| Attiva di default | Il coach si arma appena colleghi una finestra. |
| Un solo interruttore | *Ferma il coach* dalla prima schermata o da *Trigger* lo mette a tacere; lo stop viene ricordato, collegare un'altra finestra non ti parla sopra. |
| Profili online | `context = "online"` esegue il coach come ogni altro profilo, con un avviso che continua a leggere lo schermo durante una partita live. |
| Finestra allegata | Senza finestra allegata il timer non parte e dice perché. |
| Intervallo minimo | Sotto i 5 secondi l'intervallo viene alzato a 5. |
| Limite di richieste | L'esecuzione si ferma dopo `continuous_max_asks` richieste. |
| Errori | La prima richiesta fallita ferma l'esecuzione, così una chiave rotta non brucia il budget. |
| Una alla volta | Un tick mentre una richiesta è ancora in volo viene saltato, non accodato. |

Non è mai un autopilota: non preme tasti, non gioca, e la risposta arriva dai canali che hai
scelto. Pausa e ripresa mantengono il conteggio; fermarsi riparte da zero la volta successiva.
Il loop vale per la singola esecuzione: chiudere l'app la termina.

La prima schermata mostra il loop e il suo interruttore; la pagina *Trigger* mostra lo stesso
stato con la riga della scorciatoia, il conteggio (`{asks}` su `{max}`) e il motivo esatto per cui
si è fermato.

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
