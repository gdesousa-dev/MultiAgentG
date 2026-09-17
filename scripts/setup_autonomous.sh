#!/usr/bin/env bash
# setup_autonomous.sh — Linux secundario (compatible con Windows setup)
# Uso: bash scripts/setup_autonomous.sh

set -e

echo "=== MultiAgentG — Setup Autónomo Linux ==="

# 1. Python 3.14
echo "[1/5] Verificando Python 3.14..."
if ! command -v python3.14 &> /dev/null; then
    echo "  Python 3.14 no encontrado — intenta uv python install 3.14"
    if command -v uv &> /dev/null; then
        uv python install 3.14
    else
        echo "  Instala uv: curl -LsSf https://astral.sh/uv/install.sh | sh"
        exit 1
    fi
fi
python3.14 --version || python3 --version

# 2. uv
echo "[2/5] Verificando uv..."
if ! command -v uv &> /dev/null; then
    echo "  Instalando uv..."
    curl -LsSf https://astral.sh/uv/install.sh | sh
    export PATH="$HOME/.local/bin:$PATH"
fi
uv --version
uv python install 3.14 || true

# 3. Repo
echo "[3/5] Repo..."
if [ ! -d ".git" ]; then
    if [ -d "MultiAgentG" ]; then
        cd MultiAgentG
    else
        git clone https://github.com/gdesousarya-lang/MultiAgentG.git
        cd MultiAgentG
    fi
fi
git remote -v
git log --oneline -5

# 4. .env
echo "[4/5] .env..."
if [ ! -f ".env" ]; then
    cat > .env << 'EOF'
# MultiAgentG — claves locales, NUNCA commitear
ANTHROPIC_API_KEY=
OPENAI_API_KEY=
GITHUB_TOKEN=
OLLAMA_BASE_URL=http://127.0.0.1:11434
EOF
    echo "  Creado .env de ejemplo — edita con tus claves"
fi

# 5. Deps y verificación
echo "[5/5] Instalando y verificando..."
uv sync --extra dev
uv run mag version --verbose
uv run mag doctor
uv run pytest tests/multiagentg/ -v --noconftest -o addopts="" -p no:xdist

echo ""
echo "=== Setup completado ==="
echo "Siguiente:"
echo "  ./scripts/autonomous_agent.sh --install-cron  # cron cada 30 min"
echo "  ./scripts/autonomous_agent.sh                 # foreground una vez"
echo "  ./scripts/final_validation.sh"
