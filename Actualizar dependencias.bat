@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PY=%LOCALAPPDATA%\Programs\Python\Python315\python.exe"
if not exist "%PY%" set "PY=python"
"%PY%" -m pip install -r requirements.txt
"%PY%" -c "import adblock"
if errorlevel 1 (echo ERROR: no se pudo instalar el bloqueador.) else (echo Listo. Cierra Game Hub desde su icono junto al reloj y vuelve a abrirlo.)
pause
