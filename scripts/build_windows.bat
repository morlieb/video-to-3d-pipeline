@echo off
setlocal
REM Build standalone Windows executable for v3d Studio (v3d-studio.exe)

cd /d "%~dp0\.."

if not exist ".venv" (
    echo [1/3] Creating virtual environment...
    py -3 -m venv .venv
)

echo [2/3] Installing dependencies and PyInstaller...
.venv\Scripts\python.exe -m pip install --upgrade pip wheel
.venv\Scripts\pip.exe install -e ".[vision,build]"

echo [3/3] Building dist\v3d-studio.exe...
.venv\Scripts\pyinstaller.exe --noconfirm --onefile --windowed ^
    --name v3d-studio ^
    --paths src ^
    scripts\launch_gui.py

echo.
echo Done! Executable created at: dist\v3d-studio.exe
pause
