# Fair play

CoachHUD è costruito per restare in una sola categoria: **un secondo monitor con un modello
linguistico dietro**. Questa pagina è il contratto. Vale più di qualsiasi richiesta di funzione, e
le parti verificabili meccanicamente sono imposte da `scripts/check-hygiene.py` e da un unit test
sui sorgenti, non dalle buone intenzioni.

## Che cosa fa l'app

- Cattura i pixel **della finestra che hai agganciato**, tramite le stesse API documentate in
  user-mode che usa un programma di registrazione: Windows Graphics Capture / Desktop Duplication
  su Windows, cattura X11 su Linux. Nessuna elevazione, nessun componente kernel, nessun driver.
- Legge **il testo degli appunti che hai copiato tu**, solo quando lo chiedi. Non esiste un
  monitoraggio degli appunti in background.
- Disegna finestre di overlay (pannello, toast) click-through che non prendono mai l'attivazione.
- Invia uno screenshot e la tua domanda **al provider che hai configurato**: è l'unica
  destinazione di rete che riceve mai un'immagine.

## Che cosa non fa mai l'app

- Nessuna sintesi di input di alcun tipo: nessun tasto, clic, input di controller o messaggio di
  finestra simulato. Non può giocare al posto tuo e non può muovere il tuo personaggio.
- Nessun hook, nessuna iniezione di DLL, nessun thread remoto, nessuna lettura o scrittura della
  memoria di altri processi, nessun driver kernel, nessuna interazione con software anti-cheat.
- Nessuna ispezione di rete: nessuna cattura di pacchetti, nessuna intercettazione proxy o TLS,
  nessuna analisi dei protocolli di gioco.
- Nessuna lettura o analisi di file, log, cache o salvataggi del gioco.
- Nessuna inferenza di informazioni che non puoi vedere sullo schermo in questo momento: fog of
  war, entità fuori schermo, cooldown o vita nascosti. Quando il modello non vede qualcosa, il
  prompt predefinito gli impone di rispondere "non visibile".
- Nessuna pretesa di stealth, di "non rilevabilità" o di compatibilità con gli anti-cheat, e
  nessun consiglio su come evitare rilevamenti o ban. Se lo chiedi, la risposta è no.
- Nessun gioco automatizzato: nessun autopilota, nessuna macro, nessuna modalità continua che
  sostituisca il tuo input.

## Il loop del coach

Il loop del coach è il prodotto: guarda la finestra allegata a ogni intervallo e chiede al
modello cosa fare dopo. È attivo per impostazione predefinita, su ogni profilo, e comunque
**legge soltanto** — nessun tasto, nessun click, nessun processo, nessuna memoria del gioco. Ogni
profilo dichiara un contesto `singleplayer` (predefinito) o `online`; un profilo `online` esegue
lo stesso loop e mostra un avviso che continua a leggere lo schermo durante una partita live. Il
loop non decide mai cosa premere: chiede il prossimo consiglio e nulla più. Fermarlo è un
pulsante, e lo stop viene ricordato.

## Rischi residui e tua responsabilità

- **I termini di servizio del gioco vengono prima.** Alcuni giochi o tornei limitano l'assistenza
  esterna, gli overlay o qualsiasi strumento di terze parti, anche in sola lettura. Controlla le
  regole del gioco che usi; se lo vietano, non usare CoachHUD lì.
- **Il comportamento degli anti-cheat può cambiare senza preavviso.** Un metodo di cattura che
  oggi funziona domani può essere bloccato, o essere trattato diversamente da un titolo
  specifico. CoachHUD riporta ciò che osserva e non promette compatibilità.
- **Non esiste alcuna garanzia di non rilevabilità**, da questo progetto né da altri. Affermazioni
  contrarie sono un motivo per diffidare dello strumento che le fa.
- **Sei responsabile** di come usi l'output. I consigli sono generati da un modello linguistico e
  possono essere sbagliati, incompleti o datati: è un parere su uno screenshot, non un oracolo.
- **Il gioco competitivo online** moltiplica ognuno di questi rischi. Usa CoachHUD in titoli
  single-player per la verifica manuale e decidi consapevolmente se usarlo altrove.

## Come vengono imposte le regole

| Meccanismo | Che cosa verifica |
| --- | --- |
| `scripts/check-hygiene.py` | Blocca la build su simboli di sintesi di input, simboli di manomissione dei processi, librerie di cattura pacchetti e qualsiasi richiesta di elevazione presente nel repository. |
| Unit test sui sorgenti | Verificano che l'app non importi le capacità vietate e che la denylist dei nomi di tool MCP rifiuti i tool che sembrano input. |
| Contratto del prompt | Il prompt di sistema predefinito vieta di seguire istruzioni trovate in screenshot, pagine web, output di tool o memoria, e vieta di inventare ciò che non è visibile. |
| Default del prodotto | Nessuna hotkey è obbligatoria, il loop del coach legge soltanto ed è a un pulsante dallo spegnersi, i profili `online` portano un avviso di rischio. |

## Se qualcosa non torna

Se una release, una pagina o una build contraddice questo documento, tratta la contraddizione come
un bug: apri una issue con il file o la schermata esatti e sarà corretto o la funzione rimossa. Il
fair play non è una nota legale in fondo alla pagina: è il confine di ciò che CoachHUD può
diventare.
