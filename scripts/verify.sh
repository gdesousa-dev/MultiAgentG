#!/usr/bin/env sh
# Verificacion reproducible de MultiAgentG (envoltorio de scripts/verify.py).
#
# Uso: scripts/verify.sh [--rapido] [--estricto] [--listar]
#
# Cada comprobacion acaba en OK, FALLO o NO VERIFICADO (con su motivo). Sale con
# codigo 1 si alguna falla; con --estricto, tambien si alguna queda sin verificar.
set -eu

raiz="$(cd "$(dirname "$0")/.." && pwd)"
cd "$raiz"

if [ -x ".venv/bin/python" ]; then
    python_bin=".venv/bin/python"
elif [ -x ".venv/Scripts/python.exe" ]; then
    python_bin=".venv/Scripts/python.exe"
else
    python_bin="$(command -v python3 || command -v python || true)"
fi
if [ -z "$python_bin" ]; then
    echo "No hay Python: crea el entorno con 'uv sync' y vuelve a ejecutar." >&2
    exit 2
fi

estado=0
"$python_bin" scripts/verify.py "$@" || estado=$?
exit "$estado"
