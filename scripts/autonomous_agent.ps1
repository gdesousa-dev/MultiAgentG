# autonomous_agent.ps1 — Wrapper PowerShell para autonomous_agent.py
# Uso:
#   .\scripts\autonomous_agent.ps1                # una vez
#   .\scripts\autonomous_agent.ps1 -Loop           # loop 30 min
#   .\scripts\autonomous_agent.ps1 -InstallTask    # instala tarea programada Windows

param(
    [switch]$Loop,
    [switch]$InstallTask,
    [int]$Interval = 1800,
    [string]$Repo = "."
)

$ErrorActionPreference = "Continue"

if ($InstallTask) {
    Write-Host "=== Instalando tarea programada MultiAgentG Autonomous ===" -ForegroundColor Cyan
    $repoPath = (Resolve-Path $Repo).Path
    $scriptPath = Join-Path $repoPath "scripts\autonomous_agent.ps1"
    $action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument "-ExecutionPolicy Bypass -File `"$scriptPath`" -Repo `"$repoPath`""
    $trigger = New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 30) -RepetitionDuration (New-TimeSpan -Days 365)
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
    $principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType S4U -RunLevel Highest

    try {
        Register-ScheduledTask -TaskName "MultiAgentG-Autonomous" -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force
        Write-Host "Tarea instalada: MultiAgentG-Autonomous cada 30 min" -ForegroundColor Green
        Write-Host "Ver con: Get-ScheduledTask -TaskName MultiAgentG-Autonomous"
        Write-Host "Ejecutar ahora: Start-ScheduledTask -TaskName MultiAgentG-Autonomous"
        Write-Host "Borrar: Unregister-ScheduledTask -TaskName MultiAgentG-Autonomous"
    } catch {
        Write-Host "Error instalando tarea (¿no eres admin?): $_" -ForegroundColor Red
        Write-Host "Alternativa: ejecuta en loop en una terminal aparte: .\scripts\autonomous_agent.ps1 -Loop"
    }
    exit 0
}

# Ejecutar agente Python
$repoPath = (Resolve-Path $Repo).Path
Write-Host "Repo: $repoPath" -ForegroundColor Green

if ($Loop) {
    Write-Host "Modo loop cada $Interval s — Ctrl+C para parar" -ForegroundColor Cyan
    & uv run python scripts/autonomous_agent.py --repo $repoPath --loop --interval $Interval
} else {
    & uv run python scripts/autonomous_agent.py --repo $repoPath --once
}
