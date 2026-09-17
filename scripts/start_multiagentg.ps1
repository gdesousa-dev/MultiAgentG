# start_multiagentg.ps1 - Inicia MultiAgentG con UI y agente autónomo
$ErrorActionPreference = "Continue"

$repoPath = "D:\MultiAgentG"
cd $repoPath

Write-Host "=== Iniciando MultiAgentG ===" -ForegroundColor Cyan
Write-Host "1. Iniciando interfaz gráfica..." -ForegroundColor Green
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$repoPath'; uv run mag server"

Write-Host "2. Iniciando agente autónomo v2..." -ForegroundColor Green
python scripts/autonomous_agent_v2.py --loop --interval 120 --test-dir D:\test-web
