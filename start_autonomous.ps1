# Script para iniciar MultiAgentG en modo loop
# Ejecutar como usuario normal (no requiere admin)
# Se puede poner en inicio automático de Windows

$ErrorActionPreference = "Continue"

Write-Host "=== Iniciando MultiAgentG Autónomo ===" -ForegroundColor Cyan
Write-Host "Modo: Loop cada 30 minutos" -ForegroundColor Green
Write-Host "Presiona Ctrl+C para detener" -ForegroundColor Yellow

cd D:\MultiAgentG
& .\scripts\autonomous_agent.ps1 -Loop
