# Contributing to MultiAgentG

Thanks for helping improve MultiAgentG. MultiAgentG follows a **layered architecture** (Presentation → Application → Domain → Infrastructure).

## Before Opening A Pull Request

- Open an issue before proposing significant changes.
- Coding agents working in sessions: read `AGENTS.md` first — session protocol, environments and working rules.
- Follow the layered architecture principles documented in [`docs/ARCHITECTURE_LAYERS.md`](docs/ARCHITECTURE_LAYERS.md).
- For bugs, include the relevant layer, complete error, and reproducible steps.
- Add focused tests for behavior changes and relevant edge cases.

## Development Setup

Install [uv](https://docs.astral.sh/uv/) and Python 3.14, then run directly from the checkout:

```bash
git clone https://github.com/gdesousa-dev/MultiAgentG.git
cd MultiAgentG
uv sync
uv run mag server
```

Use `uv run` for Python commands. Do not run the project with a global Python interpreter.

## Quality Checks

Run the complete local CI sequence before opening a pull request:

```bash
uv run pytest
uv run ruff check .
uv run ty check src
```

Individual repair and test commands:

```bash
uv run ruff format
uv run ruff check --fix
uv run ty check
uv run pytest -v --tb=short
```

## Layered Architecture Guidelines

- **Presentation Layer:** UI Web, Electron Desktop, CLI - Keep dependencies minimal
- **Application Layer:** Business logic, session management - Test without infrastructure
- **Domain Layer:** Core models, contracts - Pure logic, no infrastructure dependencies
- **Infrastructure Layer:** API, storage, processes - Technical implementation only

See [`docs/ARCHITECTURE_LAYERS.md`](docs/ARCHITECTURE_LAYERS.md) for detailed guidelines.

## Project Standards

- Target Python 3.14 and rely on native lazy annotations; do not add `from __future__ import annotations`.
- The Python floor is declared once and repeated the same way in `pyproject.toml`
  (`requires-python`), `.python-version`, CI, `ruff.target-version` and
  `doctor.MIN_PYTHON`; `tests/multiagentg/test_doctor.py` fails if they disagree.
- Python 3.14 supports multiple exception types without parentheses, such as `except TypeError, ValueError:`.
- Keep layer dependencies clear: upper layers depend on lower layers, never the reverse.
- Remove dead compatibility code when completing migrations unless preserving a published interface is explicitly required.

## Versioning

Changes to runtime code, packaging, dependencies, or install/CI scripts require a semantic version bump in `pyproject.toml` and a matching `uv lock` update in the same commit. Documentation, tests, smoke coverage, and repository configuration do not require a version bump by themselves.

## Capas

El código vive en cuatro capas y las dependencias **solo apuntan hacia abajo**:
`domain` < `application` < `infrastructure` < `presentation`.

- `domain` no toca disco, red, procesos ni reloj.
- `application` orquesta y decide; pide el trabajo sucio a `infrastructure`.
- `infrastructure` habla con el mundo y es la única capa que se puede mockear.
- `presentation` traduce; no tiene reglas de negocio.
- `tooling/` (`layers`) es una herramienta de desarrollo: puede importarla
  `presentation` y los tests, nadie más.

Dos reglas más que se comprueban igual (`mag capas --check`, R1..R6):

- **el núcleo no toca el borde**: `domain` y `application` no importan procesos,
  red, disco persistente, servidores ni SDKs de servicios. Eso entra por un
  **puerto** (`Protocol` junto a quien lo consume; adaptador en `infrastructure`), y
  el puerto se declara en `layers.PORTS` cuando tiene su adaptador de verdad.
- **sin ciclos** entre componentes: un cruce dentro de una capa es normal (el
  dominio usa sus modelos, el CLI arma su interfaz); un ciclo no.

En CI todo corre en Python 3.14. Qué corre en cada entorno y por qué hay pruebas
que se saltan: `docs/ENTORNO-Y-PRUEBAS.md`.

Antes de subir un cambio:

```bash
uv run mag capas --check
uv run pytest tests/multiagentg/test_capas.py -q
```

Si tu cambio necesita importar hacia arriba, **no lo hagas**: pasa el dato por
parámetro (así se resolvió el servidor que servía la interfaz, ver
`docs/ARCHITECTURE_LAYERS.md` §6).
