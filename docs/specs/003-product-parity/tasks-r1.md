<!-- Migrated on 2026-10-25 from docs/superpowers/plans/2026-09-27-paridad-fase2.md (commit dc886d81); body unchanged. -->
# Tasks r1 · Spec 003 · Product parity

- **Status:** open
- **Approval:** not recorded (pre-workflow)
- **Origin:** `docs/superpowers/plans/2026-09-27-paridad-fase2.md`, first commit f5418d41 2026-09-27
- **Decisions:** ADR-0011 (items 1, 2 and 4 depend on the vendored agent server) and ADR-0055 (the evidence of item 9)

## Tasks

| ID | Task | Status | Evidence |
|---|---|---|---|
| 1 | `/undo` and action history | done | `mag deshacer` (`src/multiagentg/presentation/cli.py:341`), `/api/deshacer` (`src/multiagentg/infrastructure/agent_server/mag_api.py:489`), the "Deshacer" screen (`vendor/agent-canvas/src/routes/mag-preferences.tsx:59`); built on git snapshots per turn (`src/multiagentg/infrastructure/ops_historial.py:1`), not on an agent operation log; `tests/multiagentg/test_deshacer_cli.py`, `test_ops_historial.py`; commit 6df787f8 |
| 2 | Rules per path | done | `src/multiagentg/infrastructure/reglas.py:1`; `tests/multiagentg/test_reglas.py`; commits 6df787f8, bcb215cc |
| 3 | Formatters | done | `mag formato` (`src/multiagentg/presentation/cli.py:351`), `src/multiagentg/infrastructure/formato.py`; `tests/multiagentg/test_formato.py`, `test_formato_cli.py`; commit 6df787f8 |
| 4 | Share with a link, or export a conversation | pending | only the diagnostics zip exists (`/api/diagnostico`, `src/multiagentg/infrastructure/agent_server/mag_api.py:712`); the conversation export is missing, and a share link waits for the owner's cloud gate |
| 5 | ACP, IDE remotes, Go client | pending | not to be done unless the product changes (body item 5) |
| 6 | Third-party plugins and a public SDK | pending | waits until there are third parties (body item 6) |
| 7 | SSO, teams, roles, billing | pending | blocked by the owner's cloud gate (cloud with accounts yes/no) |
| 8 | Own model gateway | pending | blocked by the same gate as item 7 |
| 9 | Tauri shell and single window | done | `desktop-tauri/src/main.rs` (commit bcb215cc); the window starts the engine with its own token and free port and keeps one instance (commit 05cd19bd) |
| 10 | Personal/Free badges, mobile pairing | pending | discarded with the owner unless there is a cloud (body item 10); waits for the owner's cloud gate |

---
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
