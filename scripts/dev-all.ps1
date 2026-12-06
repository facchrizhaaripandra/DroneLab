# Menjalankan semua layanan (gateway 8000, planner 8001, AI 8002, simulator 5173) di satu jendela.
#   .\scripts\dev-all.ps1            jalankan yang sudah ada
#   .\scripts\dev-all.ps1 --setup    buat lingkungan Python dan pasang paket dulu
#   .\scripts\dev-all.ps1 --check    hanya periksa layanan yang menjawab
# Ollama (11434) hanya diperiksa, jalankan sendiri. Ctrl+C menghentikan semuanya.
$ErrorActionPreference = 'Stop'
if (-not (Get-Command node -ErrorAction SilentlyContinue)) {
    Write-Host 'Node.js belum terpasang. Unduh dari https://nodejs.org lalu buka ulang PowerShell.'
    exit 1
}
Set-Location (Split-Path $PSScriptRoot -Parent)
node scripts/dev-all.mjs @args
exit $LASTEXITCODE
