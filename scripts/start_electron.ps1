# start_electron.ps1 - Inicia MultiAgentG como aplicación Electron
$ErrorActionPreference = "Continue"

$repoPath = "D:\MultiAgentG"
cd $repoPath

Write-Host "=== Iniciando MultiAgentG Electron ===" -ForegroundColor Cyan

# Verificar si Node.js está instalado
$node = Get-Command node -ErrorAction SilentlyContinue
if (-not $node) {
    Write-Host "Node.js no encontrado. Instalando..." -ForegroundColor Yellow
    winget install OpenJS.NodeJS -AcceptPackageAgreements -AcceptSourceAgreements
    $env:Path = [System.Environment]::GetEnvironmentVariable("Path","Machine") + ";" + [System.Environment]::GetEnvironmentVariable("Path","User")
}

# Verificar si están instaladas las dependencias de Electron
if (-not (Test-Path "node_modules")) {
    Write-Host "Instalando dependencias de Electron..." -ForegroundColor Yellow
    npm install
}

Write-Host "Iniciando aplicación Electron..." -ForegroundColor Green
npm start
