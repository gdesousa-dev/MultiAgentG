<!-- Migrated on 2026-10-25 from docs/superpowers/specs/2026-09-26-loop-post-pr-design.md (commit ac7256c4); body unchanged. -->
# Spec 002 · Post-PR loop

- **Status:** implemented
- **Approval:** 2026-09-26, in conversation (body: "Aprobado en charla el 2026-09-26"); the approver is not named
- **Origin:** `docs/superpowers/specs/2026-09-26-loop-post-pr-design.md`, first commit ac7256c4 2026-09-26
- **Decisions:** none recorded

## Revisions

| Rev | Date | What it delivers or changes | Tasks | Status |
|---|---|---|---|---|
| r1 | 2026-09-26 | the guided generic post-PR loop: pure domain and triggers, the orchestrator with three retries per phase and batch, the git, checks and tasks adapters, `mag loop-post-pr` and the manual CI workflow | `tasks-r1.md` | done |
| r2 | — | as far as the owner approves: `loop-post-pr.yml` run once through `workflow_dispatch` (inventory item 37); the refactor and hardening phases, the guided pauses, the `loop/post-*` branch and the batch revert, designed but not built (item 38); the automatic CI path (b) and its exclusion of `pull_request_target` (item 40) | `tasks-r2.md` | not opened |

---
# Loop post-PR genérico guiado — spec de diseño

> Aprobado en charla el 2026-09-26 (secciones 1–5 + 10 esquinas + gatillos +
> enterprise por defecto). Núcleo simple-abierto; detalle en apéndices.
> Estado: diseño validado, sin implementar.

## 1. Objetivo y garantías

Loop genérico post-PR que deja el repo mejor que lo encontró o igual, nunca peor.

1. Ante un fallo de verificación **no revierte a la primera**: entra en sub-loop
   `ir al fallo → analizar → entender → corregir → re-verificar`, hasta 3
   intentos por fase y lote.
2. Solo revierte el lote como último recurso si agota intentos o deja el repo
   peor que la foto base; lo marca en informe como `no resuelto + evidencia`.
3. Refactor profundo siempre con red (tests/lint/types detrás de cada lote).
4. Nunca toca `main` ni pushea. Trabaja en rama `loop/post-<PR>`, un commit
   local por lote en verde (`refactor(x): …`, `harden(y): …`). Lo rojo no se
   commitea: va al informe con logs. Nunca toca secretos/`.env`, ni cierra
   Issues, ni sube `major` de deps, ni borra ficheros de estado: todo eso solo
   se propone. El humano decide el merge.

## 2. Fases

0. **Arranque**: exige árbol limpio, crea `loop/post-<PR>`, recoge entradas.
1. **Foto base**: detecta stack, corre lint/format/types/tests, guarda
   verde/rojo previo.
2. **Refactor**: en lotes pequeños, cada uno con su sub-loop de reintento.
   El lote que no queda verde se aparca y se sigue con el siguiente.
3. **Hardening**: calidad + audit deps + secretos + permisos + deuda documentada.
4. **Tareas**: propone actualización de pendientes/en curso, no cierra nada solo.
5. **Informe**: qué cambió por fase con evidencia, qué quedó sin resolver y con
   qué prompt pedir la siguiente ronda.

**Paradas guiadas**: pausa tras 1, 2 y 3. El humano dice
`sigue / más X intentos a Y / para`.

## 3. Entradas y salida

Entradas:

- `PR <ID>` o `rama vs base` (ej. `rama actual vs main`): el loop saca qué
  ficheros tocó el PR y profundiza ahí primero, no en todo el repo a ciegas.
- Extra del humano por ronda (ej. `"prioriza auth, no toques migraciones"`).
  El extra manda sobre el genérico.
- Límites: `max intentos = 3` por fase y lote; `paths prohibidos`; `no-go`
  (ej. no subir majors sin permiso). `full` fuerza las 10 esquinas.

Salida — informe único por ronda:

- por fase: `verde/rojo antes → después + comando + evidencia + commits`.
- `no resueltos`: dónde falló, qué entendió, qué intentó en cada intento.
- `siguiente prompt sugerido`: copiable, ej.
  `en loop/post-42 dale 2 intentos al lote auth que quedó rojo, sin tocar
  migraciones`. La siguiente ronda retoma rama y foto, no empieza de cero.

## 4. Guardarraíles y rollback

- Todo en `loop/post-<PR>`; árbol limpio al arrancar o no arranca.
- Un commit local por lote en verde. Lo rojo queda sin commitear + informe.
- Reintento antes que revertir (3 intentos); revertir lote solo si queda peor
  que la foto base.
- Prohibidos duros: push, merge a `main`, secretos/`.env`, cerrar Issues,
  `major` de deps, borrar ficheros de estado.
- Parada: rompe foto base, humano dice `para`, o max intentos.

## 5. Guiado + cierre de ronda

- Pausas tras foto base, refactor y hardening.
- Más intentos con el prompt sugerido del informe.
- Cierre: informe + rama con commits verdes + lista para PR. Merge humano.
- Éxito: todo verde o mejor que foto base + 0 rojos nuevos + tareas propuestas.

## Apéndice A — 10 esquinas (enterprise por defecto)

1. Alcance PR + superficie: blast radius + entry points/CLIs/scripts/CI
   ejecutables.
2. Stack y foto base: detección de stack + lint/format/types/tests.
3. Salud de código: muerto, duplicados, capas, nombres, simplificar.
4. Tests esquina + gates: huérfanos, skips, sin asserts, cobertura del blast
   radius, flakys nuevos.
5. Config/env/deps: `.env.example`, pins, lockfiles, majors.
6. Seguridad: secretos, audit CVE, SAST básico, permisos, OWASP base.
7. Contratos/migraciones: APIs públicas, esquema, plan migración + rollback.
8. Docs + trazabilidad: README/ARCH/HANDOFF, changelog, SBOM/licencias,
   breaking changes.
9. Tareas + gobernanza: Issues/PRs/TODOs/estado, duplicados, CODEOWNERS,
   sin auto-merge.
10. Runtime + informe: logs/métricas si toca runtime; informe
    bloqueante/aviso + siguiente prompt.

## Apéndice B — gatillos (cómo se entera el loop)

Base: `git diff --name-only <base>...<head>` + ficheros del PR.

- `pyproject/lock/package.json` tocados → 5 full + SBOM de 8.
- `migrations/*`, `schema.*`, `openapi.*`, `proto/*` o cambio de firma
  pública → 7 full.
- `src/server*`, handlers, workers, `api/*` tocados → 10 runtime.
- Solo `docs/*.md`/`tests/*` y < 5 ficheros → modo ligero (1+2+9), resto aviso.
- Tag release o cambio de deps → 8 changelog completo.
- Extra humano manda siempre: `full` fuerza las 10, `solo X` limita.

## Apéndice C — severidad

- `bloqueante`: base roja, secretos, tests rotos, CVE en deps tocadas,
  breaking sin plan. Para el loop.
- `aviso`: resto enterprise. Sale en informe, no para el loop.

## Apéndice D — invocación (decisión: manual primero)

- a) Manual guiado primero: `mag loop-post-pr --pr <ID> --extra "..."` en
  local, con pausas e informe.
- b) CI post-merge preparado después: workflow que corre el ciclo y abre PR
  nuevo (bloqueado hoy por billing P-012: aunque se cree, no corre en CI).
