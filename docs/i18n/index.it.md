# Lingue

Due decisioni sono indipendenti e l'interfaccia non le confonde mai:

- **`app.language`** è la lingua dell'interfaccia. Un valore è accettato solo se esiste
  un catalogo, quindi il selettore non può proporre una lingua che tornerebbe
  all'inglese a metà finestra.
- **`app.answer_language`** è la lingua in cui il modello scrive i consigli. È un campo
  libero: si può tenere l'interfaccia in inglese e ricevere risposte in italiano.

La lingua dell'interfaccia viene salvata dalla pagina impostazioni ed entra in vigore al
prossimo avvio: finestra, pannello e ogni schermata nascono con un solo vocabolario, così
una finestra mezza tradotta non compare a metà sessione. `--locale <codice>` la sostituisce
per un singolo comando, ed è così che si verifica una lingua senza toccare la configurazione.

## Cosa spedisce oggi

| Locale | Lingua | Tier | Copertura | Stato |
| --- | --- | --- | --- | --- |
| `en` | English | 1 | 100% | spedita, il fallback di tutto |
| `it` | Italiano | 1 | 100% | spedita |
| `de-DE` | Deutsch | 1 | 100% | spedita |
| `fr-FR` | Français | 1 | 100% | spedita |
| `es-ES` | Español | 1 | 100% | spedita |
| `pt-BR` | Português (Brasil) | 1 | 100% | spedita |
| `ru-RU` | Русский | 1 | 100% | spedita |
| `en-XA` | — | — | generata | pseudo-locale, solo per i test di impaginazione |

Questo è l'intero Tier 1: ogni locale che il brief vuole completa prima di un rilascio
qui è completa. Il blocco Tier 2 CJK/Thai (`ja-JP`, `ko-KR`, `th-TH`, `zh-CN`) e la
coppia Tier 3 (`pl-PL`, `tr-TR`) sono **pending**: `--i18n-status` li elenca a ogni
esecuzione e `--doctor`/le note di rilascio ripetono la copertura esatta. Sono
traduzioni mancanti, non cose rotte — l'app lo dice invece di proporre una finestra
tradotta a metà, e una locale compare nel selettore solo il giorno in cui compare il suo
catalogo.

Il russo è la prima locale le cui forme plurali non seguono lo schema inglese/germanico
(tre forme, non due). Quella regola la possiede Qt tramite il catalogo compilato, ed è
il motivo per cui l'interfaccia legge il `.qm` e non il JSON: un `n == 1 ? … : …`
scritto a mano è sbagliato in ogni lingua slava. Le stringhe che richiederebbero un
nome contato sono scritte come etichetta e valore (`токенов: {tokens}`), così la frase
resta corretta per qualsiasi numero senza un ramo di plurale che il JSON non sa
esprimere.

## Come funziona un catalogo

I file JSON in `coachhud/i18n/` sono ciò che modifica chi traduce: un oggetto piatto di
frasi complete con segnaposto nominati.

```json
{ "picker.cannot_list": "Impossibile elencare le finestre: {reason}" }
```

Due regole vengono da questa forma: nessuna stringa si costruisce concatenando
frammenti (una frase va tradotta come frase), e ogni segnaposto ha un nome, così una
traduzione può spostarlo.

`scripts/gen-ts.py` trasforma ogni JSON in un catalogo Qt `.ts` — un `<message>` per
chiave, la chiave come `<source>`, la traduzione come `<translation>` — e lo compila con
`pyside6-lrelease` dal wheel dentro `.venv` in `coachhud/i18n/qt/<code>.qm`. Gli
strumenti Qt non vengono mai installati a livello di sistema. A runtime l'interfaccia
legge il catalogo compilato, ed è ciò che lascia a Qt le regole dei plurali per lingua;
un comando che non importa Qt ricade sul file JSON e funziona uguale.

Entrambi gli artefatti sono versionati ed entrambi sono un gate:

```sh
python scripts/gen-ts.py          # rigenera .ts e .qm
python scripts/gen-ts.py --check  # fallisce se l'albero è vecchio
python scripts/i18n-status.py --check  # fallisce se una locale spedita è sotto il suo tier
```

`make check` esegue entrambi prima dei test, e la CI ha un job `i18n` che lancia lo stesso
script: una traduzione committata ma non compilata non può passare.

## La pseudo-locale

`en-XA` è generata dall'inglese al caricamento: ogni stringa cresce di circa il 30% e
prende caratteri accentati, mentre i `{segnaposto}` restano intatti così la formattazione
continua a funzionare. `--locale en-XA` la mostra in una finestra vera, e il gate visivo
rende la finestra principale e il selettore in inglese, in ogni locale spedita e in
`en-XA`, poi verifica che il render pseudo differisca davvero dall'inglese: un traduttore
che non arriva ai widget fa fallire il gate invece di passare in silenzio.

Quello che intercetta è esattamente la classe di difetti che una revisione delle
traduzioni non vede: un'etichetta che sta solo perché l'inglese è corto, una larghezza
fissa, una colonna che tronca.

## Il gate sul sorgente: nessun letterale scavalca il traduttore

La pseudo-locale non può vedere una parola inglese scritta a mano: `"Refresh"` resta
`"Refresh"` in inglese e `"Refresh"` anche in `en-XA`, perché nessun catalogo è stato
interrogato. Per questo un secondo gate legge il sorgente: `tests/test_i18n.py` analizza
ogni modulo in `coachhud/ui/` e fallisce quando un letterale di stringa arriva a
`QLabel`, `QPushButton`, `QCheckBox`, `QGroupBox`, `setText`, `setPlaceholderText`,
`setToolTip`, `setWindowTitle`, alle intestazioni di tabella, alle etichette delle tab o
al titolo di una finestra. Le uniche eccezioni sono i valori che *sono* il dato — l'id di
una collezione, `sqlite`/`chroma`, i nomi dei trasporti, le parole chiave di politica
`auto`/`ask`/`deny` — perché tradurli cambierebbe la configurazione, non l'interfaccia.
Un test dà allo scanner uno spezzone sbagliato e uno corretto, quindi il gate è
dimostrato capace di fallire alla prossima parola inglese aggiunta.

## Aggiungere una lingua

1. Copia `coachhud/i18n/en.json` in `<locale>.json` e traduci i valori, mantenendo ogni
   `{segnaposto}`.
2. `python scripts/gen-ts.py` — il `.ts` e il `.qm` compaiono accanto agli altri.
3. `python scripts/i18n-status.py` — la copertura deve raggiungere il tier della locale
   (Tier 1 100%, Tier 2 ≥95%), altrimenti il gate fallisce.
4. `make check` — la matrice visiva rende la nuova locale da sola, perché l'elenco delle
   locale viene letto dai cataloghi.
5. Aggiungi la lingua alla tabella del README e alle note di rilascio con la copertura
   esatta.
