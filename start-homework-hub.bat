@echo off
cd /d "%~dp0"

where py >nul 2>nul
if not errorlevel 1 goto use_py

where python >nul 2>nul
if not errorlevel 1 goto use_python

echo Python was not found. Install Python 3 from https://www.python.org/downloads/
echo Then run this file again.
pause
exit /b 1

:use_py
start "" "http://127.0.0.1:8000"
py -3 server.py
if errorlevel 1 goto startup_failed
goto finished

:use_python
start "" "http://127.0.0.1:8000"
python server.py
if errorlevel 1 goto startup_failed
goto finished

:startup_failed
echo Homework Hub could not start. Install Python 3.9 or newer and try again.
pause
exit /b 1

:finished
echo.
echo Homework Hub has stopped.
pause
