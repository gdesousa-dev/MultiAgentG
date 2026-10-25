# Fase 2 de producto (lo que aún falta tras reverificación 2026-09-27)

> Reverificación profunda: suite 541/9, puertas verdes, humo vivo en buque
> (`server_info` 200, `/api/brains|modos|permisos|boveda` OK). Hallazgos
> corregidos: `server_info` ausente en rama vendor, `__version__` fósil
> en el venv (reinstalado editable 6.2.51).

## Hecho (no repetir)

Loop guiado + skill global, registro proveedores con toggles, failover
filtrado, `/api/brains`, Manage models, Preferences
unificado, modo claro + temas JSON, hooks con veto, projects/worktrees,
shortcuts + command menu, modos plan/build + preguntar/auto/bypass,
reglas granulares, imágenes en `/v1`, investigar (Tavily),
login local + bóveda, GitHub device flow, comandos custom + `/init`,
updater con aviso, sidecar, bitácora, onboarding, shell-env, canales,
deep links, drafts, prune, server_info en ambas ramas.

## Backlog priorizado

1. **`/undo` + historial de acciones** — exige log de operaciones del
   agente (vendor-side). Grande. Decidir: ¿dentro del vendor (parche
   de cableado) o fuera (proxy de herramientas)? Sin esto no hay redo.
2. **Rules por ruta** — hoy solo AGENTS.md global; el agente vendor no
   las consume. Mediano: capa de reglas nuestras inyectadas al contexto.
3. **Formatters al guardar** — el loop verifica, nadie formatea. Pequeño:
   `mag formato` por stack o hook en el servidor de ficheros.
4. **Share con link** — imposible sin nube (contradice local-first).
   Alternativa honesta: exportar conversación a md/zip (tenemos el zip
   de diagnóstico; falta el de conversación, que pide claves de sesión
   del vendor).
5. **ACP / IDE remotes / cliente Go** — fuera del Windows-local-first.
   No hacer salvo que cambie el producto.
6. **Plugins de terceros + SDK público** — cuando haya terceros, no antes.
7. **SSO/Teams/roles/facturación** — exige backend con cuentas.
   Bloqueado por decisión de producto (nube sí/no).
8. **Gateway propio de modelos** — exige backend con facturación.
   Misma puerta que 7.
9. **Shell Tauri + ventana única** — proyecto separado (diseño aprobado
   en spec aparte). Requiere Rust + Python embebido + CI.
10. **Badges Personal/Free, mobile pairing** — exigen cuenta cloud.
    Descartados con el dueño salvo que haya nube.

## Puertas de decisión del dueño

- Nube con cuentas sí/no (desbloquea 4, 7, 8, 10).
- Tauri ahora o después (desbloquea 9).
- Vendor: parche de cableado para 1–2 o superficie propia.
