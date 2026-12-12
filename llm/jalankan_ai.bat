@echo off
rem Menjalankan hanya layanan AI (main.py), mis. setelah dronelab_adapter.py diubah.
rem Gateway dan simulator dari jalankan_semua.bat boleh tetap terbuka. Port: AI_PORT (bawaan 8002).
cd /d "%~dp0"
if not defined AI_PORT set AI_PORT=8002
title AI DroneLab3d - port %AI_PORT%
"%~dp0venv\Scripts\python.exe" -m uvicorn main:app --host 127.0.0.1 --port %AI_PORT%
pause
