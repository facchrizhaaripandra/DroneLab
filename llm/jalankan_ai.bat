@echo off
rem Menjalankan hanya AI kita (main.py) di port 8002, mis. setelah dronelab_adapter.py diubah.
rem Gateway dan simulator dari jalankan_dronelab.bat boleh tetap terbuka.
cd /d "%~dp0"
title AI DroneLab3d - port 8002
"%~dp0venv\Scripts\python.exe" -m uvicorn main:app --host 127.0.0.1 --port 8002
pause
