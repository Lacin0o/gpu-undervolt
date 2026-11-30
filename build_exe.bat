@echo off
rem Zabali gpu_undervolt.py do jedneho .exe (vyzaduje Python v PATH). Spusti v priecinku so skriptom.
python -m pip install --upgrade customtkinter pyinstaller
python -m PyInstaller --noconsole --onefile --uac-admin --collect-all customtkinter --name GpuUndervolt gpu_undervolt.py
echo.
echo Hotovo: dist\GpuUndervolt.exe
pause
