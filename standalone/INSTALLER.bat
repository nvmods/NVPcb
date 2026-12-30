@echo off
cd /d "%~dp0"
echo Installation locale NVPcb R11 - aucun contact avec la CNC.
if not exist ".venv\Scripts\python.exe" (
    call "%~dp0CHOISIR_PYTHON.bat"
    if errorlevel 1 goto failed
    call :makevenv
    if errorlevel 1 goto failed
)
".venv\Scripts\python.exe" -c "import tkinter; import serial; assert serial.__version__=='3.5'" >nul 2>nul
if not errorlevel 1 goto ready
if exist "wheels\pyserial-3.5-py2.py3-none-any.whl" (
    ".venv\Scripts\python.exe" -m pip install --no-index --find-links "%~dp0wheels" pyserial==3.5
) else (
    ".venv\Scripts\python.exe" -m pip install --index-url https://pypi.org/simple pyserial==3.5
)
if errorlevel 1 goto failed
:ready
".venv\Scripts\python.exe" -c "import tkinter, serial; print('Tkinter OK, PySerial',serial.__version__)"
if errorlevel 1 goto failed
echo Installation OK. Lancer LANCER.bat.
pause
exit /b 0

:makevenv
"%NICO_PYTHON_EXE%" -m venv ".venv"
exit /b %errorlevel%

:failed
echo Echec installation. Verifier Python, Tkinter, pip et la connexion internet.
pause
exit /b 1
