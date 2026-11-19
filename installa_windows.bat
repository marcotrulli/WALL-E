@echo off
rem WALL-E - installazione su Windows (PC). Da lanciare una volta, dalla cartella WALL-E estratta dallo zip.
rem Serve Python 3.11-3.13 (python.org, con "Add python.exe to PATH"). Il Raspberry si installa da solo dal PC (deploy_robot.py).
chcp 65001 >nul
cd /d "%~dp0"
where python >nul 2>&1
if errorlevel 1 (
  echo Python non trovato. Installa Python 3.12 da https://www.python.org/downloads/ con "Add python.exe to PATH" e rilancia.
  pause
  exit /b 1
)
python --version

echo.
echo === 1/4  pip ===
python -m pip install --upgrade pip

echo.
echo === 2/4  PyTorch (GPU NVIDIA se c'e', altrimenti CPU) ===
nvidia-smi >nul 2>&1
if errorlevel 1 (
  python -m pip install torch torchvision
) else (
  python -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cu128
)

echo.
echo === 3/4  Pacchetti del programma ===
python -m pip install -r requirements-pc.txt
if errorlevel 1 (
  echo Errore nell'installazione dei pacchetti: leggi il messaggio qui sopra.
  pause
  exit /b 1
)

echo.
echo === 4/4  Configurazione di questo PC ===
if not exist "software\robot\config\pi_accesso.json" (
  copy /y "software\robot\config\pi_accesso.esempio.json" "software\robot\config\pi_accesso.json" >nul
  echo Creato software\robot\config\pi_accesso.json: mettici indirizzo, utente e password del TUO Raspberry.
)

echo.
echo Fatto. Prossimi passi:
echo   1. modelli (circa 2 GB):   python software\robot\scarica_modelli.py
echo   2. server LLM (BIONIC o LM Studio) con Gemma 4 12B sulla porta 5000
echo   3. avvio:   software\robot\avvia_tutto.bat   (col Raspberry)   oppure   software\robot\avvia_simulazione_locale.bat   (senza)
pause
