@echo off
rem WALL-E - applicazione di controllo sul PC: camera, stato, comandi, parametri, comportamenti, installazione sul Pi.
cd /d "%~dp0"
echo === BIONIC: server e modello ===
python bionic_auto.py
python -m pip install --quiet customtkinter pillow paramiko
python walle_pc.py
if errorlevel 1 pause
