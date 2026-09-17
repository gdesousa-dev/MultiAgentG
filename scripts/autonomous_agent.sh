#!/usr/bin/env bash
# autonomous_agent.sh — Linux wrapper

set -e

REPO="."
LOOP=""
INTERVAL=1800

while [[ $# -gt 0 ]]; do
    case $1 in
        --loop) LOOP="--loop"; shift ;;
        --interval) INTERVAL="$2"; shift 2 ;;
        --repo) REPO="$2"; shift 2 ;;
        --install-cron)
            echo "Instalando cron cada 30 min..."
            CRON_CMD="cd $(realpath $REPO) && uv run python scripts/autonomous_agent.py --once >> local_validation.log 2>&1"
            (crontab -l 2>/dev/null; echo "*/30 * * * * $CRON_CMD") | crontab -
            echo "Cron instalado. Ver con crontab -l"
            exit 0
            ;;
        *) shift ;;
    esac
done

if [ "$LOOP" = "--loop" ]; then
    uv run python scripts/autonomous_agent.py --repo "$REPO" --loop --interval "$INTERVAL"
else
    uv run python scripts/autonomous_agent.py --repo "$REPO" --once
fi
