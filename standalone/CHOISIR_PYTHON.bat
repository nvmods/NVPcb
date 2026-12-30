@echo off
rem Direct interpreter selection; do not invoke Store/PyManager app aliases.
set "NICO_PYTHON_EXE="
set "NICO_PYTHON_OVERRIDE="
if exist "%~dp0PYTHON_CHEMIN.txt" set /p "NICO_PYTHON_OVERRIDE="<"%~dp0PYTHON_CHEMIN.txt"
if defined NICO_PYTHON_OVERRIDE call :candidate "%NICO_PYTHON_OVERRIDE%"
for %%V in (313 312 314 315 311 310 39 38 37) do (
    call :candidate "%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe"
    call :candidate "%LOCALAPPDATA%\Programs\Python\Python%%V-32\python.exe"
    call :candidate "%ProgramFiles%\Python%%V\python.exe"
    call :candidate "%ProgramFiles(x86)%\Python%%V-32\python.exe"
    call :candidate "C:\Python%%V\python.exe"
)
if not defined NICO_PYTHON_EXE for /f "delims=" %%P in ('where python.exe 2^>nul') do call :candidate "%%P"
if not defined NICO_PYTHON_EXE (
    echo Python avec Tkinter introuvable.
    echo Installer Python 3.13 64 bits depuis https://www.python.org/downloads/windows/
    echo Cocher Tcl/Tk, pip et Add python.exe to PATH.
    echo Sinon indiquer le chemin absolu de python.exe dans PYTHON_CHEMIN.txt.
    exit /b 1
)
echo Python utilise : "%NICO_PYTHON_EXE%"
"%NICO_PYTHON_EXE%" --version
exit /b 0

:candidate
if defined NICO_PYTHON_EXE exit /b 0
if not exist "%~1" exit /b 0
echo %~1| findstr /i /c:"\WindowsApps\" /c:"\PyManager\" >nul
if not errorlevel 1 exit /b 0
"%~1" -c "import sys,tkinter; assert sys.version_info >= (3,7)" >nul 2>nul
if errorlevel 1 exit /b 0
set "NICO_PYTHON_EXE=%~1"
exit /b 0
