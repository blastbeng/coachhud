# Limiti

CoachHUD è volutamente ristretto. Questa pagina elenca ciò che non può fare, così il confine è
chiaro prima di installarlo.

## Cos'è l'app

Un secondo monitor con un modello linguistico dietro: legge i pixel di una finestra che agganci,
eventualmente cerca sul web, richiama la propria memoria e chiama i tool MCP che hai abilitato,
poi risponde sul canale che hai scelto. Non muove il tuo personaggio, non preme tasti e non legge
mai il processo di un gioco.

## Cattura e overlay

- Il **fullscreen esclusivo** non è supportato: cattura e overlay richiedono un gioco in finestra
  senza bordi o in finestra. L'app lo dice invece di fingere che abbia funzionato.
- **Su Wayland la cattura passa dal portale desktop.** Il compositor non consente a un
  client ordinario di leggere la finestra di un'altra applicazione, quindi il bersaglio è una
  regione dell'uscita e il desktop chiede il permesso una volta. I frame arrivano dal portale
  `ScreenCast` come flusso PipeWire dal vivo quando è installato l'extra opzionale
  `[fast-capture]`; senza quell'extra il portale fornisce uno `Screenshot` per richiesta,
  quindi tick più lenti e nessuna anteprima dal vivo, e l'app dice quale dei due hai. Con
  l'extra opzionale `[layer-shell]` e un compositor che espone `zwlr_layer_shell_v1` il
  pannello è ancorato nel layer shell; altrimenti la sua posizione dipende dal compositor.
  Vedi [Wayland](capture/wayland.md).
- Viene catturata **solo l'area client** della finestra agganciata. Launcher, barre del titolo e
  altre finestre non fanno parte dello screenshot.
- **Un solo bersaglio alla volta.** Non c'è mosaico multi-finestra o multi-monitor: agganci una
  finestra e quella è ciò che il modello vede.
- **HDR e spazi colore insoliti** vengono catturati così come arrivano. L'anteprima può sembrare
  diversa dal gioco; il modello riceve il frame grezzo.
- I **contenuti protetti** (superfici video DRM, alcune finestre protette dall'anti-cheat) possono
  restituire un frame nero dall'API di cattura documentata. Non esiste un bypass, per design.

## Il modello

- La **visione è obbligatoria, mai data per scontata.** Il catalogo dichiara
  `vision = yes/no/unknown` per provider e per preset di modello. Una voce che dichiara `no` resta
  in elenco con il suo motivo e non può essere attivata: la selezione la rifiuta, una domanda
  nomina l'errore con la correzione, e il coach mostra `needs setup` invece di raccontare uno
  schermo che non vede. Una voce `unknown` viene decisa una volta all'attivazione con un'immagine
  generata di 8×8 — mai uno screenshot — e il verdetto resta in `provider.vision_probed` per
  provider e modello, così la domanda si fa una volta sola.
- **L'OCR è opzionale e locale.** Il testo nello screenshot è letto dalla visione del modello, se ne
  ha una. Installare l'extra `[ocr]` (`pytesseract`, con il binario `tesseract` dal sistema
  operativo) aggiunge un passaggio locale che legge il frame prima della richiesta, così
  l'osservazione porta il testo visibile e un'etichetta di scena anche prima che il modello
  risponda; senza l'extra `--doctor` segnala `needs setup` e la lettura del modello è l'unica via.
  Il frame resta comunque sulla macchina, e la risposta del modello sostituisce la lettura locale
  quando le due non concordano.
- **Una richiesta per volta, e niente va mai in coda.** Una nuova domanda mentre una risposta è in
  generazione viene rifiutata con il motivo, e un tick di coaching che scatta nel frattempo viene
  scartato e contato; nulla attende in una coda, così un modello lento non può consegnare consigli
  vecchi. Non c'è fan-out parallelo.
- **Il modello può sbagliare.** Un consiglio è un'opinione su uno screenshot. Il prompt predefinito
  gli dice di rispondere "non visibile" invece di indovinare, ma un modello può comunque indovinare.
- **Nessuna informazione nascosta.** Il modello vede ciò che vedi tu sullo schermo in quel momento:
  niente fog of war, entità fuori schermo, cooldown nascosti o memoria del gioco.

## Consegna

- Gli **overlay sono di sola lettura e click-through.** Non accettano mai input e non sono mostrati
  quando il bersaglio non è agganciato.
- L'**uscita vocale dipende dal provider o dalla voce di sistema.** Non c'è una voce neurale
  inclusa; qualità e supporto linguistico variano, e il TTS può fallire senza bloccare la risposta
  testuale.
- Il **testo parlato viene espanso, non tradotto.** Le tabelle di abbreviazioni e cifre esistono
  per ogni lingua spedita — `en`, `it`, `de`, `fr`, `es`, `pt`, `ru`, `pl`, `tr`, `ja`, `ko`,
  `zh` e `th`; una lingua fuori da questo insieme viene letta come è scritta, e una lingua la cui
  voce legge male le cifre senza una tabella se le tiene così.
- **La voce parte con la prima frase della risposta**, appena la risposta esiste, e legge il
  resto una frase alla volta; una nuova risposta o *Stop* abbandonano il resto fra due frasi.
  Quello che la voce *non* fa è partire sul testo parziale del modello: un consiglio di coaching
  resta non filtrato finché non è completo, e l'impronta dei duplicati, un fatto appreso che il
  giocatore ha corretto e il suo stesso "questo consiglio è sbagliato" decidono *dopo* che la
  risposta esiste. Dirlo prima significherebbe leggere ad alta voce un consiglio che il coach poi
  ritira, cioè l'unica cosa che il [ciclo del coach](coaching/index.md#the-coach-loop) vieta, quindi
  la prima frase parte appena il consiglio accettato esiste e non un token prima.
- **Nessuna funzione richiede una hotkey**: la hotkey è un acceleratore opzionale e può essere
  scollegata. Su Wayland esiste solo tramite il portale `GlobalShortcuts` del desktop: un desktop
  senza quel portale non ha acceleratori globali, l'app dice quale pacchetto lo fornisce, e una
  presa su XWayland non viene mai presentata come tale.
- La **modalità continua si limita a richiedere di nuovo.** Confronta pixel ridotti, la lettura
  OCR locale opzionale e ciò che riporta il modello; «cosa è cambiato» è un segnale sui pixel e sul
  testo visibile estratto, non una HUD interpretata. Un cambiamento del testo visibile conta anche
  sotto `change_threshold`, e un cambiamento transitorio deve persistere per
  `coach.debounce_ticks` osservazioni, così un lampo di un solo frame viene ignorato. Non gioca e
  non decide un input; è armata per default anche sui profili `online`, che mostrano un avviso una
  volta sola e sono esclusi da ogni validazione automatica.

## Ricerca, memoria e MCP

- La **ricerca è attiva per impostazione predefinita** e non invia mai lo screenshot. I
  risultati sono testo remoto non attendibile; un backend rotto o irraggiungibile degrada a
  "nessun risultato", mai a uno inventato, e una catena non configurata segnala `needs setup`
  mentre il consiglio viene comunque prodotto.
- La **memoria è local-first e solo testo.** Gli screenshot non vengono mai archiviati. Il fallback
  deterministico a hashing mantiene tutto funzionante offline ma richiama peggio di un vero modello
  di embedding.
- I **server MCP sono codice di terze parti.** L'app non ne include nessuno, non può garantirlo e
  nega i tool che sembrano sintesi di input o controllo di processi.
- **Nessun sistema di plugin** per codice arbitrario nel processo. MCP è il punto di estensione
  supportato.

## Piattaforme e pacchetti

- Solo **Windows e Linux**, 64 bit. Nessuna build macOS e nessuna promessa di supporto macOS.
- **Nessun installer e nessun aggiornamento automatico.** Scarichi un archivio, lo estrai ed esegui
  il binario.
- **Nessuna telemetria e nessun crash reporting.** La diagnostica è ciò che contengono `--doctor`,
  i log e una segnalazione di issue.
- **La build pacchettizzata per Linux carica le librerie Qt, X11 e Wayland del sistema.** Servono
  `libgl1`, `libegl1`, `libfontconfig1`, `libdbus-1-3`, `libxkbcommon-x11-0`, `libxcb-cursor0`,
  `libxcb-icccm4`, `libxcb-image0`, `libxcb-keysyms1`, `libxcb-randr0`, `libxcb-render-util0`,
  `libxcb-shape0`, `libxcb-xinerama0`, `libxcb-xkb1`, `libx11-6`, `libx11-xcb1`, `libxext6`,
  `xdg-desktop-portal`, `fonts-noto-cjk` e `fonts-thai-tlwg`. [Dipendenze di sistema](development/system-dependencies.md) nomina ogni
  pacchetto con la versione minima e gli equivalenti Fedora/Arch, `make deps` le installa una
  volta e `--doctor` riporta cosa manca; le note di rilascio portano la stessa lista. L'archivio
  Windows porta le proprie DLL.
- L'**interfaccia esce in quattordici cataloghi e ogni tier del brief è completo**:
  Tier 1 (`en`, `it`, `de-DE`, `fr-FR`, `es-ES`, `pt-BR`, `ru-RU`), lo strato latinoamericano
  `es-419` sopra il castigliano, il blocco Tier 2 CJK/Thai (`ja-JP`, `ko-KR`, `th-TH`, `zh-CN`)
  e la coppia Tier 3 (`pl-PL`, `tr-TR`), tutti al 100% di copertura. `--i18n-status` stampa la
  copertura esatta a ogni esecuzione e le note di rilascio la ripetono. Ogni catalogo viene
  controllato per parità di chiavi, segnaposto e forme plurali richieste; un passaggio di
  formulazione da madrelingua resta comunque benvenuto come issue. La lingua delle risposte si
  imposta separatamente e non richiede un'interfaccia tradotta.
- **Un modello locale piccolo risponde in una lingua Tier 2 o Tier 3 in modo meno affidabile
  di un modello cloud.** Il motore `llama-server` incluso esegue un modello da 9B sul tuo
  hardware; per giapponese, coreano, thai, cinese, polacco e turco i consigli sono utilizzabili
  ma derivano più di quelli di un grande modello hosted. La schermata Lingua lo dice appena
  abbini quel motore a una di queste lingue di risposta, e la soluzione è un modello più grande
  oppure una lingua che sai verificare. Nessuna parità è promessa, né per l'interfaccia né per
  i consigli.
- La **documentazione è solo in inglese (autorevole) e italiano.** Le altre locale escono con
  l'interfaccia tradotta e rimandano alle pagine inglesi; le pagine generate restano in inglese.

## Fair play

- Non viene fatta **alcuna dichiarazione di compatibilità con l'anti-cheat**, qui o altrove. Leggi
  [Fair play](fair-play.md); le regole del gioco e di un eventuale torneo vengono prima, e il
  rischio residuo è tuo.
