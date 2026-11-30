@echo off
rem Zabali gpu_undervolt.py do jedneho .exe (vyzaduje Python v PATH). Spusti v priecinku so skriptom.
python -m pip install --upgrade -r requirements.txt pyinstaller
python -m PyInstaller --noconsole --onefile --uac-admin --collect-all customtkinter --hidden-import pystray._win32 --icon assets\icon.ico --add-data "assets;assets" --name GpuUndervolt gpu_undervolt.py
echo.
echo Hotovo: dist\GpuUndervolt.exe
pause
