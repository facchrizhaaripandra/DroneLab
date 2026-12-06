@echo off
rem Menjalankan tiga proses di jendela terpisah:
rem   1. AI kita (Ollama + YOLO, main.py) di port 8002 = layanan "Peran C" yang dipanggil gateway
rem   2. Gateway backend teman di port 8000
rem   3. Simulator (Vite) di port 5173, lalu membukanya di browser
rem Ollama harus sudah aktif. Tutup ketiga jendela untuk berhenti.
cd /d "%~dp0"

if not exist "dronelab\backend\.venv\Scripts\python.exe" (
  echo Gateway belum disiapkan. Jalankan siapkan_dronelab.bat dulu.
  pause
  exit /b
)
if not exist "dronelab\node_modules" (
  echo Paket npm belum dipasang. Jalankan siapkan_dronelab.bat dulu.
  pause
  exit /b
)

rem 127.0.0.1, bukan localhost: di Windows "localhost" bisa dicoba lewat IPv6 dulu dan melewati batas cek 0,5 detik.
set "DETECTOR_URL=http://127.0.0.1:8002"

start "AI DroneLab3d - port 8002" /D "%~dp0." cmd /k venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8002
start "Gateway teman - port 8000" /D "%~dp0dronelab\backend" cmd /k .venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
start "Simulator - port 5173" /D "%~dp0dronelab" cmd /k npm run dev

echo Menunggu server siap ...
timeout /t 10 >nul
start "" http://localhost:5173/
