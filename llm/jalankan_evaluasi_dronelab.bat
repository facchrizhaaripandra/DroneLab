@echo off
rem Uji pendahuluan tiga studi kasus DroneLab lewat gateway (3 ulangan). Gateway dan AI harus menyala.
cd /d "%~dp0"
title Evaluasi DroneLab
venv\Scripts\python.exe evaluasi_dronelab.py --ulang 3
pause
