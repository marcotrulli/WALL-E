@echo off
rem WALL-E passo 2: video del Raspberry + analisi con il modello vision caricato in BIONIC.
rem Prima: in BIONIC carica un modello con supporto immagini e avvia il server locale (porta 5000).
cd /d "%~dp0"
python -m pip install --quiet pillow
python vision_llm.py
pause
