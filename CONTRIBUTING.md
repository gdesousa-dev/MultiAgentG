# Contributing


## Before Opening A Pull Request

- Open an issue before proposing README changes.
- Do not open Docker integration pull requests.
- For bugs, include every model mapping, the active model when the failure occurred, the complete error, and reproducible steps.
- Add focused tests for behavior changes and relevant edge cases.

## Development Setup

Install [uv](https://docs.astral.sh/uv/) and Python 3.14, then run directly from the checkout:

```bash
uv python install 3.14.0
```

Use `uv run` for Python commands. Do not run the project with a global Python interpreter.

## Quality Checks

Run the complete local CI sequence before opening a pull request:

```bash
./scripts/ci.sh
```

```powershell
.\scripts\ci.ps1
```

Useful iteration flags are `--only`, `--skip`, and `--dry-run` on macOS/Linux, or `-Only`, `-Skip`, and `-DryRun` in PowerShell.

Individual repair and test commands:

```bash
uv run ruff format
uv run ruff check --fix
uv run ty check
uv run pytest -v --tb=short
```

GitHub CI runs Ruff in check-only mode and also bans `# type: ignore`, `# ty: ignore`, and legacy annotation workarounds. Fix underlying typing and import-boundary problems instead of suppressing them.

## Project Standards

- Target Python 3.14 and rely on native lazy annotations; do not add `from __future__ import annotations`.
- The Python floor is declared once and repeated the same way in `pyproject.toml`
  (`requires-python`), `.python-version`, CI, `ruff.target-version` and
  `doctor.MIN_PYTHON`; `tests/multiagentg/test_doctor.py` fails if they disagree.
- Python 3.14 supports multiple exception types without parentheses, such as `except TypeError, ValueError:`.
- Keep provider-specific configuration in the provider that owns it.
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
  `presentation` y los tests, nadie más.

Dos reglas más que se comprueban igual (`mag capas --check`, R1..R6):

- **el núcleo no toca el borde**: `domain` y `application` no importan procesos,
  red, disco persistente, servidores ni SDKs de servicios. Eso entra por un
  **puerto** (`Protocol` junto a quien lo consume; adaptador en `infrastructure`), y
  el puerto se declara en `layers.PORTS` cuando tiene su adaptador de verdad.
- **sin ciclos** entre componentes: un cruce dentro de una capa es normal (el
  dominio usa sus modelos, el CLI arma su interfaz); un ciclo no.

y lo que se talla tiene que correr en los dos (`docs/ENTORNO-Y-PRUEBAS.md`).

Antes de subir un cambio:

```bash
uv run mag capas --check
uv run pytest tests/multiagentg/test_capas.py -q
```

Si tu cambio necesita importar hacia arriba, **no lo hagas**: pasa el dato por
parámetro (así se resolvió el servidor que servía la interfaz, ver
`docs/ARCHITECTURE_LAYERS.md` §6).
