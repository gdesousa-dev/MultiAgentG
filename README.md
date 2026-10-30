# MultiAgentG

A **local code-execution** agent, directed by a remote brain.

It is not a chat. It opens a folder on your machine, starts a coding agent,
streams what it does in real time and **asks for your permission before acting**.

---

## Current state

Where the project is, what works and what comes next: `HANDOFF.md`.
Everything found and not yet fixed, with its evidence and its plan:
`PROBLEMS.md`. The rules of the repo: `CLAUDE.md`.

---

## Installation

Requires **Python 3.14** and `uv`.

```bash
git clone https://github.com/gdesousa-dev/MultiAgentG.git
cd MultiAgentG
uv sync
```

## Usage

```bash
uv run mag version --verbose
uv run mag doctor
uv run mag capas               # layered architecture: map and dependency rule
uv run mag reset               # back to the ladder's start: purge the failure register
```

## Layer structure

The code is in four layers, and dependencies **only point downwards**:
`domain` (models and pure rules) → `application` (use cases) →
`infrastructure` (disk, processes, network) → `presentation` (CLI and interface).

```
src/multiagentg/
├── domain/          models · harness · failures · json_types
├── application/     bench · ladder
├── infrastructure/  api · store · runner · git · installer · doctor
├── presentation/    cli · ui
└── tooling/         layers   (development tool, outside the order)
```

Six rules, and they are checked, not drawn (R1 declared layer · R2 nothing goes up a
layer · R3 only presentation imports the tooling · **R4 the core does not touch the edge**
· R5 the component graph has no cycles · R6 the declared ports have an
adapter). R4 is the hexagon's rule in short: `domain` and `application` do not
import `subprocess`, `socket`, `sqlite3`, `httpx`, `fastapi` or `uvicorn`; what
touches the system lives in `infrastructure`.

```bash
uv run mag capas              # map, violations and the reason why
uv run mag capas --grafo      # the horizontal graph: components and their crossings
uv run mag capas --puertos    # declared ports and who implements them
uv run mag capas --check      # exit 1 if any rule breaks (R1..R6)
uv run pytest tests/multiagentg/test_capas.py -q
```

Detail and decisions: [`docs/architecture/layers.md`](docs/architecture/layers.md).
What runs in each environment and why some tests are skipped or cannot
run here: [`docs/guides/environment-and-tests.md`](docs/guides/environment-and-tests.md).

`mag doctor` checks the environment and **modifies nothing**:

```
[ ok ] python       Python 3.14.7
[ ok ] puerto       127.0.0.1:8082 libre
[ ok ] estado       /home/user/.multiagentg
[ ok ] instancia    lock disponible
[warn] agentes      ningún agente de código en PATH
[skip] ollama       no hay nada en 127.0.0.1:11434
```

Exit code 1 if something blocks. Warnings do not fail: a clean installation without
an agent is a normal state.

### Post-PR round

`mag loop-post-pr` looks at what the PR changed with a real `git diff` and activates the
corners it touches (manifests, migrations, server...):

```bash
uv run mag loop-post-pr --base main                 # current branch against main (main...HEAD)
uv run mag loop-post-pr --base main --head feat/x   # any two refs
uv run mag loop-post-pr                             # no refs: only what is uncommitted
```

With a ref that does not exist it exits with code 2 and says which one. `--head` without `--base`
is an error too. The report shows the scope (`alcance: N ficheros`) and the
active corners.

### Coding agents

`mag doctor` says which ones are on the PATH and `mag install-agent` really installs one
with the manager it belongs to (`npm` or `uv tool`). Before running anything it
shows the exact command and asks for confirmation; it uses no shell and, when it finishes,
checks that the executable is on the PATH and answers `--version`:

```bash
uv run mag install-agent claude --dry-run   # only shows the command
uv run mag install-agent claude             # asks [s/N] and installs it
uv run mag install-agent claude --yes       # without asking (CI, scripts)
```

`mag uninstall <agent>` does the opposite with the same manager, with the same
confirmation, and checks that the executable is no longer on the PATH. Without an agent
name it cleans MultiAgentG's local state (`MULTIAGENTG_HOME`, by default
`~/.multiagentg`): without `--purge` only what startup regenerates (lock and logs);
with `--purge`, everything, sessions, settings and secrets included. It shows the list
before deleting, refuses while an instance is running and never touches the
root, your home folder or a git repository:

```bash
uv run mag uninstall claude                 # asks [s/N] and removes it
uv run mag uninstall                        # cleans lock and logs
uv run mag uninstall --purge --dry-run      # shows everything it would delete
uv run mag uninstall --purge --yes          # deletes the whole state without asking
```

The agents and how they are installed are in `src/multiagentg/domain/agents.py`: it is the
only list, and the doctor and the installer read it. Integrity: the manager's (npm
checks the `integrity` the registry publishes); MultiAgentG adds no signature or
checksums of its own. If the agent is already on the PATH it is not touched.

## Development

```bash
uv run pytest          # multiagentg and scripts suites
uv run ruff check .
uv run ty check src
```

---

## Design

Industry-standard layered architecture:

```
┌─────────────────────────────────────────────────────────────┐
│                   Presentation Layer                        │
│  (UI Web Canvas + Tauri Desktop + CLI)                            │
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

**Three decisions that define the project:**

**1. It executes, it does not converse.** The core is 4 concepts: session (a folder),
turn (a request), event (what the agent emits) and question (when it asks for
permission).

**2. Secure by default.** The server listens on `127.0.0.1` with
authentication always on.

**3. Intelligence is measured, not opined on.** The fallback order between models
will come from `mag bench`, not from a list typed by hand.

## Known debt

- **Open problems**: everything detected and not yet fixed is in
  `PROBLEMS.md`, with its evidence and its plan.
- **Desktop app**: the state of the desktop window and its installer is in
  `HANDOFF.md`.

## License

MIT. See [`LICENSE`](LICENSE).

Third-party code notices: [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).

"Claude" and "Claude Code" are trademarks of Anthropic. This project is not
affiliated with or endorsed by Anthropic.
