@echo off
setlocal enabledelayedexpansion
cd /d "%~dp0"
title MikroPPPoE Server

echo ==================================================
echo    MikroPPPoE - Server Manager (Windows)
echo ==================================================
echo.

REM 1) Cari Python (utamakan launcher "py")
set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY (
  where python >nul 2>nul && set "PY=python"
)
if not defined PY (
  echo [X] Python tidak ditemukan.
  echo     Download: https://www.python.org/downloads/
  echo     Saat install, centang "Add Python to PATH".
  echo.
  pause
  exit /b 1
)
echo [OK] Python terdeteksi: !PY!

REM 2) Virtual environment
if not exist "venv\Scripts\python.exe" (
  echo [..] Membuat virtual environment...
  %PY% -m venv venv
  if errorlevel 1 (
    echo [X] Gagal membuat venv.
    pause
    exit /b 1
  )
)
call "venv\Scripts\activate.bat"

REM 3) Dependency
echo [..] Memasang dependency (sekali di awal)...
python -m pip install --quiet --upgrade pip
python -m pip install --quiet -r requirements.txt
if errorlevel 1 (
  echo [X] Gagal memasang dependency. Periksa koneksi internet.
  pause
  exit /b 1
)

REM 4) Konfigurasi .env
if not exist ".env" (
  if exist ".env.example" (
    copy ".env.example" ".env" >nul
    echo [!] File .env dibuat dari .env.example.
    echo     Isi ROUTER_HOST / ROUTER_API_PORT / ROUTER_USER / ROUTER_PASSWORD.
    echo.
    notepad ".env"
  )
)

REM 5) Port & auto-buka browser
if "%PORT%"=="" set "PORT=5000"
set "OPEN_BROWSER=1"

echo.
echo ==================================================
echo    Server : http://localhost:%PORT%
echo    Tutup jendela ini untuk menghentikan server.
echo ==================================================
echo.

python app.py

echo.
echo Server berhenti.
pause
