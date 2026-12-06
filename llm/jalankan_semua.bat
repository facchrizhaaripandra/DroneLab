@echo off
rem Menjalankan AI (port 8002), gateway (port 8000), dan simulator (port 5173) dari dalam repo DroneLab.
rem Ollama harus sudah aktif. Tutup ketiga jendela untuk berhenti.
cd /d "%~dp0"
if not exist "venv\Scripts\python.exe" (echo Jalankan siapkan.bat dulu. & pause & exit /b)
set "DETECTOR_URL=http://127.0.0.1:8002"
start "AI DroneLab3d - port 8002" /D "%~dp0." cmd /k venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8002
start "Gateway - port 8000" /D "%~dp0..\backend" cmd /k .venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
start "Simulator - port 5173" /D "%~dp0.." cmd /k npm run dev
timeout /t 10 >nul
start "" http://localhost:5173/
