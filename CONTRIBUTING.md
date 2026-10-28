# Contributing to MultiAgentG

Thanks for helping improve MultiAgentG. MultiAgentG follows a **layered architecture** (Presentation → Infrastructure → Application → Domain).

## Before Opening A Pull Request

- Open an issue before proposing significant changes.
- Coding agents working in sessions: read `CLAUDE.md` first — working rules, gates and environments — and `HANDOFF.md` for the current state.
- Follow the layered architecture principles documented in [`docs/architecture/layers.md`](docs/architecture/layers.md).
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

Run the seven gates before opening a pull request. All exit 0, except the suppressions
gate, which passes on exit 1 (no match):

```bash
git grep -nE '# type: ignore|# ty: ignore|from __future__ import annotations' -- '*.py' ':(exclude)vendor'  # 1 suppressions
uv run --locked ruff format --check                     # 2 ruff-format
uv run --locked ruff check                              # 3 ruff-check
uv run --locked ty check --python-platform linux        # 4 ty
uv run --locked python -m pytest tests/multiagentg tests/scripts -o addopts="" -q --noconftest -p no:cacheprovider  # 5 pytest
cd vendor/agent-canvas && npm ci && npm run typecheck && npx vitest run   # 6 canvas
uv run --locked python scripts/auditar_dependencias.py  # 7 dependencias
```

Details and environments: section 5 of `CLAUDE.md`.

## Layered Architecture Guidelines

- **Presentation Layer:** UI Web, Tauri desktop window, CLI - Keep dependencies minimal
- **Infrastructure Layer:** API, storage, processes - Technical implementation only
- **Application Layer:** Business logic, session management - Test without infrastructure
- **Domain Layer:** Core models, contracts - Pure logic, no infrastructure dependencies

See [`docs/architecture/layers.md`](docs/architecture/layers.md) for detailed guidelines.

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

## Layers

The code lives in four layers and dependencies **only point downwards**:
`domain` < `application` < `infrastructure` < `presentation`.

- `domain` touches no disk, network, processes or clock.
- `application` orchestrates and decides; it asks `infrastructure` for the dirty work.
- `infrastructure` talks to the world and is the only layer that can be mocked.
- `presentation` translates; it has no business rules.
- `tooling/` (`layers`) is a development tool: `presentation` and the tests
  may import it, nobody else.

Two more rules that are checked the same way (`mag capas --check`, R1..R6):

- **the core does not touch the edge**: `domain` and `application` do not import processes,
  network, persistent disk, servers or service SDKs. That comes in through a
  **port** (a `Protocol` next to whoever consumes it; adapter in `infrastructure`), and
  the port is declared in `layers.PORTS` when it has its real adapter.
- **no cycles** between components: a crossing within a layer is normal (the
  domain uses its models, the CLI assembles its interface); a cycle is not.

In CI everything runs on Python 3.14. What runs in each environment and why some tests
are skipped: `docs/guides/environment-and-tests.md`.

Before pushing a change:

```bash
uv run mag capas --check
uv run pytest tests/multiagentg/test_capas.py -q
```

If your change needs to import upwards, **do not do it**: pass the data as a
parameter (that is how the server that served the interface was solved, see
`docs/architecture/layers.md` §6).
