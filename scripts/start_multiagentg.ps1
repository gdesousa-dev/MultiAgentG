# start_multiagentg.ps1 - Inicia MultiAgentG como producto completo
$ErrorActionPreference = "Continue"

$repoPath = "D:\MultiAgentG"
cd $repoPath

Write-Host "=== Iniciando MultiAgentG ===" -ForegroundColor Cyan
Write-Host "Iniciando componentes..." -ForegroundColor Green

# Iniciar agente en background
$agentProcess = Start-Process python -ArgumentList "scripts/autonomous_agent_v2.py", "--loop", "--interval", "120", "--test-dir", "D:\test-web" -PassThru

# Iniciar servidor UI en background
$uiProcess = Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$repoPath'; uv run mag server" -PassThru

Write-Host "Esperando que el servidor arranque..." -ForegroundColor Yellow
Start-Sleep -Seconds 3

# Abrir navegador automáticamente con la UI
$uiUrl = "http://127.0.0.1:8082"
Write-Host "Abriendo interfaz en navegador..." -ForegroundColor Green
Start-Process $uiUrl

Write-Host "=== MultiAgentG iniciado ===" -ForegroundColor Cyan
Write-Host "Interfaz: $uiUrl" -ForegroundColor Yellow
Write-Host "Presiona Ctrl+C aquí para detener todo" -ForegroundColor Yellow

# Monitorear procesos
try {
    while ($true) {
        # Verificar si el proceso UI sigue corriendo
        if ($uiProcess.HasExited) {
            Write-Host "Servidor UI cerrado" -ForegroundColor Yellow
            break
        }

        # Verificar si el servidor sigue respondiendo
        try {
            $response = Invoke-WebRequest -Uri "$uiUrl/health" -UseBasicParsing -TimeoutSec 2
        } catch {
            Write-Host "Servidor no responde, cerrando..." -ForegroundColor Yellow
            break
        }

        Start-Sleep -Seconds 2
    }
} finally {
    # Detener todo al salir
    Write-Host "=== Deteniendo MultiAgentG ===" -ForegroundColor Cyan
    if (-not $uiProcess.HasExited) {
        Stop-Process -Id $uiProcess.Id -Force -ErrorAction SilentlyContinue
    }
    if (-not $agentProcess.HasExited) {
        Stop-Process -Id $agentProcess.Id -Force -ErrorAction SilentlyContinue
        Write-Host "Agente detenido" -ForegroundColor Green
    }
    Write-Host "MultiAgentG detenido" -ForegroundColor Green
}
