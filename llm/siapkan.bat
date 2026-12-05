@echo off
rem Menyiapkan semua bagian di dalam repo DroneLab (jalankan sekali): venv AI (llm\venv), venv gateway (backend\.venv), paket npm simulator.
rem Butuh Python 3.11, Node.js, dan Ollama dengan model qwen2.5:3b (ollama pull qwen2.5:3b).
cd /d "%~dp0"
echo [1/3] venv AI di llm\venv ...
if not exist "venv\Scripts\python.exe" py -3.11 -m venv venv
"venv\Scripts\python.exe" -m pip install -r requirements.txt
echo [2/3] venv gateway di backend\.venv ...
pushd ..\backend
if not exist ".venv\Scripts\python.exe" py -3.11 -m venv .venv
".venv\Scripts\python.exe" -m pip install -r requirements.txt
popd
echo [3/3] paket npm simulator (npm ci, package-lock.json tidak diubah) ...
pushd ..
call npm ci
popd
echo Selesai. Jalankan llm\jalankan_semua.bat.
pause
