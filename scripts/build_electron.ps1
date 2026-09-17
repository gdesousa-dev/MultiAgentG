# build_electron.ps1 - Construye la aplicación Electron para distribución
$ErrorActionPreference = "Continue"

$repoPath = "D:\MultiAgentG"
cd $repoPath

Write-Host "=== Construyendo MultiAgentG Electron ===" -ForegroundColor Cyan

# Verificar dependencias
if (-not (Test-Path "node_modules")) {
    Write-Host "Instalando dependencias..." -ForegroundColor Yellow
    npm install
}

Write-Host "Construyendo para Windows..." -ForegroundColor Green
npm run build:win

Write-Host "=== Construcción completada ===" -ForegroundColor Cyan
Write-Host "El instalador estará en: dist\." -ForegroundColor Green
