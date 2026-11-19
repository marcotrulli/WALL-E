# WALL-E — un robot vero, con un cervello sul PC

Progetto personale per costruire un **WALL-E fisico**: cingoli, due bracci, collo snodato, due occhi rotondi, una telecamera, un microfono
e una personalità. Il robot non segue un copione: **guarda, ascolta, ricorda e decide** con un modello linguistico (LLM) e modelli di
visione che girano in locale sul PC, senza servizi cloud.

> Stato: **software completo e provato in simulazione e sul Raspberry vero; meccanica ed elettronica in costruzione.**
> Il firmware della scheda dei motori passo-passo è caricato e provato sulla scheda vera; ESP32, servo e display degli occhi non sono ancora collegati.

---

## Indice
- [Obiettivo](#obiettivo)
- [Come è fatto](#come-è-fatto)
- [Dove siamo arrivati](#dove-siamo-arrivati)
- [Cosa manca](#cosa-manca)
- [Scarica e installa](#scarica-e-installa)
- [Avvio](#avvio)
- [Struttura del repository](#struttura-del-repository)
- [Configurazione e percorsi](#configurazione-e-percorsi)
- [Prove automatiche](#prove-automatiche)
- [Sicurezza](#sicurezza)

---

## Obiettivo
Un robot da casa che si comporta come il personaggio:
- **capisce la voce** («Wall-E, vai a esplorare la cucina», «cerca la bottiglia», «seguimi», «stop»);
- **vede** persone e oggetti e stima le distanze con una sola telecamera;
- **ha un umore** (curiosità, gioia, paura, energia) che cambia con quello che succede e cambia i suoi gesti;
- **si esprime** con gli occhi (animazioni disegnate dall'utente), i versi (mp3, niente voce sintetica a regime) e i movimenti di braccia e collo;
- **ricorda** persone (volti e nomi), fatti e missioni passate;
- è **sicuro**: lo STOP vince sempre, i motori si fermano da soli se si perde il collegamento.

## Come è fatto
> «Il PC pensa, il Raspberry coordina, l'ESP32 e la scheda muovono.»

```
                     ┌─────────────────────────── PC (Windows o Linux, GPU NVIDIA) ───────────────────────────┐
 microfono ────────► │ Whisper ─► CERVELLO (Gemma 4 12B in locale) ─► missione / personalità / gesti / versi  │
                     │ camera ─► PERCEZIONE (YOLO26 + profondità) ─► PILOTA (10 Hz) ─► guida cingoli          │
                     │ REGISTA (ogni ~3 s) · MEMORIA (persone, fatti, episodi) · app di controllo             │
                     └───────────────▲──────────────────────────────┬─────────────────────────────────────────┘
                         telemetria, eventi, video              WebSocket JSON (comandi da lista fissa)
                     ┌───────────────┴──────────────────────────────▼─────────── Raspberry Pi 3A+ ───────────┐
                     │ Rx (smista + SFS) · State Manager · Intera (occhi, display, suoni, riflessi) · Loco      │
                     │ Debug · camera · potenza · finestre di gestione e display del busto                     │
                     └──────────────┬───────────────────────────────────────────┬──────────────────────────────┘
                       UART, righe KEY:VAL*CS                         USB, righe KEY:VAL*CS
                     ┌──────────────▼──────────────┐             ┌──────────────▼──────────────────────────────┐
                     │ ESP32: 7 Feetech (collo,    │             │ Geeetech GT2560: 2 NEMA 17 cingoli +         │
                     │ bracci) + 6 MG90S (mani)    │             │ 2 NEMA 17 bracci (asse X), finecorsa         │
                     └─────────────────────────────┘             └──────────────────────────────────────────────┘
```

| Parte | Hardware | Software |
|---|---|---|
| **PC** | RTX 5060 Ti 16 GB (provato), microfono Kinect | `software/robot/walle_pc.py` (app), `pc/` (cervello, regista, pilota, percezione, memoria, voce, animazioni) |
| **Raspberry Pi 3A+** | camera CSI, display del busto (HDMI), 2 display GC9A01 1,28" per gli occhi, altoparlante | `software/robot/pi/` — solo libreria standard + pacchetti apt, ~130 MB di RAM |
| **ESP32** | bus Feetech STS3215 (7 servo) + PCA9685 (6 MG90S) | firmware da scrivere; simulatore completo in `sim/esp32_sim.py` |
| **Scheda stampante** | Geeetech GT2560 (ATmega2560) con driver A4988 | `software/robot/firmware/scheda/` (caricato e provato), simulatore `sim/scheda_sim.py` |

Protocollo completo (PC ↔ Pi ↔ dispositivi): [`docs/protocollo_comunicazioni.txt`](docs/protocollo_comunicazioni.txt).

**Modelli usati sul PC** (misurati sulla RTX 5060 Ti):

| Ruolo | Modello | Prestazioni |
|---|---|---|
| Cervello / regista | Gemma 4 12B Q4_K_M (BIONIC o LM Studio, porta 5000) | ~10,6 GB VRAM, decisione ~2,5 s |
| Oggetti e persone | YOLO26l (480 px, fp16), filtro anti-sfarfallio | ~9 ms per fotogramma |
| Profondità | Depth Anything V2 Small + YOLO26n-depth ("fusione") | ~14 ms |
| Voce | faster-whisper large-v3-turbo | su GPU |
| Volti | YuNet + SFace (OpenCV Zoo) | 128 numeri per volto, niente foto |

## Dove siamo arrivati
**Software (provato)**
- ✅ Protocollo a righe con checksum, SFS (scarta righe rovinate e ID sconosciuti), Q/ACK/ritrasmissione, watchdog.
- ✅ Programma del Raspberry a processi separati con riavvio automatico; bus interno a code (un processo bloccato non blocca gli altri).
- ✅ App di controllo sul PC: camera dal vivo, STOP (anche Esc), parametri dei motori, editor dei comportamenti, installazione sul Pi.
- ✅ Cervello con schema JSON *strict*, missioni (esplora, cerca, segui), regista con umore, pilota a 10 Hz con sicurezza (la guida si ferma da sola dopo 0,5 s).
- ✅ ~85 funzioni vocali dirette (muovi, gira, cingoli, braccia, occhi, memoria…): 123/123 frasi di prova giuste.
- ✅ Animazioni a fasi con condizioni (voce, visione, stato del robot); l'IA sceglie o crea piani.
- ✅ Editor degli occhi (livelli, quote, variabili, interpolazione) e sincronizzazione col Pi.
- ✅ Memoria: persone, volti, fatti, episodi, ricerca testuale; tutto cancellabile anche a voce.
- ✅ Supporto a più telecamere (testa e busto).
- ✅ Funziona su **Windows e Linux** (PC) e Raspberry Pi OS (robot).

**Hardware**
- ✅ Raspberry Pi 3A+ con camera, display del busto, audio HDMI: il programma gira sul Pi vero.
- ✅ Scheda GT2560: firmware caricato, 14/14 prove del protocollo superate sulla scheda vera, mappa dei motori verificata.
- ✅ Schede elettroniche progettate in KiCad: scheda principale e scheda di alimentazione, con i file per la produzione PCBWay (cartella [`hardware/`](hardware)).
- 🔧 Meccanica, bracci, cingoli: in costruzione.

## Cosa manca
| Area | Cosa | Note |
|---|---|---|
| Firmware | **ESP32** per i servo (Feetech + MG90S) | il simulatore definisce già il comportamento atteso |
| Firmware | finecorsa e **HOME** dei bracci sulla scheda vera | finecorsa non ancora collegati |
| Hardware | **display degli occhi** GC9A01 | driver scritto dalla scheda tecnica, mai provato su display veri |
| Hardware | sensore di corrente **INA219** | oggi il consumo del Pi è stimato |
| Prove | voce vera → animazione/piano; persona vera davanti alla camera (soglie dei volti) | logica provata con dati finti |
| Robustezza | STOP durante un MOVEG già partito; processi bloccati (non solo morti); LIMIT dopo reset dell'ESP32; code audio | dettagli in [`docs/analisi_19-11-2026.md`](docs/analisi_19-11-2026.md), sezione 4 |
| Visione | profondità metrica tarata col metro; memoria spaziale "a oggetti e posti" | proposta nel rapporto di analisi |
| Sicurezza | chiave del collegamento casuale, SSH con chiave, camera non aperta a tutta la rete | vedi [Sicurezza](#sicurezza) |

## Scarica e installa
Le due versioni sono nella pagina **[Releases](../../releases)**:

| File | Per chi | Contiene |
|---|---|---|
| `WALL-E-Windows.zip` | PC Windows 10/11 | programma del PC + cartella `raspberry` (il Pi si installa dal PC via SSH) |
| `WALL-E-Linux.zip` | PC Linux (Fedora, Ubuntu/Debian, Arch, openSUSE…) **e** Raspberry Pi | programma del PC + Raspberry: `installa_linux.sh` capisce da solo dove si trova |

Il codice è lo stesso: cambiano solo lanciatori (`.bat` / `.sh`) e installatore. **Non sono inclusi** modelli LLM/ML, dati, registri e suoni mp3.

### Windows
1. Python 3.11–3.13 da python.org (con *Add python.exe to PATH*).
2. Estrai lo zip, poi doppio clic su `installa_windows.bat` (PyTorch con CUDA se c'è una NVIDIA).
3. `python software\robot\scarica_modelli.py` (~2 GB).
4. BIONIC o LM Studio con **Gemma 4 12B** e server sulla porta **5000**.
5. Metti i dati del tuo Raspberry in `software\robot\config\pi_accesso.json`.

### Linux (PC)
```bash
unzip WALL-E-Linux.zip && cd WALL-E
bash installa_linux.sh                 # pacchetti di sistema (dnf/apt/pacman/zypper), .venv, PyTorch
.venv/bin/python software/robot/scarica_modelli.py
```
Su Fedora con Python di sistema troppo nuovo per PyTorch/Whisper, l'installatore aggiunge Python 3.13 accanto. Per il LLM: LM Studio
(`lms server start -p 5000`) o qualunque server compatibile OpenAI sulla porta 5000. Il microfono Kinect su Linux può richiedere il
firmware audio del Kinect; qualunque altro microfono va bene (`--mic "nome"`).

### Raspberry Pi
Normalmente non si fa nulla: il PC copia e avvia il programma via SSH. Per installarlo dal Pi stesso: copia la cartella WALL-E sul Pi e
`bash installa_linux.sh` (oppure `bash raspberry/installa_raspberry.sh --avvio-automatico`). Dettagli in [`raspberry/README.md`](raspberry/README.md).

## Avvio
| Cosa | Windows | Linux |
|---|---|---|
| **Tutto** (LLM, Pi, simulatori, voce, app) | `software\robot\avvia_tutto.bat` | `software/robot/avvia_tutto.sh` |
| Solo l'app di controllo | `avvia_pc.bat` | `avvia_pc.sh` |
| Col Pi, senza app | `avvia_con_pi.bat` | `avvia_con_pi.sh` |
| **Tutto simulato sul PC** (senza Pi) | `avvia_simulazione_locale.bat` | `avvia_simulazione_locale.sh` |
| Audio Studio (suoni, emozioni) | `software\avvia_studio.bat` | `software/avvia_studio.sh` |

Su Linux ogni pezzo si apre nel suo terminale (GNOME Terminal, Ptyxis, Konsole, Xfce, xterm); senza desktop o con `WALLE_TERMINALE=no`
parte in background con il log in `software/robot/log/`. Guida completa dei comandi: [`software/robot/README.md`](software/robot/README.md).

## Struttura del repository
```
WALL-E/
├── installa_windows.bat · installa_linux.sh · requirements-pc.txt
├── software/                 assistente vocale, Audio Studio, display, primi strumenti camera
│   └── robot/                IL PROGRAMMA DEL ROBOT
│       ├── pi/               parte del Raspberry (Rx, State Manager, Intera, Loco, Debug, camera, gui, display, occhi)
│       ├── pc/               parte del PC (cervello, regista, pilota, percezione, memoria, voce, funzioni, animazioni)
│       ├── sim/              ESP32 e scheda simulati (stesso protocollo dei veri)
│       ├── firmware/         firmware della scheda GT2560 + strumenti di prova
│       ├── config/           robot.json (motori, gesti, stati: l'unico file da modificare), animazioni.json
│       └── bench/            prove automatiche e benchmark
├── raspberry/                installazione diretta sul Pi e file che c'erano solo sul Pi
├── hardware/                 le due PCB in KiCad: scheda_principale, scheda_alimentazione, librerie comuni
├── Audio MP3/                progetto di Audio Studio (gli mp3 si aggiungono a mano)
└── docs/                     protocollo, rapporto di analisi, primi passi
```

## Hardware: le due PCB
Progetti KiCad (9/10) in [`hardware/`](hardware):

| Scheda | Contenuto | Ultimo salvataggio |
|---|---|---|
| [`scheda_principale`](hardware/scheda_principale) | scheda principale del robot, con l'ESP32 (NodeMCU 38 pin) | PCB 18/11/2026 21:42 · schema 17/11/2026 · export PCBWay 18/11/2026 21:33 |
| [`scheda_alimentazione`](hardware/scheda_alimentazione) | alimentazione del robot | PCB 18/11/2026 21:43 · schema 10/11/2026 · export PCBWay 18/11/2026 21:30 |

Ogni cartella ha: progetto (`.kicad_pro`), schema (`.kicad_sch`), PCB (`.kicad_pcb`), librerie del progetto (`*.pretty`, `*.kicad_sym`), lo schema
in PDF e in `produzione_pcbway/` l'ultimo export per l'ordine (gerber zip, BOM, posizioni dei componenti, netlist IPC).
Le impronte del display rotondo GC9A01 e del Raspberry Pi 3A+ sono in `hardware/librerie` (nei PCB sono comunque già incluse).

## Configurazione e percorsi
Niente percorsi fissi nel codice: tutto si sceglie così.

| Cosa | Predefinito | Si cambia con |
|---|---|---|
| Dati pesanti (modelli, memoria, registro, rapporti) | `D:\WALL-E` se esiste, altrimenti `~/WALL-E-dati` | `WALLE_DATI_BASE` (anche `WALLE_MODELLI`, `WALLE_MEMORIA`, `WALLE_DATI`) |
| Raspberry: indirizzo, utente, password | `192.168.1.188`, `pi`, chiavi SSH | `software/robot/config/pi_accesso.json` o `WALLE_PI_IP` / `WALLE_PI_USER` / `WALLE_PI_PASS` |
| Ruolo della macchina | Raspberry riconosciuto da `/proc/device-tree/model` | `WALLE_RUOLO=pi` / `pc` |
| Server LLM | `http://127.0.0.1:5000/v1` | opzione `--api` |
| CLI di BIONIC / LM Studio | `~/.lmstudio/bin/lms` | `WALLE_LMS` |
| Impostazioni di una sola macchina | — | `software/robot/config/locale.json` (si unisce a `robot.json`) |

## Prove automatiche
Dalla cartella `software/robot`, senza robot e senza GPU:
```
python test_proto.py               protocollo e WebSocket
python bench/prova_bus.py          bus del Pi: un processo bloccato non ferma gli altri
python bench/prova_corpo.py        123 frasi di comandi vocali
python bench/prova_animazioni.py · prova_compiti.py · prova_funzioni.py · prova_occhi.py · prova_filtro.py
python bench/prova_pi_locale.py    robustezza del programma del Pi (con avvia_simulazione_locale già avviato)
```

## Sicurezza
- Il collegamento PC ↔ Pi usa una chiave condivisa: quella in `robot.json` (`walle-locale-cambiami`) è **solo un esempio**.
  Mettine una tua in `software/robot/config/locale.json`: `{"pc": {"chiave": "una-frase-lunga-e-tua"}}` — il deploy la porta anche sul Pi.
- La password del Raspberry sta solo in `config/pi_accesso.json`, che **non** va su GitHub (vedi `.gitignore`). Meglio ancora le chiavi SSH.
- Il Pi accetta la guida dei cingoli solo durante una missione, con velocità limitata, e ferma tutto se il PC sparisce.

---
Progetto amatoriale, non affiliato a Disney/Pixar. WALL·E è un marchio dei rispettivi proprietari.
