# install-mag.ps1 — Instalador autocontenido de MultiAgentG para maquinas Windows limpias.
#
# Fases: F0 (requisitos) + F1-F8 (repo, Python/uv, sync, Node/UI, Ollama, cerebro, humo final, app desktop lista).
# Fuente de verdad de las versiones pineadas: installer/third_party.toml (bump trimestral por PR).
# The script is self-contained: it loads no other script. With -DryRun nothing on
# disk or network changes, and a program that fails stops the installation.

param(
    [switch] $DryRun,
    [switch] $Help,
    [switch] $Detallado,
    [string] $BrainChoicePref = "",
    [string] $AnswersFile = "",
    [string] $Phase = "",
    # P-084 (owner, 2026-11-07): "1" fija el opt-out, "0" no lo toca.
    # Vacío = se resuelve por respuestas del asistente o pregunta interactiva;
    # sin ninguno de los dos NO se modifica (ver Confirm-PowerShellTelemetry).
    [string] $PowerShellTelemetry = ""
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"

# Espejo de installer/third_party.toml: las versiones solo se usan para mensajes;
# las URLs + sha256 las consumen las fases F1-F2 al descargar (verifican el hash
# ANTES de usar el artefacto; espejo caido o hash distinto = siguiente URL).
# No editar a mano: bump por PR junto con installer/third_party.toml.
# Regla (P-029 a): cada url lleva la version pineada y ninguna apunta a "latest".
$MinGitVersion = "2.47.1"
$MinPythonVersion = "3.14.0"
$MinUvVersion = "0.12.13"
$MinNodeVersion = "24.14.1"
$MinOllamaVersion = "0.34.4"

$GitWingetId = "Git.Git"
$GitInstallerUrls = @(
    "https://github.com/git-for-windows/git/releases/download/v2.47.1.windows.1/Git-2.47.1-64-bit.exe",
    "https://npmmirror.com/mirrors/git-for-windows/v2.47.1.windows.1/Git-2.47.1-64-bit.exe"
)
$GitInstallerSha256 = "25527923debc06515b3016f2d6bca0820656e8281a23be2f43bfb658bd5dda70"

$UvInstallerUrls = @(
    "https://github.com/astral-sh/uv/releases/download/0.12.13/uv-installer.ps1",
    "https://astral.sh/uv/0.12.13/install.ps1"
)
$UvInstallerSha256 = "6a749fe05b2617ede62127832d6f4c37e7b406740c7bc0dc62fe77f5e5ebdb20"

# Pins espejados para las fases siguientes (los consume Task 4; F2 resuelve Python
# via `uv python install`, el exe queda como pin espejado fijado por el test).
$PythonInstallerUrls = @(
    "https://www.python.org/ftp/python/3.14.0/python-3.14.0-amd64.exe",
    "https://mirrors.tuna.tsinghua.edu.cn/python/3.14.0/python-3.14.0-amd64.exe"
)
$PythonInstallerSha256 = "52ceb249f65009d936e6504f97cce42870c11358cb6e48825e893f54e11620aa"

$NodeInstallerUrls = @(
    "https://nodejs.org/dist/v24.14.1/node-v24.14.1-x64.msi",
    "https://npmmirror.com/mirrors/node/v24.14.1/node-v24.14.1-x64.msi"
)
$NodeInstallerSha256 = "fd8ba3e8262738959cad50e6f6e71d689eab7dd09fc7231b51d78abe7852d4ec"

$OllamaInstallerUrls = @(
    "https://github.com/ollama/ollama/releases/download/v0.34.4/OllamaSetup.exe"
)
$OllamaInstallerSha256 = "4a6514323eb8c131f6c8bb651b4fe2edf5f1525f4fd8b84315ba20f1af3e210f"

$MagRepoUrl = "https://github.com/gdesousa-dev/MultiAgentG.git"
# Lo que se instala: el setup lo fija a un commit o etiqueta con MAG_RELEASE_REF
# (P-029); sin él, una instalación a mano sigue la rama principal.
$MagReleaseRef = $env:MAG_RELEASE_REF
if ([string]::IsNullOrWhiteSpace($MagReleaseRef)) { $MagReleaseRef = "main" }
# Lo escribe F1 en la carpeta que crea: solo una carpeta con esta marca es del
# instalador y solo esa borra el desinstalador (P-036).
$MarcaDeCarpetaPropia = ".mag-instalado-por-el-setup"

$RequiredFreeBytesOnC = 12GB

# Perfil destino: el usuario real (F0 lo refina si hay elevación).
$script:PerfilDestino = $env:USERPROFILE

# Estado: el mismo directorio que `mag` resuelve por defecto (~/.multiagentg),
# para que brains.toml y .env caigan donde el producto los busca.
$stateBase = $env:USERPROFILE
if ([string]::IsNullOrWhiteSpace($stateBase)) {
    $stateBase = $env:LOCALAPPDATA
}
if ([string]::IsNullOrWhiteSpace($stateBase)) {
    throw "No se pudo determinar el directorio de estado (USERPROFILE y LOCALAPPDATA estan vacios)."
}
$script:StateDir = Join-Path $stateBase ".multiagentg"
$script:BrainChoice = $null
$script:Answers = @{}
# P-084: $null = sin respuesta, que NO es un "no": es "no se toca la variable".
# Se inicializa aquí porque -DryRun no pasa por el bloque que la resuelve y
# Set-StrictMode exige que exista antes de que la lea Invoke-Fase.
$script:TelemetryAnswer = $null
$script:ProgressTotal = 8
$script:ProgressCurrent = 0
# DryRun es modo técnico: muestra todo como -Detallado.
if ($DryRun) {
    $Detallado = $true
}

function Write-InstallProgress {
    param([string] $Message)

    $script:ProgressCurrent++
    $percentComplete = [math]::Round(($script:ProgressCurrent / $script:ProgressTotal) * 100)
    Write-Progress -Activity "Instalando MultiAgentG" -Status $Message -PercentComplete $percentComplete
}

# Checkout del repo en la maquina destino (F1 lo clona; F3 y F4 trabajan en el).
$checkoutBase = $env:USERPROFILE
if ([string]::IsNullOrWhiteSpace($checkoutBase)) {
    $checkoutBase = $stateBase
}
$script:RepoDir = Join-Path $checkoutBase "MultiAgentG"

# Piezas sin red (setup.exe monolito): MAG_OFFLINE_DEPS con los instaladores
# ya descargados evita cualquier descarga de programas. Si la carpeta no
# existe, se descarga de la red como siempre; si existe, es estricta: pieza
# que falte o con sha256 distinto = throw honesto, nada de red a escondidas.
$script:OfflineDepsDir = $env:MAG_OFFLINE_DEPS
$script:OfflineEstricto = (-not [string]::IsNullOrWhiteSpace($script:OfflineDepsDir)) -and (Test-Path -LiteralPath $script:OfflineDepsDir)
if ((-not [string]::IsNullOrWhiteSpace($script:OfflineDepsDir)) -and (-not $script:OfflineEstricto) -and (-not $DryRun)) {
    Write-Host "Aviso: MAG_OFFLINE_DEPS apunta a '$($script:OfflineDepsDir)' que no existe; se descargara de la red."
}

function Show-Usage {
    @"
Usage: install-mag.ps1 [-DryRun] [-Help]

Instala MultiAgentG en una maquina Windows limpia.

Options:
  -DryRun   Muestra lo que haria sin ejecutar nada ni cambiar disco o red.
  -Help     Muestra esta ayuda.

Fases:
  F0  Requisitos: Windows x64, ~12 GB libres en C:, red a github.com.
  F1  Repo (Ensure-Repo), F2 Python/uv (Ensure-PythonUv), F3 sync (Invoke-UvSync),
  F4  Node/UI (Ensure-NodeUi), F5 Ollama (Ensure-Ollama), F6 cerebro (Invoke-BrainWizard),
  F7  humo final (Invoke-FinalSmoke), F8 app desktop (Install-DesktopApp).
  -Phase F0..F8 ejecuta una sola fase (el instalador online lanza una por
  entrada [Run], cada una con su mensaje en la GUI; sin -Phase corre todo).

El instalador hace UNA sola pregunta (cerebro: local, API o ambos) antes de las fases.
"@
}

function Write-Step {
    param([string] $Message)

    # A blank line and a colour set each step apart from what programs print.
    Write-Host ""
    Write-Host "== $Message ==" -ForegroundColor Cyan

    # The setup window reads the step in progress from this file.
    if ([string]::IsNullOrWhiteSpace($env:MAG_STATUS_FILE)) {
        return
    }
    try {
        [IO.File]::WriteAllText($env:MAG_STATUS_FILE, $Message, (New-Object Text.UTF8Encoding $false))
    }
    catch {
        Write-Detalle "No se pudo anotar el paso en MAG_STATUS_FILE: $($_.Exception.Message)"
    }
}

function Write-Detalle {
    param([string] $Message)

    if ($Detallado) {
        Write-Host $Message
    }
}

function Format-Argument {
    param([string] $Value)

    # Letters, digits and the punctuation of paths and options mean nothing
    # special to PowerShell. Anything else goes in single quotes, where only a
    # quote (straight or typographic) has to be doubled.
    if ($Value -match '\A[\p{L}\p{Nd}_.:=+~/\\-]+\z') {
        return $Value
    }
    return "'" + ($Value -replace '[\u0027\u2018-\u201B]', '$0$0') + "'"
}

function Format-Command {
    param(
        [string] $FilePath,
        [string[]] $Arguments = @()
    )

    $words = @($FilePath) + @($Arguments)
    return @($words | ForEach-Object { Format-Argument $_ }) -join " "
}

function Invoke-NativeCommand {
    param(
        [string] $FilePath,
        [string[]] $Arguments = @()
    )

    $commandLine = Format-Command -FilePath $FilePath -Arguments $Arguments
    Write-Detalle "+ $commandLine"
    if ($DryRun) {
        return
    }

    # Whatever sets no exit code must not inherit the previous one.
    $global:LASTEXITCODE = 0
    # Not captured: what the program says belongs to the caller and the log.
    & $FilePath @Arguments
    if ($global:LASTEXITCODE -ne 0) {
        throw "El programa terminó con error (exit $($global:LASTEXITCODE)): $commandLine"
    }
}

function Get-MagExe {
    # El `mag` del programa instalado: el del PATH o el del venv del checkout
    # (F3 lo deja ahí). Sin él no hay nada que ejecutar.
    $magCommand = Get-ApplicationCommand "mag"
    if ($magCommand) {
        return $magCommand.Source
    }
    $venvMag = Join-Path $script:RepoDir ".venv\Scripts\mag.exe"
    if (Test-Path -LiteralPath $venvMag) {
        return $venvMag
    }
    throw "No se encontro 'mag' en PATH ni en el venv del checkout; completa F3 (Invoke-UvSync) antes."
}

function Invoke-MagService {
    # `mag service <orden>` sobre una carpeta de estado: su codigo y lo que dijo.
    # Windows PowerShell 5.1 convierte el stderr redirigido en un error, y con
    # "Stop" eso abortaria la fase: aqui manda el codigo de salida.
    param([string] $MagPath, [string] $Carpeta, [string] $Orden)

    $previousPreference = $ErrorActionPreference
    $previousHome = $env:MULTIAGENTG_HOME
    try {
        $env:MULTIAGENTG_HOME = $Carpeta
        $ErrorActionPreference = "Continue"
        $global:LASTEXITCODE = 0
        $lineas = @(& $MagPath service $Orden 2>&1 | ForEach-Object { "$_".Trim() })
        return @{ Codigo = $LASTEXITCODE; Texto = ($lineas -join " ").Trim() }
    }
    finally {
        $ErrorActionPreference = $previousPreference
        $env:MULTIAGENTG_HOME = $previousHome
    }
}

function Stop-ServicioDeMag {
    # El servicio de segundo plano (`mag service`) ejecuta el programa que F1 y F3
    # van a cambiar y ocupa la carpeta de estado en la que F7 lo prueba: se para
    # antes de tocar nada, o no se toca nada. Solo se para el servicio; un
    # servidor que abrio el usuario (la ventana, `mag server`) lo cierra el.
    if ($DryRun) {
        Write-Host "+ mag service status (y mag service stop si esta en marcha)"
        return
    }
    # Primero el programa que se va a actualizar; si no, el que haya en el PATH.
    $magPath = Join-Path $script:RepoDir ".venv\Scripts\mag.exe"
    if (-not (Test-Path -LiteralPath $magPath)) {
        $magCommand = Get-ApplicationCommand "mag"
        if (-not $magCommand) {
            return
        }
        $magPath = $magCommand.Source
    }
    $carpetas = @($script:StateDir)
    if ((-not [string]::IsNullOrWhiteSpace($env:MULTIAGENTG_HOME)) -and ($env:MULTIAGENTG_HOME -ne $script:StateDir)) {
        $carpetas += $env:MULTIAGENTG_HOME
    }
    foreach ($carpeta in $carpetas) {
        $estado = Invoke-MagService -MagPath $magPath -Carpeta $carpeta -Orden "status"
        if ($estado.Codigo -eq 2) {
            return # Una version anterior a `mag service`: no hay servicio.
        }
        if (($estado.Codigo -ne 0) -and ($estado.Texto -notmatch "error: ")) {
            Write-Warning "El programa instalado no contesta si hay un servicio en marcha; se sigue para repararlo."
            return
        }
        if ($estado.Codigo -ne 0) {
            throw "No se pudo saber si el servicio de MultiAgentG esta en marcha, y no se ha cambiado nada: $($estado.Texto)"
        }
        if ($estado.Texto -eq "unmanaged") {
            throw "MultiAgentG esta abierto (la ventana o 'mag server') y no se ha cambiado nada: cierralo y vuelve a instalar."
        }
        if ($estado.Texto -eq "stopped") {
            continue
        }
        Write-Host "El servicio de MultiAgentG esta en marcha: se para para actualizar el programa."
        $parada = Invoke-MagService -MagPath $magPath -Carpeta $carpeta -Orden "stop"
        if ($parada.Codigo -ne 0) {
            throw "El servicio de MultiAgentG no se pudo parar, y no se ha cambiado nada: $($parada.Texto)"
        }
        Write-Host "Servicio parado. Al terminar, arrancalo de nuevo con 'mag service start'."
    }
}

function Get-ApplicationCommand {
    param([string] $Name)

    # Asking for applications only keeps aliases and functions of the same name
    # out; of several on the PATH, the first is the one a console would run.
    $found = @(Get-Command -Name $Name -CommandType Application -ErrorAction Ignore)
    if ($found.Count -eq 0) {
        return $null
    }
    return $found[0]
}

function Read-YesNo {
    param(
        [string] $Prompt,
        [bool] $DefaultYes = $true
    )

    # The capital letter is what an empty answer means.
    $hint = if ($DefaultYes) { "[Y/n]" } else { "[y/N]" }
    while ($true) {
        $reply = ([string] (Read-Host "$Prompt $hint")).Trim()
        if ($reply -eq "") { return $DefaultYes }
        if ($reply -in @("y", "yes")) { return $true }
        if ($reply -in @("n", "no")) { return $false }
        Write-Host "Responde y (sí) o n (no), o pulsa Intro para la opción en mayúscula."
    }
}

function Confirm-PowerShellTelemetry {
    # P-084 (owner, 2026-11-07): PowerShell 7 sigue enviando telemetría. Se
    # ofrece el opt-out gratuito — POWERSHELL_TELEMETRY_OPTOUT=1 en el ámbito
    # User — pero NUNCA se impone: es una variable persistente del usuario, así
    # que sin una respuesta afirmativa no se toca. Puede aparecer recomendada,
    # no puede aparecer dada por hecha.
    #
    # Idempotente a propósito: reanudar la instalación no vuelve a preguntar si
    # la variable ya está en 1 (cada fase del instalador online es un proceso
    # nuevo y F0 se recorre al reanudar).
    #
    # Reutiliza Read-YesNo en vez de sumar otra pregunta propia: el instalador
    # tiene UNA sola pregunta esencial (el cerebro) y las pruebas de
    # tests/scripts/test_install_mag.py lo comprueban contando las llamadas a la
    # lectura interactiva, comentarios incluidos, así que ni la nombro aquí.
    param([string] $Answer = "")

    $yaPuesto = [Environment]::GetEnvironmentVariable("POWERSHELL_TELEMETRY_OPTOUT", "User")
    if ($yaPuesto -eq "1") {
        Write-Host "Telemetría de PowerShell: POWERSHELL_TELEMETRY_OPTOUT ya está en 1 (no se pregunta otra vez)."
        return
    }

    if ($DryRun) {
        Write-Host "+ [Environment]::SetEnvironmentVariable('POWERSHELL_TELEMETRY_OPTOUT','1','User') (si aceptas)"
        return
    }

    $respuesta = Test-Sino -Value $Answer
    if ($null -eq $respuesta) {
        if (-not (Test-Interactivo)) {
            Write-Host "Telemetría de PowerShell: sin respuesta ni terminal no se modifica tu variable (puedes fijarla luego con POWERSHELL_TELEMETRY_OPTOUT=1)."
            return
        }
        $respuesta = Read-YesNo -Prompt "PowerShell 7 envía datos de uso a Microsoft. ¿Fijar POWERSHELL_TELEMETRY_OPTOUT=1 en tus variables de usuario? Es una variable persistente tuya: la verás con [Environment]::GetEnvironmentVariable('POWERSHELL_TELEMETRY_OPTOUT','User')" -DefaultYes $true
    }

    if ($respuesta) {
        [Environment]::SetEnvironmentVariable("POWERSHELL_TELEMETRY_OPTOUT", "1", "User")
        Write-Host "Telemetría de PowerShell: POWERSHELL_TELEMETRY_OPTOUT=1 fijada en tus variables de usuario."
    }
    else {
        Write-Host "Telemetría de PowerShell: no se toca nada."
    }
}

function Test-Sino {
    # Traduce la respuesta del asistente gráfico (nombre=valor por línea) a
    # booleano. Devuelve $null si el valor no es un sí/no reconocible: el que
    # llama decide qué hacer con el silencio.
    param([string] $Value)

    if ([string]::IsNullOrWhiteSpace($Value)) { return $null }
    switch ($Value.Trim().ToLowerInvariant()) {
        { $_ -in @("1", "y", "yes", "si", "sí", "true") } { return $true }
        { $_ -in @("0", "n", "no", "false") } { return $false }
        default { return $null }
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

function Read-AnswersFile {
    # Respuestas del asistente gráfico (nombre=valor por línea). Cada fase es
    # un proceso distinto y F5 y F6 las necesitan, así que leerlas NO las borra:
    # Remove-AnswersFile las quita tras F6, el último consumidor de la clave.
    # Sin fichero, @{ vacía }.
    param([string] $Path)
    $respuestas = @{}
    if ([string]::IsNullOrWhiteSpace($Path) -or -not (Test-Path -LiteralPath $Path)) {
        return $respuestas
    }
    foreach ($line in (Get-Content -LiteralPath $Path)) {
        $pos = $line.IndexOf("=")
        if ($pos -gt 0) {
            $respuestas[$line.Substring(0, $pos).Trim()] = $line.Substring($pos + 1)
        }
    }
    return $respuestas
}

function Remove-AnswersFile {
    param([string] $Path)
    if ([string]::IsNullOrWhiteSpace($Path)) {
        return
    }
    Remove-Item -LiteralPath $Path -Force -ErrorAction SilentlyContinue
}

function Remove-LegacyBrainSecrets {
    # P-030: las instalaciones anteriores (antes de que la clave fuera al almacen
    # protegido con `mag secreto guardar`) la dejaban en dos sitios que el
    # instalador gestionaba y que ya no se usan: el `.env` en claro de la carpeta
    # de estado, y las variables MAG_BRAIN_* fijadas con setx en el entorno de
    # usuario (sobrevivian hasta a la desinstalacion). La clave nueva vive en el
    # almacen protegido, asi que estos restos se quitan. Solo lo del instalador:
    # variables de USUARIO que empiecen por MAG_BRAIN_, nunca las de maquina ni
    # las de proceso, y nunca una variable ajena. Solo se llama con la clave
    # nueva ya guardada: si F6 falla antes, la clave vieja puede ser la unica
    # copia que queda y no se toca (ver Invoke-BrainWizard).
    if ($DryRun) {
        Write-Host "+ quitar el .env en claro y las variables MAG_BRAIN_* de usuario de instalaciones anteriores (la clave vive protegida)"
        return
    }
    $carpetas = @($script:StateDir)
    if (-not [string]::IsNullOrWhiteSpace($env:LOCALAPPDATA)) {
        # Instalaciones de antes del 2026-09-30: el estado caia en LOCALAPPDATA.
        $carpetas += (Join-Path $env:LOCALAPPDATA "MultiAgentG")
    }
    foreach ($carpeta in $carpetas) {
        $envPath = Join-Path $carpeta ".env"
        if (Test-Path -LiteralPath $envPath) {
            Remove-Item -LiteralPath $envPath -Force
            Write-Host "Quitado el .env en claro de $(Format-Argument $envPath): la clave vive en el almacen protegido."
        }
    }
    if ($env:OS -ne "Windows_NT") {
        return
    }
    $deUsuario = [Environment]::GetEnvironmentVariables("User")
    $nombres = @($deUsuario.Keys | Where-Object { $_ -like "MAG_BRAIN_*" })
    foreach ($nombre in $nombres) {
        # $null como valor borra la variable del usuario.
        [Environment]::SetEnvironmentVariable($nombre, $null, "User")
        Write-Host "Quitada la variable de usuario ${nombre}: la clave vive en el almacen protegido."
    }
}

function Test-Interactivo {
    try {
        return [Environment]::UserInteractive -and -not [Console]::IsInputRedirected
    }
    catch {
        return $false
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

    $application = Get-ApplicationCommand $CommandName
    if (-not $application) {
        # Just installed: its folder may so far be only in the registry's PATH.
        Update-PathDesdeElRegistro
        $application = Get-ApplicationCommand $CommandName
    }
    if (-not $application) {
        throw "$DisplayName se instaló, pero '$CommandName' no está en el PATH. Abre una terminal nueva y repite la instalación."
    }
    Invoke-NativeCommand -FilePath $application.Source -Arguments @("--version")
}

function Update-PathDesdeElRegistro {
    # Git, Node, uv y Ollama añaden su carpeta al PATH del registro al instalarse,
    # pero este proceso sigue con el PATH que tenía al nacer, y las fases que lanza
    # el setup heredan el entorno del propio setup, no el del registro: sin esto
    # el programa recién instalado «no está en el PATH» y la fase falla en un
    # equipo limpio (P-025). Solo añade lo que falta, al final: lo que ya había
    # no se quita ni se reordena. Fuera de Windows no hay registro: no hace nada.
    param(
        [string] $Maquina,
        [string] $Usuario
    )

    # Sin parametros se lee el registro. (Un [string] con valor por defecto
    # `$null` pasa a ser "", por eso se mira lo que se pasó, no el valor.)
    if (-not ($PSBoundParameters.ContainsKey("Maquina") -or $PSBoundParameters.ContainsKey("Usuario"))) {
        if ($env:OS -ne "Windows_NT") {
            return
        }
        $Maquina = [Environment]::GetEnvironmentVariable("Path", "Machine")
        $Usuario = [Environment]::GetEnvironmentVariable("Path", "User")
    }
    $actuales = @(([string] $env:Path) -split ";" | Where-Object { $_ -ne "" })
    $conocidas = @($actuales | ForEach-Object { $_.TrimEnd("\", "/").ToLowerInvariant() })
    $nuevas = @()
    foreach ($lista in @($Maquina, $Usuario)) {
        foreach ($ruta in (([string] $lista) -split ";")) {
            $ruta = [Environment]::ExpandEnvironmentVariables($ruta.Trim())
            $clave = $ruta.TrimEnd("\", "/").ToLowerInvariant()
            if (($clave -ne "") -and ($conocidas -notcontains $clave)) {
                $nuevas += $ruta
                $conocidas += $clave
            }
        }
    }
    if ($nuevas.Count -gt 0) {
        $env:Path = (($actuales + $nuevas) -join ";")
    }
}

function Write-InstallMark {
    param([string] $Phase)

    $markPath = Join-Path (Join-Path $script:StateDir ".mag-install") ("$Phase.ok")
    Write-Detalle "+ mark $Phase -> $markPath"
    if ($DryRun) {
        return
    }

    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $markPath) | Out-Null
    Set-Content -LiteralPath $markPath -Value ("$Phase ok " + (Get-Date -Format "o")) -Encoding Ascii
}

function Clear-InstallMarks {
    # Cada instalación empieza sin marcas (P-036). El setup solo lanza una fase
    # si la anterior dejó la suya; con marcas de una instalación anterior, tras un
    # fallo en F4 la F5 seguía corriendo porque su predecesora «ya estaba hecha».
    # Reanudar es volver a lanzar el setup: las fases ya hechas son rápidas.
    $carpeta = Join-Path $script:StateDir ".mag-install"
    if ($DryRun) {
        Write-Host "+ borrar las marcas de fases de $(Format-Argument $carpeta)"
        return
    }
    if (Test-Path -LiteralPath $carpeta) {
        Get-ChildItem -LiteralPath $carpeta -Filter "*.ok" -File | ForEach-Object {
            Remove-Item -LiteralPath $_.FullName -Force
        }
    }
}

function Sync-AccesosAlPerfilReal {
    # Instalación elevada: Inno dejó los accesos en el perfil del admin.
    # Se replican al usuario real (solo los nuestros, *.lnk MultiAgentG*).
    if ($script:PerfilDestino -eq $env:USERPROFILE) {
        return
    }
    $origenes = @(
        (Join-Path ([Environment]::GetFolderPath("Desktop")) "MultiAgentG*.lnk"),
        (Join-Path ([Environment]::GetFolderPath("Programs")) "MultiAgentG")
    )
    $destinos = @(
        (Join-Path $script:PerfilDestino "Desktop"),
        (Join-Path $script:PerfilDestino "AppData\Roaming\Microsoft\Windows\Start Menu\Programs")
    )
    for ($i = 0; $i -lt $origenes.Count; $i++) {
        try {
            $ficheros = @(Get-ChildItem -LiteralPath (Split-Path $origenes[$i]) -Filter (Split-Path -Leaf $origenes[$i]) -ErrorAction Stop)
        }
        catch {
            continue
        }
        if ($ficheros.Count -eq 0) {
            continue
        }
        New-Item -ItemType Directory -Force -Path $destinos[$i] | Out-Null
        foreach ($f in $ficheros) {
            Copy-Item -LiteralPath $f.FullName -Destination $destinos[$i] -Force -ErrorAction SilentlyContinue
        }
    }
    Write-Host "Accesos replicados al perfil real."
}

function Test-F0Requirements {
    if ($DryRun) {
        Write-Host "+ check Windows x64"
        Write-Host "+ check ~12 GB libres en C:"
        Write-Host "+ conexion TCP a github.com:443"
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

    # A connection to the port git uses, not a ping: many networks drop ping.
    $online = $false
    $tcp = New-Object Net.Sockets.TcpClient
    try { $online = $tcp.ConnectAsync("github.com", 443).Wait(10000) -and $tcp.Connected }
    catch { $online = $false }
    finally { $tcp.Close() }
    if (-not $online) {
        throw "MultiAgentG requiere red (no se pudo contactar github.com); revisa la conexion y reintenta."
    }

    $esAdmin = ([Security.Principal.WindowsPrincipal] [Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
    $script:PerfilDestino = $env:USERPROFILE
    if ($esAdmin) {
        # Elevado o no, todo cae en el usuario real de la consola: así los
        # accesos encuentran mag.exe se instale como se instale.
        try {
            $consola = (Get-CimInstance -ClassName Win32_ComputerSystem -ErrorAction Stop).UserName
        }
        catch {
            $consola = ""
        }
        if (-not [string]::IsNullOrWhiteSpace($consola)) {
            try {
                $sid = (New-Object System.Security.Principal.NTAccount($consola)).Translate([System.Security.Principal.SecurityIdentifier]).Value
                $ruta = (Get-ItemProperty -LiteralPath ("HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\ProfileList\" + $sid) -ErrorAction Stop)."ProfileImagePath"
                if (-not [string]::IsNullOrWhiteSpace($ruta) -and (Test-Path -LiteralPath $ruta)) {
                    $script:PerfilDestino = $ruta
                    Write-Host "Instalación elevada: se usa el perfil real ($ruta)."
                }
            }
            catch {
                Write-Host "No se pudo resolver el usuario de consola; se usa el perfil actual."
            }
        }
    }

    Write-Host "Listo: el equipo sirve para instalar."
}

function Save-VerifiedFile {
    # Tries the mirrors in order and keeps a download only if its SHA-256
    # matches; a failed one leads to the next, and when all have failed the
    # error names the piece. A dry run only prints.
    param(
        [string] $Piece,
        [string[]] $Urls,
        [string] $Sha256,
        [string] $Destination
    )

    $offline = Find-OfflinePiece -Piece $Piece -Urls $Urls -Sha256 $Sha256
    if ($DryRun) {
        if (-not $offline) {
            if ($script:OfflineEstricto) {
                Write-Host "+ throw offline: falta '$Piece' verificado (modo estricto, sin red)"
            }
            else {
                foreach ($url in $Urls) {
                    Write-Host "+ download $Piece from $url (verifica sha256 del manifiesto)"
                }
            }
        }
        Write-Host "+ save verified $Piece -> $(Format-Argument $Destination)"
        return
    }
    if ($offline) {
        Copy-Item -LiteralPath $offline -Destination $Destination -Force -ErrorAction Stop
        Write-Host "Verified $Piece sha256 offline."
        return
    }
    if ($script:OfflineEstricto) {
        throw "Modo offline (MAG_OFFLINE_DEPS='$($script:OfflineDepsDir)'): falta la pieza '$Piece' verificada; sin red no se puede seguir."
    }

    $lastError = $null
    foreach ($url in $Urls) {
        try {
            Write-Host "+ irm $url -OutFile $(Format-Argument $Destination)"
            Invoke-WebRequest -Uri $url -OutFile $Destination -UseBasicParsing -ErrorAction Stop
            $downloaded = Get-Item -LiteralPath $Destination -ErrorAction Stop
            if ($downloaded.Length -eq 0) {
                throw "La descarga de '$Piece' desde '$url' esta vacia."
            }
            $actualHash = (Get-FileHash -LiteralPath $Destination -Algorithm SHA256 -ErrorAction Stop).Hash
            if ($actualHash -ne $Sha256) {
                throw "La descarga de '$Piece' desde '$url' no coincide con el sha256 del manifiesto."
            }
            Write-Host "Verified $Piece sha256 from $url."
            return
        }
        catch {
            $lastError = $_
            Write-Host "Origen descartado para '$Piece': $url ($($_.Exception.Message))"
            if (Test-Path -LiteralPath $Destination) {
                Remove-Item -LiteralPath $Destination -Force -ErrorAction SilentlyContinue
            }
        }
    }

    if ($lastError) {
        throw "No se pudo descargar '$Piece' de ningun origen del manifiesto. Ultimo error: $($lastError.Exception.Message)"
    }
    throw "No se pudo descargar '$Piece': el manifiesto no trae origenes para esta pieza."
}

function Find-OfflinePiece {
    # Busca la pieza en la carpeta offline por nombre de fichero de sus URLs
    # y verifica el sha256 del manifiesto. Devuelve la ruta o $null (sin la
    # carpeta, o fuera de modo estricto, no hay nada que buscar).
    param(
        [string] $Piece,
        [string[]] $Urls,
        [string] $Sha256
    )

    if (-not $script:OfflineEstricto) {
        return $null
    }
    foreach ($url in $Urls) {
        $fileName = [IO.Path]::GetFileName(($url -split '\?')[0])
        if ([string]::IsNullOrWhiteSpace($fileName)) {
            continue
        }
        $candidate = Join-Path $script:OfflineDepsDir $fileName
        if (-not (Test-Path -LiteralPath $candidate)) {
            continue
        }
        if ($DryRun) {
            Write-Host "+ offline $Piece <- $(Format-Argument $candidate) (verifica sha256 del manifiesto)"
            return $candidate
        }
        $actualHash = (Get-FileHash -LiteralPath $candidate -Algorithm SHA256 -ErrorAction Stop).Hash
        if ($actualHash -ne $Sha256) {
            throw "La pieza offline '$Piece' en '$candidate' no coincide con el sha256 del manifiesto."
        }
        Write-Host "Offline $Piece verificado: $(Format-Argument $candidate)."
        return $candidate
    }
    return $null
}

function Install-GitSilently {
    # git silencioso si falta: winget Git.Git pineado a la version del manifiesto;
    # si winget falta o falla, exe pineado con sha256 verificado antes de ejecutar.
    if ($DryRun) {
        Write-Host "+ winget install --id $GitWingetId --version $MinGitVersion --silent"
        Write-Host "+ exe pineado de git con sha256 verificado (solo si winget falla)"
        return
    }

    $wingetCommand = Get-ApplicationCommand "winget"
    if ($script:OfflineEstricto) {
        Write-Host "Modo offline: sin winget, exe pineado de git del manifiesto."
        $wingetCommand = $null
    }
    if ($wingetCommand) {
        try {
            Invoke-NativeCommand -FilePath $wingetCommand.Source -Arguments @("install", "--id", $GitWingetId, "--version", $MinGitVersion, "--silent", "--accept-package-agreements", "--accept-source-agreements")
            return
        }
        catch {
            Write-Host "winget no pudo instalar Git; usando el exe pineado del manifiesto. ($($_.Exception.Message))"
        }
    }
    else {
        Write-Host "winget no disponible; usando el exe pineado del manifiesto."
    }

    $installerPath = Join-Path ([IO.Path]::GetTempPath()) ("mag-git-" + [guid]::NewGuid().ToString("N") + ".exe")
    try {
        Save-VerifiedFile -Piece "git" -Urls $GitInstallerUrls -Sha256 $GitInstallerSha256 -Destination $installerPath
        Invoke-NativeCommand -FilePath $installerPath -Arguments @("/VERYSILENT", "/NORESTART", "/NOCANCEL")
    }
    finally {
        Remove-Item -LiteralPath $installerPath -Force -ErrorAction SilentlyContinue
    }
}

function Install-UvSilently {
    if ($DryRun) {
        Write-Host "+ descargar el instalador de uv $MinUvVersion y verificar su sha256"
        Write-Host "+ comprobar su sintaxis sin ejecutarlo"
        Write-Host "+ powershell -NoProfile -ExecutionPolicy Bypass -File <instalador de uv>"
        return
    }

    $installer = Join-Path ([IO.Path]::GetTempPath()) ("mag-uv-" + [guid]::NewGuid().ToString("N") + ".ps1")
    try {
        Save-VerifiedFile -Piece "uv" -Urls $UvInstallerUrls -Sha256 $UvInstallerSha256 -Destination $installer

        # Parsing runs nothing; a download with syntax errors is never run.
        $tokens = $null
        $syntaxErrors = $null
        [void] [System.Management.Automation.Language.Parser]::ParseFile($installer, [ref] $tokens, [ref] $syntaxErrors)
        if (@($syntaxErrors).Count -gt 0) {
            throw "El instalador de uv descargado no es un script de PowerShell válido (¿lo ha sustituido un proxy?): $($syntaxErrors[0].Message)"
        }

        $shell = Get-ApplicationCommand "powershell"
        if (-not $shell) {
            throw "No se encontró 'powershell' para ejecutar el instalador de uv."
        }
        Invoke-NativeCommand -FilePath $shell.Source -Arguments @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", $installer)
    }
    finally {
        Remove-Item -LiteralPath $installer -Force -ErrorAction SilentlyContinue
    }
}

function Set-RepoRef {
    # Deja el checkout de F1 en la versión que se instala (P-029): un commit
    # completo o una etiqueta `v…` se fija sin cabeza; una rama avanza solo en
    # fast-forward, nunca con un merge que pueda dejar conflictos.
    param([string] $GitPath)

    $repo = $script:RepoDir
    # The canvas build rewrites tracked locale files, and git will not move a
    # folder with changes. They are generated, and this folder is the installer's.
    $locales = "vendor/agent-canvas/public/locales"
    if (Test-Path -LiteralPath (Join-Path $repo $locales)) {
        Invoke-NativeCommand -FilePath $GitPath -Arguments @("-C", $repo, "checkout", "--", $locales)
    }
    if (($MagReleaseRef -match '^[0-9a-f]{40}$') -or ($MagReleaseRef -match '^v\d')) {
        Invoke-NativeCommand -FilePath $GitPath -Arguments @("-C", $repo, "checkout", "--detach", $MagReleaseRef)
    }
    else {
        Invoke-NativeCommand -FilePath $GitPath -Arguments @("-C", $repo, "checkout", $MagReleaseRef)
        Invoke-NativeCommand -FilePath $GitPath -Arguments @("-C", $repo, "merge", "--ff-only", "origin/$MagReleaseRef")
    }
}

function Invoke-GitDeRed {
    # git hablando con GitHub, sin preguntar nada por la terminal. El repositorio
    # es privado: sin credenciales git las pide por la consola, y dentro del setup
    # (oculto) nadie la ve y la fase se queda colgada para siempre. Con
    # GIT_TERMINAL_PROMPT=0 falla en el acto; el Git Credential Manager sigue
    # pudiendo abrir su propia ventana de inicio de sesion (P-029).
    param(
        [string] $GitPath,
        [string[]] $Arguments
    )

    $previo = $env:GIT_TERMINAL_PROMPT
    $env:GIT_TERMINAL_PROMPT = "0"
    try {
        Invoke-NativeCommand -FilePath $GitPath -Arguments $Arguments
    }
    catch {
        throw "No se pudo bajar el programa de $MagRepoUrl con git. Si el repositorio sigue siendo privado, hace falta haber iniciado sesion en GitHub con git en este equipo (Git Credential Manager): inicia sesion y vuelve a instalar. ($($_.Exception.Message))"
    }
    finally {
        $env:GIT_TERMINAL_PROMPT = $previo
    }
}

function Write-MarcaDeCarpetaPropia {
    $marca = Join-Path $script:RepoDir $MarcaDeCarpetaPropia
    Set-Content -LiteralPath $marca -Value ("creada por el instalador " + (Get-Date -Format "o")) -Encoding Ascii
}

function Ensure-Repo {
    Write-InstallProgress "Preparando carpeta del programa"
    Write-Step "Paso 1 de 8: preparando la carpeta del programa"
    Stop-ServicioDeMag
    # Fuente local (setup.exe de Inno): MAG_LOCAL_SOURCE con el árbol ya
    # extraído evita el clone y fija la versión empaquetada, no main.
    $localSource = $env:MAG_LOCAL_SOURCE
    if ([string]::IsNullOrWhiteSpace($localSource)) { $localSource = "" }
    if ($DryRun) {
        Write-Host "+ git --version (pin $MinGitVersion)"
        Write-Host "+ winget install --id $GitWingetId --version $MinGitVersion --silent (solo si git falta)"
        if ($localSource -ne "") {
            Write-Host "+ copiar arbol local $(Format-Argument $localSource) a $(Format-Argument $script:RepoDir) (MAG_LOCAL_SOURCE, sin clone)"
        }
        else {
            Write-Host "+ git clone $MagRepoUrl $(Format-Argument $script:RepoDir) y git checkout $MagReleaseRef (o git fetch si el checkout ya existe)"
            Write-Host "+ marca $MarcaDeCarpetaPropia en la carpeta que crea el instalador"
        }
    }
    else {
        if (-not (Get-ApplicationCommand "git")) {
            Install-GitSilently
        }
        Confirm-Application -CommandName "git" -DisplayName "Git"

        $gitCommand = Get-ApplicationCommand "git"
        if (($localSource -ne "") -and (Test-Path -LiteralPath (Join-Path $localSource "pyproject.toml"))) {
            Write-Host "Fuente local en $(Format-Argument $localSource); copiando sin tocar la red."
            New-Item -ItemType Directory -Force -Path $script:RepoDir | Out-Null
            # `-LiteralPath` no expande el comodín: se listan los hijos (con los
            # ocultos, como `.python-version`) y se copian uno a uno.
            Get-ChildItem -LiteralPath $localSource -Force | Copy-Item -Destination $script:RepoDir -Recurse -Force
            Write-MarcaDeCarpetaPropia
        }
        elseif (Test-Path -LiteralPath (Join-Path $script:RepoDir ".git")) {
            Invoke-GitDeRed -GitPath $gitCommand.Source -Arguments @("-C", $script:RepoDir, "fetch", "origin", "--tags")
            if (Test-Path -LiteralPath (Join-Path $script:RepoDir $MarcaDeCarpetaPropia)) {
                Write-Host "Ya había una copia del instalador en $(Format-Argument $script:RepoDir); se lleva a $MagReleaseRef."
                Set-RepoRef -GitPath $gitCommand.Source
            }
            else {
                # Una carpeta que el instalador no creó puede ser un clon del
                # usuario con su trabajo: se baja lo nuevo y no se mueve nada.
                Write-Warning "La carpeta $(Format-Argument $script:RepoDir) no la creó este instalador: solo se ha hecho 'git fetch', no se cambia de versión ni se borrará al desinstalar."
            }
        }
        else {
            Invoke-GitDeRed -GitPath $gitCommand.Source -Arguments @("clone", $MagRepoUrl, $script:RepoDir)
            Write-MarcaDeCarpetaPropia
            Set-RepoRef -GitPath $gitCommand.Source
        }
    }
    Write-InstallMark -Phase "f1-repo"
}

function Ensure-PythonUv {
    $pythonLine = $MinPythonVersion -replace '^(\d+\.\d+).*$', '$1'
    Write-InstallProgress "Instalando Python y el gestor uv"
    Write-Step "Paso 2 de 8: instalando Python y el gestor uv"
    if ($DryRun) {
        Write-Host "+ uv --version (pin $MinUvVersion)"
        Write-Host "+ uv python install $pythonLine (pin $MinPythonVersion)"
    }
    else {
        if (-not (Get-ApplicationCommand "uv")) {
            Install-UvSilently
            if (-not [string]::IsNullOrWhiteSpace($env:USERPROFILE)) {
                foreach ($binDir in @((Join-Path $env:USERPROFILE ".local\bin"), (Join-Path $env:USERPROFILE ".cargo\bin"))) {
                    if ((Test-Path -LiteralPath $binDir) -and (($env:Path -split ";") -notcontains $binDir)) {
                        $env:Path = "$binDir;$env:Path"
                    }
                }
            }
        }
        Confirm-Application -CommandName "uv" -DisplayName "uv"

        $uvCommand = Get-ApplicationCommand "uv"
        Invoke-NativeCommand -FilePath $uvCommand.Source -Arguments @("python", "install", $pythonLine)
    }
    Write-InstallMark -Phase "f2-python-uv"
}

function Invoke-UvSync {
    # F3: dependencias del checkout con el lock pineado. Sin preguntas: uv resuelve
    # solo; exit != 0 = throw con el stderr para que el fallo sea diagnosticable.
    Write-InstallProgress "Instalando las piezas del programa"
    Write-Step "Paso 3 de 8: instalando las piezas del programa"
    if ($DryRun) {
        Write-Host "+ uv sync --frozen (en $(Format-Argument $script:RepoDir))"
    }
    else {
        $uvCommand = Get-ApplicationCommand "uv"
        if (-not $uvCommand) {
            throw "No se encontro 'uv' en PATH; completa F2 (Ensure-PythonUv) antes de F3."
        }
        if (-not (Test-Path -LiteralPath (Join-Path $script:RepoDir "pyproject.toml"))) {
            throw "No se encontro 'pyproject.toml' en '$($script:RepoDir)'; completa F1 (Ensure-Repo) antes de F3."
        }

        # uv cuenta lo que hace por stderr aunque todo vaya bien ("Checked N
        # packages"). Windows PowerShell 5.1 convierte el stderr redirigido en un
        # error, y con "Stop" eso aborta F3 con un uv sano: la preferencia pasa a
        # "Continue" solo alrededor de esta llamada y el exit code decide.
        $previousLocation = (Get-Location).Path
        $previousPreference = $ErrorActionPreference
        try {
            Set-Location -LiteralPath $script:RepoDir
            Write-Host "+ uv sync --frozen"
            $ErrorActionPreference = "Continue"
            $uvOutput = @(& $uvCommand.Source sync --frozen 2>&1 | ForEach-Object { "$_" })
            $syncExit = $LASTEXITCODE
        }
        finally {
            $ErrorActionPreference = $previousPreference
            Set-Location -LiteralPath $previousLocation
        }

        $uvOutput | ForEach-Object { Write-Host $_ }
        if ($syncExit -ne 0) {
            throw "uv sync --frozen fallo con exit $syncExit en '$($script:RepoDir)': $($uvOutput -join ' | ')"
        }
        Write-Host "Listo: piezas instaladas."
    }
    Write-InstallMark -Phase "f3-sync"
}

function Ensure-NodeUi {
    # F4: Node 24 silencioso si falta (msi pineado con sha256 verificado ANTES
    # de ejecutar) + canvas vendido del repo + npm ci + npm run build con
    # VITE_BASE_PATH=/static (medido 2026-09-24: sin esto, assets 404).
    # Verifica build/index.html: sin index.html no hay UI servible.
    Write-InstallProgress "Preparando la ventana del programa"
    Write-Step "Paso 4 de 8: preparando la ventana del programa"
    $canvasDir = Join-Path $script:RepoDir "vendor\agent-canvas"
    if ($DryRun) {
        Write-Host "+ node --version (pin $MinNodeVersion)"
        Write-Host "+ msi pineado de node con sha256 verificado (solo si node falta)"
        Write-Host "+ canvas vendido: package.json verificado en $(Format-Argument $canvasDir)"
        Write-Host "+ npm ci (en $(Format-Argument $canvasDir))"
        Write-Host "+ npm run build con VITE_BASE_PATH=/static (en $(Format-Argument $canvasDir))"
        Write-Host "+ check build/index.html en $(Format-Argument $canvasDir)"
    }
    else {
        if (-not (Get-ApplicationCommand "node")) {
            $msiPath = Join-Path ([IO.Path]::GetTempPath()) ("mag-node-" + [guid]::NewGuid().ToString("N") + ".msi")
            try {
                Save-VerifiedFile -Piece "node" -Urls $NodeInstallerUrls -Sha256 $NodeInstallerSha256 -Destination $msiPath
                Invoke-NativeCommand -FilePath "msiexec" -Arguments @("/i", $msiPath, "/qn", "/norestart")
            }
            finally {
                Remove-Item -LiteralPath $msiPath -Force -ErrorAction SilentlyContinue
            }
        }
        Confirm-Application -CommandName "node" -DisplayName "Node.js"
        Confirm-Application -CommandName "npm" -DisplayName "npm"

        $canvasPkg = Join-Path $canvasDir "package.json"
        if (-not (Test-Path -LiteralPath $canvasPkg)) {
            throw "No se encontro 'vendor/agent-canvas/package.json' en '$canvasDir': el repo debe traer el canvas vendido (completa F1, Ensure-Repo, con un clon intacto)."
        }

        $npmCommand = Get-ApplicationCommand "npm"
        $previousLocation = (Get-Location).Path
        $previousViteBasePath = $env:VITE_BASE_PATH
        $previousViteDoNotTrack = $env:VITE_DO_NOT_TRACK
        try {
            Set-Location -LiteralPath $canvasDir
            $env:VITE_BASE_PATH = "/static"
            # Sin telemetria: el canvas enviaria un evento de instalacion sin consentimiento.
            $env:VITE_DO_NOT_TRACK = "1"
            Invoke-NativeCommand -FilePath $npmCommand.Source -Arguments @("ci")
            Invoke-NativeCommand -FilePath $npmCommand.Source -Arguments @("run", "build")
        }
        finally {
            Set-Location -LiteralPath $previousLocation
            $env:VITE_BASE_PATH = $previousViteBasePath
            $env:VITE_DO_NOT_TRACK = $previousViteDoNotTrack
        }

        $indexPath = Join-Path $canvasDir "build\index.html"
        if (-not (Test-Path -LiteralPath $indexPath)) {
            throw "El build de la UI no dejo 'index.html' en '$indexPath'; revisa 'npm run build' en '$canvasDir'."
        }
        Write-Host "Listo: ventana del programa preparada."
    }
    Write-InstallMark -Phase "f4-node-ui"
}

function Ensure-Ollama {
    # F5: Ollama SOLO si la pregunta unica incluyo local (local/ambos).
    # Con "api" no hay nada que instalar: se salta dejando marca. winget
    # Ollama.Ollama silencioso pineado; si winget falta o falla, exe pineado
    # con sha256 verificado antes de ejecutar (el instalador es Inno:
    # /SILENT). `ollama --version` confirma. NO descarga modelo aqui:
    # eso es F6 (Invoke-BrainWizard).
    Write-InstallProgress "Instalando el cerebro local (Ollama)"
    Write-Step "Paso 5 de 8: instalando el cerebro local (Ollama)"
    if ($DryRun) {
        Write-Host "+ ollama --version (pin $MinOllamaVersion)"
        Write-Host "+ winget install --id Ollama.Ollama --version $MinOllamaVersion --silent (solo si local/ambos y ollama falta)"
        Write-Host "+ exe pineado de ollama con sha256 verificado (solo si winget falla)"
    }
    elseif (($script:BrainChoice -ne "local") -and ($script:BrainChoice -ne "ambos")) {
        Write-Host "Cerebro '$($script:BrainChoice)': sin Ollama local; se salta F5."
    }
    else {
        if (-not (Get-ApplicationCommand "ollama")) {
            $wingetCommand = Get-ApplicationCommand "winget"
            if ($script:OfflineEstricto) {
                Write-Host "Modo offline: sin winget, exe pineado de ollama del manifiesto."
                $wingetCommand = $null
            }
            $ollamaInstalled = $false
            if ($wingetCommand) {
                try {
                    Invoke-NativeCommand -FilePath $wingetCommand.Source -Arguments @("install", "--id", "Ollama.Ollama", "--version", $MinOllamaVersion, "--silent", "--accept-package-agreements", "--accept-source-agreements")
                    $ollamaInstalled = $true
                }
                catch {
                    Write-Host "winget no pudo instalar Ollama; usando el exe pineado del manifiesto. ($($_.Exception.Message))"
                }
            }
            else {
                Write-Host "winget no disponible; usando el exe pineado del manifiesto."
            }
            if (-not $ollamaInstalled) {
                $exePath = Join-Path ([IO.Path]::GetTempPath()) ("mag-ollama-" + [guid]::NewGuid().ToString("N") + ".exe")
                try {
                    Save-VerifiedFile -Piece "ollama" -Urls $OllamaInstallerUrls -Sha256 $OllamaInstallerSha256 -Destination $exePath
                    Invoke-NativeCommand -FilePath $exePath -Arguments @("/SILENT")
                }
                finally {
                    Remove-Item -LiteralPath $exePath -Force -ErrorAction SilentlyContinue
                }
            }
        }
        Confirm-Application -CommandName "ollama" -DisplayName "Ollama"
    }
    Write-InstallMark -Phase "f5-ollama"
}

function New-BrainProfileLines {
    # Un [[profiles]] de brains.toml con el esquema que valida BrainProfileStore.
    # Cada línea va entre paréntesis: en una lista el operador coma liga más que
    # `+` y `'a = "' + $x + '"'` sin paréntesis se parte en elementos sueltos.
    param(
        [string] $Name,
        [string] $Kind,
        [string] $BaseUrl,
        [string] $Model,
        [string] $Band,
        [string] $ApiKeyEnv
    )

    return @(
        '[[profiles]]'
        ('name = "' + $Name + '"')
        ('kind = "' + $Kind + '"')
        ('base_url = "' + $BaseUrl + '"')
        ('model = "' + $Model + '"')
        ('band = "' + $Band + '"')
        ('api_key_env = "' + $ApiKeyEnv + '"')
        ''
    )
}

function ConvertTo-BrainsToml {
    # Las líneas completas de brains.toml: cabecera con default_profile y los
    # [[profiles]] ya armados. Los paréntesis son los de New-BrainProfileLines:
    # sin ellos `default_profile` salía con un salto de línea dentro de la cadena
    # y el servidor respondía 500 a todo.
    param(
        [string] $DefaultProfile,
        [string[]] $ProfileLines
    )

    $header = @(
        '# Generado por scripts/install-mag.ps1 F6 desde installer/third_party.toml.'
        ('default_profile = "' + $DefaultProfile + '"')
        ''
    )
    return @($header + $ProfileLines)
}

function Save-BrainsToml {
    # Escribe brains.toml. El producto también lo escribe (conectar un cerebro,
    # fijar el defecto) y F6 corre en cada instalación, así que si ya hay uno
    # distinto se guarda una copia al lado antes de sustituirlo: actualizar o
    # reinstalar no puede borrar los perfiles que el usuario ya tenía (P-036).
    param(
        [string] $Path,
        [string[]] $Lines
    )

    if (Test-Path -LiteralPath $Path) {
        $anterior = ([string] (Get-Content -LiteralPath $Path -Raw)) -replace "`r`n", "`n"
        $nuevo = ($Lines -join "`n")
        if ($anterior.TrimEnd() -ne $nuevo.TrimEnd()) {
            $copia = $Path + ".anterior-" + (Get-Date -Format "yyyyMMdd-HHmmss")
            Copy-Item -LiteralPath $Path -Destination $copia -Force
            Write-Host "Ya habia un brains.toml distinto: se guardo una copia en $(Format-Argument $copia)."
        }
    }
    Set-Content -LiteralPath $Path -Value $Lines -Encoding Ascii
}

function Invoke-BrainWizard {
    # F6: configura el cerebro elegido en Ask-BrainChoice. La pregunta
    # local/API/ambos YA esta hecha: esta funcion consume $BrainChoice, no la
    # repite. local/ambos: `ollama pull` del modelo espejo de
    # installer/third_party.toml [brains] + pegada sin auth contra
    # 127.0.0.1:11434. api/ambos: un proveedor de la lista fija con
    # PromptForChoice (la lista fija no abre otro prompt con eco: el cupo de
    # prompts con eco lo limita test_install_mag_has_single_question) + clave
    # con lectura oculta (solo memoria; al almacén protegido por Windows con
    # `mag secreto guardar`, por la entrada estándar; ni .env ni setx; jamas a
    # log) + pegada POST contra el perfil con timeout 120s.
    # Escribe brains.toml (default_profile + [[profiles]] del esquema que
    # valida BrainProfileStore: kind local/openai_compatible, banda A/B).
    Write-InstallProgress "Configurando tu cerebro"
    Write-Step "Paso 6 de 8: eligiendo tu cerebro"
    # Espejo de installer/third_party.toml [brains] (revisado 2026-09-24):
    # solo mensajes y valores por defecto; el bump trimestral toca ambos.
    # MAG_INSTALL_LOCAL_MODEL solo lo usa la CI para el modelo pequeno de verdad;
    # por defecto manda qwen3:8b.
    $localModel = if ($env:MAG_INSTALL_LOCAL_MODEL) { $env:MAG_INSTALL_LOCAL_MODEL } else { "qwen3:8b" }
    $localBaseUrl = "http://127.0.0.1:11434/v1"
    $remoteOrder = @("openrouter", "gemini", "nvidia", "openai", "anthropic")
    $remoteBrains = @{
        "openrouter" = @{ Modelo = "meta-llama/llama-3.3-70b-instruct:free"; BaseUrl = "https://openrouter.ai/api/v1"; EnvVar = "MAG_BRAIN_OPENROUTER_API_KEY" }
        "gemini" = @{ Modelo = "gemini-2.0-flash"; BaseUrl = "https://generativelanguage.googleapis.com/v1beta/openai/"; EnvVar = "MAG_BRAIN_GEMINI_API_KEY" }
        "nvidia" = @{ Modelo = "moonshotai/kimi-k2-instruct"; BaseUrl = "https://integrate.api.nvidia.com/v1"; EnvVar = "MAG_BRAIN_NVIDIA_API_KEY" }
        "openai" = @{ Modelo = "gpt-4o-mini"; BaseUrl = "https://api.openai.com/v1"; EnvVar = "MAG_BRAIN_OPENAI_API_KEY" }
        "anthropic" = @{ Modelo = "anthropic/claude-haiku-4-5"; BaseUrl = ""; EnvVar = "MAG_BRAIN_ANTHROPIC_API_KEY" }
    }
    if ($DryRun) {
        Write-Host "+ ollama pull $localModel (solo si cerebro local o ambos)"
        Write-Host "+ eleccion de proveedor OpenRouter/Gemini/NVIDIA/OpenAI/Anthropic (solo si cerebro api o ambos)"
        Write-Host "+ clave con lectura oculta (solo memoria, jamas a log)"
        Write-Host "+ mag secreto guardar MAG_BRAIN_<proveedor>_API_KEY (la clave por la entrada estandar; protegida por Windows en $(Format-Argument (Join-Path $script:StateDir 'secretos')))"
        Write-Host "+ pegada POST /v1/chat/completions con timeout 120s"
        Write-Host "+ escribe $(Format-Argument (Join-Path $script:StateDir 'brains.toml'))"
        Write-Host "+ quitar el .env en claro y las variables MAG_BRAIN_* de usuario de instalaciones anteriores (la clave vive protegida)"
    }
    else {
        $choice = $script:BrainChoice
        if ($choice -notin @("local", "api", "ambos")) {
            throw "Cerebro '$choice' no valido; responde local, api o ambos en Ask-BrainChoice antes de F6."
        }
        $wantsLocal = ($choice -eq "local") -or ($choice -eq "ambos")
        $wantsRemote = ($choice -eq "api") -or ($choice -eq "ambos")
        $defaultProfile = "local"
        $tomlLines = @()
        if ($wantsLocal) {
            $ollamaCommand = Get-ApplicationCommand "ollama"
            if (-not $ollamaCommand) {
                throw "No se encontro 'ollama' en PATH; completa F5 (Ensure-Ollama) antes de F6 con cerebro local o ambos."
            }
            Invoke-NativeCommand -FilePath $ollamaCommand.Source -Arguments @("pull", $localModel)
            $localPegada = @{ model = $localModel; messages = @(@{ role = "user"; content = "di HOLA" }); max_tokens = 1 } | ConvertTo-Json -Depth 4
            try {
                Invoke-RestMethod -Uri ($localBaseUrl + "/chat/completions") -Method Post -Body $localPegada -ContentType "application/json" -TimeoutSec 120 | Out-Null
            }
            catch {
                throw "La pegada local contra Ollama ($localModel) fallo; revisa 'ollama list' y reintenta. ($($_.Exception.Message))"
            }
            Write-Host "Listo: $localModel responde."
            $tomlLines += New-BrainProfileLines -Name "local" -Kind "local" -BaseUrl $localBaseUrl -Model $localModel -Band "A" -ApiKeyEnv ""
        }
        if ($wantsRemote) {
            $choiceLabels = @()
            for ($index = 0; $index -lt $remoteOrder.Count; $index++) {
                $choiceLabels += (New-Object Management.Automation.Host.ChoiceDescription ("&" + ($index + 1) + " " + $remoteOrder[$index], $remoteOrder[$index]))
            }
            if ($script:Answers.ContainsKey("provider") -and ($remoteOrder -contains $script:Answers["provider"])) {
                $providerName = $script:Answers["provider"]
            }
            else {
                $picked = $Host.UI.PromptForChoice("Proveedor del cerebro API", "Elige un proveedor remoto:", $choiceLabels, 0)
                $providerName = $remoteOrder[$picked]
            }
            $provider = $remoteBrains[$providerName]
            $remoteModel = $provider.Modelo
            $remoteBase = $provider.BaseUrl
            $remoteEnvVar = $provider.EnvVar
            if ($script:Answers.ContainsKey("key") -and -not [string]::IsNullOrWhiteSpace($script:Answers["key"])) {
                $plainKey = $script:Answers["key"]
                $secureKey = $null
            }
            else {
                $secureKey = Read-Host "Pega la clave de $providerName (no se muestra; solo se guarda protegida en tu equipo)" -AsSecureString
                $keyBstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secureKey)
                $plainKey = $null
                try {
                    $plainKey = [Runtime.InteropServices.Marshal]::PtrToStringAuto($keyBstr)
                }
                finally {
                    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($keyBstr)
                }
            }
            if ([string]::IsNullOrWhiteSpace($plainKey)) {
                throw "La clave de $providerName esta vacia; pega una clave valida y reintenta."
            }
            # La clave va al almacén protegido del producto (DPAPI de Windows):
            # por la entrada estándar y nunca por argumentos, y no queda en un
            # `.env` ni en el entorno persistente del usuario (P-030). `mag server`
            # la carga solo al arrancar.
            New-Item -ItemType Directory -Force -Path $script:StateDir | Out-Null
            $magExe = Get-MagExe
            $env:MULTIAGENTG_HOME = $script:StateDir
            $global:LASTEXITCODE = 0
            $plainKey | & $magExe secreto guardar $remoteEnvVar | Out-Null
            if ($LASTEXITCODE -ne 0) {
                throw "mag secreto guardar no pudo guardar '$remoteEnvVar' (codigo $LASTEXITCODE); repite F6."
            }
            [Environment]::SetEnvironmentVariable($remoteEnvVar, $plainKey, "Process")
            Write-Host "Clave de $providerName guardada y protegida por Windows (no se muestra)."
            if ([string]::IsNullOrWhiteSpace($remoteBase)) {
                $anthropicHeaders = @{ "x-api-key" = $plainKey; "anthropic-version" = "2023-06-01" }
                try {
                    Invoke-RestMethod -Uri "https://api.anthropic.com/v1/models" -Method Get -Headers $anthropicHeaders -TimeoutSec 120 | Out-Null
                }
                catch {
                    throw "La pegada contra Anthropic fallo (clave o red); revisa la clave y reintenta. ($($_.Exception.Message))"
                }
            }
            else {
                $remotePegada = @{ model = $remoteModel; messages = @(@{ role = "user"; content = "di HOLA" }); max_tokens = 1 } | ConvertTo-Json -Depth 4
                $remoteHeaders = @{ Authorization = ("Bearer " + $plainKey) }
                try {
                    Invoke-RestMethod -Uri ($remoteBase + "/chat/completions") -Method Post -Headers $remoteHeaders -Body $remotePegada -ContentType "application/json" -TimeoutSec 120 | Out-Null
                }
                catch {
                    throw "La pegada contra $providerName ($remoteModel) fallo; revisa clave y red y reintenta. ($($_.Exception.Message))"
                }
            }
            Write-Host "Pegada $providerName ok (clave valida, no se muestra)."
            $plainKey = $null
            if ($null -ne $secureKey) {
                $secureKey.Dispose()
            }
            $tomlLines += New-BrainProfileLines -Name $providerName -Kind "openai_compatible" -BaseUrl $remoteBase -Model $remoteModel -Band "B" -ApiKeyEnv $remoteEnvVar
            if (-not $wantsLocal) {
                $defaultProfile = $providerName
            }
        }
        $brainsPath = Join-Path $script:StateDir "brains.toml"
        Save-BrainsToml -Path $brainsPath -Lines (ConvertTo-BrainsToml -DefaultProfile $defaultProfile -ProfileLines $tomlLines)
        # P-030: la clave nueva ya esta en el almacen protegido y brains.toml
        # escrito. Los sitios en claro que dejaban las instalaciones anteriores
        # (el `.env` del estado y las variables MAG_BRAIN_* de usuario) ya no se
        # usan y se quitan aqui, no en el camino del fallo: si algo de lo de
        # arriba fallo, la clave vieja puede ser la unica copia que queda.
        Remove-LegacyBrainSecrets
        Write-Host "Listo: cerebro '$choice' configurado."
    }
    Write-InstallMark -Phase "f6-wizard"
}

function Format-ChannelFrame {
    param(
        [string] $Token,
        [string] $Approval = ""
    )

    # P-075: the private channel's frame, exactly as
    # `infrastructure/canal_token.py` reads it —one marked UTF-8 line, written on
    # the child's standard input—. The token and the approval are escaped because
    # the frame is JSON; this installer only ever writes tokens it generates
    # itself (base64), but the escaping does not depend on that.
    $tokenEscapado = $Token.Replace('\', '\\').Replace('"', '\"')
    $aprobacionEscapada = $Approval.Replace('\', '\\').Replace('"', '\"')
    return ('mag-canal-v1 {{"token":"{0}","approval":"{1}"}}' -f $tokenEscapado, $aprobacionEscapada)
}

function Start-ProcessWithPlainPipe {
    # Windows PowerShell 5.1 gives the child's input pipe the console's encoding,
    # and with a UTF-8 console it writes a byte order mark first: the server then
    # takes the whole frame for another token and answers 401.
    param([Diagnostics.ProcessStartInfo] $StartInfo)

    $previous = $null
    try {
        $previous = [Console]::InputEncoding
        [Console]::InputEncoding = New-Object Text.UTF8Encoding $false
    }
    catch { $previous = $null } # no console, no preamble
    try { return [Diagnostics.Process]::Start($StartInfo) }
    finally {
        if ($null -ne $previous) { try { [Console]::InputEncoding = $previous } catch { } }
    }
}

function Invoke-FinalSmoke {
    # F7: humo final; equivale a P1-P4 de la bateria 2026-09-24: mag doctor,
    # arranque de mag server, GET /v1/models con 200 y chat real contra el
    # perfil por defecto de F6. El token Bearer es de usar y tirar: se genera con
    # RNG y viaja por el canal privado, una tuberia en la entrada estandar del
    # hijo (P-075); no se imprime, no llega al log, no queda en argv y ya tampoco
    # en el entorno del hijo. La ventana de la aplicacion genera el suyo en cada
    # arranque.
    Write-InstallProgress "Probando que todo arranca"
    Write-Step "Paso 7 de 8: probando que todo arranca"
    # Un puerto libre y no el 8082 fijo: otro programa del usuario puede tenerlo.
    $smokePort = 8082
    if (-not $DryRun) {
        $sondaDePuerto = New-Object Net.Sockets.TcpListener ([Net.IPAddress]::Loopback), 0
        $sondaDePuerto.Start()
        $smokePort = $sondaDePuerto.LocalEndpoint.Port
        $sondaDePuerto.Stop()
    }
    if ($DryRun) {
        Write-Host "+ mag doctor --port <puerto libre>"
        Write-Host "+ mag server --port <puerto libre> (token de usar y tirar por el canal privado, sin imprimirlo)"
        Write-Host "+ GET http://127.0.0.1:$smokePort/v1/models (200 con auth)"
        Write-Host "+ POST http://127.0.0.1:$smokePort/v1/chat/completions (chat real, timeout 120s)"
        Write-Host "+ detiene el servidor de prueba"
    }
    else {
        $magPath = Get-MagExe
        # El mismo puerto que la prueba: el 8082 puede ser de otro programa.
        Invoke-NativeCommand -FilePath $magPath -Arguments @("doctor", "--port", "$smokePort")
        $tokenBytes = New-Object byte[] 32
        (New-Object Security.Cryptography.RNGCryptoServiceProvider).GetBytes($tokenBytes)
        $smokeToken = [Convert]::ToBase64String($tokenBytes)
        Write-Host "+ mag server --port $smokePort (token by the private channel: not in argv, the environment or the log)"
        # P-075 (owner's decision of 2026-11-07): the session token leaves the
        # child's environment. Any process of the same user reads another's
        # environment from the process list (`/proc/<pid>/environ`, and the
        # Windows equivalent), so the environment is not a transport any more:
        # what there is now is a pipe on the child's standard input, the same
        # primitive the product's window uses (`Stdio::piped()`).
        # `Start-Job` could not give it to the child —the job is a second
        # PowerShell process that launches the grandchild with whatever
        # environment it is handed—, so the process is started directly here.
        $psi = New-Object System.Diagnostics.ProcessStartInfo
        $psi.FileName = $magPath
        $psi.Arguments = ("server --port " + $smokePort)
        $psi.UseShellExecute = $false
        # The pipe on the standard input is the channel: without it the frame is
        # not a frame and the server gets no token. The child's output stays on
        # the console, like any other native command of this installer.
        $psi.RedirectStandardInput = $true
        # The state where the product looks for brains.toml and its .env, same as
        # it was handed to the job before.
        $psi.EnvironmentVariables["MULTIAGENTG_HOME"] = $script:StateDir
        $servidor = Start-ProcessWithPlainPipe -StartInfo $psi
        try {
            # The frame is written as soon as the child exists and the channel is
            # closed: the ephemeral part is the close (the server reads it once).
            $servidor.StandardInput.WriteLine((Format-ChannelFrame -Token $smokeToken))
            $servidor.StandardInput.Flush()
            $servidor.StandardInput.Close()
            $modelsUrl = ("http://127.0.0.1:" + $smokePort + "/v1/models")
            $smokeHeaders = @{ Authorization = ("Bearer " + $smokeToken) }
            $ready = $false
            for ($attempt = 1; $attempt -le 48; $attempt++) {
                Start-Sleep -Seconds 5
                if ($servidor.HasExited) {
                    throw "mag server no arranco; revisa 'mag doctor' y reintenta."
                }
                try {
                    Invoke-RestMethod -Uri $modelsUrl -Method Get -Headers $smokeHeaders -TimeoutSec 15 | Out-Null
                    $ready = $true
                    break
                }
                catch {
                    # Servidor aun arrancando: el siguiente intento espera 5s.
                }
            }
            if (-not $ready) {
                throw "mag server no respondio 200 en /v1/models tras 240s en el puerto $smokePort."
            }
            Write-Host "P3 ok: /v1/models responde 200 con auth."
            $chatBody = @{ messages = @(@{ role = "user"; content = "di HOLA" }); max_tokens = 32 }
            $chatJson = $chatBody | ConvertTo-Json -Depth 4
            try {
                $chatAnswer = Invoke-RestMethod -Uri ("http://127.0.0.1:" + $smokePort + "/v1/chat/completions") -Method Post -Headers $smokeHeaders -Body $chatJson -ContentType "application/json" -TimeoutSec 120
            }
            catch {
                throw "El chat real del humo final fallo; revisa el cerebro F6 y reintenta. ($($_.Exception.Message))"
            }
            $chatText = [string] $chatAnswer.choices[0].message.content
            if ([string]::IsNullOrWhiteSpace($chatText)) {
                throw "El chat real del humo final devolvio 200 sin contenido; revisa el cerebro F6 y reintenta."
            }
            Write-Host "Listo: el programa arranca y conversa."
        }
        finally {
            # The smoke server stops here, not when the installer exits: left
            # alive it would keep listening on the smoke port. The tree is killed,
            # because `mag.exe` is a launcher: the one holding the port is the
            # Python it starts.
            if (-not $servidor.HasExited) {
                $matador = Get-Command taskkill.exe -CommandType Application -ErrorAction SilentlyContinue
                if ($matador) {
                    $null = & $matador.Source /PID $servidor.Id /T /F
                }
                else {
                    $servidor.Kill()
                }
            }
            $servidor.Dispose()
        }
    }
    Write-InstallMark -Phase "f7-smoke"
}

function Install-DesktopApp {
    # F8: deja la aplicación de escritorio lista. La ventana (MultiAgentG.exe)
    # ya viene compilada dentro del setup y el propio setup crea los accesos:
    # aquí solo se comprueba que está y se escribe `app.json`, que le dice dónde
    # está el motor (python del venv y carpeta del programa). Nada se compila en
    # la máquina del usuario: sin Rust, sin Visual Studio Build Tools y sin
    # variables de entorno persistentes (P-025).
    Write-InstallProgress "Dejando la aplicacion lista"
    Write-Step "Paso 8 de 8: dejando la aplicacion lista"
    $appExe = $env:MAG_APP_EXE
    $sidecarPython = Join-Path $script:RepoDir ".venv\Scripts\python.exe"
    $appJson = Join-Path $script:StateDir "app.json"
    if ($DryRun) {
        Write-Host "+ comprobar la ventana de la aplicacion (MAG_APP_EXE) y el python del venv"
        Write-Host "+ escribir $(Format-Argument $appJson) (python y carpeta del motor, para la ventana)"
    }
    elseif ([string]::IsNullOrWhiteSpace($appExe)) {
        # Only the setup brings a window. The script run from a clone ends here.
        Write-Host "Sin ventana de escritorio (solo la trae el setup): usa $(Format-Argument (Join-Path $script:RepoDir '.venv\Scripts\mag.exe'))."
    }
    else {
        if (-not (Test-Path -LiteralPath $appExe)) {
            throw "No se encontro la ventana de la aplicacion en '$appExe': el setup debe traer MultiAgentG.exe y pasar su ruta en MAG_APP_EXE."
        }
        if (-not (Test-Path -LiteralPath $sidecarPython)) {
            throw "No se encontro el python del venv en '$sidecarPython': F3 (uv sync) debe completarse antes de F8."
        }
        New-Item -ItemType Directory -Force -Path $script:StateDir | Out-Null
        $contenido = @{ python = $sidecarPython; repo = $script:RepoDir } | ConvertTo-Json
        # UTF-8 sin BOM: lo lee el shell de la ventana (Rust).
        [IO.File]::WriteAllText($appJson, $contenido, (New-Object Text.UTF8Encoding $false))
        Write-Host "Listo: la aplicacion sabe donde esta el motor ($(Format-Argument $appJson))."
    }
    Write-InstallMark -Phase "f8-app"
}

if ($Help) {
    Show-Usage
    return
}

function Invoke-Fase {
    # Una fase por nombre (F0-F8) para el instalador online: cada entrada
    # [Run] de Inno ejecuta la suya con su StatusMsg en la GUI. Sin -Phase
    # se corre todo como siempre (monolito y manual).
    param([string] $Id)

    # Cada fase es un proceso nuevo con el PATH del setup, que no ve lo que las
    # fases anteriores instalaron (uv, Git, Node, Ollama).
    Update-PathDesdeElRegistro
    switch ($Id) {
        "F0" {
            Write-Step "Paso 0: comprobando que el equipo sirve (Windows 64 bits, sitio en C:, internet)"
            Clear-InstallMarks
            Test-F0Requirements
            # P-084: antes de que nadie abra una terminal, y solo una vez (la
            # función no repregunta si la variable ya está en 1).
            Confirm-PowerShellTelemetry -Answer $script:TelemetryAnswer
            Write-InstallMark -Phase "f0"
        }
        "F1" { Ensure-Repo }
        "F2" { Ensure-PythonUv }
        "F3" { Invoke-UvSync }
        "F4" { Ensure-NodeUi }
        "F5" { Ensure-Ollama }
        "F6" {
            # El fichero lleva la clave en claro: se borra también si F6 falla.
            try {
                Invoke-BrainWizard
            }
            finally {
                Remove-AnswersFile -Path $AnswersFile
            }
        }
        "F7" { Invoke-FinalSmoke }
        "F8" { Install-DesktopApp }
        default { throw "Fase desconocida: '$Id' (F0-F8)." }
    }
}

if ($DryRun) {
    $script:BrainChoice = "ambos"
    Write-Host "Cerebro (DryRun): ambos (se asume sin preguntar)"
}
else {
    try {
        New-Item -ItemType Directory -Force -Path $script:StateDir | Out-Null
        Start-Transcript -LiteralPath (Join-Path $script:StateDir "install.log") -Append | Out-Null
        $script:Transcribiendo = $true
    }
    catch {
        $script:Transcribiendo = $false
    }
    # Marcador fresco: se borra al empezar y solo se escribe al final real.
    $script:MarcaOk = ""
    if (-not [string]::IsNullOrWhiteSpace($env:MAG_LOCAL_SOURCE)) {
        $script:MarcaOk = Join-Path (Split-Path -Parent $env:MAG_LOCAL_SOURCE) "instalar-ok.txt"
        Remove-Item -LiteralPath $script:MarcaOk -Force -ErrorAction SilentlyContinue
    }
    elseif (-not [string]::IsNullOrWhiteSpace($env:MAG_STATUS_FILE)) {
        # Instalador online: sin MAG_LOCAL_SOURCE no hay {app}\bundle; la
        # marca cae junto al fichero de estado, en {tmp}.
        $script:MarcaOk = Join-Path (Split-Path -Parent $env:MAG_STATUS_FILE) "instalar-ok.txt"
        Remove-Item -LiteralPath $script:MarcaOk -Force -ErrorAction SilentlyContinue
    }
    $respuestas = Read-AnswersFile -Path $AnswersFile
    if ($BrainChoicePref -in @("local", "api", "ambos")) {
        $script:BrainChoice = $BrainChoicePref
    }
    elseif ($respuestas.ContainsKey("brain") -and ($respuestas["brain"] -in @("local", "api", "ambos"))) {
        $script:BrainChoice = $respuestas["brain"]
    }
    elseif (Test-Interactivo) {
        $script:BrainChoice = Ask-BrainChoice
    }
    else {
        $script:BrainChoice = "local"
        Write-Host "Sin respuestas ni terminal: cerebro local por defecto."
    }
    # P-084: el opt-out de telemetría se resuelve igual que el cerebro — parámetro,
    # respuestas del asistente, pregunta — pero el silencio significa NO tocar una
    # variable persistente del usuario, así que aquí no hay valor por defecto.
    # Se pasa como texto y no como booleano: PS 5.1 no convierte $null a [boolean]
    # al llamar a una función, y pasar "" es justo "sin respuesta".
    $resp = Test-Sino -Value $PowerShellTelemetry
    if ($null -eq $resp) { $resp = Test-Sino -Value $script:Answers["telemetry"] }
    $script:TelemetryAnswer = if ($null -eq $resp) { "" } elseif ($resp) { "1" } else { "0" }
    if ($null -eq $resp) {
        Write-Host "Telemetría de PowerShell: sin respuesta previa; se preguntará si hay terminal."
    }
}

if ([string]::IsNullOrWhiteSpace($Phase)) {
    foreach ($id in @("F0", "F1", "F2", "F3", "F4", "F5", "F6", "F7", "F8")) {
        Invoke-Fase $id
    }
}
else {
    Invoke-Fase $Phase
}

if ($DryRun) {
    Write-Host ""
    Write-Host "Fin de la simulación: no se ha cambiado nada en este equipo."
}
else {
    # Cierre real solo al final: todo junto, o F8 en modo por fases.
    if ([string]::IsNullOrWhiteSpace($Phase) -or ($Phase -eq "F8")) {
        Write-Host "MultiAgentG instalado y verificado (cerebro: $($script:BrainChoice))."
        Sync-AccesosAlPerfilReal
        if (-not [string]::IsNullOrWhiteSpace($script:MarcaOk)) {
            Set-Content -LiteralPath $script:MarcaOk -Value ("ok " + (Get-Date -Format "o")) -Encoding Ascii
        }
    }
    if ($script:Transcribiendo) {
        try { Stop-Transcript | Out-Null } catch { }
    }
}
