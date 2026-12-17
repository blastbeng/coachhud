# Contribuire

I contributi sono benvenuti, a patto che rispettino i due contratti del progetto: le
[regole di fair play](fair-play.md) e le regole sul contenuto non attendibile. Entrambe sono
applicate meccanicamente, quindi una modifica che le viola fallisce un gate invece di aprire un
dibattito.

## Preparare l'ambiente

Esiste esattamente un ambiente Python per checkout: `.venv` nella radice del repository. Non
installare mai globalmente, non usare `--user`, non modificare i pacchetti di sistema.

```sh
scripts/dev-env.sh          # Linux
pwsh scripts/dev-env.ps1    # Windows
```

Ogni comando passa dall'interprete del progetto. `make check` esporta `PY=./.venv/bin/python` ed
esegue la stessa catena della CI:

```sh
make check                  # pacchetti di sistema → lint → test → self-test → doctor
                            # → round-trip config → doc generate → igiene
                            # → passeggiata qa → controllo visivo → allineamento doc → mkdocs --strict
make deps                   # Linux: installa le librerie di sistema del primo gate
```

Su Windows usa `pwsh scripts/check.ps1`: chiama lo stesso `scripts/run_steps.py`, così locale e CI
non possono divergere. Un gate rosso si corregge alla causa; `xfail` e test saltati per far passare
la CI non sono accettati. Redirigerne l'output è supportato — `powershell -File scripts\check.ps1 *>
out.log` e `& .\scripts\check.ps1 | Tee-Object -FilePath check.log` finiscono con lo stesso verdetto
di un'esecuzione su console, perché lo stderr della catena (la nota sui font di Qt, gli INFO di
mkdocs) viene convertito in testo invece di diventare un errore di PowerShell.

`make check` copre il gate visivo offscreen (livello 1). I due livelli su display sono separati e
richiedono una macchina vera: `scripts/visual-check.py --display` in locale, e
`scripts/visual-remote-win.sh` / `scripts/visual-remote-linux.sh` su un host, dentro la sessione
dell'utente. Vedi [Test visivo remoto](development/remote-visual-test.md) per capire perché un SSH
nudo non disegna niente e quali motivi PENDING sono ammessi.

## I test sono offline

Test unitari e CI non contattano mai un provider, un motore di ricerca, Chroma o un server MCP. Il
progetto include un provider echo, server HTTP finti, fixture di ricerca salvate, un fallback
deterministico per gli embedding e un server MCP stdio finto esattamente per questo. I controlli
live sono manuali e documentati con placeholder; `--doctor --live` è l'unico comando autorizzato a
dichiarare verificato un sottosistema.

Quando aggiungi una funzione, aggiungi il test che ne intercetterebbe la regressione — ed estendi un
test equivalente esistente invece di aggiungerne uno quasi duplicato.

## Convenzioni di codice

- Python 3.12+, formattato e verificato con `ruff` (`make format` applica entrambi).
- Nessuna nuova dipendenza runtime senza un motivo scritto nel CHANGELOG; tutto il runtime va in
  `[project.dependencies]`, il tooling dev in `[dev]` o `[packaging]`.
- La configurazione è dato, non codice: un provider è un file TOML più un golden test, e i doc
  generati (`gen-config-docs.py`, `gen-provider-docs.py`) si rigenerano, non si modificano a mano.
- Nessun colore cablato: l'interfaccia è guidata dai token di `coachhud/themes/`.
- Un processo figlio si avvia solo tramite `coachhud/security/spawn.py`. Nessun altro modulo sotto
  `coachhud/` importa `subprocess`, l'allowlist in quel file è la lista completa degli helper che
  l'app può eseguire — il `llama-server` gestito, `nvidia-smi`, l'helper degli appunti, il motore
  vocale, il lettore audio e il reaper di un server rimasto orfano — e un nuovo chiamante aggiunge
  lì una funzione o non avvia nulla. `tests/test_spawn.py` fallisce se un modulo aggira il
  chokepoint e `scripts/check-hygiene.py` fallisce su una chiamata di spawn altrove.
- Il contenuto pubblico passa `scripts/check-hygiene.py`: niente IP privati, hostname, percorsi
  utente, chiavi, simboli di sintesi input o manomissione di processi, nessuna richiesta di
  elevazione — e nessun peso di modello committato (`*.gguf`, `*.part`), nessun binario di
  llama.cpp, nessun artefatto di build o dei gate (`artifacts/`, `dist/`, `site/`) e nemmeno un
  frame di `replay-corpus/`, che è footage di terzi.
- Ogni script risponde con uno di tre codici di uscita: `0` pass / dovuto, `3` in attesa / saltato /
  non dovuto con il motivo su stderr, `1` tutto il resto, un flag sbagliato compreso. `argparse`
  risponderebbe `2` per conto suo; `coachhud/cli.py` lo rimappa e `tests/test_exit_codes.py`
  fallisce se uno script reintroduce il quarto codice.

## Documentazione

Ogni pagina esiste in inglese e italiano (`page.md` e `page.it.md`), tranne le due pagine di
riferimento generate. L'inglese è il default; l'italiano è una vera traduzione dello stesso
contenuto, non uno stub. `mkdocs build --strict` è un gate bloccante: una voce di nav senza pagina
fallisce. Subito prima gira `scripts/docs-check.py`: ogni pagina è nella nav, ogni link relativo
si risolve, ogni chiave, flag, script e target `make` citato nel codice esiste, e le
affermazioni del README — numero di provider, tabella delle lingue, default degli strumenti
integrati, nomi degli asset di release — vengono confrontate con lo schema, il catalogo e i
workflow invece di essere credute sulla parola. Sui flag il controllo gira in due direzioni:
fallisce uno che una pagina inventa, e fallisce anche uno che il parser accetta e nessuna pagina
nomina.

Aggiorna il CHANGELOG sotto `## [Unreleased]` con cosa è cambiato e perché. Il numero di versione si
incrementa con `scripts/bump.py X.Y.Z`, che tiene allineati pyproject, il pacchetto e il CHANGELOG.

## Commit e pull request

- Conventional Commits in inglese: `feat(mcp): tool policy engine`, `fix(theme): overlay
  contrast`, `docs(search): …`.
- Un argomento per commit, nessun refactor estraneo, nessun artefatto di build o log.
- Una pull request dichiara cosa è cambiato, come è stato verificato e quali gate sono passati. Per
  le modifiche all'interfaccia servono screenshot.
- Non fare mai force-push su un branch condiviso e non riscrivere la storia.

## Segnalare un bug

Apri una issue con sistema operativo, versione dell'app, backend di cattura, gioco e output di
`coachhud --doctor` (e `--doctor --live` quando hai una chiave). Non incollare mai una chiave API,
uno screenshot con dati personali o un log intero senza controllare la redazione.

## Cosa verrà rifiutato

Qualsiasi modifica che aggiunga sintesi di input, hooking o injection di processi, intercettazione
di rete, lettura della memoria o dei file di gioco, inferenza di informazioni nascoste, un bypass
dell'anti-cheat o una dichiarazione di "stealth". Non sono funzioni di questo prodotto e non sono
negoziabili. Vedi [Fair play](fair-play.md).
