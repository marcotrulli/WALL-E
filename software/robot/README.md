# WALL-E – robot simulato: LLM → Raspberry → ESP32 / scheda stampante (e ritorno)

## Avvio rapido e mappa del progetto
- **Tutti i giorni:** la scorciatoia **WALL-E** sul desktop (= `avvia_tutto.bat`): chiude i programmi vecchi, accende BIONIC e Gemma, aspetta il Raspberry (fino a 2 minuti dopo averlo acceso), installa e avvia il programma sul Pi,
  apre i simulatori ESP32/scheda, l'assistente vocale e l'app. Altri avvii: `avvia_pc.bat` (solo l'app), `avvia_simulazione_locale.bat` (tutto sul PC, senza Pi), `avvia_con_pi.bat` (come tutto ma senza app).
- **Cartelle:** `pi/` = programma del Raspberry (Rx, Loco, State Manager, Intera, camera, display, gui, potenza) · `pc/` = cervello e logica sul PC (cervello, regista, pilota, percezione, funzioni vocali, animazioni, autonomia) ·
  `sim/` = ESP32 e scheda finti · `config/` = `robot.json` (motori, gesti, stati) e `animazioni.json` · `bench/` = prove e misure · `assets/` = immagini · radice = app (`walle_pc.py`), assistente, strumenti (`monitor_pc.py`, `isola_clic.py`, `registra_clic.py`, `potenza_pi.py`, `deploy_robot.py`).
- **Prove senza robot:** `python bench\prova_corpo.py` (comandi vocali, 114 frasi) · `bench\prova_animazioni.py` · `bench\prova_compiti.py` · `bench\prova_pi_locale.py` (con `avvia_simulazione_locale.bat` gia' avviato: robustezza del programma del Pi) · `python test_proto.py`.
- **Dove stanno i dati:** `D:\WALL-E` (modelli, registro delle decisioni, monitor, backup). Il disco E: e' un HDD meccanico: non usarlo per i dati; C: e' quasi pieno.

Il robot non c'è ancora, quindi i dispositivi sono **simulati**. I simulatori parlano esattamente il protocollo di
`..\..\comunicazioni software\readme_comunicazioni.txt`. Quando arriva il robot vero si cambia solo l'indirizzo dei dispositivi.

```
LLM (PC) ─JSON strict─► Rx/pc_link (SFS) ─► State Manager (stato)
                                         └► Intera ─► occhi SX/DX · display · suono (ID mp3)
                                                  └─(se serve)─► Loco ─► ESP32 (smart_servo_1..7, servo_1..6)
                                                                     └─► scheda (braccio_stepper_destro/sx, cingolo_destro/sx)
ESP32 / scheda ─righe─► Loco (le gira grezze) ─► Rx (SFS, smista) ─► Intera (riflessi), Debug, PC ─► LLM
```

## Cervello e visione sul PC (GPU RTX 5060 Ti 16 GB) – impostazioni misurate il 17/11/2026
| Parte | Modello | Impostazioni | Misure |
|---|---|---|---|
| **Regista** (BIONIC) | Gemma 4 12B Q4_K_M | cache K/V **q8_0**, flash attention, contesto 8k, batch 512, 1 sessione, **ragionamento spento** (`reasoning_effort: none`). Predefinite in BIONIC: `~/.lmstudio/apps/bionic/.internal/user-concrete-model-default-config/google/gemma-4-12b.json` | ~10,6 GB di VRAM; decisione 2,5 s; fotogramma 768 px circa 4 s; 12/12 decisioni giuste |
| **Oggetti / persone** | YOLO26n (`D:\WALL-E\modelli`) | 480 px, fp16 | 7 ms per fotogramma |
| **Profondità** | **fusione**: Depth Anything V2 Small (forma, 364 px) + YOLO26n-depth (scala in metri) | preparazione sulla GPU, mappe 120×160 | 14 ms; metri plausibili; pensili e muri riconosciuti |
| **Percezione completa** | `pc/percezione.py` | tetto di 12 fps (il pilota ne usa circa 10) | 24 ms per fotogramma, 48 fps massimi, ~0,4 GB di VRAM |

Prova di carico (3 min, Gemma che decide ogni 3 s con un fotogramma, più percezione continua): **0 errori**, VRAM di picco 12,3 GB su 16 (Whisper incluso), GPU al 70% in media, percezione 11–12 fps. Quando Gemma lavora, la percezione sale a ~70 ms (al massimo ~110 ms): basta per un robot lento.

Benchmark: `python bench\bench_llm.py` (LLM), `bench\gemma_opt.py` (impostazioni di Gemma), `bench\bench_visione.py` (percezione), `bench\prova_carico.py` (tutto insieme). Rapporti e immagini in `D:\WALL-E\bench\rapporti`.

## Il cervello completo (tutto dentro l'app del PC)
```
camera Pi ──► PERCEZIONE (YOLO + profondità, 12 fps) ──► PILOTA (10 Hz) ──guida sx/dx──► Pi ─► cingoli
                    │ scena                                  ▲ modo/bersaglio/velocità
                    ▼                                        │
voce Kinect / frase ─► CERVELLO (Gemma: frase → personalità o missione)
                           └─ missione ─► REGISTA (Gemma ogni ~3 s: fotogramma + scena + umore + tue istruzioni)
                                             └─► gesti, occhi, versi, umore, osservazioni, fine missione
tutto ─► REGISTRO D:\WALL-E\dati\AAAA-MM-GG\eventi.jsonl (+ foto)  ← tuoi 👍/👎 e "avrebbe dovuto…"
```
- **Missioni**: "vai ed esplora la casa" (esplora), "cerca la bottiglia" (cerca), "seguimi" (segui), "basta così" (fine). Si possono avviare anche dalla scheda **Missione**. Durante una missione ogni frase è un'istruzione per il regista.
- **Umore**: curiosità, gioia, paura, energia. Cambia con quello che vede (persone, oggetti nuovi), con gli eventi (mano stretta, motore caldo) e con le scelte dell'LLM; entra in ogni decisione.
- **Sicurezza**:
  - il Pi accetta `guida` **solo durante una missione**, limita la velocità (`vel_max_guida`) e ferma i cingoli se la guida smette di arrivare per 0,5 s;
  - visione assente o vecchia → il pilota manda 0;
  - STOP ed Esc vincono sempre;
  - "stop/basta" detto al microfono ferma subito, anche senza "Wall-E".
- **Più PC insieme**: il Pi accetta più collegamenti (app, assistente). La guida va data da **una sola app** alla volta.
- `assistente_robot.py` resta per le prove da riga di comando. Il modo consigliato ora è l'app, con l'interruttore **Microfono Kinect** (il microfono lo può usare un solo programma alla volta).

File nuovi: `pc/percezione.py`, `pc/pilota.py`, `pc/regista.py` (regista + umore), `pc/registro.py`, `pc/voce.py`. Comandi PC → Pi nuovi: `guida {sx, dx}`, `missione {attiva, nome}`.

## Applicazione di controllo sul PC
`avvia_pc.bat` (oppure `python walle_pc.py`) apre un'applicazione desktop, non una web app:
- **camera dal vivo** del Pi: accendi/spegni, foto salvate in `foto\`;
- **in alto**: collegamento (indirizzo del Pi), stato, comportamento in corso, **STOP** (anche col tasto Esc);
- **Controllo**: comportamento, occhi SX/DX, verso, stato, frase per l'LLM (con la camera se chiedi "cosa vedi"); può reagire da solo agli eventi;
- **Motori**: posizioni, temperature, coppia e stato in tempo reale, salute di processi e dispositivi;
- **Parametri**: motori (limiti, riposo, velocità, soglie), stati, occhi, riflessi, camera, audio, collegamento. Si modificano con il doppio clic;
- **Comportamenti**: editor dei fotogrammi con controllo degli errori, nuovo/duplica/elimina, "Prova sul robot";
- **Robot**: installa/ferma il programma sul Pi, log, RAM e CPU, avvio dei simulatori.

"Salva" scrive `config/robot.json` e ne mette una copia in `config/backup/`. "Salva e applica al robot" copia la configurazione sul Pi e riavvia il programma (circa 15 s).

## Col Raspberry vero (consigliato)
`avvia_con_pi.bat` (BIONIC acceso) fa tutto:
1. `deploy_robot.py` installa e avvia il programma sul Pi in `~/walle/robot`. Sulla TV compaiono due finestre: **gestione** e **display del busto**.
2. Apre sul PC i simulatori di ESP32 e scheda. Sono loro a collegarsi al Pi (`--collega 192.168.1.188`), così il firewall di Windows non blocca nulla.
3. Avvia `assistente_robot.py`: microfono Kinect → "Wall-E" → Whisper → LLM strict → Pi. I versi escono dalla TV.

Per scrivere le frasi invece di parlare: `avvia_con_pi.bat --tastiera`.

Comandi utili:
- `python deploy_robot.py --stop`: ferma il programma sul Pi
- `python deploy_robot.py --log`: mostra il log del Pi
- `--display-intero`: display del busto a schermo intero
- `--vero`: seriali vere, quando ci saranno ESP32 e scheda

RAM misurata sul Pi 3A+: circa 130 MB per i 9 processi, di cui 42 MB per il display e 20 MB per la gestione. Restano circa 140 MB liberi.

## Avvio rapido (tutto simulato sul PC)
`avvia_simulazione.bat`: apre i due simulatori, il programma del Raspberry e la prova.
Ci vuole BIONIC acceso sulla porta 5000; senza BIONIC si usano i comandi a mano.

A mano, dalla cartella `robot`:
```
python sim\esp32_sim.py          (finestra 1)
python sim\scheda_sim.py         (finestra 2)
python -m pi.main                (finestra 3: il "Raspberry")
python prova_robot.py            (finestra 4: tu + LLM)   opzioni: --senza-llm  --reagisci  --muto  --api  --pi
```
Nella prova puoi scrivere frasi, oppure:
- `/c saluto felici ammicca Felice giocando` (comportamento, occhi SX, occhi DX, emozione, stato)
- `/stop`, `/salute`, `/tel`, `/cat`
- `/sim esp32 forza smart_servo_5`: simula un guasto nel simulatore

Nelle finestre dei simulatori (o con `/sim`) puoi provocare questi casi:
- `forza <id>`: mano stretta
- `caldo <id>`: motore troppo caldo
- `muto <id>`: servo che non risponde
- `ok <id>`: rimette a posto il motore
- `rumore 0.05`: righe rovinate, per provare l'SFS
- `stato`

## File
| File | Cosa fa |
|---|---|
| `walle_proto.py` | Protocollo comune: righe `KEY:VAL*CS` (checksum, decodifica, scarto) e busta JSON `{v,t,ts,id}` |
| `ws.py` | WebSocket minimale con la sola libreria standard: sul Pi non serve installare niente |
| `link.py` | "Seriale" vera (pyserial) o simulata (TCP): `tcp://...` oppure `serial:///dev/serial0?baud=115200` |
| `config/robot.json` | **Unico file da modificare**: motori con ID, articolazione, limiti, velocità; stati, occhi, riflessi, comportamenti a fotogrammi |
| `pi/main.py` | Programma principale: bus locale e avvio dei processi. Se uno cade, ferma i motori e lo riavvia |
| `pi/bus.py` | Bus locale tra i processi (JSON di una riga, argomenti con `*`) |
| `pi/rx.py` | Smista le informazioni e applica l'SFS (righe rovinate o ID sbagliati vengono scartati). Riassunto a 5 Hz al PC |
| `pi/pc_link.py` | Collegamento WebSocket col PC, con chiave e lista fissa dei comandi. Ora lo ospita Rx; per separarlo: `"pc.ospite": "pc_link"` |
| `pi/state_manager.py` | Stato del robot (fermo, movimento, standby, curiosando…) |
| `pi/intera.py` | Occhi SX/DX e display (per ora scritti nel log), suono vero (HDMI sul Pi), riflessi immediati |
| `pi/loco.py` | Unico che scrive ai dispositivi. Trasforma i comportamenti in MOVEG/MOVE/RUN/TURN, gestisce Q/ACK/ritrasmissione e i limiti di livello 1 |
| `pi/gui.py` | Finestra di **gestione** (tkinter): stato, STOP, processi, dispositivi, motori, eventi, comandi manuali |
| `pi/display.py` | Finestra del **display del busto** (lamiera, occhio a LED, chat, onda): dati dal bus e dal PC |
| `assistente_robot.py` | Assistente vocale del PC (Kinect + Whisper + LLM) collegato al robot. Manda al display fase, chat e livello del microfono |
| `deploy_robot.py`, `avvia_con_pi.bat` | Installazione e avvio sul Pi |
| `pi/debug.py` | Salute di processi e dispositivi, contatori SFS ed errori, `log/debug.log` |
| `sim/esp32_sim.py`, `sim/scheda_sim.py` | Dispositivi finti, con watchdog, limiti di livello 2 e guasti simulabili |
| `pc/robot_client.py` | Lato PC: comandi, telemetria, eventi e contesto per l'LLM |
| `pc/cervello.py` | LLM con schema JSON strict, costruito dal catalogo che manda il robot |
| `test_proto.py` | Test del protocollo e del WebSocket |

## Decisioni prese nel codice (da riportare nel readme comunicazioni)
- **ID motori**:
  - `smart_servo_1..7` per i Feetech: 1–3 collo, 4–5 braccio DX, 6–7 braccio SX;
  - `servo_1..6` per gli MG90S: 1–3 DX, 4–6 SX;
  - `braccio_stepper_destro/braccio_stepper_sinistro` e `cingolo_destro/cingolo_sinistro` per gli stepper.

  L'abbinamento alle articolazioni è provvisorio e si cambia in `config/robot.json`.
- **Checksum**: somma dei byte del corpo modulo 256, in 2 cifre esadecimali maiuscole.
- **Tipo di riga**: lo dà la prima chiave (CMD, ACK, ERR, EVT, HB, ID). I numeri possono essere negativi e decimali col punto.
- **MOVEG**: `CMD:MOVEG,Q:n,TIME:ms,<id>:<pos>,...`
- **Q non riparte da 1** dopo un riavvio di Loco: il primo numero dipende dall'ora. Un Q già visto viene confermato ma non rieseguito.
- **Nuovi eventi**:
  - `EVT:FORZA,ID,VAL` (feedback di forza, VAL in kg·cm);
  - `EVT:NON_RISPONDE,ID`;
  - `EVT:WATCHDOG`.

  Arrivano tutti dall'ESP32. Il Pi li manda al PC con anche la parte del corpo.
- **Fermare un cingolo**: `CMD:RUN,...,VEL:0`.
- **Suoni**: l'ID di un suono è il percorso del file mp3 (`creati/stupore.mp3`). L'LLM sceglie l'emozione e il PC sceglie il file tra quelli che ha il robot.
- **Comandi PC → Pi**: `esprimi` (stato, comportamento, occhi_sx, occhi_dx, suono), `stop`, `salute`. Ogni altro comando o campo viene rifiutato.

## Voce -> azione autonoma (assistente_robot.py)
Una frase diventa un gesto/verso oppure una **missione** (`pc/autonomia.py`): "vai avanti", "vai davanti alla porta", "esplora", "cerca la palla", "seguimi".
Con una missione parte la visione, il pilota guida i cingoli e il regista (Gemma + camera) decide ogni ~3 s. **"Vai avanti" non e' piu' un movimento a tempo**:
i motori restano accesi finche' (1) dici "stop"/"basta", (2) dai un altro ordine, (3) c'e' un ostacolo davanti (il pilota si ferma e il regista prova ad aggirarlo, altrimenti la missione finisce),
(4) il compito con punto d'arrivo e' compiuto (il regista guarda la camera), (5) passano 120 s, o un motore da' problemi. Senza punto d'arrivo ("vai avanti") il regista non puo' chiudere la missione da solo.

## Comandi al corpo a voce (pc/corpo.py)
Capiti **senza l'LLM** (istantanei): "muovi la testa", "gira la testa a destra/sinistra (di 20 gradi)", "guarda su/giu'", "inclina la testa a sinistra", "no/si con la testa",
"alza/abbassa il braccio destro/sinistro (un po')", "alza le braccia", "piega il gomito", "stendi il braccio", "apri/chiudi la pinza sinistra", "ruota il polso", "saluta (con la sinistra)",
e per nome: "smart servo 3 a 20 gradi", "servo 5 di 10 gradi in piu'", "s 2 al massimo", "motore 4 a riposo". Il Pi ha il comando `muovi {pose, tempo_ms}` (limiti dei motori sempre applicati);
il catalogo del Pi porta nomi, parti e limiti dei motori. Prova senza robot: `python bench\prova_corpo.py`. In `config/robot.json` ci sono 18 nuovi gesti (alza_braccio_destro, muovi_testa, ...).

### Cingoli a voce
"muovi cingolo_destro", "c sx indietro", "cingolo destro avanti a 30 per due secondi", "cingoli avanti": comando `cingolo {id, vel, tempo_ms}`. Un cingolo (o `entrambi`) a velocita' costante per un tempo BREVE
(default 1,5 s, max 4 s), poi si ferma da solo; il Pi limita la velocita' a `vel_max_guida` (60), ignora il comando durante una missione e lo ferma con STOP.
Ora i nomi si capiscono anche come "c trattino basso dx", "ci dx", "c destro".

## Funzioni vocali in un posto solo: `pc/funzioni.py`
Tutto quello che il robot capisce a parole sta li', ordinato per gruppi (cingoli, motori, movimento, posizioni, gesti, espressioni, suoni, braccia, testa, informazioni). Una frase passa per le funzioni
in ordine di priorita'; la prima che la riconosce decide l'azione SENZA l'LLM (immediata). Se nessuna la riconosce, ci pensa l'LLM (missioni, conversazione, emozioni).
- **Vedere tutto:** `python -m pc.funzioni` (elenco con esempi). **Provare senza robot:** `python bench\prova_corpo.py` (114 frasi).
- **Aggiungere una funzione:** un blocco `@funzione("gruppo", "nome", ["esempi"], priorita=45)` + una funzione che ritorna l'azione o `None`; l'intestazione del file ha il modello da copiare.
- **Curve sul posto:** "gira a destra di 180 gradi", "mezzo giro a sinistra", "dietrofront", "un quarto di giro", "fai un giro completo" (default 90 gradi). Destra = cingolo sinistro avanti e destro indietro; sinistra il contrario.
  Comando Pi `gira {dir, gradi, vel}` (la scheda calcola il tempo con `TURN`); angolo approssimato, da calibrare sul robot vero (`gradi_al_secondo_a_vel_100` in `robot.json`).
- **Passi:** "vai avanti per 3 secondi", "fai un passo indietro", "indietreggia" (max 4 s). "Vai avanti" da solo resta una missione (continua finche' non dici stop).
- **Gesti ed emozioni:** "sii felice", "fai il triste", "balla", "abbracciami", "prendi/lascia l'oggetto", "fai un verso triste", "mettiti a riposo".
- **Informazioni sul display:** "stato dei motori", "cosa sai fare".
- Curve e cingoli manuali non si fanno durante una missione (guida il pilota): "stop" prima.

## Animazioni a fasi (scheda "Animazioni" dell'app, `pc/animazioni.py`)
Un **gruppo** di animazioni ha un nome, frasi vocali e **fasi** da 1 a N. Ogni fase fa piu' **azioni insieme** (muovi un motore a N con velocita' 1-100, un cingolo avanti/indietro per N secondi, gira sul posto,
gesto, occhi, verso, messaggio sul display) e poi aspetta una **condizione** per passare alla fase dopo. Si crea nella scheda (nuova/duplica/elimina, ↑↓ per ordinare le fasi, "▶ Prova sul robot", "■ Ferma", "Salva"),
si salva in `config/animazioni.json` (con due esempi: "saluto curioso" e "ronda") e si lancia a voce con le sue frasi (es. "fai la ronda").
- **Condizioni** (si possono mettere piu' condizioni: "una qualsiasi" oppure "tutte", piu' un tempo massimo con cosa fare se scade: continua / fermati / ripeti la fase / ricomincia, e "poi vai alla fase N"):
  *tempo e azioni:* quando le azioni sono finite, aspetta N secondi, tempo a caso, subito, dopo una certa ora · *voce:* quando dico qualcosa, quando dico una di queste parole (la frase viene "consumata" dall'animazione) ·
  *visione (camera + YOLO):* vede una persona (almeno N, da sinistra/centro/destra), non vede nessuna persona da N s, vede un oggetto (classe, lato, sicurezza), non lo vede piu' da N s, un oggetto e' piu' vicino di X m, ostacolo davanti, strada libera ·
  *robot:* un motore ha raggiunto una posizione, un motore e' caldo, evento (FORZA = mano stretta, TEMP_ALTA, NON_RISPONDE...), stato del robot, consumo del Raspberry, sottotensione.
- Regole: i motori di una fase arrivano **insieme** (nel tempo del piu' lento); "gira sul posto" va da sola (con occhi, versi, messaggi); un gesto parte dopo i motori della stessa fase; i cingoli sono limitati a 60 e il Pi li ferma da solo
  ogni 4 s se il collegamento cade (per durate lunghe il PC rinnova il comando). Non parte durante una missione. STOP / "stop" ferma tutto.
- **Aggiungere un tipo di azione o condizione:** una riga nelle tabelle `AZIONI` / `CONDIZIONI` di `pc/animazioni.py` + il metodo `_a_...` / `_c_...` nel Motore: la finestra lo mostra da sola.
- Prova senza robot: `python bench\prova_animazioni.py` (tutte le condizioni, timeout, salti, ripetizioni, voce, STOP).

### Le animazioni le conosce anche l'IA
- Ogni gruppo ha una **descrizione per l'IA** (campo nella scheda: cosa fa e quando usarla) e delle frasi. Quando dici qualcosa che non e' un comando diretto, un **selettore dedicato** (Gemma, ~0,7 s) decide se
  la frase chiede una delle tue animazioni, anche con parole diverse ("portati davanti alla porta" -> "vai alla porta"); se si', parte. Il cervello grande conosce l'elenco e puo' sceglierne una (campo `animazione`).
- Ordine: comandi diretti e frasi delle animazioni (immediati) -> selettore delle animazioni -> cervello (missioni, gesti, conversazione).
- Per far riconoscere bene un'animazione: **descrizione chiara** e qualche frase d'esempio. Le classi di visione disponibili sono le 80 di YOLO (COCO): la porta non c'e', per "vai alla porta" si usano ostacolo davanti, tempi, persone.
- Pulsanti per fase: **+ motore, + cingolo, + gesto, + occhi (SINISTRO e DESTRO), + verso, + altra azione, + condizione**. I cingoli di una fase si fermano quando la fase finisce.

### Compiti con la visione e piani creati dall'IA
- **Bersaglio e parti:** YOLO da' il riquadro di ogni oggetto; la percezione misura la distanza anche delle **parti di una persona** (testa, busto, **gambe**); per gli altri oggetti le parti (alto, basso...) si ricavano dal riquadro.
- **Azioni nuove:** `scansiona` (cerca il bersaglio muovendo la testa a destra e a sinistra e, se vuoi, girando il corpo di 45 gradi fino a un giro completo; quando lo vede allinea il corpo) e `raggiungi`
  (avvicinamento in anello chiuso 5 volte al secondo: tiene il bersaglio al centro, rallenta e si ferma alla distanza scelta; non avanza se qualcosa di piu' vicino blocca la strada).
- **Condizioni nuove:** vede il bersaglio (classe, parte, lato), ha raggiunto il bersaglio (distanza), ha perso il bersaglio (per N s). **Ostacolo davanti** ora sceglie il **tipo**: di qualsiasi tipo (mappa di profondita')
  oppure un oggetto preciso (es. una persona) piu' vicino di X m. In una fase con "scansiona" le condizioni "vede..." scattano solo a scansione e allineamento finiti.
- **Due modi:** (1) li scegli tu nella scheda (oggetto, parte, distanza); (2) **li crea l'IA**: dici "vai verso le gambe di una persona", l'IA capisce (missione "piano"), scrive il piano a fasi usando solo le azioni e le condizioni che il robot ha
  (`Cervello.crea_animazione`, ~10-15 s, controllato e corretto da solo), lo **salva** nella scheda Animazioni (marcato "creato dall'IA", modificabile; la tua frase diventa una frase vocale: la volta dopo parte subito) e lo esegue.
  Il vocabolario dell'IA si genera dalle tabelle AZIONI / CONDIZIONI: se ne aggiungi una, l'IA la conosce. STOP annulla anche un piano in preparazione.
- Prove: `python bench\prova_compiti.py` (mondo simulato: scansione, avvicinamento, parti, ostacolo per tipo, piani dell'IA).

## Manutenzione del 18/11/2026 (analisi approfondita)
Backup prima di toccare niente: `D:\WALL-Eackup\PC-completo-*.zip` e `Raspberry-walle-*.tar.gz` (copia anche sul Pi in `~/backup_walle/`).
**Bug corretti:** `walle_pc.py` (`NameError` nel messaggio "LLM non disponibile"; STOP e comandi diretti che potevano bloccare la finestra; animazione non fermata alla chiusura) ·
Loco: se un comportamento falliva in modo imprevisto il thread moriva e il robot restava sordo; STOP e lavori in coda (race); un lavoro richiesto prima dello STOP ora e' scartato · valori NaN/Infinity dal PC portavano un motore al massimo (ora rifiutati) ·
collegamenti WebSocket morti (Wi-Fi caduto) bloccavano l'invio e restavano "collegati" (keepalive, timeout di invio, chiusura dei muti, anche sul PC dopo 6 s senza battiti) · simulatori ESP32/scheda: un collegamento morto ma non chiuso impediva di riconnetterli (ora riapre dopo 8 s di silenzio) ·
`potenza.py` si schiantava sul PC (`fcntl`) · animazioni: avvio mentre la precedente si stava fermando, compiti in background che potevano muovere i cingoli dopo uno STOP.
**Ottimizzazioni (il Pi 3A+ stava a 60 gradi con il limite termico attivo):** camera a 15 fps (bastano: la percezione ne usa 12) e accesa solo se qualcuno guarda · finestra di gestione sul Pi meno CPU (telemetria unita) · cache dei suoni decodificati · `debug.log` che cresceva 1 MB/ora (34 MB) ora ruota a 4 MB ·
riga di salute rara · riavvii dei sottoprogrammi senza bloccare il controllo · `aspetta_pi.py`: la scorciatoia aspetta il boot del Pi · dati vecchi del consumo non piu' inviati.


## Occhi disegnati e due telecamere (19/11/2026 sera)

**Editor degli occhi** (scheda "Occhi" dell'app -> "Apri l'editor", oppure `python -m pc.occhi_ui` dalla cartella robot): mini paint/CAD per i due display rotondi
GC9A01 (240x240). Due occhi indipendenti (o "specchia"), penna libera e forme CAD quotate (linea, cerchio, ellisse, rettangolo, arco, poligono), secchiello, gomma,
colori, **livelli = fasi dell'animazione** (il livello di prima resta in trasparenza sotto), durata e "interpola col successivo" per livello, **variabili e formule**
(`120 + sguardo*30`), slider di prova, annulla/ripristina, riproduci. Formato e regole: docstring di `occhi.py`. File: `config/occhi.json`.
Un'espressione salvata diventa un occhio come gli altri: l'IA la sceglie per nome (la descrizione e' quello che legge), a voce si chiama col nome o con le sue
"frasi a voce" (`occhi_disegnati` in pc/funzioni_extra.py). `Salva` scrive il file; l'assistente (o "Invia al robot") manda le espressioni al Pi senza riavvii
(comando `occhi_sync`, validato dal Pi: formule solo aritmetiche, limiti di livelli/forme/dimensione).
Sul Pi: `pi/occhi_driver.py` - `GestoreOcchi` anima e spinge sul display solo le immagini che cambiano; **driver GC9A01 (SPI0, CE0=SX/GPIO8, CE1=DX/GPIO7, DC 25,
RST 24, BL 18) NON provato sull'hardware**: di base `occhi_display.driver = "simulato"`; per accenderlo `"occhi_display": {"driver": "gc9a01"}` in robot.json e prima
`python3 -m pi.occhi_driver --prova` (barre di colore + occhi). `python -m pi.occhi_driver --guarda` salva le espressioni in PNG (cartella anteprima_occhi).
Test: `bench/prova_occhi.py` (formule, forme, interpolazione, animatore), `prova_occhi_ui.py` (editor), `prova_occhi_pi.py` (parte Pi, comandi, voce).

**Due telecamere**: config `camere` in robot.json (esempio in `_camere_esempio`: togli il `_` e rinomina la chiave in `camere`). Ogni camera = un processo `python3 -m pi.camera NOME` con
la sua porta (testa 8080, busto 8081...), sorgente `csi` | `usb` (webcam, `dispositivo: "auto"`: sul Pi /dev/video0 e' la camera CSI!) | `finta` (immagini di prova). La seconda parte spenta;
comando `camera` con `nome` ("tutte" = tutte; senza nome = la prima, come prima). Sul PC: `pc/camere.py` (indirizzi e stato), selettore camera nell'app (compare con piu' camere),
la percezione guarda anche le altre camere accese (`Percezione.scene_extra`, riassunto per l'LLM con "camera busto: ...") e i volti si cercano su ogni camera (tracce separate).
Con una sola camera tutto e' identico a prima. Test: `bench/prova_camere.py` (anche programma principale del Pi in locale con camere finte).


## Manutenzione del 20/11/2026: Windows + Linux, GitHub
- **Percorsi portabili** (`common.py`): `cartella_dati()` (WALLE_DATI_BASE; `D:\WALL-E` se c'e', altrimenti `~/WALL-E-dati`), `accesso_pi()` / `PI_IP`
  (`config/pi_accesso.json`, che NON va su GitHub, o WALLE_PI_IP / WALLE_PI_USER / WALLE_PI_PASS), `ON_PI` vero solo su un Raspberry (prima bastava "e' Linux":
  su un PC Fedora il programma si credeva il Pi). Nessun `D:\WALL-E` o indirizzo fisso nel codice; `deploy_pi.py` non serve piu' al robot.
- **Corretto `ws.py`**: sul Pi (Raspbian 13, time_t a 64 bit) il tempo massimo di invio non veniva mai applicato.
- **Corretto `pi/bus.py`**: ogni ricevente ha la sua coda e il suo thread di scrittura; un processo bloccato non blocca piu' chi pubblica (STOP compreso).
  Prova: `python bench/prova_bus.py` (col codice vecchio restava bloccata).
- **Linux**: `avvia_*.sh` e `chiudi_vecchi.sh` fanno gli stessi passi dei `.bat`; `libera_mic.py`, `bionic_auto.py` (LM Studio `lms`) e la voce (`espeak-ng`) funzionano anche su Linux.
- **Pacchetti**: `..\crea_pacchetti.py` prepara il repository e i due zip (Windows, Linux) in `D:\WALL-E\github`; `scarica_modelli.py` scarica i modelli su un PC nuovo.
