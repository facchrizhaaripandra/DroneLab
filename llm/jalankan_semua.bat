@echo off
rem Menjalankan AI (AI_PORT, bawaan 8002), gateway (8000), dan simulator (5173) dari dalam repo DroneLab.
rem Ollama harus sudah aktif. Tutup ketiga jendela untuk berhenti.
rem Planner Peran B (8001) tidak ikut; untuk semuanya sekaligus pakai "npm run dev:all" di folder repo.
cd /d "%~dp0"
if not exist "venv\Scripts\python.exe" (echo Jalankan siapkan.bat dulu. & pause & exit /b)
if not defined AI_PORT set AI_PORT=8002
set "DETECTOR_URL=http://127.0.0.1:%AI_PORT%"
start "AI DroneLab3d - port %AI_PORT%" /D "%~dp0." cmd /k venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port %AI_PORT%
start "Gateway - port 8000" /D "%~dp0..\backend" cmd /k .venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
start "Simulator - port 5173" /D "%~dp0.." cmd /k npm run dev
timeout /t 10 >nul
start "" http://localhost:5173/
