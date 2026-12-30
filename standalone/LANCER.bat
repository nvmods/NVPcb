@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Premiere utilisation : lancer INSTALLER.bat, puis ce fichier.
    pause
    exit /b 1
)
".venv\Scripts\python.exe" -c "import tkinter,serial; assert serial.__version__=='3.5'" >nul 2>nul
if errorlevel 1 (
    echo Installation incomplete. Relancer INSTALLER.bat.
    pause
    exit /b 1
)
".venv\Scripts\python.exe" NicoPCB.py
if errorlevel 1 pause
