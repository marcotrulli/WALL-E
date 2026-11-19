@echo off
rem WALL-E passo 3: assistente vocale. Servono BIONIC con server acceso (porta 5000) e, per "cosa vedi", la camera del Pi.
cd /d "%~dp0"
python -m pip install --quiet pillow
python assistente.py
pause
