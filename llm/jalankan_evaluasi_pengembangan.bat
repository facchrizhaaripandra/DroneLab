@echo off
rem Evaluasi pada SET PENGEMBANGAN (bukan untuk angka akhir)
cd /d "%~dp0"
"%~dp0venv\Scripts\python.exe" evaluasi.py --dataset dataset\instruksi_pengembangan.json %*
pause
