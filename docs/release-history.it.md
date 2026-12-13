# Cronologia delle release

Ogni release è un tag `vX.Y.Z` su `main`. Il workflow Build compila i due archivi onedir, li
verifica con `--self-test` e `--doctor` e allega alla release GitHub `coachhud-win64.zip`,
`coachhud-linux-x64.tar.gz` e `SHA256SUMS`. Il CHANGELOG è la fonte di verità per i dettagli:
[CHANGELOG.md](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md).

| Versione | Tema | In sintesi |
| --- | --- | --- |
| [1.1.0](https://github.com/blastbeng/coachhud/releases/tag/v1.1.0) | Irrobustimento release | Workflow Build, version-guard e Dependabot; script di build locale e remota; l'intero set di documentazione EN+IT |
| [1.0.0](https://github.com/blastbeng/coachhud/releases/tag/v1.0.0) | Tool MCP e GUI | Client MCP stdio/HTTP con policy engine dei tool, finestra a dodici schede, sistema di temi e walkthrough |
| [0.7.0](https://github.com/blastbeng/coachhud/releases/tag/v0.7.0) | La pipeline di richiesta | Cattura → memoria → ricerca → prompt → ciclo tool del provider → consegna, prompt di sistema modificabile, template per canale |
| [0.4.1](https://github.com/blastbeng/coachhud/releases/tag/v0.4.1) | Compatibilità cattura Windows | Correzioni del backend di cattura su Windows 10/11 |
| [0.4.0](https://github.com/blastbeng/coachhud/releases/tag/v0.4.0) | Cattura e aggancio finestre | Cattura Windows e X11, selettore in stile OBS, pannello e toast di consegna, trigger |
| [0.1.0](https://github.com/blastbeng/coachhud/releases/tag/v0.1.0) | Fondamenta | Pacchetto, catena di gate, sito di documentazione, contratto fair play, nucleo di configurazione, CLI, `--doctor`, `--self-test` |

## Come nasce una release

1. `scripts/bump.py X.Y.Z` aggiorna `pyproject.toml`, `coachhud/__init__.py` e sposta il corpo di
   `Unreleased` in una sezione datata del CHANGELOG.
2. Si committa `chore(release): vX.Y.Z` e si creano e pushano il tag `vX.Y.Z`.
3. Il tag avvia il workflow Build. Un passo di preflight controlla prima `gh release view "vX.Y.Z"`:
   una release già esistente viene saltata, così rieseguire il workflow non duplica gli asset.
4. Dopo la pubblicazione il workflow Docs viene invocato di nuovo, così la cronologia delle release
   sul sito corrisponde al repository.
