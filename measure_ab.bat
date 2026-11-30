@echo off
rem Sprievodca meranim A/B (pred/po). Spusti dvojklikom v priecinku appky. Potrebuje Python 3.9+ (python.org).
cd /d "%~dp0"
set PY=python
where py >nul 2>nul && set PY=py -3
%PY% --version >nul 2>nul || (echo Python sa nenasiel - nainstaluj ho z python.org ^(zaskrtni "Add to PATH"^). & pause & exit /b 1)

echo.
echo ===== Meranie A (aktualne nastavenie) =====
set /p NA=Poznamka k A (napr. 45W odporucane), Enter = bez poznamky: 
%PY% measure.py run A --note "%NA%"
if errorlevel 1 goto :err

echo.
echo ===== Teraz zmen nastavenie =====
echo V appke GPU Undervolt nastav nove hodnoty a daj "Pouzit" (alebo nacitaj profil).
echo Benchmark zatial vypni. Ked je zmena hotova, stlac klavesu.
pause >nul

echo.
echo ===== Meranie B (nove nastavenie) =====
set /p NB=Poznamka k B (napr. 40W), Enter = bez poznamky: 
%PY% measure.py run B --note "%NB%"
if errorlevel 1 goto :err

echo.
%PY% measure.py compare A B
echo.
%PY% measure.py pack
echo.
echo Posli vytvoreny .zip subor.
pause
exit /b 0

:err
echo Meranie zlyhalo - pozri spravu vyssie.
pause
exit /b 1
