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
coachhud --llamacpp install --llamacpp-from ./llama-b6000-bin-ubuntu-x64.zip \
                            --llamacpp-sha256 <hex>
```

`install` rifiuta un archivio senza digest, un archivio il cui digest non corrisponde e
un archivio che non contiene nessun binario `llama-server`: i tre modi in cui un
download sbagliato diventava una build "riuscita" che non partiva.

**Il dispositivo.** L'enumerazione è in sola lettura e non tocca mai un processo di
gioco: `/sys/class/drm` su Linux (nome, VRAM totale e libera da `mem_info_vram_*`) e
`nvidia-smi` su Windows. `llamacpp.device_policy = auto` sceglie la scheda con più VRAM
libera che **non** sia l'adattatore del display primario e stampa il perché; `manual`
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
binary: not installed; the pinned build is b6000-linux-cpu (llama-b6000-bin-ubuntu-x64.zip)
server: stopped
```

Ogni avvio e arresto è visibile in `--doctor --llamacpp`, che stampa anche il margine di
VRAM lasciato al gioco (`llamacpp.vram_headroom_mb`, 2 GiB per default) e dice
`needs setup` — mai un errore — finché non esiste un binario.

## Hardware: due GPU, una GPU, nessuna GPU

Due GPU sono la configurazione consigliata: il gioco renderizza su una, il modello gira
sull'altra, e nessuna delle due aspetta l'altra. `auto` propone esattamente questo.

Una GPU è supportata e il gestore dice quanto costa: l'inferenza compete con il
rendering per VRAM e compute, quindi aspettati meno frame e qualche scatto mentre il
modello risponde. La scelta è marcata `coexistence` in `--llamacpp status`, e
`llamacpp.idle_unload_s` è la leva che tiene la scheda libera mentre giochi.

Nessuna GPU funziona dall'inizio alla fine con il build CPU. È più lento, è documentato e
non viene mai rallentato di nascosto.

I build pinnati sono x64. Su un'altra architettura `--llamacpp status` lo dice e rimanda
a `binary_mode = external`, che è la risposta onesta invece di un download che risponde
404.

## Cosa non è ancora implementato

È la metà del modello locale che l'issue #2 tiene ancora aperta, e l'app non finge il
contrario: non c'è un gestore dei modelli (ricerca su HuggingFace, parsing dell'header
GGUF, rilevamento `mmproj`, stima della memoria, download riprendibile), non c'è una
pagina Modello locale nell'interfaccia e non c'è una riga `llamacpp-managed` in
`--providers`. Finché non arrivano, avvia il server con
`--llamacpp start --llamacpp-model <file.gguf>` e punta un provider personalizzato
OpenAI-compatible sull'URL di loopback che stampa.

Nessun peso e nessun binario `llama-server` viene mai incluso in un archivio di release:
al primo uso si scaricano, con consenso esplicito.
