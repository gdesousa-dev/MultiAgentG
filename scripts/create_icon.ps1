# create_icon.ps1 - Crea icono de acceso directo en escritorio
param(
    [switch]$DesktopToo
)

$ErrorActionPreference = "Continue"

Write-Host "=== Creando icono MultiAgentG ===" -ForegroundColor Cyan

$repoPath = (Resolve-Path "..").Path
$scriptPath = Join-Path $repoPath "scripts\autonomous_agent_v2.py"

# Crear acceso directo en carpeta actual
$shortcutPath = Join-Path $repoPath "MultiAgentG-Autonomous.lnk"
$wsh = New-Object -ComObject WScript.Shell
$shortcut = $wsh.CreateShortcut($shortcutPath)
$shortcut.TargetPath = "python.exe"
$shortcut.Arguments = "`"$scriptPath`" --loop --interval 120 --test-dir D:\test-web"
$shortcut.WorkingDirectory = $repoPath
$shortcut.Description = "MultiAgentG Agente Autónomo v2"
$shortcut.Save()

Write-Host "Icono creado: $shortcutPath" -ForegroundColor Green

if ($DesktopToo) {
    $desktopPath = [Environment]::GetFolderPath("Desktop")
    $desktopShortcut = Join-Path $desktopPath "MultiAgentG-Autonomous.lnk"
    Copy-Item $shortcutPath $desktopShortcut
    Write-Host "Icono copiado al escritorio: $desktopShortcut" -ForegroundColor Green
}

Write-Host "Para ejecutar agente manualmente: python scripts/autonomous_agent_v2.py --loop --interval 120 --test-dir D:\test-web" -ForegroundColor Yellow
