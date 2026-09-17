# Contributing to MultiAgentG

Thanks for helping improve MultiAgentG. MultiAgentG follows a **layered architecture** (Presentation → Application → Domain → Infrastructure).

## Before Opening A Pull Request

- Open an issue before proposing significant changes.
- Follow the layered architecture principles documented in [`docs/ARCHITECTURE_LAYERS.md`](docs/ARCHITECTURE_LAYERS.md).
- For bugs, include the relevant layer, complete error, and reproducible steps.
- Add focused tests for behavior changes and relevant edge cases.

## Development Setup

Install [uv](https://docs.astral.sh/uv/) and Python 3.14, then run directly from the checkout:

```bash
git clone https://github.com/gdesousarya-lang/MultiAgentG.git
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
- Python 3.14 supports multiple exception types without parentheses, such as `except TypeError, ValueError:`.
- Keep layer dependencies clear: upper layers depend on lower layers, never the reverse.
- Remove dead compatibility code when completing migrations unless preserving a published interface is explicitly required.

## Versioning

Changes to runtime code, packaging, dependencies, or install/CI scripts require a semantic version bump in `pyproject.toml` and a matching `uv lock` update in the same commit. Documentation, tests, smoke coverage, and repository configuration do not require a version bump by themselves.
