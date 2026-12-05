@echo off
rem Evaluasi pada DATASET UJI v2 (angka akhir). Tambahkan --cek untuk memeriksa dataset saja.
cd /d "%~dp0"
"%~dp0venv\Scripts\python.exe" evaluasi.py %*
pause
