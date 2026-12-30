@echo off
setlocal
title Case del catasto - Sardegna
cd /d "%~dp0"
if not exist "case-catasto" mkdir "case-catasto"
cd "case-catasto"
if not exist "dati\fogli" mkdir "dati\fogli"
set "PYTHONUTF8=1"
set "UV_CACHE_DIR=%CD%\programmi\cache"
set "UV_PYTHON_INSTALL_DIR=%CD%\programmi\python"
set "UV_PYTHON_PREFERENCE=only-managed"
set "BASE=https://raw.githubusercontent.com/freidrichs-web/catasto-portale/main"

echo Preparo quello che serve (solo la prima volta ci vuole qualche minuto)...
if not exist "programmi" mkdir "programmi"
if exist "programmi\uv.exe" goto programma
curl.exe -fL --retry 5 -o "programmi\uv.zip" "https://github.com/astral-sh/uv/releases/latest/download/uv-x86_64-pc-windows-msvc.zip"
if errorlevel 1 goto errore
tar.exe -xf "programmi\uv.zip" -C "programmi"
if errorlevel 1 goto errore
del "programmi\uv.zip"

:programma
curl.exe -fsSL --retry 5 -o "fabbricati.py" "%BASE%/fabbricati.py"
if errorlevel 1 if not exist "fabbricati.py" goto errore
if exist "dati\fogli\fogli_SARDEGNA.geojson.gz" goto leggi
curl.exe -fL --retry 5 -o "dati\fogli\scarico.tmp" "%BASE%/dati/fogli/fogli_SARDEGNA.geojson.gz"
if errorlevel 1 goto errore
move /y "dati\fogli\scarico.tmp" "dati\fogli\fogli_SARDEGNA.geojson.gz" >nul

:leggi
echo.
echo Leggo le case dal catasto. Puoi usare il computer normalmente.
echo Se chiudi questa finestra non si perde niente: riapri il file e riparte da dove era.
echo.
"programmi\uv.exe" run --no-project --python 3.12 --with numpy --with opencv-python-headless python fabbricati.py leggi SARDEGNA
if not errorlevel 1 goto finito
echo.
echo Manca ancora qualche pezzo o si e' interrotta la connessione: riprovo tra un minuto.
timeout /t 60 /nobreak >nul
goto leggi

:finito
"programmi\uv.exe" run --no-project --python 3.12 --with numpy --with opencv-python-headless python fabbricati.py consegna SARDEGNA
if errorlevel 1 goto errore
echo.
echo FINITO. I file da mandare a Claude sono nella cartella che si apre adesso.
explorer "%CD%\risultato"
pause
exit /b 0

:errore
echo.
echo Qualcosa non e' andato. Manda a Claude una foto di questa finestra.
pause
exit /b 1
