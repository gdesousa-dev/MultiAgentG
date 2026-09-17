# setup_autonomous.ps1 - Configura MultiAgentG autonomo en Windows (primario)
# Uso: powershell -ExecutionPolicy Bypass -File scripts/setup_autonomous.ps1
# Lo ejecutas UNA vez con tu agente local, queda autonomo.

$ErrorActionPreference = "Stop"

Write-Host "=== MultiAgentG - Setup Autonomo Windows ===" -ForegroundColor Cyan

# 1. Verificar admin (opcional, no requerido)
$isAdmin = ([Security.Principal.WindowsPrincipal] [Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) {
    Write-Host "[warn] No eres admin - OK, no se requiere para pipx/uv" -ForegroundColor Yellow
}

# 2. Python 3.14
Write-Host "`n[1/6] Verificando Python 3.14..." -ForegroundColor Green
$python = Get-Command python -ErrorAction SilentlyContinue
if (-not $python) { $python = Get-Command python3 -ErrorAction SilentlyContinue }
$pyVersion = & python --version 2>&1
Write-Host "  Python: $pyVersion"
if ($pyVersion -notmatch "3\.14") {
    Write-Host "  [warn] Se requiere Python 3.14, tienes $pyVersion - instalando con winget..." -ForegroundColor Yellow
    try {
        winget install Python.Python.3.14 --accept-package-agreements --accept-source-agreements
        $env:Path = [System.Environment]::GetEnvironmentVariable("Path","Machine") + ";" + [System.Environment]::GetEnvironmentVariable("Path","User")
    } catch {
        Write-Host "  Instala Python 3.14 manualmente desde https://www.python.org/downloads/" -ForegroundColor Red
        exit 1
    }
}

# 3. uv
Write-Host "`n[2/6] Verificando uv >=0.12.13..." -ForegroundColor Green
$uv = Get-Command uv -ErrorAction SilentlyContinue
if (-not $uv) {
    Write-Host "  uv no encontrado - instalando..." -ForegroundColor Yellow
    try {
        powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
        $env:Path = "$env:USERPROFILE\.local\bin;$env:Path"
    } catch {
        Write-Host "  Instala uv: https://docs.astral.sh/uv/getting-started/installation/" -ForegroundColor Red
        exit 1
    }
}
& uv --version
& uv python install 3.14

# 4. Node >=22.6 (opcional, solo para 8 tests de pi_extension)
Write-Host "`n[3/6] Verificando Node.js..." -ForegroundColor Green
$node = Get-Command node -ErrorAction SilentlyContinue
if ($node) {
    $nodeVer = & node --version
    Write-Host "  Node: $nodeVer"
    if ($nodeVer -match "v(\d+)\.") {
        $major = [int]$matches[1]
        if ($major -lt 22) {
            Write-Host "  [warn] Node $nodeVer menor a 22.6 - 8 tests fallaran (esperado). Actualiza con winget install OpenJS.NodeJS" -ForegroundColor Yellow
        }
    }
} else {
    Write-Host "  [skip] Node no encontrado - opcional, solo afecta 8 tests" -ForegroundColor Yellow
}

# 5. Clonar / actualizar repo
Write-Host "`n[4/6] Repo MultiAgentG..." -ForegroundColor Green
if (-not (Test-Path ".git")) {
    Write-Host "  No es un repo git - clonando..."
    $repoUrl = "https://github.com/gdesousarya-lang/MultiAgentG.git"
    if (Test-Path "MultiAgentG") {
        Set-Location MultiAgentG
    } else {
        git clone $repoUrl
        Set-Location MultiAgentG
    }
}
git remote -v
Write-Host "  Rama actual: $(git branch --show-current)"
Write-Host "  Ultimos commits:"
git log --oneline -5

# 6. Env y deps
Write-Host "`n[5/6] Instalando dependencias..." -ForegroundColor Green
if (-not (Test-Path ".env")) {
    Write-Host "  Creando .env de ejemplo..."
    @"
# MultiAgentG - claves locales, NUNCA commitear
# Copia este fichero a .env y pon tus claves reales
ANTHROPIC_API_KEY=
OPENAI_API_KEY=
GITHUB_TOKEN=
# Para modo local-only opcional
OLLAMA_BASE_URL=http://127.0.0.1:11434
"@ | Out-File -Encoding utf8 .env
    Write-Host "  [info] Edita .env con tus claves si vas a usar proveedores remotos" -ForegroundColor Yellow
}

& uv sync --group dev
if ($LASTEXITCODE -ne 0) { throw "uv sync fallo" }

Write-Host "`n[6/6] Verificacion inicial..." -ForegroundColor Green
& uv run mag version --verbose
& uv run mag doctor
& uv run python -m pytest tests/multiagentg/ -v --noconftest -o addopts="" -p no:xdist

Write-Host "`n=== Setup completado ===" -ForegroundColor Cyan
Write-Host "Siguiente: configura el agente autonomo que queda en marcha" -ForegroundColor Green
Write-Host "  .\scripts\autonomous_agent.ps1 -InstallTask   # instala tarea programada cada 30 min"
Write-Host "  .\scripts\autonomous_agent.ps1               # ejecuta una vez en foreground para probar"
Write-Host "  .\scripts\final_validation.ps1               # validacion completa final"

# Crear acceso directo para agente local si existe
if (Test-Path "$env:USERPROFILE\Desktop") {
    Write-Host "`n[info] Repo listo en: $((Get-Location).Path)" -ForegroundColor Yellow
}
