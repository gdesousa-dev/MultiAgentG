# install-mag.ps1 — Instalador autocontenido de MultiAgentG para maquinas Windows limpias.
#
# Fases: F0 (requisitos) + F1-F8 (repo, Python/uv, sync, Node/UI, Ollama, cerebro, humo final, app desktop).
# Fuente de verdad de las versiones pineadas: installer/third_party.toml (bump trimestral por PR).
# Autocontenido a proposito: NO hace dot-source de scripts/install.ps1 (ese fichero se ejecuta
# al cargarse). Los helpers copian sus patrones probados (echo "+ ...", respeto a $DryRun,
# throw si el exit code != 0).

param(
    [switch] $DryRun,
    [switch] $Help,
    [switch] $Detallado,
    [string] $BrainChoicePref = "",
    [string] $AnswersFile = "",
    [string] $Phase = ""
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"

# Espejo de installer/third_party.toml: las versiones solo se usan para mensajes;
# las URLs + sha256 las consumen las fases F1-F2 al descargar (verifican el hash
# ANTES de usar el artefacto; espejo caido o hash distinto = siguiente URL).
# No editar a mano: bump por PR junto con installer/third_party.toml.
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
    "https://astral.sh/uv/install.ps1",
    "https://releases.astral.sh/installers/uv/latest/uv-installer.ps1"
)
$UvInstallerSha256 = "f44cf87798d181653f4c160ee28df6353ccf0ac4efea16c9a32abff694c8f45b"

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
    "https://github.com/ollama/ollama/releases/download/v0.34.4/OllamaSetup.exe",
    "https://ollama.com/download/OllamaSetup.exe"
)
$OllamaInstallerSha256 = "4a6514323eb8c131f6c8bb651b4fe2edf5f1525f4fd8b84315ba20f1af3e210f"

$RustInstallerUrls = @(
    "https://static.rust-lang.org/rustup/dist/x86_64-pc-windows-msvc/rustup-init.exe",
    "https://mirrors.ustc.edu.cn/rust-static/rustup/dist/x86_64-pc-windows-msvc/rustup-init.exe"
)
$RustInstallerSha256 = "6f4bef66261261fcb43131be8720bab817d403a09edec7455c371974b90bdb7e"

$MagRepoUrl = "https://github.com/gdesousa-dev/MultiAgentG.git"
$MagReleaseRef = "main"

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
# Modelo del perfil por defecto: lo fija F6 (Invoke-BrainWizard) y lo consume
# F7 (Invoke-FinalSmoke) para el chat real; $null = el servidor usa su defecto.
$script:DefaultChatModel = $null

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
  F7  humo final (Invoke-FinalSmoke), F8 app desktop (Build-TauriApp).
  -Phase F0..F8 ejecuta una sola fase (el instalador online lanza una por
  entrada [Run], cada una con su mensaje en la GUI; sin -Phase corre todo).

El instalador hace UNA sola pregunta (cerebro: local, API o ambos) antes de las fases.
"@
}

function Write-Step {
    param([string] $Message)

    Write-Host ""
    Write-Host "==> $Message"
    # Instalador online: espeja la fase en el fichero de estado para la GUI.
    if (-not [string]::IsNullOrWhiteSpace($env:MAG_STATUS_FILE)) {
        try {
            Set-Content -LiteralPath $env:MAG_STATUS_FILE -Value $Message -Encoding UTF8 -ErrorAction Stop
        }
        catch {
            Write-Detalle "Sin espejo de fase ($($_.Exception.Message))."
        }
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
    Write-Detalle "+ $commandText"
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

    $command = Get-ApplicationCommand $CommandName
    if (-not $command) {
        throw "$DisplayName was installed, but '$CommandName' is not available on PATH."
    }
    Invoke-NativeCommand -FilePath $command.Source -Arguments @("--version")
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
    # Descarga una pieza desde sus espejos ordenados verificando el sha256 del
    # manifiesto ANTES de darla por buena (precedente: Install-Rtk en install.ps1).
    # Hash que no cuadra u origen caido = siguiente URL; si caen todas, throw
    # nombrando la pieza. En -DryRun solo imprime, sin red ni disco.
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
    # uv via install.ps1 del manifiesto: descarga con sha256 verificado ANTES de
    # usar, parse-check del script (un proxy podria devolver HTML) y ejecucion
    # (patron Invoke-DownloadedPowerShellInstaller de install.ps1).
    if ($DryRun) {
        Write-Host "+ download uv install.ps1 (verifica sha256 del manifiesto, con parse-check)"
        Write-Host "+ powershell -NoProfile -ExecutionPolicy Bypass -File <temporary-script>"
        return
    }

    $temporaryScript = Join-Path ([IO.Path]::GetTempPath()) ("mag-uv-" + [guid]::NewGuid().ToString("N") + ".ps1")
    try {
        Save-VerifiedFile -Piece "uv" -Urls $UvInstallerUrls -Sha256 $UvInstallerSha256 -Destination $temporaryScript

        $tokens = $null
        $parseErrors = $null
        [System.Management.Automation.Language.Parser]::ParseFile($temporaryScript, [ref] $tokens, [ref] $parseErrors) | Out-Null
        if ($parseErrors.Count -gt 0) {
            throw "El instalador descargado de 'uv' no es PowerShell valido; un proxy o filtro de red puede haberlo sustituido por otra respuesta."
        }

        $powerShellCommand = Get-ApplicationCommand "powershell"
        if (-not $powerShellCommand) {
            throw "No se encontro 'powershell' en PATH para ejecutar el instalador de 'uv'."
        }
        Invoke-NativeCommand -FilePath $powerShellCommand.Source -Arguments @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", $temporaryScript)
    }
    finally {
        Remove-Item -LiteralPath $temporaryScript -Force -ErrorAction SilentlyContinue
    }
}

function Ensure-Repo {
    Write-InstallProgress "Preparando carpeta del programa"
    Write-Step "Paso 1 de 8: preparando la carpeta del programa"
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
            Write-Host "+ git clone --branch $MagReleaseRef $MagRepoUrl $(Format-Argument $script:RepoDir) (o git fetch si el checkout ya existe)"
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
            Copy-Item -LiteralPath (Join-Path $localSource "*") -Destination $script:RepoDir -Recurse -Force
        }
        elseif (Test-Path -LiteralPath (Join-Path $script:RepoDir ".git")) {
            Write-Host "Ya había una copia en $(Format-Argument $script:RepoDir); se actualiza sin tocar tu trabajo."
            Invoke-NativeCommand -FilePath $gitCommand.Source -Arguments @("-C", $script:RepoDir, "fetch", "origin")
        }
        else {
            Invoke-NativeCommand -FilePath $gitCommand.Source -Arguments @("clone", "--branch", $MagReleaseRef, $MagRepoUrl, $script:RepoDir)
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

        $stderrPath = Join-Path ([IO.Path]::GetTempPath()) ("mag-uvsync-" + [guid]::NewGuid().ToString("N") + ".log")
        $previousLocation = (Get-Location).Path
        try {
            Set-Location -LiteralPath $script:RepoDir
            try {
                Write-Host "+ uv sync --frozen"
                & $uvCommand.Source sync --frozen 2> $stderrPath
                $syncExit = $LASTEXITCODE
            }
            finally {
                Set-Location -LiteralPath $previousLocation
            }

            if ($syncExit -ne 0) {
                $stderrText = ""
                if (Test-Path -LiteralPath $stderrPath) {
                    $stderrText = [string] (Get-Content -LiteralPath $stderrPath -Raw -ErrorAction SilentlyContinue)
                }
                throw "uv sync --frozen fallo con exit $syncExit en '$($script:RepoDir)': $stderrText"
            }
        }
        finally {
            Remove-Item -LiteralPath $stderrPath -Force -ErrorAction SilentlyContinue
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

function Install-RustSilently {
    # Rust via rustup-init.exe: descarga con sha256 verificado ANTES de
    # ejecutar, instalación silenciosa con defaults (stable toolchain).
    if ($DryRun) {
        Write-Host "+ download rustup-init.exe (verifica sha256 del manifiesto)"
        Write-Host "+ rustup-init.exe -y --default-toolchain stable --profile default"
        return
    }

    $installerPath = Join-Path ([IO.Path]::GetTempPath()) ("mag-rustup-" + [guid]::NewGuid().ToString("N") + ".exe")
    try {
        Save-VerifiedFile -Piece "rust" -Urls $RustInstallerUrls -Sha256 $RustInstallerSha256 -Destination $installerPath
        Invoke-NativeCommand -FilePath $installerPath -Arguments @("-y", "--default-toolchain", "stable", "--profile", "default")
    }
    finally {
        Remove-Item -LiteralPath $installerPath -Force -ErrorAction SilentlyContinue
    }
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

function Invoke-BrainWizard {
    # F6: configura el cerebro elegido en Ask-BrainChoice. La pregunta
    # local/API/ambos YA esta hecha: esta funcion consume $BrainChoice, no la
    # repite. local/ambos: `ollama pull` del modelo espejo de
    # installer/third_party.toml [brains] + pegada sin auth contra
    # 127.0.0.1:11434. api/ambos: un proveedor de la lista fija con
    # PromptForChoice (la lista fija no abre otro prompt con eco: el cupo de
    # prompts con eco lo limita test_install_mag_has_single_question) + clave
    # con lectura oculta (solo memoria; al .env del state dir con ACL de
    # usuario + setx en el entorno de usuario para futuros terminales;
    # jamas a log) + pegada POST contra el perfil con timeout 120s.
    # Escribe brains.toml (default_profile + [[profiles]] del esquema que
    # valida BrainProfileStore: kind local/openai_compatible, banda A/B).
    Write-InstallProgress "Configurando tu cerebro"
    Write-Step "Paso 6 de 8: eligiendo tu cerebro"
    # Espejo de installer/third_party.toml [brains] (revisado 2026-09-24):
    # solo mensajes y valores por defecto; el bump trimestral toca ambos.
    $localModel = "qwen3:8b"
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
        Write-Host "+ clave con lectura oculta a $(Format-Argument (Join-Path $script:StateDir '.env')) (solo memoria, ACL de usuario, jamas a log)"
        Write-Host "+ setx MAG_BRAIN_<proveedor>_API_KEY *** (persiste la clave en el entorno de usuario; terminal nuevo para verla)"
        Write-Host "+ pegada POST /v1/chat/completions con timeout 120s"
        Write-Host "+ escribe $(Format-Argument (Join-Path $script:StateDir 'brains.toml'))"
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
            $tomlLines += '[[profiles]]'
            $tomlLines += 'name = "local"'
            $tomlLines += 'kind = "local"'
            $tomlLines += 'base_url = "' + $localBaseUrl + '"'
            $tomlLines += 'model = "' + $localModel + '"'
            $tomlLines += 'band = "A"'
            $tomlLines += 'api_key_env = ""'
            $tomlLines += ''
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
                $secureKey = Read-Host "Pega la clave de $providerName (no se muestra; solo se guarda en el .env local)" -AsSecureString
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
            $envPath = Join-Path $script:StateDir ".env"
            New-Item -ItemType Directory -Force -Path $script:StateDir | Out-Null
            $envLines = @()
            if (Test-Path -LiteralPath $envPath) {
                foreach ($line in (Get-Content -LiteralPath $envPath)) {
                    if ($line -notmatch ("^" + $remoteEnvVar + "=")) {
                        $envLines += $line
                    }
                }
            }
            $envLines += ($remoteEnvVar + "=" + $plainKey)
            Set-Content -LiteralPath $envPath -Value $envLines -Encoding Ascii
            Invoke-NativeCommand -FilePath "icacls" -Arguments @($envPath, "/inheritance:r", "/grant:r", ($env:USERNAME + ":(R,W)"))
            [Environment]::SetEnvironmentVariable($remoteEnvVar, $plainKey, "Process")
            Write-Host "+ setx $remoteEnvVar *** (persiste la clave en el entorno de usuario; valor oculto)"
            $global:LASTEXITCODE = 0
            & setx $remoteEnvVar $plainKey | Out-Null
            if ($LASTEXITCODE -ne 0) {
                throw "setx no pudo persistir '$remoteEnvVar' en el entorno de usuario; abre un terminal nuevo y repite F6."
            }
            Write-Host "Abre un terminal NUEVO para usar $remoteEnvVar con futuros 'mag server'; este terminal ya la tiene en memoria."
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
            $tomlLines += '[[profiles]]'
            $tomlLines += 'name = "' + $providerName + '"'
            $tomlLines += 'kind = "openai_compatible"'
            $tomlLines += 'base_url = "' + $remoteBase + '"'
            $tomlLines += 'model = "' + $remoteModel + '"'
            $tomlLines += 'band = "B"'
            $tomlLines += 'api_key_env = "' + $remoteEnvVar + '"'
            $tomlLines += ''
            if (-not $wantsLocal) {
                $defaultProfile = $providerName
            }
        }
        $brainsPath = Join-Path $script:StateDir "brains.toml"
        $brainsHeader = @("# Generado por scripts/install-mag.ps1 F6 desde installer/third_party.toml.", 'default_profile = "' + $defaultProfile + '"', "")
        Set-Content -LiteralPath $brainsPath -Value ($brainsHeader + $tomlLines) -Encoding Ascii
        if ($defaultProfile -eq "local") {
            $script:DefaultChatModel = $localModel
        }
        else {
            $script:DefaultChatModel = $remoteModel
        }
        Write-Host "Listo: cerebro '$choice' configurado."
    }
    Write-InstallMark -Phase "f6-wizard"
}

function Invoke-FinalSmoke {
    # F7: humo final; equivale a P1-P4 de la bateria 2026-09-24: mag doctor,
    # arranque de mag server, GET /v1/models con 200 y chat real contra el
    # perfil por defecto de F6. El token Bearer se genera una vez con RNG y se
    # imprime una sola vez para el usuario; al log solo viaja oculto con ***.
    Write-InstallProgress "Probando que todo arranca"
    Write-Step "Paso 7 de 8: probando que todo arranca"
    $smokePort = 8082
    if ($DryRun) {
        Write-Host "+ mag doctor"
        Write-Host "+ mag server --port $smokePort (token por entorno MAG_AUTH_TOKEN: generado una vez, impreso una vez)"
        Write-Host "+ GET http://127.0.0.1:$smokePort/v1/models (200 con auth)"
        Write-Host "+ POST http://127.0.0.1:$smokePort/v1/chat/completions (chat real, timeout 120s)"
        Write-Host "+ detiene el servidor de prueba"
    }
    else {
        $magCommand = Get-ApplicationCommand "mag"
        $magPath = ""
        if ($magCommand) {
            $magPath = $magCommand.Source
        }
        else {
            $venvMag = Join-Path $script:RepoDir ".venv\Scripts\mag.exe"
            if (Test-Path -LiteralPath $venvMag) {
                $magPath = $venvMag
            }
        }
        if ([string]::IsNullOrWhiteSpace($magPath)) {
            throw "No se encontro 'mag' en PATH ni en el venv del checkout; completa F3 (Invoke-UvSync) antes de F7."
        }
        Invoke-NativeCommand -FilePath $magPath -Arguments @("doctor")
        $tokenBytes = New-Object byte[] 32
        (New-Object Security.Cryptography.RNGCryptoServiceProvider).GetBytes($tokenBytes)
        $smokeToken = [Convert]::ToBase64String($tokenBytes)
        Write-Host "Token de esta instalacion (guardalo: solo se muestra una vez): $smokeToken"
        Write-Host "+ mag server --port $smokePort (token por entorno MAG_AUTH_TOKEN, oculto en el log y fuera de argv)"
        $serverJob = Start-Job -ScriptBlock {
            param($InnerMag, $InnerPort, $InnerToken, $InnerState)
            $env:MULTIAGENTG_HOME = $InnerState
            # El token viaja por entorno, no por argv: la linea de comandos del
            # proceso hijo es legible por cualquier proceso del mismo usuario.
            $env:MAG_AUTH_TOKEN = $InnerToken
            & $InnerMag server --port $InnerPort
        } -ArgumentList @($magPath, $smokePort, $smokeToken, $script:StateDir)
        try {
            $modelsUrl = ("http://127.0.0.1:" + $smokePort + "/v1/models")
            $smokeHeaders = @{ Authorization = ("Bearer " + $smokeToken) }
            $ready = $false
            for ($attempt = 1; $attempt -le 48; $attempt++) {
                Start-Sleep -Seconds 5
                if (($serverJob.State -eq "Failed") -or ($serverJob.State -eq "Completed")) {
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
            if (-not [string]::IsNullOrWhiteSpace($script:DefaultChatModel)) {
                $chatBody["model"] = $script:DefaultChatModel
            }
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
            Stop-Job -Job $serverJob -ErrorAction SilentlyContinue | Out-Null
            Remove-Job -Job $serverJob -Force -ErrorAction SilentlyContinue | Out-Null
        }
    }
    Write-InstallMark -Phase "f7-smoke"
}

function Build-TauriApp {
    # F8: compila la app Tauri (ventana única con sidecar Python) y crea
    # accesos directos. Requiere Rust (instalado al principio) y Node.js
    # (ya en F4). La config vive plana en desktop-tauri/tauri.conf.json
    # (--config). El bundle NSIS genera un .exe que contiene la UI canvas
    # y arranca mag server como proceso hijo con cleanup al cerrar.
    # Fija MAG_TAURI_REPO/MAG_TAURI_PYTHON (P-025) para que el .exe
    # instalado encuentre el motor.
    Write-InstallProgress "Construyendo la aplicación de escritorio"
    Write-Step "Paso 8 de 8: construyendo la aplicación de escritorio"
    $tauriDir = Join-Path $script:RepoDir "desktop-tauri"
    if ($DryRun) {
        Write-Host "+ rustc --version"
        Write-Host "+ cargo --version"
        Write-Host "+ cargo tauri build --config tauri.conf.json (en $(Format-Argument $tauriDir))"
        Write-Host "+ copiar .exe generado a $(Format-Argument $script:StateDir)"
        Write-Host "+ crear acceso directo en Desktop"
        Write-Host "+ crear acceso directo en Start Menu"
        Write-Host "+ setx MAG_TAURI_REPO (repo instalado, para el sidecar)"
        Write-Host "+ setx MAG_TAURI_PYTHON (python del venv, para el sidecar)"
    }
    else {
        if (-not (Get-ApplicationCommand "rustc")) {
            Install-RustSilently
        }
        Confirm-Application -CommandName "rustc" -DisplayName "Rust"
        Confirm-Application -CommandName "cargo" -DisplayName "Cargo"

        if (-not (Test-Path -LiteralPath (Join-Path $tauriDir "Cargo.toml"))) {
            throw "No se encontro 'desktop-tauri/Cargo.toml' en '$tauriDir': el repo debe traer el proyecto Tauri."
        }

        $cargoCommand = Get-ApplicationCommand "cargo"
        $previousLocation = (Get-Location).Path
        try {
            Set-Location -LiteralPath $tauriDir
            Write-Host "+ cargo tauri build --config tauri.conf.json (esto puede tardar varios minutos)"
            & $cargoCommand.Source tauri build --config tauri.conf.json
            $buildExit = $LASTEXITCODE
        }
        finally {
            Set-Location -LiteralPath $previousLocation
        }

        if ($buildExit -ne 0) {
            throw "cargo tauri build fallo con exit $buildExit en '$tauriDir'; revisa el log de Tauri y reintenta."
        }

        $bundleDir = Join-Path $tauriDir "src-tauri\target\release\bundle\nsis"
        if (-not (Test-Path -LiteralPath $bundleDir)) {
            $bundleDir = Join-Path $tauriDir "target\release\bundle\nsis"
        }
        $exeFile = Get-ChildItem -LiteralPath $bundleDir -Filter "*.exe" -ErrorAction SilentlyContinue | Select-Object -First 1
        if (-not $exeFile) {
            throw "No se encontro el .exe generado por Tauri en '$bundleDir'; revisa 'cargo tauri build'."
        }

        $installDir = Join-Path $script:StateDir "app"
        New-Item -ItemType Directory -Force -Path $installDir | Out-Null
        $targetExe = Join-Path $installDir $exeFile.Name
        Copy-Item -LiteralPath $exeFile.FullName -Destination $targetExe -Force
        Write-Host "Listo: aplicacion construida en $(Format-Argument $targetExe)."

        $shell = New-Object -ComObject WScript.Shell
        $desktopShortcut = $shell.CreateShortcut((Join-Path ([Environment]::GetFolderPath("Desktop")) "MultiAgentG.lnk"))
        $desktopShortcut.TargetPath = $targetExe
        $desktopShortcut.WorkingDirectory = $installDir
        $desktopShortcut.Save()

        $startMenuDir = Join-Path ([Environment]::GetFolderPath("Programs")) "MultiAgentG"
        New-Item -ItemType Directory -Force -Path $startMenuDir | Out-Null
        $startMenuShortcut = $shell.CreateShortcut((Join-Path $startMenuDir "MultiAgentG.lnk"))
        $startMenuShortcut.TargetPath = $targetExe
        $startMenuShortcut.WorkingDirectory = $installDir
        $startMenuShortcut.Save()

        Write-Host "Listo: accesos directos creados en Desktop y Start Menu."

        # P-025: la app instalada arranca el sidecar con MAG_TAURI_REPO (chdir)
        # y MAG_TAURI_PYTHON (`python -m multiagentg...`). Sin estas variables
        # el .exe no encuentra el motor. Rutas, no secretos: setx en usuario.
        $sidecarPython = Join-Path $script:RepoDir ".venv\Scripts\python.exe"
        if (-not (Test-Path -LiteralPath $sidecarPython)) {
            throw "No se encontro el python del venv en '$sidecarPython': F3 (uv sync) debe completarse antes de F8."
        }
        Write-Host "+ setx MAG_TAURI_REPO (repo instalado, para el sidecar)"
        & setx MAG_TAURI_REPO $script:RepoDir | Out-Null
        Write-Host "+ setx MAG_TAURI_PYTHON (python del venv, para el sidecar)"
        & setx MAG_TAURI_PYTHON $sidecarPython | Out-Null
    }
    Write-InstallMark -Phase "f8-tauri"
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

    switch ($Id) {
        "F0" {
            Write-Step "Paso 0: comprobando que el equipo sirve (Windows 64 bits, sitio en C:, internet)"
            Test-F0Requirements
            Write-InstallMark -Phase "f0"
        }
        "F1" { Ensure-Repo }
        "F2" { Ensure-PythonUv }
        "F3" { Invoke-UvSync }
        "F4" { Ensure-NodeUi }
        "F5" { Ensure-Ollama }
        "F6" {
            Invoke-BrainWizard
            Remove-AnswersFile -Path $AnswersFile
        }
        "F7" { Invoke-FinalSmoke }
        "F8" { Build-TauriApp }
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
    $script:Answers = $respuestas
}

if ([string]::IsNullOrWhiteSpace($Phase)) {
    foreach ($id in @("F0", "F1", "F2", "F3", "F4", "F5", "F6", "F7", "F8")) {
        Invoke-Fase $id
    }
}
else {
    Invoke-Fase $Phase
}

Write-Host ""
if ($DryRun) {
    Write-Host "Dry run complete. No changes were made."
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
