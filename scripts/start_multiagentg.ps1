# start_multiagentg.ps1 - Inicia MultiAgentG con UI y agente autónomo
$ErrorActionPreference = "Continue"

$repoPath = "D:\MultiAgentG"
$controlFile = Join-Path $repoPath ".running"
cd $repoPath

# Crear archivo de control
"RUNNING" | Out-File -FilePath $controlFile -Force

Write-Host "=== Iniciando MultiAgentG ===" -ForegroundColor Cyan
Write-Host "1. Iniciando interfaz gráfica..." -ForegroundColor Green

# Iniciar UI en background
$uiProcess = Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$repoPath'; uv run mag server" -PassThru

Write-Host "2. Iniciando agente autónomo v2..." -ForegroundColor Green
$agentProcess = Start-Process python -ArgumentList "scripts/autonomous_agent_v2.py", "--loop", "--interval", "120", "--test-dir", "D:\test-web" -PassThru

Write-Host "=== MultiAgentG iniciado ===" -ForegroundColor Green
Write-Host "UI: http://127.0.0.1:8082" -ForegroundColor Yellow
Write-Host "Para detener: borra el archivo .running o presiona Ctrl+C" -ForegroundColor Yellow

# Monitorear archivo de control
try {
    while ($true) {
        # Verificar si el archivo de control fue borrado
        if (-not (Test-Path $controlFile)) {
            Write-Host "Archivo de control borrado, deteniendo..." -ForegroundColor Yellow
            break
        }

        # Verificar si los procesos siguen corriendo
        if ($uiProcess.HasExited) {
            Write-Host "UI cerrada, deteniendo agente..." -ForegroundColor Yellow
            break
        }
        if ($agentProcess.HasExited) {
            Write-Host "Agente detenido, deteniendo UI..." -ForegroundColor Yellow
            break
        }
        Start-Sleep -Seconds 1
    }
} finally {
    # Limpiar procesos y archivo al salir
    Write-Host "=== Deteniendo MultiAgentG ===" -ForegroundColor Cyan
    if (-not $uiProcess.HasExited) {
        Stop-Process -Id $uiProcess.Id -Force -ErrorAction SilentlyContinue
    }
    if (-not $agentProcess.HasExited) {
        Stop-Process -Id $agentProcess.Id -Force -ErrorAction SilentlyContinue
    }
    if (Test-Path $controlFile) {
        Remove-Item $controlFile -Force
    }
    Write-Host "MultiAgentG detenido" -ForegroundColor Green
}
