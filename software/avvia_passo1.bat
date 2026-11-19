@echo off
rem WALL-E passo 1: installa le dipendenze, avvia la camera sul Raspberry e apre il viewer.
cd /d "%~dp0"
echo === Installo dipendenze ===
python -m pip install --quiet paramiko pillow
echo.
echo === Avvio il server camera sul Raspberry (192.168.1.188) ===
python deploy_pi.py
if errorlevel 1 (
  echo.
  echo Errore nel collegamento al Raspberry. Copia il messaggio qui sopra e mandalo a Claude.
  pause
  exit /b 1
)
echo.
echo === Apro il viewer ===
python viewer.py
pause
