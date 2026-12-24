@echo off
cd /d "%~dp0"
py -3.12 -m pip install -r requirements.txt
if errorlevel 1 goto fin
py -3.12 observatoire.py --demo --site demo
if errorlevel 1 goto fin
start "" "%~dp0demo\index.html"
:fin
pause
