<#
.SYNOPSIS
  Instala y registra el runner propio de GitHub Actions (self-hosted) de este repo.

.DESCRIPTION
  Descarga la version FIJADA del runner, verifica su sha256 antes de tocar nada,
  lo registra con la etiqueta mag-ci y lo deja arrancando al iniciar sesion.

  El token de registro NO es un parametro (quedaria en el historial de la
  consola): se lee de la variable de entorno MAG_RUNNER_TOKEN. Se genera en
  Settings > Actions > Runners > New self-hosted runner, caduca a la hora y solo
  sirve una vez.

  Ejecutalo con un usuario local DEDICADO y sin permisos de administrador, nunca
  con el perfil donde vive el arbol de trabajo (ver docs/RUNNER.md).

.EXAMPLE
  $env:MAG_RUNNER_TOKEN = "<token de registro>"
  .\scripts\instalar-runner.ps1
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
    [switch] $Quitar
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

function Get-TokenDeRegistro {
    $token = $env:MAG_RUNNER_TOKEN
    if ([string]::IsNullOrWhiteSpace($token)) {
        throw "Falta la variable de entorno MAG_RUNNER_TOKEN (token de registro, valido una hora)."
    }
    return $token
}

if ($Servicio -and -not (Test-Administrador)) {
    throw "-Servicio instala un servicio de Windows y exige una consola de administrador."
}
if ((Test-Administrador) -and -not $Servicio) {
    Write-Warning "Estas en una consola elevada. El runner ejecuta codigo de los PR: usa un usuario sin administrador."
}

if ($Quitar) {
    $token = Get-TokenDeRegistro
    Push-Location -LiteralPath $Directorio
    try {
        & .\config.cmd remove --token $token
        if ($LASTEXITCODE -ne 0) { throw "config.cmd remove fallo con codigo $LASTEXITCODE" }
    }
    finally {
        Pop-Location
        Remove-Item Env:\MAG_RUNNER_TOKEN -ErrorAction SilentlyContinue
    }
    Unregister-ScheduledTask -TaskName "mag-runner" -Confirm:$false -ErrorAction SilentlyContinue
    Write-Host "Runner dado de baja."
    return
}

$token = Get-TokenDeRegistro

# Prerrequisitos que usan los workflows: avisa, no falla (uv y Python los instala el workflow).
foreach ($herramienta in @("git", "pwsh", "sh")) {
    if (-not (Get-Command $herramienta -ErrorAction SilentlyContinue)) {
        Write-Warning "No hay '$herramienta' en PATH: parte de las pruebas se saltara o fallara."
    }
}

if (-not (Test-Path -LiteralPath (Join-Path $Directorio "config.cmd"))) {
    New-Item -ItemType Directory -Force -Path $Directorio | Out-Null
    $zip = Join-Path ([IO.Path]::GetTempPath()) "actions-runner-$RunnerVersion.zip"
    Write-Host "Descargando el runner $RunnerVersion..."
    Invoke-WebRequest -Uri $RunnerUrl -OutFile $zip -UseBasicParsing
    $hash = (Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($hash -ne $RunnerSha256) {
        Remove-Item -LiteralPath $zip -Force
        throw "sha256 distinto del esperado: $hash (esperado $RunnerSha256). No se instala."
    }
    Expand-Archive -LiteralPath $zip -DestinationPath $Directorio -Force
    Remove-Item -LiteralPath $zip -Force
}

Set-EntornoDelRunner -Directorio $Directorio
Write-Host "Telemetria de PowerShell desactivada en $(Join-Path $Directorio '.env') (el runner la lee al arrancar: reinicialo si ya estaba en marcha)."

$argumentos = @(
    "--unattended", "--replace",
    "--url", $RepoUrl,
    "--token", $token,
    "--name", $Nombre,
    "--labels", "mag-ci",
    "--work", "_work"
)
if ($Efimero) { $argumentos += "--ephemeral" }
if ($Servicio) { $argumentos += "--runasservice" }

Push-Location -LiteralPath $Directorio
try {
    & .\config.cmd @argumentos
    if ($LASTEXITCODE -ne 0) { throw "config.cmd fallo con codigo $LASTEXITCODE" }
}
finally {
    Pop-Location
    Remove-Item Env:\MAG_RUNNER_TOKEN -ErrorAction SilentlyContinue
}

if (-not $Servicio) {
    $accion = New-ScheduledTaskAction -Execute (Join-Path $Directorio "run.cmd") -WorkingDirectory $Directorio
    $disparador = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
    $ajustes = New-ScheduledTaskSettingsSet -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) `
        -ExecutionTimeLimit ([TimeSpan]::Zero)
    Register-ScheduledTask -TaskName "mag-runner" -Action $accion -Trigger $disparador -Settings $ajustes `
        -Description "Runner propio de GitHub Actions (mag-ci)" -Force | Out-Null
    Write-Host "Tarea 'mag-runner' registrada: arranca al iniciar sesion. Para arrancarlo ahora: Start-ScheduledTask mag-runner"
}

Write-Host "Runner '$Nombre' registrado con la etiqueta mag-ci."
