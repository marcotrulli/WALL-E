# WALL-E – software test

Requisiti sul PC: Python 3.9+ e `pip install paramiko pillow`. Per il passo 2 anche BIONIC.

## Passo 1 – camera live
1. `python deploy_pi.py` – copia ed avvia il server camera sul Raspberry (indirizzo, utente e password da `robot/config/pi_accesso.json` o dalle variabili WALLE_PI_IP / WALLE_PI_USER / WALLE_PI_PASS; ferma con `--stop`).
2. `python viewer.py` – finestra con il video live (S = snapshot, ESC = esci).
   Oppure apri http://192.168.1.188:8080/ nel browser.

## Passo 2 – video -> LLM (BIONIC)
In BIONIC: carica un modello con supporto immagini (es. Qwen3-VL, Gemma 3) e avvia il server locale (porta 5000).
- `python vision_llm.py` – finestra con video live + descrizione del modello (campo prompt modificabile, Pausa, Analizza ora).
- `python vision_llm.py --once` – un solo frame, risposta nel terminale. `--no-gui` per l'analisi continua solo testo.
  Opzioni: `--api`, `--model`, `--prompt`, `--every`, `--size`.

## Passo 3 – assistente vocale con reazioni (IA + suoni di Audio Studio)
`python assistente.py` (o `avvia_assistente.bat`): microfono Kinect -> wake word "Wall-E" -> Whisper -> l'IA (BIONIC) capisce il senso
della frase e sceglie l'emozione -> suona un verso di quell'emozione (dal progetto di Audio Studio, con effetti e pesi).
- "Wall-E, io ti odio" -> reazione Triste/Arrabbiato. "Wall-E, ho una domanda..." -> risponde anche a voce.
- Comandi: "vai avanti" avvia l'animazione Movimento in ripetizione finche' non dici "stop" (anche senza wake word).
- `comandi_voce.json` (creato al primo avvio): descrizioni di emozioni/animazioni per l'IA, frasi chiave (scorciatoie), parole di stop.
- Prove senza microfono: `--tastiera`, `--testo "frase" --dopo 8`, `--solo-decisione` (non suona). Opzioni: `--muto`, `--volume`, `--conversazione`.

## Display – lo schermo verticale del busto
`python walle_display.py` (o `avvia_display.bat`): solo lo schermo, disegnato come una lamiera arancione ammaccata con scritte nere incise, viti agli angoli
e il WALL·E rosso in basso a destra (da `assets/logo.png`). Mostra stato in tempo reale, un "occhio" a LED che pulsa a ritmo del suono e colorato con
l'emozione, la chat compatta (cosa senti, cosa ha capito con i tempi, cosa fa), l'onda del suono e il livello del microfono.
- `--senza-mic`: scrivi le frasi (Invio). `--senza-bordo`: senza bordo finestra, trascinabile. F11 schermo intero (sul display del robot).
- Comandi: Esc ferma tutto, Spazio ascolto on/off, M solo suoni, Su/Giu volume, clic destro menu.
- Font: se metti un .ttf (es. Michroma) in `assets/fonts` lo usa per i titoli; senza, usa Bahnschrift con lettere spaziate.
- Una sola copia alla volta puo' usare il microfono (assistente.py e walle_display.py non vanno aperti insieme).

## Audio Studio – libreria, emozioni, animazioni ed effetti
`python walle_studio.py` (o `avvia_studio.bat`). Legge gli MP3 di `..\Audio MP3` (si cambia dalla Libreria).
- **Libreria**: ascolta (doppio clic / barra spaziatrice), forma d'onda, assegna le emozioni con un clic.
- **Emozioni**: gruppi come Stupito, Curioso... (crea/modifica/elimina, colore ed emoji), "Suona a caso", "Suggerisci dai nomi dei file".
- **Animazioni**: gruppi di suoni suonati in sequenza o uno a caso, ognuno con pausa ed effetti propri.
- **Editor effetti**: volume, taglio, dissolvenze, tono, filtri, distorsione, robot, vibrato, eco, riverbero, inverti, normalizza + preset. Non distruttivo: salva la "ricetta" sul suono o esporta un nuovo MP3 in `Audio MP3\modificati`.
Il progetto (emozioni, animazioni, effetti) e' in `Audio MP3\walle_studio.json`. Le immagini sono in `assets` (dalla cartella `scheda\WALL-E\grafiche`).
- **Unisci suoni**: metti in fila 2+ suoni, pause per ogni giunzione (0 ms = fusione continua con dissolvenza incrociata e allineamento dell onda), taglia silenzi, pareggia volume. Salva con un nome in `Audio MP3\creati` (diventa un suono della Libreria); i mix salvati si riaprono e si modificano.
