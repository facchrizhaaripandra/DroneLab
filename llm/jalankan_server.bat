@echo off
rem Menjalankan backend AI (FastAPI) di http://localhost:8000 untuk simulator uji index.html.
rem Untuk simulator teman (folder dronelab) pakai jalankan_dronelab.bat: gateway teman memakai port 8000.
cd /d "%~dp0"
echo Menjalankan server. Tutup jendela ini untuk berhenti.
"%~dp0venv\Scripts\python.exe" -m uvicorn main:app --reload --port 8000
pause
