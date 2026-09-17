# start_multiagentg.ps1 - Inicia MultiAgentG con UI y agente autónomo
$ErrorActionPreference = "Continue"

$repoPath = "D:\MultiAgentG"
cd $repoPath

Write-Host "=== Iniciando MultiAgentG ===" -ForegroundColor Cyan
Write-Host "1. Iniciando agente autónomo v2..." -ForegroundColor Green

# Iniciar agente en background
$agentProcess = Start-Process python -ArgumentList "scripts/autonomous_agent_v2.py", "--loop", "--interval", "120", "--test-dir", "D:\test-web" -PassThru

Write-Host "2. Iniciando interfaz gráfica..." -ForegroundColor Green
Write-Host "UI: http://127.0.0.1:8082" -ForegroundColor Yellow
Write-Host "Abre esta URL en tu navegador para interactuar con el sistema" -ForegroundColor Yellow
Write-Host "Presiona Ctrl+C aquí para detener todo" -ForegroundColor Yellow

# Iniciar servidor UI como proceso principal
try {
    uv run mag server
} finally {
    # Al cerrar el servidor, detener el agente
    Write-Host "=== Deteniendo MultiAgentG ===" -ForegroundColor Cyan
    if (-not $agentProcess.HasExited) {
        Stop-Process -Id $agentProcess.Id -Force -ErrorAction SilentlyContinue
        Write-Host "Agente detenido" -ForegroundColor Green
    }
    Write-Host "MultiAgentG detenido completamente" -ForegroundColor Green
}
