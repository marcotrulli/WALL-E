@echo off
rem WALL-E - AVVIA TUTTO con un clic (e' quello che parte dalla scorciatoia WALL-E sul desktop):
rem   1. chiude le copie vecchie   2. BIONIC: server + Gemma 4 12B   3. Raspberry: installa e avvia il programma (gestione + display sulla TV)
rem   4. simulatori ESP32 e scheda (si collegano al Pi)   5. assistente vocale (microfono Kinect, Whisper, visione, comandi)   6. app di controllo
rem Opzione: avvia_tutto.bat --tastiera   (scrivi le frasi invece di parlare)
chcp 65001 >nul
title WALL-E - avvio completo
cd /d "%~dp0"
set PI=192.168.1.188
rem indirizzo del Pi da config\pi_accesso.json o WALLE_PI_IP (vedi common.py)
for /f "delims=" %%i in ('python -c "import common;print(common.PI_IP)"') do set PI=%%i

echo.
echo === 1/5  Chiudo i programmi vecchi ===
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0chiudi_vecchi.ps1"

echo.
echo === 2/5  BIONIC: server e modello ===
python bionic_auto.py
if errorlevel 1 echo (BIONIC non pronto: il robot parte lo stesso, ma senza cervello finche' non lo accendi)

echo.
echo === 3/5  Raspberry: installo e avvio il programma ===
python aspetta_pi.py --ip %PI%
python deploy_robot.py
if errorlevel 1 (
  echo.
  echo ERRORE: il Raspberry non risponde. Controlla che sia acceso e sulla stessa rete ^(%PI%^).
  pause
  exit /b 1
)

echo.
echo === 4/5  Simulatori ESP32 e scheda ===
start "WALL-E ESP32 simulato" /min cmd /c python sim\esp32_sim.py --collega %PI%
start "WALL-E scheda simulata" /min cmd /c python sim\scheda_sim.py --collega %PI%
timeout /t 4 /nobreak >nul

echo.
echo === 5/5  Assistente vocale e app di controllo ===
start "WALL-E assistente vocale" /min cmd /k python assistente_robot.py --pi ws://%PI%:8765/ %*
timeout /t 2 /nobreak >nul
start "WALL-E app di controllo" /min cmd /k python walle_pc.py

echo.
echo Fatto. Il robot si sta svegliando: ci vogliono circa 40 secondi per Whisper e la visione.
echo Per spegnere tutto chiudi le finestre dei programmi, oppure rilancia questa scorciatoia.
timeout /t 8 >nul
