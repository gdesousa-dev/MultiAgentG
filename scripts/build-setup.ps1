# build-setup.ps1 - construye el instalador de MultiAgentG.
#
# 1. Compila la ventana de escritorio (cargo build --release --locked en
#    desktop-tauri). Hace falta Rust y Visual Studio Build Tools: en ESTA maquina,
#    no en la del usuario.
# 2. Fija la version del programa que F1 dejara en el equipo del usuario: el
#    commit actual (P-029). El commit tiene que estar en origin, porque el
#    instalador lo clona de alli; si no, F1 fallaria en la maquina del usuario.
# 3. Compila installer\install-mag-online.iss con ISCC (Inno Setup 6).
#
# Salida: installer\Output\setup-MultiAgentG-online-<version>.exe, con su tamano
# y su sha256 (el que hay que comparar antes de ejecutarlo en otra maquina).
#
# Uso:
#   .\scripts\build-setup.ps1
#   .\scripts\build-setup.ps1 -Ref v6.2.56      # una etiqueta
#   .\scripts\build-setup.ps1 -SinComprobarRemoto   # solo para pruebas locales
[CmdletBinding()]
param(
    # Commit completo o etiqueta v... que F1 instalara. Por defecto, HEAD.
    [string] $Ref = "",
    # No exigir que el commit este en origin (el instalador no podra clonarlo).
    [switch] $SinComprobarRemoto,
    # No recompilar la ventana: usa el .exe que ya hay.
    [switch] $SinCompilarVentana
)

$ErrorActionPreference = "Stop"
$raiz = Split-Path -Parent $PSScriptRoot
$ventana = Join-Path $raiz "desktop-tauri\target\release\multiagentg-desktop.exe"

function Buscar-Iscc {
    foreach ($candidato in @(
            (Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe"),
            (Join-Path ${env:ProgramFiles(x86)} "Inno Setup 6\ISCC.exe"),
            (Join-Path $env:ProgramFiles "Inno Setup 6\ISCC.exe"))) {
        if (Test-Path -LiteralPath $candidato) { return $candidato }
    }
    $enPath = Get-Command ISCC.exe -ErrorAction SilentlyContinue
    if ($enPath) { return $enPath.Source }
    throw "No se encontro ISCC.exe (Inno Setup 6)."
}

Push-Location $raiz
try {
    if ([string]::IsNullOrWhiteSpace($Ref)) {
        $Ref = (git rev-parse HEAD).Trim()
        if ($LASTEXITCODE -ne 0) { throw "git rev-parse HEAD fallo." }
    }
    elseif ($Ref -notmatch '^[0-9a-f]{40}$' -and $Ref -notmatch '^v\d') {
        throw "-Ref debe ser un commit completo o una etiqueta v...: '$Ref'."
    }

    $sucio = git status --porcelain --untracked-files=no
    if ($sucio) {
        Write-Warning "Hay cambios sin commitear: la ventana se compila con ellos, pero F1 instalara el commit $Ref sin ellos."
    }

    if (-not $SinComprobarRemoto) {
        git fetch origin --quiet
        $contenido = git branch -r --contains $Ref 2>$null
        if ([string]::IsNullOrWhiteSpace(($contenido | Out-String))) {
            throw "El commit $Ref no esta en origin: el instalador lo clona de alli y F1 fallaria. Haz push primero o usa -SinComprobarRemoto para una prueba local."
        }
    }

    if (-not $SinCompilarVentana) {
        Write-Host "+ cargo build --release --locked (desktop-tauri)"
        Push-Location (Join-Path $raiz "desktop-tauri")
        try {
            cargo build --release --locked
            if ($LASTEXITCODE -ne 0) { throw "cargo build --release fallo con codigo $LASTEXITCODE." }
        }
        finally { Pop-Location }
    }
    if (-not (Test-Path -LiteralPath $ventana)) {
        throw "No esta la ventana compilada: $ventana"
    }

    $iscc = Buscar-Iscc
    Write-Host "+ ISCC /DMagRef=$Ref /DDesktopExe=<ventana> installer\install-mag-online.iss"
    & $iscc /Q "/DMagRef=$Ref" "/DDesktopExe=$ventana" (Join-Path $raiz "installer\install-mag-online.iss")
    if ($LASTEXITCODE -ne 0) { throw "ISCC fallo con codigo $LASTEXITCODE." }

    $setup = Get-ChildItem (Join-Path $raiz "installer\Output") -Filter "setup-MultiAgentG-online-*.exe" |
        Sort-Object LastWriteTime -Descending | Select-Object -First 1
    $hash = (Get-FileHash -LiteralPath $setup.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
    Write-Host ""
    Write-Host "Instalador: $($setup.FullName)"
    Write-Host ("Tamano:     {0:N1} MB" -f ($setup.Length / 1MB))
    Write-Host "Version:    $Ref"
    Write-Host "sha256:     $hash"
}
finally {
    Pop-Location
}
