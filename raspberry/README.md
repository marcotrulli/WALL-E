# Raspberry Pi del robot

Il Raspberry (Pi 3A+, Raspberry Pi OS 13 "trixie", 32 bit) fa girare **la parte del robot**: `software/robot/pi/` più alcuni moduli
comuni. Sul Pi il programma sta in `~/walle/robot`, i suoni in `~/walle/audio`.

## Due modi per installarlo
1. **Dal PC (quello di tutti i giorni).** `avvia_tutto.bat` (Windows) o `avvia_tutto.sh` (Linux) chiamano `deploy_robot.py`, che via SSH
   copia i file sul Pi, scrive `config/locale.json` e avvia `python3 -m pi.main`. Indirizzo, utente e password del Pi stanno in
   `software/robot/config/pi_accesso.json` (non va su GitHub; c'è l'esempio `pi_accesso.esempio.json`).
2. **Direttamente sul Pi.** Copia la cartella WALL-E sul Pi e lancia `bash installa_linux.sh` (riconosce da solo che è un Raspberry) oppure
   `bash raspberry/installa_raspberry.sh [--avvio-automatico]`. Installa i pacchetti con apt (niente pip: sul Pi 3A+ sarebbe lentissimo).

## Cosa gira sul Pi
`python3 -m pi.main` avvia e sorveglia i sottoprogrammi (se uno cade lo riavvia e ferma i motori):
`rx` (smista + SFS e collegamento col PC), `state_manager`, `intera` (occhi, display, suoni, riflessi), `loco` (unico che scrive a ESP32 e
scheda), `debug`, `potenza`, `camera`, `gui` (finestra di gestione) e `display` (display del busto).

## File che c'erano solo sul Pi (copiati qui il 20/11/2026)
- `home_pi/stream_pi.py`: prima prova di streaming con Picamera2 (27/10). Sostituito da `software/pi_camera_server.py` e poi da `pi/camera.py`.
- `home_pi/prove_fps/*.py`: misure veloci degli fps della camera (16/11).

Il resto di quello che c'è in `~/walle/robot` sul Pi è **identico** a `software/robot` (controllato file per file il 20/11/2026).
Sul Pi c'è anche `~/robot6dof-v1-20260915`: è un altro progetto (braccio robotico 6 assi), non fa parte di WALL-E e non è qui.
