# Linux half of .github/workflows/install-smoke.yml, run as root in a fresh Ubuntu:
# a new user installs "From source", talks, updates, finds the talk, uninstalls.
# Needs OLD_REF, NEW_REF, GITHUB_SERVER_URL and GITHUB_REPOSITORY.
set -euxo pipefail

export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -qqy git curl python3 sudo tmux > /dev/null
useradd --create-home --shell /bin/bash magtest
install -d -o magtest /tmp/smoke
cp scripts/install_smoke.py /tmp/install_smoke.py
python3 /tmp/install_smoke.py llm > /dev/null 2>&1 &
trap 'kill $!' EXIT

mag=/home/magtest/MultiAgentG/.venv/bin/mag
smoke() { sudo -iu magtest python3 /tmp/install_smoke.py "$@"; }

sudo -iu magtest sh -c 'curl -LsSf https://astral.sh/uv/0.12.13/install.sh | sh'
smoke snapshot --home /home/magtest --file /tmp/smoke/before.json

sudo -iu magtest env REF="$OLD_REF" URL="$GITHUB_SERVER_URL/$GITHUB_REPOSITORY.git" bash -euxo pipefail <<'USER'
git clone "$URL" MultiAgentG
cd MultiAgentG
git checkout --detach "$REF"
uv sync --locked
uv run mag doctor
uv run mag brain connect ollama --kind local --base-url http://127.0.0.1:11434/v1
uv run mag brain use ollama qwen3:8b
uv run mag health
USER
smoke create --mag "$mag" --file /tmp/smoke/conversation

sudo -iu magtest env REF="$NEW_REF" bash -euxo pipefail <<'USER'
cd MultiAgentG
git fetch origin
git checkout --detach "$REF"
uv sync --locked
# Earlier versions wrote here. The one under test must not bring it back.
rm -rf "$HOME/.openhands"
USER
smoke find --mag "$mag" --file /tmp/smoke/conversation

sudo -iu magtest bash -euxo pipefail <<'USER'
cd MultiAgentG
uv run mag uninstall --purge --yes
cd
rm -rf MultiAgentG
python3 /tmp/install_smoke.py left --home "$HOME" --file /tmp/smoke/before.json --tool work --tool "Mi proyecto" --tool .cache/uv --tool .local/share/uv
USER
