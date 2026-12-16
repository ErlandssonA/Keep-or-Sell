@echo off
rem Starts Tarkov Inventory Helper. The first start sets up Python packages.
cd /d "%~dp0"

if not exist ".venv\Scripts\pythonw.exe" (
    echo First start: setting up, this takes a minute...
    py -3 -m venv .venv 2>nul || python -m venv .venv
    if errorlevel 1 (
        echo Python 3.11 or newer is needed. Get it from https://www.python.org/downloads/
        echo and tick "Add python.exe to PATH" during the install.
        pause
        exit /b 1
    )
    ".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements.txt
    if errorlevel 1 (
        echo Installing packages failed. Check your internet connection and try again.
        rmdir /s /q .venv
        pause
        exit /b 1
    )
)

start "" ".venv\Scripts\pythonw.exe" -m tarkov_inv_helper
