@echo off
cd /d "%~dp0"
python -B scripts\open_motions.py
if errorlevel 1 pause
