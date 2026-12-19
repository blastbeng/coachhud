# Hardware: due GPU, una GPU, nessuna GPU

Il modello gira sulla stessa macchina del gioco. È tutto il senso del motore gestito —
niente esce dalla macchina — ed è anche l'unica domanda di risorse a cui CoachHUD deve
rispondere prima di avviare qualcosa: quale scheda fa girare il modello, e se il modello ci
sta accanto al gioco.

Due GPU sono la configurazione consigliata, una è supportata con un costo dichiarato, e
nessuna deve comunque funzionare. Questa pagina descrive cosa l'app misura, come sceglie, e
i numeri che mostra prima di un download.

## Cosa viene misurato, e come

L'enumerazione è in sola lettura e non tocca mai un processo di gioco: legge file che il
kernel pubblica e il testo che stampa un comando.

- **Linux** — `/sys/class/drm/card*/device`. Il nome della scheda viene dal PCI ID e dal
  driver, la VRAM totale da `mem_info_vram_total` e quella libera da
  `mem_info_vram_total - mem_info_vram_used`. `i915` e il modulo proprietario `nvidia` non
  pubblicano nessuno dei due file, quindi una scheda così è elencata con il suo nome e una
  dimensione sconosciuta invece di essere scartata.
- **Windows** — DXGI via `ctypes` per l'elenco degli adattatori (nome, vendor PCI, VRAM
  dedicata), unito a `nvidia-smi` per la cifra libera. DXGI è ciò che fa esistere una scheda
  AMD e una iGPU Intel, ed è il motivo per cui una macchina solo AMD riceve il build Vulkan
  invece di quello CPU. Il vendor viene dal PCI ID (`VEN_10DE`, `VEN_1002`, `VEN_8086`),
  mai dal nome dell'adattatore, che un OEM o una localizzazione possono riscrivere.
  `nvidia-smi` risponde alla domanda che DXGI non sa rispondere — quanta VRAM è libera
  adesso — e risponde solo per NVIDIA, quindi una scheda di cui nessuno riporta la VRAM
  libera è elencata come "VRAM libera sconosciuta", mai come zero, che si leggerebbe come
  "questa scheda è piena".
- **Niente di leggibile** — se nessuna delle due fonti risponde, lo stato è "dispositivo
  sconosciuto" (`local.devices_unknown`): la lista è vuota, l'utente sceglie una scheda per
  indice, e nessuna eccezione arriva alla riga di stato. Un'enumerazione fallita non è mai
  un errore dell'app.

## Come viene scelto il dispositivo

`llamacpp.device_policy` ha tre valori, tutti raggiungibili dalla pagina Local model:

| Politica | Cosa fa |
| --- | --- |
| `auto` (default) | la scheda con più VRAM libera che **non** è l'adattatore primario del display, con il motivo stampato |
| `manual` | la scheda a `llamacpp.device_index` |
| `split` | distribuisce i layer su più schede con i pesi in `llamacpp.tensor_split` |

L'indice che restituisce una sonda DXGI o `nvidia-smi` non è il nome che `llama-server`
accetta: `--device` vuole `Vulkan0`, `CUDA0` e così via, nell'ordine che stampa il binario.
L'app chiede quindi al binario una volta (`llama-server --list-devices`), mette quella lista
in cache e confronta la nostra descrizione con essa. Quando nulla corrisponde — un driver
che rinomina una scheda tra le due enumerazioni — il flag viene omesso e il log dice quali
nomi ha visto, perché un server che si rifiuta di partire per un nome è peggio di uno che
gira sulla scheda predefinita del backend.

Nominare il dispositivo non basta a farlo lavorare: i pesi si spostano con `-ngl`, e senza
quel flag `llama-server` resta sulla CPU mentre la riga di stato parla di una GPU. Tutti i
layer vengono offloadati per default — llama.cpp degrada da lì per conto suo quando la
scheda non li tiene — e una voce che ha impostato il proprio numero di layer tiene il suo.

## Due GPU: la raccomandazione

Il gioco renderizza su una scheda e il modello gira sull'altra, così nessuna delle due
aspetta l'altra. `auto` propone esattamente questo: la scheda con più VRAM libera che non è
l'adattatore primario del display. Il preset di convivenza qui sotto non viene mai applicato
quando sono rilevate due GPU — non c'è contesa da mitigare.

## Una GPU: supportata, con il costo dichiarato prima

Una scheda funziona, e la pagina Local model dice quanto costa prima del primo avvio:
l'inferenza compete con il rendering per VRAM e compute, quindi aspettati meno frame e
qualche scatto mentre un'immagine viene risposta. Quella frase compare una volta, accanto al
**preset di convivenza** (`llamacpp.coexistence`, attivo di default), che poi si applica a
ogni avvio su quella macchina. *Non mostrarlo più* la nasconde
(`llamacpp.coexistence_notice = false`) e lascia un pulsante sulla stessa scheda per
riportarla, così il costo non si ripete a ogni visita e non diventa irraggiungibile:

- al massimo **20 layer sulla GPU**, invece di tutti;
- un contesto di al massimo **4096 token**, invece di 8192;
- uno scaricamento dopo **300 s** di inattività;
- `llama-server` avviato **sotto la priorità normale** (`nice -n 10` su Linux, la classe
  below-normal su Windows), così il gioco resta avanti allo scheduler; anche la priorità
  del processo per modello (`--prio`, `low` è il minimo) viene limitata a `low`.

Ogni valore è un tetto, non una crescita: una voce che chiede già meno layer, un contesto
più piccolo o un tempo di inattività più breve tiene il proprio numero. La pagina mostra il
preset con quei valori, una casella lo disattiva, e `--llamacpp status` stampa i numeri che
userà su una riga `preset:`. Niente di tutto questo blocca un avvio: l'app non rifiuta mai
di girare su una scheda sola.

## Nessuna GPU: il build CPU, documentato come lento

Senza GPU la scelta è "solo CPU" e il server parte comunque. È più lento, è documentato e
non viene mai rallentato di nascosto: la schermata di ricerca lo dice chiaramente
(`local.search_cpu`) e il test di ingombro passa dalla VRAM alla RAM installata meno una
riserva di sistema di 4 GiB.

I build pinnati sono x64. Su un'altra architettura `--llamacpp status` lo dice e rimanda a
`binary_mode = external`, che è la risposta onesta invece di un download che risponde 404.

## Il modello ci sta accanto al gioco?

Un modello viene misurato prima di essere offerto, e la misura include il gioco:

- pesi e proiettore sono esatti — l'elenco del repository pubblica i loro byte;
- la KV cache è una stima: il 18% dei pesi al contesto predefinito, scalata sul contesto
  con cui il server verrà davvero avviato;
- i buffer si aggiungono sopra;
- il totale viene confrontato con la VRAM libera che le schede rilevate riportano, **meno**
  `llamacpp.vram_headroom_mb` (2048 MiB di default, disegnato nella pagina Local model).

Un piano che non sta in quel budget è marcato "non ci starà accanto al gioco"
(`local.fit_over`) e la risposta è il quant più piccolo, mai un'offerta silenziosa. Senza
GPU lo stesso test usa il budget di RAM. Quando la piattaforma non dice quanta memoria ha, il
budget è sconosciuto e il test di dimensione smette di escludere modelli invece di escluderli
tutti.

La schermata di ricerca applica questo filtro per default e spiega ogni voce esclusa. Esiste
una sola via d'uscita, spenta di default e mai salvata: **mostra i modelli che non ci
stanno**, una casella nella scheda di ricerca. Non esiste una via d'uscita per i modelli
solo testo — un modello che non vede lo schermo non ha nulla su cui basare un consiglio — quindi quelli
sono elencati in sola lettura con il loro motivo.

## Leggere i numeri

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
preset: 20 GPU layers, 4096 context, unload after 300 s idle, low process priority
```

`devices:` nomina ogni scheda rilevata, la sua VRAM totale e libera, il vendor e se guida il
display; `selected:` ripete la scelta e il motivo. Su una macchina con una scheda l'ultima
riga porta il preset di convivenza; con due è assente. `--doctor --llamacpp` stampa le stesse
schede con l'headroom lasciato al gioco, e dice `needs setup` — mai un fallimento — finché
un binario non esiste.
