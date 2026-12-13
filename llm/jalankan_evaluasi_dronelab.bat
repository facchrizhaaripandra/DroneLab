@echo off
rem Set pendahuluan tiga misi lewat gateway (sudah dipakai selama pengembangan, BUKAN angka akhir).
cd /d "%~dp0"
title Evaluasi DroneLab (pendahuluan)
"%~dp0venv\Scripts\python.exe" evaluasi_dronelab.py --dataset dataset\instruksi_uji_pendahuluan.json --paksa %*
pause
