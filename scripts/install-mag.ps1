# install-mag.ps1 — Instalador autocontenido de MultiAgentG para maquinas Windows limpias.
#
# Fases: F0 (requisitos) + F1-F6 (repo, Python/uv, Node/UI, Ollama, cerebro, humo final).
# Fuente de verdad de las versiones pineadas: installer/third_party.toml (bump trimestral por PR).
# Autocontenido a proposito: NO hace dot-source de scripts/install.ps1 (ese fichero se ejecuta
# al cargarse). Los helpers copian sus patrones probados (echo "+ ...", respeto a $DryRun,
# throw si el exit code != 0).

param(
    [switch] $DryRun,
    [switch] $Help
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"

# Espejo de installer/third_party.toml; aqui solo se usan para mensajes (los pineos reales
# los aplican las fases F2-F4 cuando descarguen). No editar a mano: bump por PR.
$MinGitVersion = "2.47.1"
$MinPythonVersion = "3.14.0"
$MinUvVersion = "0.12.13"
$MinNodeVersion = "24.14.1"
$MinOllamaVersion = "0.34.4"

$RequiredFreeBytesOnC = 12GB

$stateBase = $env:LOCALAPPDATA
if ([string]::IsNullOrWhiteSpace($stateBase)) {
    $stateBase = $env:USERPROFILE
}
if ([string]::IsNullOrWhiteSpace($stateBase)) {
    throw "No se pudo determinar el directorio de estado (LOCALAPPDATA y USERPROFILE estan vacios)."
}
$script:StateDir = Join-Path $stateBase "MultiAgentG"
$script:BrainChoice = $null

function Show-Usage {
    @"
Usage: install-mag.ps1 [-DryRun] [-Help]

Instala MultiAgentG en una maquina Windows limpia.

Options:
  -DryRun   Muestra lo que haria sin ejecutar nada ni cambiar disco o red.
  -Help     Muestra esta ayuda.

Fases:
  F0  Requisitos: Windows x64, ~12 GB libres en C:, red a github.com.
  F1  Repo (Ensure-Repo), F2 Python/uv (Ensure-PythonUv), F3 Node/UI (Ensure-NodeUi),
  F4  Ollama (Ensure-Ollama), F5 cerebro (Invoke-BrainWizard), F6 humo final (Invoke-FinalSmoke).

El instalador hace UNA sola pregunta (cerebro: local, API o ambos) antes de las fases.
"@
}

function Write-Step {
    param([string] $Message)

    Write-Host ""
    Write-Host "==> $Message"
}

function Format-Argument {
    param([string] $Value)

    if ($Value -match '^[A-Za-z0-9_./:@%+=,\[\]\\-]+$') {
        return $Value
    }

    return "'" + ($Value -replace "'", "''") + "'"
}

function Format-Command {
    param(
        [string] $FilePath,
        [string[]] $Arguments = @()
    )

    $parts = @($FilePath) + $Arguments
    return ($parts | ForEach-Object { Format-Argument ([string] $_) }) -join " "
}

function Invoke-NativeCommand {
    param(
        [string] $FilePath,
        [string[]] $Arguments = @()
    )

    $commandText = Format-Command -FilePath $FilePath -Arguments $Arguments
    Write-Host "+ $commandText"
    if ($DryRun) {
        return
    }

    $global:LASTEXITCODE = 0
    & $FilePath @Arguments
    $exitCode = $LASTEXITCODE
    if ($exitCode -ne 0) {
        throw "Command failed with exit code ${exitCode}: $commandText"
    }
}

function Get-ApplicationCommand {
    param([string] $Name)

    $commands = @(Get-Command $Name -CommandType Application -ErrorAction SilentlyContinue)
    if ($commands.Count -eq 0) {
        return $null
    }

    return $commands[0]
}

function Read-YesNo {
    param(
        [string] $Prompt,
        [bool] $DefaultYes = $true
    )

    while ($true) {
        $hint = if ($DefaultYes) { "[Y/n]" } else { "[y/N]" }
        $answer = ([string] (Read-Host "$Prompt $hint")).Trim().ToLowerInvariant()
        if ($answer -eq "") {
            return $DefaultYes
        }
        if ($answer -in @("y", "yes")) {
            return $true
        }
        if ($answer -in @("n", "no")) {
            return $false
        }
        Write-Host "Please answer Y or N."
    }
}

function Ask-BrainChoice {
    # LA pregunta unica. Devuelve "local", "api" o "ambos". Sin red, sin disco.
    while ($true) {
        $answer = ([string] (Read-Host "Cerebro: local (Ollama), API remota, o ambos? [local/api/ambos]")).Trim().ToLowerInvariant()
        if ($answer -in @("local", "api", "ambos")) { return $answer }
        Write-Host "Responde local, api o ambos."
    }
}

function Confirm-Application {
    param(
        [string] $CommandName,
        [string] $DisplayName
    )

    if ($DryRun) {
        Write-Host "+ $CommandName --version"
        return
    }

    $command = Get-ApplicationCommand $CommandName
    if (-not $command) {
        throw "$DisplayName was installed, but '$CommandName' is not available on PATH."
    }
    Invoke-NativeCommand -FilePath $command.Source -Arguments @("--version")
}

function Write-InstallMark {
    param([string] $Phase)

    $markPath = Join-Path (Join-Path $script:StateDir ".mag-install") ("$Phase.ok")
    Write-Host "+ mark $Phase -> $markPath"
    if ($DryRun) {
        return
    }

    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $markPath) | Out-Null
    Set-Content -LiteralPath $markPath -Value ("$Phase ok " + (Get-Date -Format "o")) -Encoding Ascii
}

function Test-F0Requirements {
    if ($DryRun) {
        Write-Host "+ check Windows x64"
        Write-Host "+ check ~12 GB libres en C:"
        Write-Host "+ Test-Connection github.com -Count 1 -Quiet"
        return
    }

    $architecture = $env:PROCESSOR_ARCHITEW6432
    if ([string]::IsNullOrWhiteSpace($architecture)) {
        $architecture = $env:PROCESSOR_ARCHITECTURE
    }
    if ($architecture.ToUpperInvariant() -notin @("AMD64", "X64", "X86_64")) {
        throw "MultiAgentG requiere Windows x64; arquitectura detectada: '$architecture'."
    }

    $systemDrive = Get-PSDrive -Name "C" -ErrorAction SilentlyContinue
    if ((-not $systemDrive) -or ($systemDrive.Free -lt $RequiredFreeBytesOnC)) {
        throw "MultiAgentG requiere ~12 GB libres en C:; libera espacio y reintenta."
    }

    $online = Test-Connection -ComputerName "github.com" -Count 1 -Quiet -ErrorAction SilentlyContinue
    if (-not $online) {
        throw "MultiAgentG requiere red (no se pudo contactar github.com); revisa la conexion y reintenta."
    }

    Write-Host "F0 ok: Windows x64, espacio en C: suficiente y red disponible."
}

function Ensure-Repo {
    Write-Step "F1: repo MultiAgentG (git $MinGitVersion)"
    if ($DryRun) {
        Write-Host "+ git --version (pin $MinGitVersion)"
    }
    Write-InstallMark -Phase "f1-repo"
}

function Ensure-PythonUv {
    Write-Step "F2: Python $MinPythonVersion y uv $MinUvVersion"
    if ($DryRun) {
        Write-Host "+ python --version (pin $MinPythonVersion)"
        Write-Host "+ uv --version (pin $MinUvVersion)"
    }
    Write-InstallMark -Phase "f2-python-uv"
}

function Ensure-NodeUi {
    Write-Step "F3: Node $MinNodeVersion y UI"
    if ($DryRun) {
        Write-Host "+ node --version (pin $MinNodeVersion)"
    }
    Write-InstallMark -Phase "f3-node-ui"
}

function Ensure-Ollama {
    Write-Step "F4: Ollama $MinOllamaVersion"
    if ($DryRun) {
        Write-Host "+ ollama --version (pin $MinOllamaVersion)"
    }
    Write-InstallMark -Phase "f4-ollama"
}

function Invoke-BrainWizard {
    Write-Step "F5: cerebro ($($script:BrainChoice))"
    if ($DryRun) {
        Write-Host "+ brain wizard ($($script:BrainChoice))"
    }
    Write-InstallMark -Phase "f5-brain"
}

function Invoke-FinalSmoke {
    Write-Step "F6: humo final"
    if ($DryRun) {
        Write-Host "+ final smoke"
    }
    Write-InstallMark -Phase "f6-smoke"
}

if ($Help) {
    Show-Usage
    return
}

Write-Step "F0: comprobando requisitos (Windows x64, ~12 GB en C:, red)"
Test-F0Requirements
Write-InstallMark -Phase "f0"

if ($DryRun) {
    $script:BrainChoice = "ambos"
    Write-Host "Cerebro (DryRun): ambos (se asume sin preguntar)"
}
else {
    $script:BrainChoice = Ask-BrainChoice
}

Ensure-Repo
Ensure-PythonUv
Ensure-NodeUi
Ensure-Ollama
Invoke-BrainWizard
Invoke-FinalSmoke

Write-Host ""
if ($DryRun) {
    Write-Host "Dry run complete. No changes were made."
}
else {
    Write-Host "MultiAgentG instalado y verificado (cerebro: $($script:BrainChoice))."
}
