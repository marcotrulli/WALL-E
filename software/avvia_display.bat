@echo off
rem WALL-E Display: assistente vocale con schermo (stato, chat, suoni). Servono BIONIC (porta 5000) e il Kinect.
cd /d "%~dp0"
python walle_display.py %*
if errorlevel 1 pause
