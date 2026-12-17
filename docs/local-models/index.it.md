# Modello locale (llama.cpp)

CoachHUD può eseguire il modello da solo: un `llama-server` gestito su loopback, con il
consiglio prodotto sulla tua macchina e niente inviato altrove. Questa pagina descrive
cosa fa oggi il gestore, come pilotarlo da riga di comando e — senza giri di parole — le
parti che non sono ancora scritte.

## Cosa è implementato

**Il binario.** Con `llamacpp.binary_mode = managed` viene scaricato un `llama-server`
pinnato per la tua piattaforma e il tuo backend in
`~/.local/share/coachhud/llamacpp/bin/<build-id>/`. L'archivio viene verificato contro
lo SHA256 pubblicato **prima** di qualsiasi estrazione, estratto in una cartella
temporanea accanto alla destinazione definitiva e attivato con un file puntatore scritto
tramite file temporaneo e rename. Un build non viene mai sovrascritto sul posto:
`previous.json` conserva quello che era attivo, quindi `--llamacpp rollback` è un solo
comando.

`llamacpp.binary_mode = external` punta a un `llama-server` compilato o installato da
te (`llamacpp.binary_path`); il gestore lo risolve, lo avvia e lo ferma come qualsiasi
altro build e non scarica nulla.

```sh
coachhud --llamacpp install              # la release pinnata per questa macchina
coachhud --llamacpp update               # prima controlla, poi la sostituisce senza server attivo
coachhud --llamacpp install --llamacpp-from ./llama-server.zip --llamacpp-sha256 <hex>
```

Senza archivio, `install` legge i metadati della release, sceglie l'asset che corrisponde
a questa piattaforma, backend e architettura, e prende lo SHA256 da quegli stessi
metadati: il digest non è mai un hash digitato a mano. Rifiuta un archivio senza digest,
un archivio il cui digest non corrisponde e un archivio che non contiene nessun binario
`llama-server`: i tre modi in cui un download sbagliato diventava una build "riuscita"
che non partiva.

**L'aggiornamento.** `--llamacpp update` comincia con un controllo, non con un download:
legge i metadati della release, confronta la build che la release pubblica per questa
macchina con quella sul disco e stampa la risposta. `llamacpp.binary_update = off` non fa
nessun controllo e lo dice, `notify` (il default) si ferma alla frase e a un pulsante
**Update** nella pagina Local model, e `auto` installa da solo — ma solo mentre nessun
server gira, perché un aggiornamento non sostituisce mai l'eseguibile che un `llama-server`
attivo ha aperto. Una build già attuale esce con codice `3` invece di riscaricare
l'archivio che ha già. La build che era attiva resta sul disco come precedente, quindi
**Roll back** nella stessa pagina (o `--llamacpp rollback`) la rimette, e la nota nomina la
build di nuovo attiva.

**La build.** Quale backend di llama.cpp viene scaricato lo decidono le schede, mai un
tentativo: una GPU NVIDIA prende la build **CUDA** — il suo runtime, la via più veloce lì — e
una AMD o Intel prende **Vulkan**, l'unica build che quelle schede possono eseguire. Su una
macchina NVIDIA Vulkan resta una scelta, perché un driver può non essere d'accordo con CUDA:
è la riga `llamacpp.backend` nella pagina Local model, o la stessa chiave da riga di comando.
Un valore che le schede non possono eseguire viene sostituito da quel default e il motivo
viene stampato, invece di un download da 391 MB che finisce senza device. Una build CUDA è
collegata a un runtime che non contiene, quindi l'archivio `cudart-…` corrispondente viene
scaricato insieme, verificato come il server e messo accanto a `llama-server`: senza, il
server parte, non elenca nessun device e risponde dalla CPU mentre ogni riga di stato dice
"GPU". La build installata è etichettata dall'archivio realmente scaricato, quindi un
download Vulkan non può finire in una cartella chiamata `…-cpu`.

**Il dispositivo.** L'enumerazione è in sola lettura e non tocca mai un processo di
gioco: `/sys/class/drm` su Linux (nome, VRAM totale e libera da `mem_info_vram_*`) e, su
Windows, DXGI via `ctypes` per l'elenco degli adattatori (nome, vendor PCI, VRAM dedicata)
unito a `nvidia-smi` per il dato libero. DXGI è ciò che fa esistere una scheda AMD e una
iGPU Intel — è il motivo per cui una macchina solo AMD riceve la build Vulkan e non quella
CPU — e il vendor viene dall'ID PCI (`VEN_10DE`, `VEN_1002`, `VEN_8086`), mai dal nome
dell'adattatore, che un OEM o una localizzazione possono riscrivere. `nvidia-smi` risponde
alla domanda che DXGI non sa porre ("quanto è libero adesso") e risponde solo per NVIDIA,
quindi una scheda di cui nessuno riporta la VRAM libera è elencata con la sua capacità e un
esplicito "VRAM libera sconosciuta" — mai con uno zero, che si leggerebbe come "scheda
piena". `llamacpp.device_policy = auto` sceglie la scheda con più VRAM utilizzabile che
**non** sia l'adattatore del display primario e stampa il perché; `manual`
usa `llamacpp.device_index`; `split` distribuisce i layer con
`llamacpp.tensor_split`. Una macchina senza GPU non è un errore: la scelta è "CPU only"
e il server parte comunque.

**Il processo.** Ascolta su `127.0.0.1` con una porta assegnata dal kernel e una chiave
API effimera generata a ogni avvio, attende `/health` con un timeout invece di darlo per
scontato, tiene un ring buffer dell'output del figlio, riavvia un server caduto con
backoff fino a un tetto, scarica dopo `llamacpp.idle_unload_s` di inattività, mantiene un
lock di istanza singola che nomina il pid che lo tiene e raccoglie il figlio all'uscita —
anche in caso di eccezione non gestita, perché lo stop è registrato con `atexit`.

```sh
coachhud --llamacpp status
```

```text
devices: #0 NVIDIA GeForce RTX 4090: 23456 of 24564 MB free, nvidia, primary display; #1 NVIDIA GeForce RTX 3060: 11000 of 12288 MB free, nvidia
selected: #1 NVIDIA GeForce RTX 3060: 11000 of 12288 MB free, nvidia (the GPU with the most free VRAM that is not the primary display)
binary: mode managed, update notify, platform linux, machine x86_64
backend: cuda (auto: cuda is the build these cards want)
binary: not installed; the pinned build is b13269-linux-cuda (llama-b13269-bin-ubuntu-cuda-13.5-x64.tar.gz)
server: stopped
idle: unloads after 300s idle
```

Ogni avvio e arresto è visibile in `--doctor --llamacpp`, che stampa anche il margine di
VRAM lasciato al gioco (`llamacpp.vram_headroom_mb`, 2 GiB per default) e dice
`needs setup` — mai un errore — finché non esiste un binario. `--doctor --live --llamacpp`
risolve la voce attiva su HuggingFace senza scaricare nulla e stampa i file, la dimensione e
lo stato della visione; quando il problema è la rete è un `SKIP` e il codice di uscita resta 0.

**Thinking.** `llamacpp.reasoning` vale `off` per impostazione predefinita e viene passato
al server come `--reasoning off`. Un modello visione-linguaggio lasciato a se stesso spende
tutto il budget di token pensando ad alta voce e la richiesta torna con `content` vuoto e
una catena di pensieri troncata sul pannello; il coach vuole la risposta, quindi il
thinking è opt-in. `auto` lascia decidere il chat template, `on` pensa prima e risponde
dopo. `--llamacpp status` stampa la modalità in uso.

**Scarico per inattività.** `llamacpp.idle_unload_s` (0 tiene i pesi in memoria) si conta
dall'ultima richiesta: ogni domanda al provider gestito registra l'uso, e il tick di stato
della finestra ogni due secondi ferma il server passato il limite, così la scheda torna al
gioco invece di tenere il modello fino all'uscita dell'app. Una voce di modello con un
proprio `idle_unload_s` sostituisce il valore globale per quel modello. Entrambi i numeri
sono stampati — quello effettivo da `--llamacpp status`, quello configurato da
`--doctor --llamacpp` — e `--llamacpp start` dice nel suo output che ferma il server
all'uscita del comando, perché un comando di shell non può sopravvivere a se stesso.

**Impostazioni del server e del binario.** La schermata Modello locale disegna le chiavi che
prima esistevano solo nel file: `llamacpp.binary_mode` (`managed` o `external`) e
`llamacpp.binary_path` sotto la scheda del binario, poi `llamacpp.port`, `startup_timeout_s`,
`idle_unload_s`, `reasoning`, `models_dir` e `extra_args` sotto i comandi di avvio e arresto
che le leggono. Una riga scritta lì finisce subito nella configurazione, perché il gestore del
binario risolve l'eseguibile quando viene interrogato e il server legge il resto al momento
dell'avvio: niente aspetta Salva, e la porta digitata è quella su cui si mette in ascolto il
prossimo avvio. Ogni chiave che lo schema dichiara è ora disegnata da una schermata oppure
dichiarata come deliberatamente non un controllo — il nome di una variabile d'ambiente, o un
valore che l'app scrive da sé — e `tests/qa/test_qa_bindings.py` fallisce su quella che non è né
l'uno né l'altro. La schermata Ricerca disegna `search.fetch_max_bytes` e `search.google_cse_cx`,
e la schermata Memoria mostra `memory.db_path` in sola lettura, perché il file viene aperto
all'avvio e cambiarlo da una finestra già in esecuzione lascerebbe lo store aperto a scrivere
quello precedente.

## Hardware: due GPU, una GPU, nessuna GPU

Due GPU sono la configurazione consigliata: il gioco renderizza su una, il modello gira
sull'altra, e nessuna delle due aspetta l'altra. `auto` propone esattamente questo.

Una GPU è supportata e il gestore dice quanto costa: l'inferenza compete con il
rendering per VRAM e compute, quindi aspettati meno frame e qualche scatto mentre il
modello risponde. `--llamacpp status` chiama la scelta `coexistence` e stampa i numeri che
userà su una riga `preset:`, perché il **preset di convivenza** (`llamacpp.coexistence`,
attivo di default) si applica a ogni avvio su quella macchina:

- al massimo **20 layer sulla GPU**, invece di tutti;
- un contesto di al massimo **4096 token**, invece di 8192;
- uno scaricamento dopo **300 s** di inattività;
- `llama-server` avviato **sotto la priorità normale** (`nice -n 10` su Linux, la classe
  below-normal su Windows), così il gioco resta avanti allo scheduler.

Ogni valore è un tetto: una voce del modello che chiede già meno layer, un contesto più
piccolo o un tempo di inattività più breve tiene il proprio numero. Il preset è mostrato
con quei valori nella pagina Local model, una casella lo disattiva, e non viene applicato
quando sono rilevate due GPU — lì non c'è contesa da mitigare.

Nessuna GPU funziona dall'inizio alla fine con il build CPU. È più lento, è documentato e
non viene mai rallentato di nascosto.

I build pinnati sono x64. Su un'altra architettura `--llamacpp status` lo dice e rimanda
a `binary_mode = external`, che è la risposta onesta invece di un download che risponde
404.

## I pesi

I pesi non sono mai nel repository, nell'ambiente virtuale o in un archivio di release:
stanno sotto `<data>/models/<id-entry>/` (`llamacpp.models_dir` li sposta) e un manifest
accanto registra cosa è stato installato, da dove e quando.

L'header di un file GGUF viene letto **prima** di proporre qualsiasi cosa: architettura,
numero di layer, contesto, quantizzazione e, per un file mixture-of-experts, quanti
esperti sono usati. La dimensione dei pesi viene da dove iniziano davvero i dati dei
tensori, quindi la stima non dipende dal nome del file.

La visione è una proprietà del file, mai della voce: una voce è capace di vedere solo
quando ha un proiettore `mmproj` collegato. Il default spedito è la release GGUF di
`Ornith-1.5-9B` (9B dense), `ornith-ai/Ornith-1.5-9B-GGUF`: llama.cpp carica solo GGUF,
quindi il repository safetensors dello stesso modello non viene mai proposto come
download. Quella release include un `mmproj` e l'app lo collega — la model card del
repository originale pubblicizza la visione tramite adattatori LoRA, che llama.cpp non può
caricare come proiettore, ma il repack GGUF ne porta uno vero, quindi `--doctor` dice
"vision" solo quando il proiettore è su disco. Un repository senza alcun GGUF viene
rifiutato con il comando di ricerca da eseguire, e uno che pubblica solo safetensors viene
risolto nel suo repack `-GGUF`, con la sostituzione stampata: niente viene cambiato in
silenzio.

La stima di memoria è pesi + proiettore + cache KV al contesto scelto + 512 MB di buffer
di calcolo, confrontata con la VRAM libera **meno** `llamacpp.vram_headroom_mb` (2 GiB
di default) lasciati al gioco. Un modello che non ci sta viene segnalato come "non ci
sta accanto al gioco", con la quantizzazione più piccola da provare, e non viene
installato di nascosto.

La **schermata di ricerca applica la politica di selezione**, e così fa `--llamacpp search`:
un repository viene proposto solo se porta un GGUF, un proiettore `mmproj` e una stima che
sta nella VRAM libera meno l'headroom — su una macchina senza GPU nella RAM installata meno
una riserva di 4 GiB, con l'avviso che l'inferenza sarà lenta. Tutto il resto è elencato con
il verdetto che lo ha escluso (`text-only`, `oversized`, `no-gguf`) e i numeri che lo
giustificano, e il numero di voci nascoste è stampato sotto la tabella. Le voci solo testo sono
sempre elencate, in sola lettura, con il motivo: per loro non c'è nessun interruttore, perché un
modello che non vede lo schermo è un errore di configurazione, non una preferenza. Un solo
interruttore, spento di default, riporta i modelli che non stanno in una macchina che potrebbe
comunque eseguirne uno più piccolo.

```sh
coachhud --llamacpp models                      # voci, cosa è installato, la stima
coachhud --llamacpp models search "qwen2.5-vl"  # oppure: --llamacpp search --llamacpp-query "..."
coachhud --llamacpp models add ggml-org/Qwen2.5-VL-7B-Instruct-GGUF --llamacpp-accept-license
coachhud --llamacpp start --llamacpp-id qwen2.5-vl-7b-instruct
coachhud --llamacpp models rm qwen2.5-vl-7b-instruct --llamacpp-purge
```

`add` rifiuta di scaricare senza `--llamacpp-accept-license`: la licenza del modello che
stai per scaricare fa parte della decisione, non è una casella che nessuno legge.

Due flag esistono per i casi in cui la parte scomoda sono le parole. `--llamacpp add
--llamacpp-repo <owner/name>` nomina il repository invece di accodarlo — lo stesso comando di
`models add <owner/name>`, cioè quello che uno script o un messaggio della schermata di ricerca
possono incollare. `--llamacpp start --llamacpp-model <path.gguf>` carica un file che hai già, senza
legarlo a una voce: il server lo esegue così com'è, lo dice nel suo output, e le impostazioni
per-voce dell'elenco Models non si applicano.

**Il download** è riprendibile e verificato. Il file arriva come `<nome>.part`, riprende
con una richiesta `Range`, viene hashato mentre scorre e viene rinominato solo quando la
dimensione e — se HuggingFace la pubblica — la SHA256 coincidono; una discrepanza
cancella il file parziale e lo dice. Il controllo dello spazio su disco avviene prima del
primo byte. La ricerca usa l'API pubblica di HuggingFace (`filter=gguf`, ordinata per
download) e un `HF_TOKEN` dall'ambiente viene usato se presente: viene letto, inviato
come header e mai scritto né loggato.

La scheda del primo avvio dichiara la dimensione pubblicata dal repository **prima** di
premere il pulsante, e nomina i byte già sul disco quando un tentativo precedente è stato
interrotto, così il secondo tentativo si legge come una continuazione e non come un
riavvio. Mentre il trasferimento scorre, la riga sotto la barra mostra byte, percentuale,
velocità e tempo rimanente, e *Annulla il download* lo ferma tra un blocco e l'altro
cancellando il file `.part`: chiudere la procedura annulla il trasferimento allo stesso
modo invece di lasciarlo girare in background.

**La riga del provider** è `llamacpp-managed` nel catalogo: una voce statica con endpoint
segnaposto, il cui base URL, porta e chiave effimera vengono risolti a runtime dal server
in esecuzione, e la cui capacità di visione viene dal proiettore collegato. È l'unica
definizione di "il modello locale", quindi niente può divergere da una seconda copia.

## La schermata Modello locale

Impostazioni → Modello → **Modello locale** è tutta la catena su una pagina, nell'ordine
in cui diventa vera. Qui non serve la riga di comando.

1. **llama-server.** Dice se il motore è installato, quale build e quali backend pubblica
   questa piattaforma, e offre un pulsante. Il download chiede ai metadati della release
   quale archivio spetta a questa macchina e quale SHA256 deve avere — il digest viene
   controllato prima di estrarre qualsiasi cosa, quindi un archivio manomesso o troncato
   viene rifiutato, non installato. In modalità `external` il pulsante sparisce e si vede
   il percorso che hai configurato.
2. **Modelli.** I pesi su disco con quantizzazione, dimensione, visione e stato. *Usa
   questo modello* punta l'app sulla riga, *Elimina i file* chiede conferma e poi libera
   lo spazio. Quando il modello attivo non ha proiettore la pagina lo dice una volta e
   elenca modelli con visione veri che lo includono.
3. **Aggiungi un modello.** Cerca su Hugging Face, poi *Quanto costa questo download?*
   risolve il repository e mostra i file, il totale e se esiste un proiettore. *Scarica*
   resta disabilitato finché non spunti la licenza: il consenso è il pulsante. Un file
   grande mostra una barra di avanzamento, perché una finestra ferma sembra un crash.
4. **Hardware.** Le GPU rilevate con la VRAM libera, poi automatico / questo dispositivo /
   diviso, la VRAM lasciata al gioco e, su una macchina con una sola GPU, la frase sui
   cali di frame — detta una volta, mai bloccante. La riga **Build** è quella che decide
   quale binario di llama.cpp viene scaricato: una NVIDIA offre CUDA (il default) e
   Vulkan, una AMD o Intel offre solo Vulkan, e la riga sotto dice cosa l'app ha risolto
   e perché.
5. **Il server.** Avvia, ferma e le ultime righe di output di `llama-server`. Nell'uso
   quotidiano non lo premi mai: una domanda avvia il server, carica il modello e risolve
   per quella richiesta l'URL di loopback e la chiave effimera.

La scheda del provider segue: scegliendo **Local model (managed llama.cpp)** non mostra
endpoint né chiave API, perché non c'è niente da digitare — mostra cosa è installato e un
pulsante che apre questa schermata.

## Cosa non è ancora implementato

I controlli automatici di aggiornamento dei modelli (sostituire una quantizzazione con un
build più recente dello stesso repository) devono ancora arrivare: per ora aggiungi una
voce nuova, la avvii e rimuovi la vecchia con `--llamacpp-purge`.

Nessun peso e nessun binario `llama-server` viene mai incluso in un archivio di release:
al primo uso si scaricano, con consenso esplicito.
