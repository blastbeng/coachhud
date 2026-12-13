# CoachHUD

**Un coach da scrivania in sola lettura.** Scegli una finestra con il mouse, fai una domanda a un
modello vision e leggi la risposta sul canale che hai scelto — senza uscire dal gioco.

CoachHUD è generico e multi-gioco: qualsiasi finestra, qualsiasi provider, il tuo prompt. Cattura
solo l'area client della finestra che hai agganciato, invia quei pixel al modello linguistico che
hai configurato e consegna i consigli tramite pannello in overlay, toast, voce o cronologia. Non
genera mai input, non ispeziona la memoria del gioco e non interagisce con gli anti-cheat.

![Il pannello overlay con un consiglio e un toast sopra una finestra di esempio](assets/screenshots/overlay-panel.png)

*Il sottosistema di consegna della build attuale: il pannello ancorato in alto a destra e un toast
in basso a destra, renderizzati su un display headless sopra una finestra segnaposto sintetica —
nessun gioco era in esecuzione. La finestra principale dell'app arriva con il milestone della GUI.*

!!! warning "Prima il fair play"
    CoachHUD resta nella categoria di *un secondo monitor con un modello linguistico dietro*.
    Leggi [Fair play](fair-play.md) prima di usarlo in un gioco che ti interessa: i rischi
    residui sono tuoi e i termini di servizio del gioco vengono sempre prima.

## Stato

Questo sito accompagna la build di **cattura, consegna e trigger**: struttura del progetto, gate
di qualità, contratto di fair play, nucleo della configurazione, catalogo provider completo,
scelta della finestra con un backend di cattura reale più uno sintetico per i test, il
sottosistema di consegna — pannello overlay, toast, voce, cronologia e appunti, ognuno con il
proprio template e limite di brevità — e i trigger: *Chiedi ora*, la hotkey opzionale e la
modalità continua con le sue guardie. La pipeline della domanda, la ricerca web, la memoria
condivisa e il supporto MCP arrivano nei milestone successivi; ogni pagina dice cosa è
disponibile oggi invece di promettere funzioni che non esistono.

## Che cos'è

| | |
| --- | --- |
| **Sola lettura** | Screenshot della tua finestra e, su richiesta esplicita, il testo che hai copiato tu negli appunti. Nessuna sintesi di input di alcun tipo. |
| **Multi-provider** | Oltre 30 provider come file di dati: API ufficiali, gateway, server self-hosted. Vision ed embeddings sono dichiarati per provider, mai presunti. |
| **Local-first** | Chiavi API nel keyring di sistema, memoria in un database locale, log su disco. Nessuna telemetria, nessun account, nessuna pubblicità. |
| **Onesto** | Se la risposta non è visibile sullo schermo, il coach dice "non visibile" invece di inventare. |

## Che cosa non è

- Non è un aimbot, uno strumento di macro, un autopilota o una qualsiasi forma di automazione
  dell'input.
- Non è un bypass degli anti-cheat e non avanza alcuna pretesa di "non rilevabilità".
- Non legge la memoria dei processi, non analizza pacchetti, non inietta DLL, non installa hook.
- Non mostra ciò che non puoi vedere: nessuna inferenza su fog of war, entità fuori schermo o
  stati nascosti.
- Non è una piattaforma di plugin per codice arbitrario nel processo.

## Avvio rapido

1. **Provider** — scegline uno, incolla la chiave API (salvata nel keyring di sistema), esegui il
   test di connessione.
2. **Finestra** — scegli la finestra di gioco dal selettore in stile OBS; viene letta solo l'area
   client, e solo dopo un aggancio esplicito.
3. **Consegna** — pannello overlay, toast, voce o cronologia, ognuno con posizione, contrasto e
   limite di brevità propri.
4. **Chiedi** — clicca *Chiedi ora*; la hotkey opzionale è solo un acceleratore, mai un obbligo.

## Installazione

=== "Windows 10/11"

    Scarica `coachhud-win64.zip` dalle
    [release](https://github.com/blastbeng/coachhud/releases), estrailo fuori da
    `Program Files` ed esegui `CoachHUD.exe`. Nessun installer, nessuna richiesta di
    elevazione.

=== "Linux (X11)"

    ```sh
    tar -xf coachhud-linux-x64.tar.gz
    ./coachhud/coachhud
    ```

    Le sessioni Wayland non sono supportate per la cattura: l'app lo dice chiaramente invece di
    fingere.

=== "Dai sorgenti"

    ```sh
    git clone https://github.com/blastbeng/coachhud
    cd coachhud
    scripts/dev-env.sh          # Windows: pwsh scripts/dev-env.ps1
    .venv/bin/python scripts/run_steps.py all
    ```

## Sostieni il progetto

CoachHUD è un progetto nel tempo libero: niente pubblicità, niente telemetria, nessun livello a
pagamento. Le donazioni non sbloccano mai una funzione — vedi [Supporto](support.md) se ti ha
salvato una partita ranked.
