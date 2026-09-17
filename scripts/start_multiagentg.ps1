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
Write-Host "Al cerrar la ventana del navegador se detendrá el agente automáticamente" -ForegroundColor Yellow

# Iniciar UI en background
$uiProcess = Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$repoPath'; uv run mag server" -PassThru

# Monitorear si el servidor sigue respondiendo
try {
    while ($true) {
        # Verificar si el proceso de UI sigue corriendo
        if ($uiProcess.HasExited) {
            Write-Host "Proceso UI cerrado" -ForegroundColor Yellow
            break
        }

        # Verificar si el servidor sigue respondiendo
        try {
            $response = Invoke-WebRequest -Uri "http://127.0.0.1:8082/health" -UseBasicParsing -TimeoutSec 2
        } catch {
            Write-Host "Servidor no responde, cerrando..." -ForegroundColor Yellow
            break
        }

        Start-Sleep -Seconds 2
    }
} finally {
    # Cuando la UI se cierre, detener el agente
    Write-Host "=== Deteniendo MultiAgentG ===" -ForegroundColor Cyan
    if (-not $uiProcess.HasExited) {
        Stop-Process -Id $uiProcess.Id -Force -ErrorAction SilentlyContinue
    }
    if (-not $agentProcess.HasExited) {
        Stop-Process -Id $agentProcess.Id -Force -ErrorAction SilentlyContinue
        Write-Host "Agente detenido" -ForegroundColor Green
    }
    Write-Host "MultiAgentG detenido completamente" -ForegroundColor Green
}
