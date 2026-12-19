# Modelli: ricerca, proiettore e download

Un modello qui è utilizzabile solo se riesce a vedere lo schermo e sta nella macchina
accanto al gioco. Questa pagina descrive come il manager decide entrambe le cose, cosa
verifica prima di un download e cosa stampa la riga di comando.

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

```text
models: /home/<user>/.local/share/coachhud/models
  ornith-1.5-9b: installed, vision, Q4_K_M, 5926 MB at 8192 ctx (weights 5100, projector 218, KV 96, buffers 512)
  on disk: ornith-1.5-9b from ornith-ai/Ornith-1.5-9B-GGUF, Q4_K_M, 2 file(s), 5318 MB, vision
```

`text-only` viene stampato solo per una voce il cui proiettore manca davvero su disco:
una voce non ancora installata non ha un verdetto, quindi la sua riga si ferma a
`not installed` invece di dichiarare una capacità che il manager non può vedere. Quando
l'unica voce installata non ha un proiettore, il comando elenca i modelli di visione che
lo portano:

```text
models: the active entry has no mmproj, so it is text-only. Vision models that ship a projector:
  ggml-org/Qwen2.5-VL-7B-Instruct-GGUF
  ggml-org/gemma-3-4b-it-GGUF
  ggml-org/SmolVLM2-2.2B-Instruct-GGUF
```

`add` rifiuta di scaricare senza `--llamacpp-accept-license`: la licenza del modello che
stai per scaricare fa parte della decisione, non è una casella che nessuno legge.

Due flag esistono per i casi in cui la parte scomoda sono le parole. `--llamacpp add
--llamacpp-repo <sorgente>` nomina la sorgente invece di accodarla — lo stesso comando di
`models add <sorgente>`, cioè quello che uno script o un messaggio della schermata di ricerca
possono incollare. `--llamacpp start --llamacpp-model <path.gguf>` carica un file che hai già, senza
legarlo a una voce: il server lo esegue così com'è, lo dice nel suo output, e le impostazioni
per-voce dell'elenco Models non si applicano.

**Tre sorgenti, un solo campo.** Il campo di ricerca della pagina Local model e l'argomento di
`models add` accettano le stesse tre cose: un id repository `owner/name` scritto a mano, un link
Hugging Face (`huggingface.co/...` o `hf.co/...`), o l'indirizzo diretto di un file `.gguf`
(`https://.../model.gguf`, `file://...`). La quarta è un percorso `.gguf` locale su questa macchina:
il file non viene copiato dalla rete, viene legato come pesi della voce, e un `mmproj*.gguf` che gli
sta accanto viene legato come proiettore. Un URL diretto o un file locale senza proiettore resta
**solo testo** e in sola lettura, con il motivo sulla scheda del verdetto: non c'è nessun interruttore,
esattamente come per un repository senza `mmproj`.

**Impostazioni per modello.** Selezionare una riga dell'elenco Models riempie l'editor sotto —
preferenza di quantizzazione, legame del proiettore, chat template, motore di template Jinja,
dimensione del contesto, layer GPU, thread CPU, batch, flash attention, priorità del processo,
temperatura, top-p, top-k, min-p, scaricamento dopo inattività e argomenti extra del server — e
*Salva le impostazioni di questo modello* scrive la voce in
`llamacpp.models` subito, con la stessa validazione del gate di configurazione. Il chat template
arriva a `llama-server` come `--chat-template` dopo `--jinja` quando il motore Jinja è attivo,
perché la build pinnata accetta un template Jinja personalizzato solo con Jinja abilitato. La
priorità del processo corrisponde a `--prio` (`low` -1, `normal` 0, `medium` 1, `high` 2,
`realtime` 3), e il default `normal` non emette alcun flag. Uno zero resta
zero: temperatura `0` è campionamento greedy e `top-k 0` lo disattiva, quindi nessuno dei due
viene sostituito dal default quando il file viene riletto e passato a `llama-server`. La
preferenza di quantizzazione viene rispettata quando la voce è installata, aggiornata o controllata:
`Q5_K_M` pianifica il file `Q5_K_M` e ci resta anche negli aggiornamenti, e il selettore di
quantizzazione sulla scheda del verdetto manda la stessa preferenza con il download.

**Il download** è riprendibile e verificato. Il file arriva come `<nome>.part`, riprende
con una richiesta `Range`, viene hashato mentre scorre e viene rinominato solo quando la
dimensione e — se HuggingFace la pubblica — la SHA256 coincidono; una discrepanza
cancella il file parziale e lo dice. Il controllo dello spazio su disco avviene prima del
primo byte. Un URL diretto annuncia la propria dimensione con una richiesta HEAD (uno
`stat` per una sorgente `file://`), e quella dimensione è quella usata dal controllo dello
spazio e dalla verifica; l'hash calcolato durante il flusso viene registrato nel manifest.
La ricerca usa l'API pubblica di HuggingFace (`filter=gguf`, ordinata per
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

