@echo off
rem Menghentikan AI lama di port AI_PORT (bawaan 8002; jendela lamanya ikut tertutup) lalu menjalankan AI lagi.
cd /d "%~dp0"
if not defined AI_PORT set AI_PORT=8002
for /f "tokens=5" %%p in ('netstat -ano ^| findstr /r /c:"127.0.0.1:%AI_PORT% .*LISTENING"') do taskkill /PID %%p /T /F >nul 2>nul
timeout /t 2 >nul
start "AI DroneLab3d - port %AI_PORT%" /D "%~dp0." cmd /k venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port %AI_PORT%
exit
