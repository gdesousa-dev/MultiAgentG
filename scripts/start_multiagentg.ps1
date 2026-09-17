# start_multiagentg.ps1 - Aplicación embebida única
$ErrorActionPreference = "Continue"

$repoPath = "D:\MultiAgentG"
cd $repoPath

Write-Host "=== Iniciando MultiAgentG ===" -ForegroundColor Cyan
Write-Host "Iniciando aplicación embebida..." -ForegroundColor Green

# Iniciar todo en el mismo proceso
Write-Host "Iniciando servidor UI..." -ForegroundColor Green
$serverProcess = Start-Process python -ArgumentList "-m", "uvicorn", "multiagentg.api.server:app", "--host", "127.0.0.1", "--port", "8082" -PassThru -WindowStyle Hidden

Write-Host "Iniciando agente autónomo..." -ForegroundColor Green
$agentProcess = Start-Process python -ArgumentList "scripts/autonomous_agent_v2.py", "--loop", "--interval", "120", "--test-dir", "D:\test-web" -PassThru -WindowStyle Hidden

Write-Host "Abriendo navegador..." -ForegroundColor Green
Start-Sleep -Seconds 2
Start-Process "http://127.0.0.1:8082"

Write-Host "=== MultiAgentG iniciado ===" -ForegroundColor Cyan
Write-Host "Todo corre en background" -ForegroundColor Yellow
Write-Host "Para detener: cierra el navegador y presiona Enter" -ForegroundColor Yellow

# Esperar a que el usuario presione Enter para detener
Read-Host

Write-Host "=== Deteniendo MultiAgentG ===" -ForegroundColor Cyan
Stop-Process -Id $serverProcess.Id -Force -ErrorAction SilentlyContinue
Stop-Process -Id $agentProcess.Id -Force -ErrorAction SilentlyContinue
Write-Host "MultiAgentG detenido" -ForegroundColor Green
