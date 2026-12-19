# Tema e aspetto

Ogni superficie — la finestra principale, le schede, i dialoghi, il pannello in gioco e i
messaggi — è dipinta da un piccolo insieme di token di colore. Non c'è nessun colore scritto nel
codice: cambi un token e cambiano tutte le superfici. Un test scorre i sorgenti Python e fallisce
su un letterale esadecimale, così resta vero.

![La pagina Tema nelle Impostazioni: il selettore che legge CoachHUD Dark (coachhud-dark), l'editor dei token con i campioni e l'anteprima dal vivo](../assets/screenshots/settings-theme.png)

*La pagina Tema della build attuale: selettore, un editor e un campione per token e l'anteprima
dipinta dagli stessi token. Le azioni di reset e applicazione stanno sotto l'elenco dei token,
una scorsa più in basso di quanto mostri l'immagine.*

## I due temi distribuiti

| Id | Etichetta | Quando usarlo |
| --- | --- | --- |
| `coachhud-dark` | CoachHUD Dark | il predefinito; la tavolozza blu scuro di Visual Studio |
| `high-contrast` | High Contrast | sfondo nero, testo bianco, anello di focus ambra |

L'id `visual-studio-dark` è stato distribuito fino alla 1.19 come secondo set scuro. La sua
tavolozza è quella che oggi porta `coachhud-dark`, e l'id non è più un file di tema: una
configurazione scritta da una versione precedente viene migrata a `coachhud-dark` al caricamento, e
un file che la migrazione non ha visto (modificato a mano, o un overlay locale al repository) riceve
un avviso di una riga invece di un ripiego silenzioso.

Una configurazione nuova usa `coachhud-dark`. L'overlay eredita gli stessi token ma può
essere tematizzato a parte, così il pannello in gioco resta leggibile sopra una scena chiara
mentre la finestra mantiene la tavolozza predefinita:

| Chiave | Dipinge | Vuota significa |
| --- | --- | --- |
| `app.theme` | la finestra, le schede, i dialoghi | — |
| `delivery.panel_theme` | il pannello in gioco | segui `app.theme` |
| `delivery.toast_theme` | i messaggi temporanei | segui `app.theme` |

Entrambe le chiavi di superficie sono selettori nelle schede **Overlay** e **Popup**, elencano i temi
distribuiti, i temi personalizzati e una riga *Come l'applicazione* che azzera la scelta. Le due
superfici sono indipendenti: un overlay in `high-contrast` sopra una scena chiara con la finestra
lasciata su `coachhud-dark` è una combinazione valida, e lo sono anche i messaggi in un terzo tema.

## L'insieme dei token

Un tema è un oggetto JSON con `id`, `label` ed esattamente questi diciassette token. Ogni valore è
`#RRGGBB` o `#RRGGBBAA`.

| Token | Predefinito | Dipinge |
| --- | --- | --- |
| `background` | `#1E1E1E` | la finestra dietro tutto |
| `surface` | `#252526` | pannelli, gruppi, corpo delle schede |
| `elevated` | `#2D2D30` | righe sollevate sopra la superficie |
| `activity_bar` | `#333333` | la fascia dell'intestazione e la barra di stato |
| `border` | `#3C3C3C` | separatori e cornici |
| `focus` | `#007FD4` | l'anello di focus da tastiera |
| `accent` | `#007ACC` | il pulsante predefinito e l'accento della selezione |
| `accent_hover` | `#1177BB` | quel pulsante sotto il puntatore |
| `selection` | `#094771` | righe selezionate e testo selezionato |
| `text` | `#CCCCCC` | testo corrente |
| `text_strong` | `#FFFFFF` | titoli |
| `text_muted` | `#9D9D9D` | suggerimenti, riga di stato, note secondarie |
| `link` | `#3794FF` | link stampati come testo |
| `error` | `#F48771` | errori |
| `warning` | `#CCA700` | avvisi, l'informativa fair play |
| `success` | `#89D185` | un'azione confermata |
| `shadow` | `#00000033` | l'ombra dietro l'overlay |

Lo stato non è mai solo colore: ogni stato ha anche un'icona e una parola accanto, così
l'interfaccia resta usabile per chi non distingue i colori, e il contrasto dei colori di stato
sulla superficie è verificato dalla suite di test.

## Cambiare il tema

Nell'applicazione: scheda **Tema** → scegli un tema → modifica un token → l'anteprima si ridipinge
subito → **Usa questo tema**.

Scegliere un tema ridipinge l'intera applicazione, non solo l'anteprima: finestra, dialogo
impostazioni e ogni superficie che eredita il foglio di stile prendono i nuovi token prima di
qualsiasi salvataggio, così un tema non si valuta da un rettangolo. **Usa questo tema** (e
**Salva**) è ciò che memorizza la scelta nella configurazione.

- Modificare un token e applicare lo salva come tema utente `custom`, in
  `<cartella-config>/themes/custom.json`. I file distribuiti in `coachhud/themes/` non vengono mai
  toccati.
- *Ripristina i token originali* rilegge da disco il tema selezionato.
- Un token non valido viene segnalato subito (`accent: expected #RRGGBB or #RRGGBBAA`) e non viene
  mai scritto: l'anteprima mantiene l'ultimo valore valido.

Dalla riga di comando:

```sh
coachhud --dump-theme            # il tema attivo, la sua origine e ogni token,
                                 # poi il tema a cui risolve ogni superficie
coachhud --set delivery.panel_theme=high-contrast
coachhud --set app.theme=high-contrast
```

Un tema utente con lo stesso id di uno distribuito lo sostituisce: è così che tieni il nome
`coachhud-dark` con i tuoi valori. Eliminando il file in `<cartella-config>/themes/` torna il
tema distribuito.

`coachhud --doctor` stampa la stessa risoluzione sulla riga `delivery` — `panel theme: …`,
`toast theme: …`, oppure `follows the app` — così un overlay illeggibile su una scena chiara si
diagnostica senza aprire la finestra.

## Scrivere un tema a mano

```json
{
  "id": "night-shift",
  "label": "Night Shift",
  "tokens": {
    "background": "#101418",
    "surface": "#161B21",
    "elevated": "#1D242C",
    "activity_bar": "#0C1014",
    "border": "#2A343E",
    "focus": "#4FC3F7",
    "accent": "#0288D1",
    "accent_hover": "#039BE5",
    "selection": "#123A52",
    "text": "#D7DEE5",
    "text_strong": "#FFFFFF",
    "text_muted": "#9AA7B2",
    "link": "#4FC3F7",
    "error": "#EF9A9A",
    "warning": "#E6C15A",
    "success": "#A5D6A7",
    "shadow": "#00000040"
  }
}
```

Salvalo come `<cartella-config>/themes/night-shift.json` e scegliilo con
`--set app.theme=night-shift`. Un token mancante, un token sconosciuto o un colore malformato
rendono il file non valido: l'applicazione ricade su `coachhud-dark` e dice perché, invece di
partire con mezza tavolozza.

## Caratteri, movimento e overlay

- Famiglia e dimensione del carattere sono per superficie: `delivery.panel_font_family` e
  `delivery.panel_font_size` disegnano il pannello dell'overlay, mentre
  `delivery.toast_font_family` e `delivery.toast_font_size` disegnano i messaggi. Una
  famiglia vuota nei toast segue quella del pannello e una dimensione `0` segue quella del
  pannello, così le due superfici possono condividere un solo carattere o divergere senza
  riavvio. Il TTS non ha una superficie visiva: voce, velocità e volume stanno nella pagina
  Voce.
- `app.reduced_motion` spegne le dissolvenze ovunque, overlay e messaggi compresi.
- L'overlay ha opacità, cornice e ombra proprie (`delivery.panel_opacity`,
  `delivery.panel_border`, `delivery.panel_shadow`) e i toast hanno un'opacità del fondo propria
  (`delivery.toast_opacity`), per restare leggibili sopra un'immagine in movimento: è un controllo
  separato dal tema, e il tema continua a fornire i colori.
