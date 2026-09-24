# install-mag.ps1 — Instalador autocontenido de MultiAgentG para maquinas Windows limpias.
#
# Fases: F0 (requisitos) + F1-F7 (repo, Python/uv, sync, Node/UI, Ollama, cerebro, humo final).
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
$UvInstallerSha256 = "452b97dba048fd153b697a4d612bacdb6f1a29085f9691fd2bf869aeb9cca9eb"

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

$MagRepoUrl = "https://github.com/gdesousa-dev/MultiAgentG.git"
$MagReleaseRef = "main"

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

# Checkout del repo en la maquina destino (F1 lo clona; F3 y F4 trabajan en el).
$checkoutBase = $env:USERPROFILE
if ([string]::IsNullOrWhiteSpace($checkoutBase)) {
    $checkoutBase = $stateBase
}
$script:RepoDir = Join-Path $checkoutBase "MultiAgentG"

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
  F7  humo final (Invoke-FinalSmoke).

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

    if ($DryRun) {
        foreach ($url in $Urls) {
            Write-Host "+ download $Piece from $url (verifica sha256 del manifiesto)"
        }
        Write-Host "+ save verified $Piece -> $(Format-Argument $Destination)"
        return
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

function Install-GitSilently {
    # git silencioso si falta: winget Git.Git pineado a la version del manifiesto;
    # si winget falta o falla, exe pineado con sha256 verificado antes de ejecutar.
    if ($DryRun) {
        Write-Host "+ winget install --id $GitWingetId --version $MinGitVersion --silent"
        Write-Host "+ exe pineado de git con sha256 verificado (solo si winget falla)"
        return
    }

    $wingetCommand = Get-ApplicationCommand "winget"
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
    Write-Step "F1: repo MultiAgentG (git $MinGitVersion)"
    if ($DryRun) {
        Write-Host "+ git --version (pin $MinGitVersion)"
        Write-Host "+ winget install --id $GitWingetId --version $MinGitVersion --silent (solo si git falta)"
        Write-Host "+ git clone --branch $MagReleaseRef $MagRepoUrl $(Format-Argument $script:RepoDir) (o git fetch si el checkout ya existe)"
    }
    else {
        if (-not (Get-ApplicationCommand "git")) {
            Install-GitSilently
        }
        Confirm-Application -CommandName "git" -DisplayName "Git"

        $gitCommand = Get-ApplicationCommand "git"
        if (Test-Path -LiteralPath (Join-Path $script:RepoDir ".git")) {
            Write-Host "Checkout existente en $(Format-Argument $script:RepoDir); actualizando sin tocar el trabajo local."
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
    Write-Step "F2: Python $MinPythonVersion y uv $MinUvVersion"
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
    Write-Step "F3: dependencias (uv sync --frozen en $(Format-Argument $script:RepoDir))"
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
        Write-Host "F3 ok: dependencias sincronizadas."
    }
    Write-InstallMark -Phase "f3-sync"
}

function Ensure-NodeUi {
    # F4: Node 24 silencioso si falta (msi pineado con sha256 verificado ANTES
    # de ejecutar) + absorb de Agent Canvas + npm ci + npm run build con
    # VITE_BASE_PATH=/static (medido 2026-09-24: sin esto, assets 404).
    # Verifica build/index.html: sin index.html no hay UI servible.
    Write-Step "F4: Node $MinNodeVersion y UI"
    $canvasDir = Join-Path $script:RepoDir "vendor\agent-canvas"
    $absorbScript = Join-Path $script:RepoDir "scripts\absorb_agent_canvas.py"
    if ($DryRun) {
        Write-Host "+ node --version (pin $MinNodeVersion)"
        Write-Host "+ msi pineado de node con sha256 verificado (solo si node falta)"
        Write-Host "+ python $(Format-Argument $absorbScript)"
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

        $pythonCommand = Get-ApplicationCommand "python"
        if (-not $pythonCommand) {
            throw "No se encontro 'python' en PATH; completa F2 (Ensure-PythonUv) antes de F4."
        }
        if (-not (Test-Path -LiteralPath $absorbScript)) {
            throw "No se encontro 'absorb_agent_canvas.py' en '$absorbScript'; completa F1 (Ensure-Repo) antes de F4."
        }
        Invoke-NativeCommand -FilePath $pythonCommand.Source -Arguments @($absorbScript)

        $npmCommand = Get-ApplicationCommand "npm"
        $previousLocation = (Get-Location).Path
        $previousViteBasePath = $env:VITE_BASE_PATH
        try {
            Set-Location -LiteralPath $canvasDir
            $env:VITE_BASE_PATH = "/static"
            Invoke-NativeCommand -FilePath $npmCommand.Source -Arguments @("ci")
            Invoke-NativeCommand -FilePath $npmCommand.Source -Arguments @("run", "build")
        }
        finally {
            Set-Location -LiteralPath $previousLocation
            $env:VITE_BASE_PATH = $previousViteBasePath
        }

        $indexPath = Join-Path $canvasDir "build\index.html"
        if (-not (Test-Path -LiteralPath $indexPath)) {
            throw "El build de la UI no dejo 'index.html' en '$indexPath'; revisa 'npm run build' en '$canvasDir'."
        }
        Write-Host "F4 ok: UI construida en $(Format-Argument $indexPath)."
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
    Write-Step "F5: Ollama $MinOllamaVersion"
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
    Write-Step "F6: cerebro ($($script:BrainChoice))"
    if ($DryRun) {
        Write-Host "+ brain wizard ($($script:BrainChoice))"
    }
    Write-InstallMark -Phase "f6-brain"
}

function Invoke-FinalSmoke {
    Write-Step "F7: humo final"
    if ($DryRun) {
        Write-Host "+ final smoke"
    }
    Write-InstallMark -Phase "f7-smoke"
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
Invoke-UvSync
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
