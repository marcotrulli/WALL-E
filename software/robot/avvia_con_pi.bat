@echo off
rem WALL-E col RASPBERRY VERO: il programma del robot gira sul Pi (finestre di gestione e display sulla TV),
rem ESP32 e scheda stampante sono simulati qui sul PC e si collegano al Pi, il microfono e' il Kinect del PC.
rem Serve BIONIC acceso (porta 5000). Opzione: avvia_con_pi.bat --tastiera  per scrivere invece di parlare.
cd /d "%~dp0"
echo === BIONIC: server e modello ===
python bionic_auto.py
set PI=192.168.1.188
rem indirizzo del Pi da config\pi_accesso.json o WALLE_PI_IP (vedi common.py)
for /f "delims=" %%i in ('python -c "import common;print(common.PI_IP)"') do set PI=%%i
echo === Installo e avvio il programma sul Raspberry ===
python aspetta_pi.py --ip %PI%
python deploy_robot.py
if errorlevel 1 (
  echo Errore nel collegamento al Raspberry.
  pause
  exit /b 1
)
start "WALL-E  ESP32 simulato" cmd /k python sim\esp32_sim.py --collega %PI%
start "WALL-E  scheda stampante simulata" cmd /k python sim\scheda_sim.py --collega %PI%
timeout /t 3 /nobreak >nul
python assistente_robot.py --pi ws://%PI%:8765/ %*
pause
