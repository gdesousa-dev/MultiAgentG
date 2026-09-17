# create_icon.ps1 - Crea icono de acceso directo en escritorio
param(
    [switch]$DesktopToo
)

$ErrorActionPreference = "Continue"

Write-Host "=== Creando icono MultiAgentG ===" -ForegroundColor Cyan

$repoPath = (Resolve-Path ".").Path
$scriptPath = Join-Path $repoPath "scripts\start_multiagentg.ps1"

# Crear script de inicio si no existe
$startScript = Join-Path $repoPath "scripts\start_multiagentg.ps1"
if (-not (Test-Path $startScript)) {
    @"
# start_multiagentg.ps1 - Inicia MultiAgentG con UI y agente autónomo
$ErrorActionPreference = "Continue"

cd $repoPath

Write-Host "=== Iniciando MultiAgentG ===" -ForegroundColor Cyan
Write-Host "1. Iniciando interfaz gráfica..." -ForegroundColor Green
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$repoPath'; uv run mag server"

Write-Host "2. Iniciando agente autónomo v2..." -ForegroundColor Green
python scripts/autonomous_agent_v2.py --loop --interval 120 --test-dir D:\test-web
"@ | Out-File -FilePath $startScript -Encoding utf8
    Write-Host "Script de inicio creado: $startScript" -ForegroundColor Green
}

# Crear acceso directo en carpeta actual
$shortcutPath = Join-Path $repoPath "MultiAgentG-Autonomous.lnk"
$wsh = New-Object -ComObject WScript.Shell
$shortcut = $wsh.CreateShortcut($shortcutPath)
$shortcut.TargetPath = "powershell.exe"
$shortcut.Arguments = "-ExecutionPolicy Bypass -File `"$startScript`""
$shortcut.WorkingDirectory = $repoPath
$shortcut.Description = "MultiAgentG - UI + Agente Autónomo"
$shortcut.Save()

Write-Host "Icono creado: $shortcutPath" -ForegroundColor Green

if ($DesktopToo) {
    $desktopPath = [Environment]::GetFolderPath("Desktop")
    $desktopShortcut = Join-Path $desktopPath "MultiAgentG-Autonomous.lnk"
    Copy-Item $shortcutPath $desktopShortcut
    Write-Host "Icono copiado al escritorio: $desktopShortcut" -ForegroundColor Green
}

Write-Host "Para ejecutar manualmente: python scripts/autonomous_agent_v2.py --loop --interval 120 --test-dir D:\test-web" -ForegroundColor Yellow
Write-Host "Para iniciar solo UI: uv run mag server" -ForegroundColor Yellow
