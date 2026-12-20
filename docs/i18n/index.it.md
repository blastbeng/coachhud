# Lingue

Due decisioni sono indipendenti e l'interfaccia non le confonde mai:

- **`app.language`** è la lingua dell'interfaccia. Un valore è accettato solo se esiste
  un catalogo, quindi il selettore non può proporre una lingua che tornerebbe
  all'inglese a metà finestra.
- **`app.answer_language`** è la lingua in cui il modello scrive i consigli. È un campo
  libero: si può tenere l'interfaccia in inglese e ricevere risposte in italiano. Un profilo di
  gioco può sovrascriverla con `profiles.<name>.answer_language`; quando è vuoto vale il campo
  globale, e quando entrambi sono vuoti la lingua dell'interfaccia. Vedi
  [Profili](../profiles.md). Quando il profilo attivo la sovrascrive, la schermata Lingue lo
  dice sotto il campo, perché il campo modifica il valore globale.

La lingua dell'interfaccia viene salvata dalla pagina impostazioni ed entra in vigore al
prossimo avvio: finestra, pannello e ogni schermata nascono con un solo vocabolario, così
una finestra mezza tradotta non compare a metà sessione. `--locale <codice>` la sostituisce
per un singolo comando, ed è così che si verifica una lingua senza toccare la configurazione.

Al primo avvio l'interfaccia si apre nella lingua che chiede il desktop — la locale di
sistema di Qt su Windows, la stessa impostazione su Linux — quando esiste un catalogo, e in
inglese altrimenti: un desktop tedesco apre la configurazione iniziale in tedesco. La
procedura salva poi quella scelta, quindi chi ne sceglie un'altra non viene più interrogato
né sovrascritto al riavvio. Una configurazione che nomina già una lingua (scritta a mano o
con `--set app.language=…`) resta com'è, e `--locale` vince su tutto.

## Cosa spedisce oggi

| Locale | Lingua | Tier | Copertura | Stato |
| --- | --- | --- | --- | --- |
| `en` | English | 1 | 100% | spedita, il fallback di tutto |
| `it` | Italiano | 1 | 100% | spedita |
| `de-DE` | Deutsch | 1 | 100% | spedita |
| `fr-FR` | Français | 1 | 100% | spedita |
| `es-ES` | Español | 1 | 100% | spedita |
| `es-419` | Español (Latinoamérica) | 1 | 100% | spedita, strato di override su `es-ES` |
| `pt-BR` | Português (Brasil) | 1 | 100% | spedita |
| `ru-RU` | Русский | 1 | 100% | spedita |
| `ja-JP` | 日本語 | 2 | 100% | spedita |
| `ko-KR` | 한국어 | 2 | 100% | spedita |
| `th-TH` | ไทย | 2 | 100% | spedita |
| `zh-CN` | 简体中文 | 2 | 100% | spedita |
| `pl-PL` | Polski | 3 | 100% | spedita |
| `tr-TR` | Türkçe | 3 | 100% | spedita |
| `en-XA` | — | — | generata | pseudo-locale, solo per i test di impaginazione |

Questo è l'intero Tier 1 più ogni locale del blocco Tier 2 CJK/Thai e della coppia Tier 3:
14 cataloghi spediti, tutti al 100% di copertura. `es-419` non è di proposito una
seconda traduzione: il suo file contiene solo le chiavi che in America Latina si scrivono
diversamente, e `load_catalog` fonde sotto il catalogo castigliano, così una correzione in
`es-ES` arriva a entrambi e il file regionale non può invecchiare. `--i18n-status` stampa a
ogni esecuzione la copertura esatta di ogni locale spedita e non ha più nessun tier
PENDING; una locale compare nel selettore il giorno in cui compare il suo catalogo.

### I plurali sono dati, non un ramo di codice

Una frase con un numero è un insieme di chiavi sorelle, una per forma, e il catalogo di
una lingua porta solo le forme che quella lingua richiede:

```json
{
  "mcp.saved": "{count} servers saved",
  "mcp.saved_one": "{count} server saved"
}
```

`mcp.saved` è il ripiego e la forma "other"; inglese, italiano, tedesco, francese,
spagnolo e portoghese aggiungono `_one`; russo e polacco aggiungono `_one`, `_few` e `_many`;
giapponese, coreano, thai, cinese e turco non hanno bisogno di nessuna sorella.
`tr("mcp.saved", count=…)` sceglie la forma con le categorie CLDR implementate in
`coachhud/i18n/__init__.py`, quindi `1 сервер сохранён`, `3 сервера сохранено` e
`5 серверов сохранено` vengono tutte corrette e `{count}` resta disponibile alla frase.
Niente è incollato a runtime: `"tool(s)"` non è una stringa che un catalogo possa
contenere, e un test lo rifiuta.

Le forme sono controllate due volte. `tests/test_i18n.py` fallisce quando una chiave
pluralizzata non ha una forma richiesta dalla sua lingua, e
`scripts/i18n-status.py --check` — dentro `make check` e dentro il job CI `i18n` —
rifiuta lo stesso catalogo al gate, così un file russo con solo `_one` non può uscire.
Aggiungere una forma in inglese significa aggiungerla in ogni catalogo che la richiede
nello stesso commit: è ciò che impone il test di parità delle chiavi.

L'altra metà della regola è un avviso, e non fa mai fallire una release:
`scripts/i18n-status.py` legge il pacchetto con l'AST — literal semplici, f-string,
concatenazioni e le forme plurali di una chiave che viene usata — e stampa
`warning: <n> key(s) no code references: …` quando un catalogo contiene una stringa che
niente può mostrare. La correzione è cancellare la chiave; nel frattempo il gate resta
verde, perché una chiave costruita in un modo che un'analisi statica non segue non è un
difetto.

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

## Le righe delle impostazioni e lo schema

Gran parte dell'interfaccia è fatta di dialoghi scritti a mano, ma le pagine delle
impostazioni sono costruite da `coachhud.config.schema`: una riga per chiave di
configurazione, con tipo, intervallo e valore predefinito. Anche l'etichetta di quella riga
è una voce di catalogo, sotto una chiave derivata dallo schema —
`field.<section>.<name>.label`, quindi `delivery.panel_opacity` diventa
`field.delivery.panel_opacity.label`. `coachhud/ui/labels.py` contiene quella derivazione e
il ripiego che le sta dietro: quando una chiave dello schema è nuova e nessuno l'ha ancora
tradotta, la riga mostra l'etichetta che il nome del campo produce (`max_lines` →
"Max lines"), ed è ciò che rende utilizzabile una chiave il giorno stesso in cui viene
scritta.

Il catalogo inglese contiene esattamente il testo che quel ripiego produce, così una riga
non cambia mai fra i due percorsi. Una traduzione è una voce per riga, e i quattordici cataloghi
distribuiti le hanno tutte. `tests/qa/test_qa_labels.py` è il cancello: costruisce la
finestra vera e il dialogo delle impostazioni vero, raccoglie ogni riga che disegnano e
fallisce quando una riga non ha una voce in una lingua distribuita, quando una voce nomina
una chiave che lo schema non dichiara, o quando la voce inglese si allontana
dall'etichetta derivata.

Le unità di misura restano dentro l'etichetta, mai una concatenazione a runtime: la stessa
riga legge `Timeout (secondi)` in italiano e `Timeout s` in inglese, e nessun catalogo può
contenere un `(s)` incollato a una parola — il cancello dei plurali rifiuta quella stringa
in ogni lingua.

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

Altri due controlli appartengono allo stesso gate:

- **Niente tofu.** Ogni carattere distinto contenuto in un catalogo spedito viene
  disegnato con il font dell'interfaccia e confrontato con il riquadro che dipinge un
  codepoint non mappato; un'etichetta che esce come `▯▯▯` fa fallire il gate invece di
  arrivare a chi gioca. `QFontMetrics.inFontUcs4` non può rispondere su Qt 6 — restituisce
  `True` per un codepoint che nessun font mappa — quindi il confronto è sui pixel.
- **Un'immagine di riferimento per locale.**
  `tests/visual/baseline/{superficie}-{locale}-{piattaforma}.png` esiste solo per `en`,
  `it` e `en-XA`; ogni altra locale viene verificata (non vuota, dimensione giusta,
  niente tofu) e mai confrontata, così la cartella resta piccola e spedire una traduzione
  non richiede un render di riferimento.

**Nessun file di font è distribuito.** L'interfaccia usa il font di UI della piattaforma — il
foglio di stile della finestra non ne nomina alcuno, le superfici monospaziate chiedono
`Consolas` → `DejaVu Sans Mono` → `monospace`, l'overlay prende `delivery.panel_font_family`
(vuoto segue il font di UI della piattaforma) e i toast prendono `delivery.toast_font_family`
(vuoto segue la famiglia del pannello) — e Qt risolve il resto con la catena di ripiego.
Il font dell'applicazione elenca dopo il font di UI della piattaforma le famiglie di sistema
CJK, thai e simboli (`Noto Sans CJK JP`/`KR`/`SC`, `Noto Sans Thai`, `Yu Gothic UI`,
`Malgun Gothic`, `Microsoft YaHei UI`, `Leelawadee UI` e le equivalenti macOS), così un
codepoint neutro rispetto allo script come U+30FC viene risolto invece di dipingere il
riquadro del glifo mancante; una famiglia assente sulla macchina viene saltata. La catena viene
ricostruita per la lingua dell'interfaccia attiva mettendo per prima la famiglia di quello script
(il giapponese guida con `Yu Gothic`/`MS Gothic`, il cinese semplificato con
`Microsoft YaHei`/`SimSun`), perché un'immagine Windows Server non ha un unico font Han che copra
entrambi e vince la prima famiglia Han della catena. Le famiglie installate che il database dei
font segnala per giapponese, cinese, coreano o thai vengono aggiunte al gruppo di quello script
quando nessuna delle famiglie nominate lo copre ancora. Una locale il
cui alfabeto i font installati non sanno disegnare fallisce il controllo tofu qui sopra invece
di spedire un blob di font; la soluzione è installare i font di scrittura del sistema. Su
Debian e Ubuntu `fonts-noto-cjk` e `fonts-thai-tlwg` sono in `scripts/system-deps.txt`, così
`make deps` installa i glifi che i cataloghi CJK e thai richiedono e il controllo tofu li
verifica su ogni locale spedita.

`python scripts/visual-check.py --locale <code>` rende una sola lingua, ed è ciò che usa
la corsa remota di livello 3 per controllare un'impaginazione tedesca o russa su un
display vero senza rendere tutta la matrice.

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
2. Aggiungi le forme plurali che la lingua richiede (`_one`, `_few`, `_many`) per ogni
   chiave che ha già una sorella, e dichiarale in `PLURAL_FORMS` se la lingua è nuova:
   `scripts/i18n-status.py` nomina ogni forma mancante.
3. `python scripts/gen-ts.py` — il `.ts` e il `.qm` compaiono accanto agli altri.
4. `python scripts/i18n-status.py` — la copertura deve raggiungere il tier della locale
   (Tier 1 100%, Tier 2 ≥95%) e le forme plurali devono esserci, altrimenti il gate
   fallisce.
5. `make check` — la matrice visiva rende la nuova locale da sola, perché l'elenco delle
   locale viene letto dai cataloghi.
6. Aggiungi la lingua alla tabella del README e alle note di rilascio con la copertura
   esatta.
