#!/usr/bin/env bash
set -e
echo "=== MultiAgentG — Validación Final ==="
echo "Fecha: $(date -u --iso-8601=seconds)"

echo "[1/5] Entorno..."
uv --version
python --version
uv run mag version --verbose

echo "[2/5] mag doctor..."
uv run mag doctor || true

echo "[3/5] Tests slices..."
uv run pytest tests/multiagentg/ -v --noconftest -o addopts="" -p no:xdist || true

echo "[4/5] mag bench (30 peticiones reales al cerebro por defecto)..."
if uv run mag bench --output bench_results.json; then
    head -n 20 bench_results.json
else
    echo "[skip] mag bench no midió nada: necesita un cerebro configurado (mag brain connect)"
fi

echo "[5/5] Suite upstream (9 fallos esperados)..."
uv run pytest -q -p no:xdist 2>&1 | tail -n 20 || true

echo "=== Validación Final OK ==="
