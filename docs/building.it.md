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

La console resta sull'eseguibile di proposito: `--doctor`, `--providers`, `--mcp`, `--self-test` e
`--visual-check` sono i modi documentati per ispezionare una build, e un processo windowed non
stamperebbe nulla. La GUI non ha bisogno di un terminale.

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

La firma è best-effort e mai un gate. Il job Windows di `build.yml` firma
`dist\CoachHUD\CoachHUD.exe` con `signtool` quando i secret del repository
`WINDOWS_SIGNING_PFX_BASE64` (un `.pfx` in base64) e `WINDOWS_SIGNING_PFX_PASSWORD` sono
configurati; senza di essi, o se `signtool` manca o fallisce, il passo stampa una riga e
l'archivio non firmato viene pubblicato comunque. Le build locali restano non firmate.

## Build locale e remota

`scripts/build-local.sh` compila per la macchina su cui sei: su Linux esegue `build-linux.sh`, su
Git Bash in Windows esegue `build-exe.ps1`. Su macOS si ferma con un messaggio chiaro, perché non
esiste un target di release macOS.

Compilare il binario su un vero host dell'uno o dell'altro sistema è un solo script con tre target:

```sh
BUILD_HOST=<windows-host> scripts/build-remote.sh win   --ref main
BUILD_HOST_LINUX=<linux-host> scripts/build-remote.sh linux --ref main
scripts/build-remote.sh auto --ref main
```

L'host arriva dall'ambiente (`BUILD_HOST_WIN`, `BUILD_HOST_LINUX`, oppure `BUILD_HOST`, che vale per
entrambi i ruoli), da `.build.env` o da `~/.config/coachhud/build.env` — entrambi gitignored — e non
entra mai nel repository. `auto` esiste perché i due host sono un'unica macchina dual-boot: sonda
entrambi, in sequenza e con timeout brevi, e compila su quello che risponde. Nessun host su è
`SKIP: no host up`, exit 3, `REMOTE: pending`; entrambi che rispondono è `AMBIGUOUS`, exit 1, e non
viene scelto nulla — una macchina non può essere accesa due volte. Una credenziale rifiutata o una
porta chiusa significano che è acceso l'altro sistema: è lo stesso skip dichiarato, mai un errore.

I due giri tengono tutto sotto la directory di build — checkout, `.venv`, artefatti e log — e
caricano un payload che viene cancellato su ogni via d'uscita:

- **Windows** (`G:\coachhud-build`, `%TEMP%\coachhud-build` quando manca il drive `G:`) esegue
  `scripts/check.ps1`, `build-exe.ps1` e i test `--self-test`/`--doctor` sul binario impacchettato,
  poi raccoglie `coachhud-win64.zip` e `SHA256SUMS` in `dist/remote-win64/`.
- **Linux** (`$HOME/coachhud-build`) adotta o crea il workspace, costruisce il proprio `.venv`,
  installa lì `-e ".[dev,packaging]"`, esegue `scripts/run_steps.py all`, `scripts/build-linux.sh` e
  `dist/coachhud/coachhud --doctor`, poi raccoglie `coachhud-linux-x64.tar.gz` e `SHA256SUMS` in
  `dist/remote-linux-x64/`.

Un host irraggiungibile è uno skip dichiarato — `SKIP: host unreachable`, exit 3, `REMOTE: pending` —
mai un successo silenzioso. `--dry-run` stampa l'host e il payload esatto senza caricare nulla: è
così che l'intera forma è verificata offline.

Il payload Linux controlla l'interprete prima di tutto e si rifiuta di installarne uno: un host con
solo Python 3.11 stampa `SKIP: Python 3.12+ is required; …`, `REMOTE: pending`, exit 3, perché
installare pacchetti sulla macchina di test è fuori dai limiti.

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
memoria e MCP con i fake, e il doctor offline. Per l'esecuzione si fissa a directory temporanee di
configurazione e dati, quindi non tocca mai `~/.config/coachhud` né `~/.local/share/coachhud`
dell'utente. È lo stesso controllo che gira dai sorgenti: una build che parte è una build che
funziona.

```sh
dist/coachhud/coachhud --self-test   # 22/22 checks passed
dist/coachhud/coachhud --doctor
dist/coachhud/coachhud --visual-check --visual-out /tmp/coachhud-visual
```

`--visual-check` rende le stesse superfici del gate — finestra, dialogo impostazioni, pagina del
modello locale, onboarding, picker, pannello dell'overlay e toast — direttamente dal build
impacchettato, perché il renderer vive nel pacchetto (`coachhud/visual/gate.py`) e non in
`scripts/`. Su una macchina di build è il modo più rapido per vedere disegnare l'artefatto; su un
desktop vero è ciò che esegue il livello 3, tramite `scripts/visual-remote-*.sh --binary`. Un build
impacchettato non riscrive mai le immagini di riferimento: `--update-baseline` resta un'azione da
checkout.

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
