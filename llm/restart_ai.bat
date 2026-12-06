@echo off
rem Menghentikan AI lama di port 8002 (jendela lamanya ikut tertutup) lalu menjalankan AI lagi.
cd /d "%~dp0"
for /f "tokens=5" %%p in ('netstat -ano ^| findstr /r /c:"127.0.0.1:8002 .*LISTENING"') do taskkill /PID %%p /T /F >nul 2>nul
timeout /t 2 >nul
start "AI DroneLab3d - port 8002" /D "%~dp0." cmd /k venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8002
exit
