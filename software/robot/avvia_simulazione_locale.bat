@echo off
rem WALL-E - simulazione completa: ESP32 e scheda stampante finti + programma del Raspberry + prova con l'LLM.
rem Ogni pezzo si apre in una finestra sua (nelle finestre dei simulatori puoi scrivere: forza smart_servo_5, caldo ..., muto ..., stato).
cd /d "%~dp0"
start "WALL-E  ESP32 simulato" cmd /k python sim\esp32_sim.py
start "WALL-E  scheda stampante simulata" cmd /k python sim\scheda_sim.py
timeout /t 1 /nobreak >nul
start "WALL-E  Raspberry (programma principale)" cmd /k python -m pi.main
timeout /t 5 /nobreak >nul
python prova_robot.py --reagisci %*
pause
