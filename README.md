# MultiAgentG

Agente de **ejecución de código en local**, dirigido por un cerebro remoto.

No es un chat. Abre una carpeta de tu equipo, arranca un agente de código,
transmite lo que hace en tiempo real y **te pide permiso antes de actuar**.

---

## Estado actual

Este repositorio sigue una **arquitectura por capas estándar** (Presentation → Application → Domain → Infrastructure).

Arquitectura detallada en [`docs/ARCHITECTURE_LAYERS.md`](docs/ARCHITECTURE_LAYERS.md).

- Presentación ✅
- Application ✅ (parcial)
- Domain ✅
- Infrastructure ✅

Plan completo de migración en `docs/plans/PLAN_CAPAS.md`.

---

## Instalación

Requiere **Python 3.14** y `uv`.

```bash
git clone https://github.com/gdesousarya-lang/MultiAgentG.git
cd MultiAgentG
uv sync
```

## Uso

La superficie nueva:

```bash
uv run mag version --verbose
uv run mag doctor
```

`mag doctor` comprueba el entorno y **no modifica nada**:

```
[ ok ] python       Python 3.14.7
[ ok ] puerto       127.0.0.1:8082 libre
[ ok ] estado       /home/user/.multiagentg
[ ok ] instancia    lock disponible
[warn] agentes      ningún agente de código en PATH
[skip] ollama       no hay nada en 127.0.0.1:11434
```

Exit code 1 si algo bloquea. Los avisos no fallan: una instalación limpia sin
agente es un estado normal.

funcionando sin cambios durante la migración. Su documentación original está en

## Desarrollo

```bash
uv run pytest          # ambas suites: la heredada y la nueva
uv run ruff check .
uv run ty check src
```

---

## Diseño

Arquitectura por capas estándar de la industria:

```
┌─────────────────────────────────────────────────────────────┐
│                   Presentation Layer                        │
│  (UI Web + Electron Desktop + CLI Entry Points)              │
├─────────────────────────────────────────────────────────────┤
│                    Application Layer                         │
│  (Business Logic, Session Management, Task Orchestration)   │
├─────────────────────────────────────────────────────────────┤
│                      Domain Layer                            │
│  (Core Models, Contracts, Failures, Harness Protocols)     │
├─────────────────────────────────────────────────────────────┤
│                 Infrastructure Layer                           │
│  (API Server, Security, Storage, Process Management)        │
└─────────────────────────────────────────────────────────────┘
```

**Tres decisiones que definen el proyecto:**

**1. Ejecuta, no conversa.** El núcleo son 4 conceptos: sesión (una carpeta),
turno (una petición), evento (lo que el agente emite) y pregunta (cuando pide
permiso).

**2. Seguro por defecto.** El servidor escucha en `127.0.0.1` con
autenticación siempre activa.

**3. La inteligencia se mide, no se opina.** El orden de respaldo entre modelos
saldrá de `mag bench`, no de una lista tecleada a mano.

## Deuda conocida

  ficheros**. Pendiente de migración según plan en `docs/plans/PLAN_CAPAS.md`.
- **`REPO_ARCHIVE_URL`** apunta a `gdesousarya-lang/MultiAgentG`. Verificar que
  coincide con la visibilidad real del repo.
- **Electron Desktop** está en desarrollo, ver [`electron/`](electron/) para estado actual.

## Origen y licencia

Deriva de free-claude-code, Copyright (c) 2026 Ali Khokhar, MIT.
El detalle de qué se copia y qué se descarta está en

MIT. Ver [`LICENSE`](LICENSE).

"Claude" y "Claude Code" son marcas de Anthropic. Este proyecto no está
afiliado ni respaldado por Anthropic.
