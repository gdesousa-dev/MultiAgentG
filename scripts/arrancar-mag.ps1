# arrancar-mag.ps1 — Abre MultiAgentG: arranca el servidor y el navegador.
#
# Sin argumentos raros: usa ~/MultiAgentG instalado por el setup.
# El token Bearer sale una vez por consola (o MAG_AUTH_TOKEN si ya existe).

param(
    [int] $Port = 8082
)

$ErrorActionPreference = "Stop"

$repo = Join-Path $env:USERPROFILE "MultiAgentG"
$mag = Join-Path $repo ".venv\Scripts\mag.exe"
if (-not (Test-Path -LiteralPath $mag)) {
    throw "No está instalado en '$repo': ejecuta antes el setup."
}

if ([string]::IsNullOrWhiteSpace($env:MAG_AUTH_TOKEN)) {
    $alfabeto = (48..57) + (65..90) + (97..122)
    $env:MAG_AUTH_TOKEN = -join ($alfabeto | Get-Random -Count 32 | ForEach-Object { [char]$_ })
    Write-Host "Token de esta sesión (solo se muestra una vez):"
    Write-Host $env:MAG_AUTH_TOKEN
}

$proceso = Start-Process -FilePath $mag -ArgumentList @("server", "--port", "$Port") -PassThru -WindowStyle Minimized
try {
    $listo = $false
    for ($i = 0; $i -lt 60; $i++) {
        Start-Sleep -Seconds 2
        try {
            $r = Invoke-WebRequest -Uri "http://127.0.0.1:$Port/api/server_info" -TimeoutSec 3 -UseBasicParsing
            if ($r.StatusCode -eq 200) { $listo = $true; break }
        } catch {
            # aún arrancando (el vendor tarda); se reintenta
        }
    }
    if (-not $listo) {
        throw "El servidor no respondió en 2 minutos en el puerto $Port."
    }
    Start-Process "http://127.0.0.1:$Port/static/index.html"
    Write-Host "MultiAgentG abierto en el navegador. Cierra esta ventana para detenerlo."
    Wait-Process -Id $proceso.Id
}
finally {
    if (-not $proceso.HasExited) {
        Stop-Process -Id $proceso.Id -Force
    }
}
