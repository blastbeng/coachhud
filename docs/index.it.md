# CoachHUD

**Un coach da scrivania in sola lettura.** Scegli una finestra con il mouse e lui la guarda e ti
dice la prossima cosa da fare, sul canale che hai scelto — senza uscire dal gioco.

CoachHUD è un'applicazione desktop per Windows e Linux. Scegli con il mouse la finestra che il
modello può guardare; da quel momento il coach legge quei pixel a intervalli e consegna la prossima
mossa a un pannello in overlay, a un toast, a un messaggio parlato o alla cronologia, senza mai
togliere il focus al gioco. I consigli si costruiscono su quelli già dati nella sessione. Una
casella per le domande c'è quando vuoi chiedere qualcosa di preciso. È generica rispetto al gioco e
al provider: qualsiasi finestra, qualsiasi modello supportato, il tuo prompt.

![La finestra quotidiana di CoachHUD: finestra agganciata con anteprima dal vivo, la barra del coach con il comando di pausa, un consiglio di esempio, la riga per insegnare al coach, la casella Chiedi e la riga di correzione](assets/screenshots/app-window.png)

*La schermata quotidiana, resa da `visual-check.py --screenshots` sopra una finestra e un fotogramma
di esempio: la finestra agganciata con anteprima dal vivo e stato, la barra del coach con stato e un
solo comando pausa/riprendi, un consiglio di esempio, la riga per insegnare al coach, la casella
Chiedi con i tre interruttori e la riga di correzione. La ricerca dice `needs setup` perché non c'è
né un'istanza SearXNG né un provider con chiave; la risposta è stata prodotta senza quella
funzione.*

![La pagina Modello: l'elenco del catalogo a sinistra, la scheda di connessione con endpoint, modello e Prova connessione a destra](assets/screenshots/settings-model.png)

*La pagina Modello con un provider self-hosted selezionato: l'endpoint è precompilato dal catalogo
e modificabile, l'elenco dei modelli viene dai preset e **Prova connessione** chiede al server i
suoi modelli reali.*

![Il pannello delle risposte e un toast sopra Path of Exile 2](assets/screenshots/overlay-panel.png)

*Consegna senza rubare il focus: i consigli sulle quest nel pannello in alto a destra e un breve
toast **Quest advice ready** in basso a destra, sopra il gioco in esecuzione. Il gioco mantiene
tastiera e mouse.*

!!! warning "Prima il fair play"
    CoachHUD resta nella categoria di *un secondo monitor con un modello linguistico dietro*.
    Leggi [Fair play](fair-play.md) prima di usarlo in un gioco che ti interessa: i rischi
    residui sono tuoi e i termini di servizio del gioco vengono sempre prima.

## Funzioni

- **Fa il coach mentre giochi, attivo di default.** Ogni pochi secondi il loop legge la finestra
  allegata e la confronta con il fotogramma precedente, e parla solo quando qualcosa di
  significativo è cambiato — la prossima cosa da fare, viste le condizioni attuali e i consigli già
  dati — così le risposte consecutive si costruiscono l'una sull'altra invece di ripetersi. Si arma
  da solo quando colleghi una finestra, un pulsante lo ferma e la pausa viene ricordata, e un
  profilo `online` lo esegue con un avviso.
- **Cattura della finestra, nient'altro.** Selettore in stile OBS con anteprima dal vivo e bordo;
  viene letta solo l'area client della finestra che agganci, tramite le stesse API user-mode che usa
  un programma di registrazione — Windows Graphics Capture su Windows, `mss` su X11 e il portale
  desktop su **Wayland** (`ScreenCast`, poi uno screenshot per richiesta senza il decoder opzionale
  dello stream). Nessuna elevazione.
- **45 provider, un file di dati ciascuno.** API ufficiali, gateway e server self-hosted, ognuno
  un file TOML con le sue capacità — la [matrice delle capacità](providers/index.md) generata li
  elenca tutti.
- **Un endpoint che puoi davvero impostare.** I provider self-hosted funzionano solo con il *tuo*
  indirizzo, quindi l'endpoint è sempre visibile e modificabile, precompilato con il default del
  catalogo, con **Usa predefinito**, validazione inline dell'URL e **Prova connessione** che chiede
  al server il suo elenco reale di modelli.
- **Cinque canali di consegna.** Pannello in overlay (ancore, monitor, opacità, font, righe
  massime), coda di toast, sintesi vocale, cronologia append-only con export JSON/Markdown e copia
  negli appunti che scrive solo la risposta appena chiesta. Nessuno di loro toglie il focus o
  intercetta un click destinato al gioco.
- **Ricerca web, attiva per default.** Prima SearXNG (JSON, poi HTML), motori con chiave opzionali,
  cache su disco e risultati iniettati come blocchi non fidati con citazioni in testo semplice.
  Finché non configuri un backend dice `needs setup` e il consiglio viene prodotto senza di essa.
- **Memoria locale, attiva per default.** `sqlite-vec` sulla tua macchina (o Chroma via HTTP), una
  collezione globale più una per profilo di gioco, deduplica, espulsione, export/import e redazione a
  runtime prima che qualsiasi cosa venga salvata.
- **Un coach che impara, attivo per default.** Correggi un consiglio nel pannello Cronologia
  (Mio / Nemico / Neutro, oppure *ignora questo consiglio*) e diventa un fatto con ambito (`game` o
  `session`) che il prompt porta con sé da quel momento; un consiglio che contraddice un fatto
  appreso viene soppresso, *Cosa ha imparato il coach* li elenca, modifica e dimentica, e
  `coachhud --learned` stampa lo stesso elenco. File locale, nessun addestramento.
- **Un modello locale gestito.** `llama-server` scaricato con SHA256 verificato, installato in modo
  atomico con rollback in un comando, avviato sul dispositivo che scegli (o sulla CPU) con una
  chiave effimera su loopback e sempre terminato all'uscita — con questo provider nulla lascia la
  macchina. La pagina Modello locale cerca su Hugging Face modelli di visione che stiano nella tua
  GPU, scarica il quant con il suo proiettore e avvia il server sul dispositivo che scegli: vedi
  [modelli locali](local-models/index.md).
- **Strumenti MCP, solo lato client.** stdio e streamable HTTP, policy per strumento `auto` / `ask`
  / `deny`, allowlist, limiti di output, protezioni su iterazioni e frequenza, e una denylist rigida
  per tutto ciò che somiglia a sintesi di input o accesso ai processi.
- **Un prompt di sistema modificabile.** Default versionato nel pacchetto, override completo
  nell'app con legenda delle variabili, anteprima dal vivo, diff rispetto al default e reset in un
  click.
- **Un sistema di temi che è reale.** Diciassette token di colore, `coachhud-dark` come
  predefinito e `high-contrast` accanto, un editor dei token con anteprima dal vivo e un overlay
  tematizzabile separatamente dalla finestra.
- **14 cataloghi d'interfaccia** — inglese, italiano, tedesco, francese, spagnolo (Spagna e un
  livello latinoamericano), portoghese (Brasile), russo, giapponese, coreano, thailandese, cinese,
  polacco e turco — con la lingua della risposta scelta in modo indipendente.
- **Gate offline-first.** Tutta la superficie è testata headless: backend di cattura finto,
  fixture di ricerca finte, embeddings deterministici, un server MCP finto nel repository e
  `--doctor --live` come unico controllo di rete.

## Che cos'è

| | |
| --- | --- |
| **Sola lettura** | Screenshot della tua finestra e, su richiesta esplicita, il testo che hai copiato tu negli appunti. Nessuna sintesi di input di alcun tipo. |
| **Multi-provider** | 45 provider come file di dati: API ufficiali, gateway, server self-hosted. Vision ed embeddings sono dichiarati per provider, mai presunti. |
| **Local-first** | Chiavi API nel keyring di sistema, memoria in un database locale, log su disco. Nessuna telemetria, nessun account, nessuna pubblicità. |
| **Onesto** | Se la risposta non è visibile sullo schermo, il coach dice "non visibile" invece di inventare. |

## Che cosa non è

- Non è un aimbot, uno strumento di macro, un autopilota o una qualsiasi forma di automazione
  dell'input, e non è una modalità "gioco continuo" che sostituisce le tue mani.
- Non è un bypass degli anti-cheat e non avanza alcuna pretesa di "non rilevabilità" o
  "sicurezza dal ban". Leggi [fair play](fair-play.md) prima di usarlo online.
- Non legge la memoria dei processi, non analizza pacchetti, non inietta DLL, non installa hook.
  Non tocca mai file, log, cache o memoria del gioco.
- Non mostra ciò che non puoi vedere: nessuna inferenza su fog of war, entità fuori schermo o
  cooldown nascosti.
- Non è un servizio cloud: nessuna registrazione, nessun abbonamento, nessuna analitica, nessuna
  pubblicità.
- Non è una piattaforma di plugin per codice arbitrario nel processo.

## Avvio rapido

Esegui `coachhud` senza argomenti. Il primo avvio è una procedura guidata di sette passi che dichiara
la posizione fair play prima di qualsiasi altra scelta; ogni avvio successivo apre la finestra
dell'applicazione.

1. **Modello** — scegli un provider, incolla la chiave API (mascherata, salvata nel keyring di
   sistema), punta l'endpoint al tuo server se ne hai uno e premi **Prova connessione**.
2. **Finestra** — premi **Scegli una finestra…**, scegli il gioco dal selettore in stile OBS; viene
   letta solo l'area client di quella finestra, e solo perché l'hai agganciata.
3. **Overlay / Popup / Voce** — scegli dove appare il consiglio e quanto deve essere breve.
4. **Chiedi** — scrivi una domanda, premi **Chiedi ora**, leggi la risposta. Poi chiedi di nuovo
   quando vuoi; la hotkey opzionale è un acceleratore, mai un obbligo.

[Per iniziare](getting-started.md) ripercorre lo stesso cammino in dettaglio, pagina Modello
compresa.

## Installazione

=== "Windows 10/11"

    Scarica `coachhud-win64.zip` dalla
    [release più recente](https://github.com/blastbeng/coachhud/releases) ed estrailo fuori da
    `Program Files`; l'archivio contiene l'albero onedir con `CoachHUD.exe` nella radice. Nessun
    installer, nessuna richiesta di elevazione, nessuna scrittura nel registro.

=== "Linux"

    Scarica `coachhud-linux-x64.tar.gz` dalla
    [release più recente](https://github.com/blastbeng/coachhud/releases), oppure compilalo in
    locale:

    ```sh
    scripts/build-linux.sh        # -> dist/coachhud-linux-x64.tar.gz
    tar -xf dist/coachhud-linux-x64.tar.gz
    ./coachhud/coachhud
    ```

=== "Dai sorgenti"

    Requisiti: Python 3.12 o più recente, un display e un solo ambiente virtuale locale — nessun
    pacchetto Python viene installato globalmente. Su Linux, `make deps` installa le librerie di
    sistema che il gate controlla.

    ```sh
    git clone https://github.com/blastbeng/coachhud
    cd coachhud
    scripts/dev-env.sh            # Windows: pwsh scripts/dev-env.ps1
    make deps                     # Linux: le librerie di sistema in scripts/system-deps.txt
    make check                    # deps → i18n → lint → test → selftest → doctor → config → gendocs → hygiene → qa → visual → docs
    .venv/bin/coachhud            # la finestra dell'applicazione
    ```

La cattura usa Windows Graphics Capture su Windows, `mss` su X11 e il portale desktop su
Wayland, dove il bersaglio è la regione dell'uscita che ritagli — vedi
[cattura](capture/index.md), [aggancio della finestra](window-targeting.md) e
[compilare i binari](building.md).

## Modello locale

Con il provider incluso nulla lascia la macchina: `llama-server` e il modello GGUF di visione (con
il suo proiettore `mmproj`) vivono nella tua cartella dati utente, mai nel repository o
nell'ambiente virtuale, e il modello si sceglie al primo avvio con dimensione e licenza dichiarate.

**Due GPU sono consigliate** — il gioco gira su una e il modello sull'altra, così nessuno aspetta
l'altro. Una sola GPU funziona e l'app dichiara il costo una volta (l'inferenza compete con il
rendering per VRAM e calcolo, quindi aspettati cali di frame mentre viene prodotto un consiglio) e
offre il preset di convivenza: meno layer GPU, contesto più piccolo, scaricamento aggressivo in
inattività e priorità bassa. Una macchina solo CPU funziona dall'inizio alla fine ed è lenta, e
l'app lo dice. Vedi [hardware](local-models/hardware.md).

**Parità offline**: con il motore incluso il loop di coaching è identico — cattura, continuità,
consigli, gli stessi motivi di pausa — senza alcuna rete. Un errore del provider è una pausa
tipizzata con backoff, mai un crash, e l'app non ripiega mai da sola su un provider cloud.

## Documentazione

- [Per iniziare](getting-started.md) — installazione, primo avvio, pagina Modello.
- [Aggancio della finestra](window-targeting.md) — cosa viene catturato e i limiti dichiarati.
- [Consegna](delivery/index.md) — i cinque canali e le loro impostazioni.
- [Pipeline della domanda](pipeline.md) e [Prompt](prompt/index.md) — come nasce una risposta e il prompt che puoi riscrivere.
- [Riferimento della configurazione](configuration/reference.md) — ogni chiave, generata dallo schema.
- [Provider](providers/index.md) — la matrice delle capacità generata.
- [Privacy](privacy.md), [limiti](limitations.md) e [risoluzione dei problemi](troubleshooting.md).

## Sostieni il progetto

CoachHUD è un progetto nel tempo libero: niente pubblicità, niente telemetria, nessun livello a
pagamento. Le donazioni non sbloccano mai una funzione — vedi [Supporto](support.md) se ti ha
salvato una partita ranked.
