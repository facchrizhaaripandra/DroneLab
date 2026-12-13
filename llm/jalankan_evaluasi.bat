@echo off
rem Evaluasi SET UJI v2 (angka akhir, tiga misi simulator) lewat gateway. Gateway, AI, planner, dan Ollama harus menyala.
rem Tambahkan --cek untuk memeriksa dataset saja, atau --ulang 3 untuk uji konsistensi.
cd /d "%~dp0"
"%~dp0venv\Scripts\python.exe" evaluasi_dronelab.py %*
pause
