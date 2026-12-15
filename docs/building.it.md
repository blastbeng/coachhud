# Compilare i binari

CoachHUD viene distribuito come albero **onedir** costruito con PyInstaller: `CoachHUD.exe` su
Windows e `coachhud` su Linux, ognuno con il proprio interprete e la propria copia dei dati del
pacchetto. Nessun installer e nessuna richiesta di elevazione: si scompatta, si avvia, fine. Gli
script di build usano l'unico `.venv` nella radice del repository; niente viene installato
globalmente.

## Cosa finisce dentro

- il pacchetto: cataloghi dei provider in TOML, temi, prompt predefinito e cataloghi i18n;
- `sqlite-vec` con la sua estensione `vec0.so`, così la memoria locale funziona subito;
- i trasporti del client MCP (`stdio`, `sse`, `streamable_http`);
- Qt: solo i moduli che l'interfaccia importa.

La console resta sull'eseguibile di proposito: `--doctor`, `--providers`, `--mcp` e `--self-test`
sono i modi documentati per ispezionare una build, e un processo windowed non stamperebbe nulla.
La GUI non ha bisogno di un terminale.

## Con quale interprete

`requires-python` è 3.12 e successivi, e la CI compila lo spec con 3.12, 3.13 e 3.14 su entrambe
le piattaforme: gli archivi di una release escono da 3.12, gli altri due dimostrano che un salto di
interprete produce ancora un albero che parte. Un wheel mancante per il Python più recente fa
quindi fallire un job di build, invece di comparire il giorno della release.

Lo spec non si fida degli hook standard di PyInstaller per le librerie private dei moduli di
estensione. Risolve ciò che `_ctypes`, `_sqlite3`, `_ssl`, `_hashlib`, `_lzma` e simili importano
davvero, e include tutto quello che sta dentro il prefix dell'interprete. Con un interprete
python.org è `DLLs`; sotto conda gli stessi file stanno in `Library\bin` e gli hook standard non li
vedono — l'eseguibile allora parte e muore con `DLL load failed while importing _ctypes`. Le DLL di
sistema non vengono mai copiate: restano sul sistema.

## Linux

```sh
scripts/dev-env.sh          # una volta: il .venv, extra dev e packaging
scripts/build-linux.sh
```

Lo script esegue PyInstaller su `packaging/coachhud.spec`, poi lancia
`dist/coachhud/coachhud --self-test` e si rifiuta di impacchettare se un controllo fallisce. In
caso di successo scrive `dist/coachhud-linux-x64.tar.gz` e un `SHA256SUMS` accanto:

```sh
tar -xf dist/coachhud-linux-x64.tar.gz
./coachhud/coachhud
```

Un albero onedir occupa circa 230 MB, il tarball circa 90 MB; Qt è la maggior parte. È il prezzo
di una build autosufficiente, senza dipendenze di sistema.

## Windows

```powershell
pwsh scripts/dev-env.ps1     # una volta
pwsh scripts/build-exe.ps1
```

Lo stesso spec, lo stesso controllo: lo script costruisce `dist\CoachHUD\CoachHUD.exe`, lo esegue
con `--self-test` e, con codice di uscita zero, impacchetta `dist\coachhud-win64.zip` con il suo
`SHA256SUMS`. Si scompatta ovunque fuori da `Program Files` e si avvia `CoachHUD.exe`.

## Build locale e remota

`scripts/build-local.sh` compila per la macchina su cui sei: su Linux esegue `build-linux.sh`, su
Git Bash in Windows esegue `build-exe.ps1`. Su macOS si ferma con un messaggio chiaro, perché non
esiste un target di release macOS.

Compilare il binario Windows su un vero host Windows è uno script separato:

```sh
BUILD_HOST=<windows-host> scripts/build-remote.sh win --ref main
```

`BUILD_HOST` arriva dall'ambiente, da `.build.env` o da `~/.config/coachhud/build.env` (entrambi
gitignored), e l'host non entra mai nel repository. Lo script remoto tiene checkout, `.venv`,
artefatti e log sotto `G:\coachhud-build`, ripiega su `%TEMP%\coachhud-build` quando manca il drive
`G:`, esegue `scripts/check.ps1`, `build-exe.ps1` e i test `--self-test`/`--doctor` sul binario
impacchettato, poi copia `coachhud-win64.zip` e `SHA256SUMS` in `dist/remote-win64/`. Un host
irraggiungibile è uno skip dichiarato — `SKIP: host unreachable`, exit 3, `REMOTE: pending` — mai un
successo silenzioso.

Imposta `COACHHUD_BUILD_ENV` per indicare agli script un solo dotenv invece delle due posizioni
predefinite, oppure alla stringa vuota per non leggerne nessuno: un'esecuzione automatica lo usa
perché un `.build.env` locale dello sviluppatore non ne cambi il risultato.

Due cose che lo script non dà per scontate su un host Windows appena installato. Copia il payload e
lo esegue con `powershell -File` invece di riversarlo in `powershell -Command -`, perché Windows
PowerShell 5.1 risponde a uno script in pipe con `ReadLine method not supported` e non esegue nulla;
e usa `pwsh` per `check.ps1`/`build-exe.ps1` solo quando PowerShell 7 è già installato. Adotta
inoltre un workspace lasciato indietro da una run interrotta, e controlla l'interprete prima di tutto:
un host con solo Python 3.11 stampa `SKIP: Python 3.12+ is required; this host has 3.11.9 …`,
`REMOTE: pending`, exit 3. Installare un interprete sulla macchina Windows è fuori dai limiti, quindi
il giro resta `PENDING` e lo stesso codice è comunque verificato dal job Windows della CI.

## Lo smoke test

`--self-test` è deterministico, headless e offline: default e round-trip dello schema, migrazioni,
safe mode, la regola dei profili online, il provider echo, il grabber finto, il modello del
picker, i trigger, i canali di consegna, la redazione, il gate del prompt, la pipeline, ricerca,
memoria e MCP con i fake, e il doctor offline. È lo stesso controllo che gira dai sorgenti: una
build che parte è una build che funziona.

```sh
dist/coachhud/coachhud --self-test   # 21/21 checks passed
dist/coachhud/coachhud --doctor
```

## Icone

L'icona è dipinta con i token del tema spedito, quindi segue il tema predefinito (`coachhud-dark`) invece di avere
una palette propria. Rigenera i file committati dopo una modifica ai token:

```sh
.venv/bin/python scripts/make-icons.py
```

Scrive `packaging/icons/coachhud.png` (256 × 256) e `packaging/icons/coachhud.ico` (16 → 256). Un
test fallisce quando il PNG committato non corrisponde più a quello che il generatore produce.

## Gli artefatti non si committano

`dist/` e `build/` sono in `.gitignore`, e il workflow di release li costruisce da un tag invece
di conservare binari nel repository. La build gira solo nell'ambiente del progetto: se
`scripts/require-venv.py` fallisce, lo script si ferma prima di avviare PyInstaller.
