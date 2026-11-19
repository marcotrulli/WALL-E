@echo off
rem WALL-E Audio Studio
cd /d "%~dp0"
python -m pip install --quiet customtkinter pillow numpy scipy sounddevice av
python walle_studio.py
if errorlevel 1 pause
