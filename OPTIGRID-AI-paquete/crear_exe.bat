@echo off
setlocal
python -m pip install -r requirements.txt
python -m pip install pyinstaller
python -m PyInstaller --noconfirm --clean --onefile --windowed --name OPTIGRID-AI --collect-all pulp --add-data "web;web" web_app.py
if errorlevel 1 exit /b 1
echo Ejecutable creado en dist\OPTIGRID-AI.exe
pause
