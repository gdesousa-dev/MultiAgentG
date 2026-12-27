# Contributing

Bugs and proposals go in the [issues](https://github.com/gdesousa-dev/MultiAgentG/issues). Open one
before a large change, so the approach is agreed before the code is written.

For a security problem, do not publish the details, a key or a working exploit in an issue. Open one
that only asks for a private contact.

## Set up

You need Git, [uv](https://docs.astral.sh/uv/) 0.12.13 or later, and Node 24.14.1 for the web canvas.

```bash
git clone https://github.com/gdesousa-dev/MultiAgentG.git
cd MultiAgentG
uv sync --locked
uv run --locked mag doctor
```

The tests also need `sh` (it comes with Git for Windows) and PowerShell 7. Outside Windows they need
`tmux`. The [environment guide](docs/guides/environment-and-tests.md) lists the known traps.

## The gates

Run these from the root before you open a pull request. Each one exits with 0, except the first: it
passes when it finds nothing and exits with 1.

```bash
git grep -nE '# type: ignore|# ty: ignore|from __future__ import annotations' -- '*.py' ':(exclude)vendor'
uv run --locked ruff format --check
uv run --locked ruff check
uv run --locked ty check --python-platform linux
uv run --locked pytest
uv run --locked python scripts/auditar_dependencias.py
uv run --locked mag capas --check
```

For a change in the web canvas, run these in `vendor/agent-canvas`:

```bash
npm ci
npm run typecheck
npx vitest run
npx eslint src
npx prettier --check src
```

CI does not run on pull requests from forks. The maintainer runs the gates on them before merging.

## Code

- **Layers.** An import never goes up: `domain`, then `application`, `infrastructure` and
  `presentation`. Decide the layer of a module before you write it. See
  [the layers](docs/architecture/layers.md).
- **Tests.** A fix or a new behaviour comes with a test that fails without it. Do not skip or disable
  a test. If a behaviour depends on the system, write the test for both systems.
- **Types.** Fix the type instead of silencing the checker.
- **Language.** Write documents, commits and new comments in English. Existing Spanish identifiers
  stay as they are.
- **Third-party code.** `vendor/` is checked against a manifest of hashes. A change there must be
  declared in `tests/multiagentg/test_vendor_manifiesto.py`. Keep every copyright notice, and add new
  ones to [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
- **Security.** Never commit a key, a token or an `.env` file. Do not add telemetry.

## Commits and pull requests

- Use [Conventional Commits](https://www.conventionalcommits.org/): `type(scope): sentence`.
- Keep one unit of work per commit, with its tests. Explain the reason in the body.
- Work on a branch. Do not rewrite commits that are already pushed.
- In the pull request, say what changed, what you ran and what you could not check.

## Versioning

Raise the version when you change runtime code, packaging, dependencies, or the installation or CI
scripts. Changes only to documents or tests do not need it.

The version is in several files and a test compares them. Change them in one commit:

| File | Where |
|---|---|
| `pyproject.toml` | `version`, the source of the others |
| `uv.lock` | run `uv lock`, then `uv lock --check` |
| `installer/install-mag-online.iss` | `AppVersion` |
| `desktop-tauri/tauri.conf.json` | `version` |
| `desktop-tauri/Cargo.toml` | `version` |
| `desktop-tauri/Cargo.lock` | the `multiagentg-desktop` package |
| `.github/ISSUE_TEMPLATE/bug-report.yml` | the example of the version field |
| `tests/scripts/test_release_manifest.py` | `ARTIFACT_NAME` |

## Licence

Contributions are published under the [MIT licence](LICENSE) of the project.
