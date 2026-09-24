# MultiAgentG

Agente de **ejecución de código en local**, dirigido por un cerebro remoto.

No es un chat. Abre una carpeta de tu equipo, arranca un agente de código,
transmite lo que hace en tiempo real y **te pide permiso antes de actuar**.

---

## Estado actual

Este repositorio sigue una **arquitectura por capas estándar** (Presentation → Application → Domain → Infrastructure).

Arquitectura detallada en [`docs/ARCHITECTURE_LAYERS.md`](docs/ARCHITECTURE_LAYERS.md).

Estado de migración desde código heredado:
- Presentación ✅
- Application ✅ (parcial)
- Domain ✅
- Infrastructure ✅

Plan completo de migración en `docs/plans/PLAN_CAPAS.md`.

depender de clones externos. Qué copiar de cada uno y con qué licencia está en

---

## Instalación

Requiere **Python 3.14** y `uv`.

```bash
git clone https://github.com/gdesousa-dev/MultiAgentG.git
cd MultiAgentG
uv sync
```

## Uso

La superficie nueva:

```bash
uv run mag version --verbose
uv run mag doctor
uv run mag capas               # arquitectura por capas: mapa y regla de dependencias
```

## Estructura por capas

El código está en cuatro capas, y las dependencias **solo apuntan hacia abajo**:
`domain` (modelos y reglas puras) → `application` (casos de uso) →
`infrastructure` (disco, procesos, red) → `presentation` (CLI e interfaz).

```
src/multiagentg/
├── domain/          models · harness · failures · json_types
├── application/     bench · ladder
├── infrastructure/  api · store · runner · git · installer · doctor
├── presentation/    cli · ui
```

Seis reglas, y se comprueban, no se dibujan (R1 capa declarada · R2 nada sube de
capa · R3 solo presentación importa el tooling · **R4 el núcleo no toca el borde**
· R5 el grafo de componentes no tiene ciclos · R6 los puertos declarados tienen
adaptador). R4 es la regla del hexágono en corto: `domain` y `application` no
importan `subprocess`, `socket`, `sqlite3`, `httpx`, `fastapi` ni `uvicorn`; lo que
toca el sistema vive en `infrastructure`.

```bash
uv run mag capas              # mapa, violaciones y el porqué
uv run mag capas --grafo      # el grafo horizontal: componentes y sus cruces
uv run mag capas --puertos    # puertos declarados y quién los implementa
uv run mag capas --check      # exit 1 si se rompe alguna regla (R1..R6)
uv run pytest tests/multiagentg/test_capas.py -q
```

Detalle y decisiones: [`docs/ARCHITECTURE_LAYERS.md`](docs/ARCHITECTURE_LAYERS.md).
Qué corre en cada entorno y por qué hay tests que se saltan o no pueden
leerse aquí: [`docs/ENTORNO-Y-PRUEBAS.md`](docs/ENTORNO-Y-PRUEBAS.md).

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
- **`REPO_ARCHIVE_URL`** apunta a `gdesousa-dev/MultiAgentG` (owner desde el
  2026-09-19). El repo es privado: el instalador por `zip` solo funciona con
  acceso al repositorio.
- **Electron Desktop** está en desarrollo, ver [`electron/`](electron/) para estado actual.

## Origen y licencia

MultiAgentG está construido a partir de código de múltiples proyectos open source

MIT. Ver [`LICENSE`](LICENSE).

"Claude" y "Claude Code" son marcas de Anthropic. Este proyecto no está
afiliado ni respaldado por Anthropic.
