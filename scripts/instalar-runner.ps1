<#
.SYNOPSIS
  Instala y registra el runner propio de GitHub Actions (self-hosted) de este repo.

.DESCRIPTION
  Descarga la version FIJADA del runner, verifica su sha256 antes de tocar nada,
  lo registra con la etiqueta mag-ci y lo deja arrancando al iniciar sesion.

  El token de registro NO es un parametro (quedaria en el historial de la
  consola): se lee de la variable de entorno MAG_RUNNER_TOKEN y llega a
  config.cmd por ACTIONS_RUNNER_INPUT_TOKEN, nunca como argumento (quedaria en la
  linea de ordenes del proceso, legible por otros procesos del usuario). Se
  genera en Settings > Actions > Runners > New self-hosted runner, o con
  `gh api -X POST repos/<o>/<r>/actions/runners/registration-token --jq .token`;
  caduca a la hora y solo sirve una vez.

  Ejecutalo con un usuario local DEDICADO y sin permisos de administrador, nunca
  con el perfil donde vive el arbol de trabajo (ver docs/guides/runner.md).

.EXAMPLE
  $env:MAG_RUNNER_TOKEN = "<token de registro>"
  .\scripts\instalar-runner.ps1

.EXAMPLE
  # Con un ZIP ya descargado (se comprueba el mismo sha256) y otra carpeta:
  .\scripts\instalar-runner.ps1 -Directorio D:\ci\runners\mag -Zip D:\ci\descargas\actions-runner-win-x64-2.337.0.zip
#>
[CmdletBinding()]
param(
    [string] $RepoUrl = "https://github.com/gdesousa-dev/MultiAgentG",
    [string] $Directorio = (Join-Path $env:USERPROFILE "actions-runner"),
    [string] $Nombre = "mag-ci-$($env:COMPUTERNAME)",
    # Un solo job y el runner se da de baja: el estado de un job no llega al siguiente.
    [switch] $Efimero,
    # Servicio de Windows en lugar de tarea al iniciar sesion. Exige administrador.
    [switch] $Servicio,
    # Da de baja el runner (usa un token de BAJA en MAG_RUNNER_TOKEN).
    [switch] $Quitar,
    # ZIP del runner ya descargado; se verifica con el mismo sha256 fijado.
    [string] $Zip,
    # Carpeta con `sh`, que la tarea antepone al PATH (los tests lo necesitan).
    # La de `pwsh` (WindowsApps del usuario) va tambien: ver P-104 en el PATH.
    [string] $GitBin = "C:\Program Files\Git\bin"
)

$ErrorActionPreference = "Stop"

# Version fijada y su sha256, publicado por GitHub en las notas de la release
# (https://github.com/actions/runner/releases/tag/v2.337.0). Para subir de
# version se cambian las dos lineas a la vez y se vuelve a comprobar el hash.
$RunnerVersion = "2.337.0"
$RunnerSha256 = "1150692afa94e71f872017e254ea55b6eece1eece3fe7e3a6d4c93d0a1b85cfc"
$RunnerUrl = "https://github.com/actions/runner/releases/download/v$RunnerVersion/actions-runner-win-x64-$RunnerVersion.zip"

function Test-Administrador {
    $identidad = [Security.Principal.WindowsIdentity]::GetCurrent()
    return ([Security.Principal.WindowsPrincipal] $identidad).IsInRole(
        [Security.Principal.WindowsBuiltInRole]::Administrator)
}

# Variables de entorno del runner. `Runner.Listener` lee `.env` (lineas CLAVE=VALOR)
# de la carpeta del runner al arrancar y cada job las hereda. PowerShell 7 manda
# telemetria salvo que POWERSHELL_TELEMETRY_OPTOUT valga 1 (P-074): el repo no
# lleva telemetria a terceros. Las demas lineas (proxy, etc.) se conservan y la
# clave no se duplica; sin BOM, porque el lector del runner no lo quita.
function Set-EntornoDelRunner {
    param([Parameter(Mandatory)] [string] $Directorio)
    $ruta = Join-Path $Directorio ".env"
    $clave = "POWERSHELL_TELEMETRY_OPTOUT"
    $lineas = @()
    if (Test-Path -LiteralPath $ruta) { $lineas = @(Get-Content -LiteralPath $ruta) }
    $lineas = @($lineas | Where-Object { $_ -notmatch "^\s*$clave=" }) + "$clave=1"
    [IO.File]::WriteAllLines($ruta, [string[]] $lineas, (New-Object Text.UTF8Encoding $false))
}

# El ZIP del runner, verificado: el indicado con -Zip o el descargado de la
# release fijada. Si el sha256 no coincide no se instala nada.
function Get-ZipDelRunner {
    param([string] $Zip)
    $propio = -not [string]::IsNullOrWhiteSpace($Zip)
    if ($propio) {
        $ruta = (Resolve-Path -LiteralPath $Zip).Path
    }
    else {
        $ruta = Join-Path ([IO.Path]::GetTempPath()) "actions-runner-$RunnerVersion.zip"
        Write-Host "Descargando el runner $RunnerVersion..."
        Invoke-WebRequest -Uri $RunnerUrl -OutFile $ruta -UseBasicParsing
    }
    $hash = (Get-FileHash -LiteralPath $ruta -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($hash -ne $RunnerSha256) {
        if (-not $propio) { Remove-Item -LiteralPath $ruta -Force }
        throw "sha256 distinto del esperado: $hash (esperado $RunnerSha256). No se instala."
    }
    return $ruta
}

function Get-TokenDeRegistro {
    $token = $env:MAG_RUNNER_TOKEN
    if ([string]::IsNullOrWhiteSpace($token)) {
        throw "Falta la variable de entorno MAG_RUNNER_TOKEN (token de registro, valido una hora)."
    }
    return $token
}

# Ghost state (P-107): several Runner.Listener.exe of THIS installation compete
# for the same runner session, so the runner stays busy on GitHub with no job
# running. Before registering, exactly one Listener of this install directory
# must stay. The Listener probe (scripts/runner-listeners.ps1) brings the
# functions that find and end the duplicates, selected by executable path and
# never by process name (this PC runs the runners of other projects); it is
# dot-sourced here and only its functions load.
function Sanitize-RunnerListeners {
    param([Parameter(Mandatory)] [string] $Directorio)
    $vacio = [pscustomobject]@{ Killed = @(); Failed = @(); Kept = $null; Undetermined = @() }
    $sonda = Join-Path $PSScriptRoot "runner-listeners.ps1"
    if (-not (Test-Path -LiteralPath $sonda)) {
        Write-Warning "The Listener probe ('$sonda') is missing: the duplicates of this installation are not cleaned before registering (P-107)."
        return $vacio
    }
    # The probe's own $Directorio parameter overwrites the local one when it is
    # dot-sourced: the value is kept under another name.
    $directorioDelRunner = $Directorio
    . $sonda
    return Stop-DuplicateListeners -Directorio $directorioDelRunner
}

if ($Servicio -and -not (Test-Administrador)) {
    throw "-Servicio instala un servicio de Windows y exige una consola de administrador."
}
if ((Test-Administrador) -and -not $Servicio) {
    Write-Warning "Estas en una consola elevada. El runner ejecuta codigo de los PR: usa un usuario sin administrador."
}

if ($Quitar) {
    $env:ACTIONS_RUNNER_INPUT_TOKEN = Get-TokenDeRegistro
    Push-Location -LiteralPath $Directorio
    try {
        & .\config.cmd remove
        if ($LASTEXITCODE -ne 0) { throw "config.cmd remove fallo con codigo $LASTEXITCODE" }
    }
    finally {
        Pop-Location
        Remove-Item Env:\ACTIONS_RUNNER_INPUT_TOKEN -ErrorAction SilentlyContinue
        Remove-Item Env:\MAG_RUNNER_TOKEN -ErrorAction SilentlyContinue
    }
    Unregister-ScheduledTask -TaskName "mag-runner" -Confirm:$false -ErrorAction SilentlyContinue
    Write-Host "Runner dado de baja."
    return
}

# Prerrequisitos que usan los workflows: avisa, no falla (uv y Python los instala el workflow).
if (-not (Test-Path -LiteralPath (Join-Path $GitBin "sh.exe"))) {
    Write-Warning "No hay sh.exe en '$GitBin' (-GitBin): sin sh parte de las pruebas fallara."
}
foreach ($herramienta in @("git", "pwsh")) {
    if (-not (Get-Command $herramienta -ErrorAction SilentlyContinue)) {
        Write-Warning "No hay '$herramienta' en PATH: parte de las pruebas se saltara o fallara."
    }
}

if (-not (Test-Path -LiteralPath (Join-Path $Directorio "config.cmd"))) {
    $zipVerificado = Get-ZipDelRunner -Zip $Zip
    New-Item -ItemType Directory -Force -Path $Directorio | Out-Null
    Expand-Archive -LiteralPath $zipVerificado -DestinationPath $Directorio -Force
    if ([string]::IsNullOrWhiteSpace($Zip)) { Remove-Item -LiteralPath $zipVerificado -Force }
}

Set-EntornoDelRunner -Directorio $Directorio
Write-Host "Telemetria de PowerShell desactivada en $(Join-Path $Directorio '.env') (el runner la lee al arrancar: reinicialo si ya estaba en marcha)."

# Before registering: leave a single Listener of this installation. Selected by
# path (install directory), never by process name. What cannot be ended is
# reported and the install goes on: it does not fail because of it (P-107).
$saneamiento = Sanitize-RunnerListeners -Directorio $Directorio
if ($null -ne $saneamiento.Kept) {
    Write-Host "Listener of this installation kept (pid $($saneamiento.Kept))."
}
if ($saneamiento.Killed.Count -gt 0) {
    Write-Host "Duplicate Listeners of this installation ended (pids $($saneamiento.Killed -join ', ')): the ghost state of P-107 leaves exactly one."
}
if ($saneamiento.Failed.Count -gt 0) {
    Write-Warning "The Listeners $($saneamiento.Failed -join ', ') of this installation could not be ended (another principal?): while they live the runner can stay busy with no job (P-107). End them from an elevated shell."
}
if ($saneamiento.Undetermined.Count -gt 0) {
    Write-Warning "The Listeners $($saneamiento.Undetermined -join ', ') could not be classified (their path is not readable from here): if they belong to this installation, end them from an elevated shell (P-107)."
}

$argumentos = @(
    "--unattended", "--replace",
    "--url", $RepoUrl,
    "--name", $Nombre,
    "--labels", "mag-ci",
    "--work", "_work"
)
if ($Efimero) { $argumentos += "--ephemeral" }
if ($Servicio) { $argumentos += "--runasservice" }

# `config.cmd` se niega a configurar un runner ya configurado y `--replace` no lo
# evita (P-098): con `.runner` presente se conserva el registro y solo se vuelve
# a registrar la tarea. Para volver a registrarlo de cero, `-Quitar` primero.
if (Test-Path -LiteralPath (Join-Path $Directorio ".runner")) {
    Write-Host "El runner ya está registrado en '$Directorio': se conserva. Para registrarlo de nuevo, usa -Quitar antes."
    Remove-Item Env:\MAG_RUNNER_TOKEN -ErrorAction SilentlyContinue
}
else {
    $token = Get-TokenDeRegistro
    $env:ACTIONS_RUNNER_INPUT_TOKEN = $token
    Push-Location -LiteralPath $Directorio
    try {
        & .\config.cmd @argumentos
        if ($LASTEXITCODE -ne 0) { throw "config.cmd fallo con codigo $LASTEXITCODE" }
    }
    finally {
        Pop-Location
        Remove-Item Env:\ACTIONS_RUNNER_INPUT_TOKEN -ErrorAction SilentlyContinue
        Remove-Item Env:\MAG_RUNNER_TOKEN -ErrorAction SilentlyContinue
    }
}

if (-not $Servicio) {
    # Git\bin se antepone en la propia tarea: en Windows el runner no lee `.path`
    # y aplica `.env` literal (una linea PATH= sustituiria el PATH entero). La
    # ventana va minimizada y no oculta: hay antivirus que deniegan las tareas
    # de inicio de sesion con -WindowStyle Hidden. Cerrarla mata el runner.
    # `pwsh` del usuario delante de `powershell` (P-104): la terminal del vendor
    # prueba los candidatos con 5 s cada uno y `powershell.exe` tarda mas que eso
    # con la maquina cargada (5,89 s medido el 2026-10-28 al 100% de CPU), asi que
    # sin `pwsh.exe` en el PATH la sonda agota los cuatro candidatos y falla con
    # "PowerShell is not available on this system". `pwsh` arranca en ~1,5 s.
    $pwsh = Join-Path $env:LOCALAPPDATA 'Microsoft\WindowsApps'
    $orden = "`$env:Path = '$GitBin;$pwsh;' + `$env:Path; & .\run.cmd"
    $accion = New-ScheduledTaskAction -Execute "powershell.exe" `
        -Argument "-NoProfile -WindowStyle Minimized -Command `"$orden`"" -WorkingDirectory $Directorio
    $disparador = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
    $principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited
    # Sin -AllowStartIfOnBatteries y -DontStopIfGoingOnBatteries la tarea no
    # arranca en batería y se para al desenchufar un portátil, a mitad de un job.
    $ajustes = New-ScheduledTaskSettingsSet -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) `
        -ExecutionTimeLimit ([TimeSpan]::Zero) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
    Register-ScheduledTask -TaskName "mag-runner" -Action $accion -Trigger $disparador -Principal $principal `
        -Settings $ajustes -Description "Runner propio de GitHub Actions (mag-ci)" -Force | Out-Null
    Write-Host "Tarea 'mag-runner' registrada: arranca al iniciar sesion. Para arrancarlo ahora: Start-ScheduledTask mag-runner"
}

Write-Host "Runner '$Nombre' registrado con la etiqueta mag-ci."
