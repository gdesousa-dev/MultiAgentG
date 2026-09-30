<#
.SYNOPSIS
  Verificacion reproducible de MultiAgentG (envoltorio de scripts/verify.py).

.DESCRIPTION
  Ejecuta las puertas de calidad y las comprobaciones funcionales. Cada una acaba
  en OK, FALLO o NO VERIFICADO (con su motivo). Sale con codigo 1 si alguna falla;
  con -Estricto, tambien si alguna queda sin verificar.

.EXAMPLE
  .\scripts\verify.ps1 -Rapido
#>
[CmdletBinding()]
param(
    # Omite la suite completa de pytest.
    [switch] $Rapido,
    # Trata NO VERIFICADO como fallo.
    [switch] $Estricto,
    # Lista los nombres de las comprobaciones y sale.
    [switch] $Listar
)

$ErrorActionPreference = "Stop"
$raiz = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $raiz

$python = Join-Path $raiz ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $python)) {
    $python = (Get-Command python -ErrorAction SilentlyContinue).Source
}
if ([string]::IsNullOrWhiteSpace($python)) {
    throw "No hay Python: crea el entorno con 'uv sync' y vuelve a ejecutar."
}

$argumentos = @("scripts/verify.py")
if ($Rapido) { $argumentos += "--rapido" }
if ($Estricto) { $argumentos += "--estricto" }
if ($Listar) { $argumentos += "--listar" }

& $python @argumentos
exit $LASTEXITCODE
