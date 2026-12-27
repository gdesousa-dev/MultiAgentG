# MultiAgentG — Layered architecture

**Status:** in force since 2026-09-18. Every package of `src/multiagentg/` lives
in a declared layer (§4). The code that already existed was moved to its layer the
same day (§6); `infrastructure/git/` is the example: it moved without being rewritten.

This document rules over the code. If the code and this document disagree, the one
that is wrong is the code — and `mag capas` says so.

---

## 1. The four layers

```
┌────────────────────────────────────────────────────────────────────────┐
│  PRESENTATION   what the user sees                                     │
│  presentation/  cli.py · ui/                                           │
├────────────────────────────────────────────────────────────────────────┤
│  INFRASTRUCTURE the outside world: disk, processes, network            │
│  infrastructure/ api/ · store/ · runner/ · git/ · installer/ · doctor  │
├────────────────────────────────────────────────────────────────────────┤
│  APPLICATION    use cases: they orchestrate and decide                 │
│  application/   bench/ · ladder/ · patching/ · loops/ · confirmation   │
├────────────────────────────────────────────────────────────────────────┤
│  DOMAIN         models, contracts and pure rules                       │
│  domain/        models · harness · failures · risk/ · commands/        │
└────────────────────────────────────────────────────────────────────────┘
```

### The rule (only one, and it is checked)

> **Dependencies point downwards.**
> A module may import from its own layer or from a lower one. Never from a
> higher one. The depth is: `domain` (0) < `application` (1) <
> `infrastructure` (2) < `presentation` (3).

Six short rules follow from it. All of them are checked on the AST:

| | Rule | Why |
|---|---|---|
| **R1** | Every module of `src/multiagentg/` is in a declared layer (or is tooling, declared) | a module without a layer is a module without a place: nobody knows what it may import |
| **R2** | No import goes up a layer | it is what makes the layers layers and not drawers |
| **R3** | Only `presentation` may import `tooling` | the layer map (`mag capas`) is a development tool, not product |
| **R4** | `domain` and `application` do not import the outside world | it is the hexagon's rule, in short: the core receives the edge through a port. It is what turns "this is domain" into something that can be tested without starting anything |
| **R5** | The component graph has no cycles | a cycle is what prevents understanding, testing or replacing a component on its own |
| **R6** | The declared ports exist and their adapter fulfils them | an inventory that is not checked turns into a lie shaped like a table |

### What about hexagonal?

It is the reasonable question, and the answer is in the rules above, not in a
`ports/` and an `adapters/` everywhere.

Hexagonal, stripped of its vocabulary, is **one** rule: the core does not know the
outside world. **R4 checks it**, and today `domain` and `application` import neither
`subprocess`, nor `socket`, nor `sqlite3`, nor `httpx`, nor `fastapi`, nor `uvicorn`,
nor `filelock`: zero. Everything that touches the system is in `infrastructure` and
`presentation`. It is hexagonal where it matters, with layer names.

What hexagonal **does** add, and is adopted here:

- **Ports live next to whoever consumes them**, not in a shared folder. A
  port is a `Protocol` in the package that needs it (`CodeStore` in
  `domain/harness.py`; `UISource` in `infrastructure/api/server.py`).
- **The adapter lives in `infrastructure`** (or in `presentation`, if it is the
  interface). `SqliteStore` implements `CodeStore`; `presentation/ui` implements
  `UISource`.
- **`application` may also ask for ports**, and then their adapter falls in
  `infrastructure`: `RepoIO`, `TokenCounter` and `TagCache` live in
  `application/repomap/sources.py` and the adapters (`DiskRepoIO`,
  `DiskTagCache`) in `infrastructure/repomap/`. It is the hexagon's right
  direction —the edge depends on the core, not the other way round— and R6 watches
  them all the same.
- **A port enters `PORTS` when it has an adapter**, not before. Declaring it without
  an implementation is a decorative interface, and this repository prefers having no
  interfaces to having empty ones. `mag capas --puertos` shows the inventory and R6
  checks it (method by method: they are `Protocol`s, and Python would say nothing if
  the adapter left one out).

What hexagonal does **not** solve, and why the code is not migrated to its formal
structure: **horizontal** dependencies. It does not matter what you call the folders
if `infrastructure/api` can call `infrastructure/store` and `presentation/cli`
can call both: at a million lines that is a mesh, with or without
hexagons. That is what R5 (§3) and the component graph are about.

### Why it is checked with a test and not with good will

A layered architecture that is not verified turns into a drawing. `R2` is
the one that breaks on its own: one `from multiagentg.presentation.ui import ...` in the
server is enough for the layer to stop existing without anybody noticing.

`tests/multiagentg/test_capas.py` walks the AST of every module and fails if an
import goes up. And `mag capas` shows the map and the violations:

```bash
uv run mag capas            # real map: layer, package, files, and what each one imports
uv run mag capas --check    # exit 1 if anything goes up a layer (this is what CI runs)
```

---

## 2. Real map (what there is today)

| Layer | Package | Files | Components | Imports from |
|---|---|---:|---|---|
<<<<<<< HEAD
| **domain** | `src/multiagentg/domain/` | 39 | `models` (Session, Run, Item, Prompt), `harness` (contracts), `failures` (FailureKind), `json_types`, `brain` (brain profiles as data), `agents` (the catalog of coding agents: which ones, how they are installed and how they are detected; `mag doctor` and the installer read it), `postpr` (corners, severity and triggers of the post-PR loop), `risk` (risk scale, confirmation policies, permission rules and agent modes), `commands` (classifying shell commands without running them, reading what a script launches —unquoted programs, nested `sh -c`/`pwsh -Command` scripts, wrappers and redirections—, recognizing the interface's read-only probes, reading which files a command writes or deletes without redirecting anything —`cp`, `tee`, `sed -i`, `dd of=`, `Set-Content`— and the `git` forms that run a program or destroy) | nothing of the project |
| **application** | `src/multiagentg/application/` | 33 | `bench` (measuring: 30 deterministic tasks with their checks and the executor over the `LLMTransport` port; the tasks that ask for a function (`instr-1` and the `edit-N` ones) check it by running it through the `EjecutorPython` port, and only with `--ejecutar-codigo`: without an executor they look at the form, without running anything), `ladder` (health + ranking + failover), `brain_routing` (LLM port, router with failover by bands and `sonda`: the `SondaCerebro` port and the health verdict of `mag health`), `patching` (applying patches and fuzzy block replacement), `loops` (loop detector, with its `EventLog` port), `repomap` (repo map, with its `RepoIO`, `TokenCounter` and `TagCache` ports), `postpr` (orchestrator of the post-PR round and its ports), `confirmation` (the gate that asks before touching), `command_gate` (allowing, confirming or denying a command or an action before running it: it crosses risk, mode, permission rules and the `pre_tool` hook), `comandos` (custom commands with templates), `onboarding` (first start), `agent_install` (installing a coding agent: it decides, asks for confirmation and verifies; its `EntornoAgentes` port is fulfilled by `infrastructure/installer`) | domain |
| **infrastructure** | `src/multiagentg/infrastructure/` | 142 | `api` (FastAPI + security), `store` (SQLite, epoch/cursor), `runner` (subprocess, lock), `git` (reading status, diff and commits; cloning with cache and lock), `agent_server` (mounts the vendored agent-server behind `mag`: bind, auth and base policy, the guard of its session keys, the body, attempt and rate limits, the execution gate, the server's `git` without the repository's executable config and the tolerance of tools the server does not register; it is not the vendored server; `brain_gateway` is the one brain execution pipeline behind `/v1` and `/brain/v1`, and `harness_protocols` is the harness session contract with the bounded Anthropic Messages and OpenAI Responses translations), `repomap` (`diskcache` and disk behind the map's ports), `installer` (runs `npm`/`uv` without a shell to install and remove agents, and deletes the local state with `mag uninstall`: it is world), `doctor`, `boveda` (encrypted local secrets), `brain_profiles`, `brain_discovery` (the model catalog and the query of the models a foreign URL serves, which goes through the probe), `brain_health` (the HTTP probe of `mag health`, which is also the only path that asks a brain for its model list, with a wall-clock deadline, and `destinos`, the two protections of the foreign URL: no cloud metadata and no clear-text key towards public hosts) and `brain_hooks` (profiles and their LiteLLM transport —with the variant bounded in time and tokens that the bench uses—, model catalog and the brain's hook gate), `github` (device flow), `postpr` (adapters of the post-PR round), `sidecar`, `logs`, `web`, `actualizar`, plus loose modules (`env_pool`, `formato`, `ops_historial`, `reglas`, `comandos_tienda`, `shell_env`, `ejecutor_python`: the model's code in an isolated subprocess, without being a sandbox; `proceso_privado`: `prctl(PR_SET_DUMPABLE, 0)` on Linux so that another process of the same user cannot read the server's environment; `git_seguro`: every `git` that mag and the vendored server launch runs without the repository's executable config) and `automatizaciones` (mounts the vendored automation service in local mode behind `mag server`: its configuration derived from the real port and token, its SQLite database with migrations, the lifecycle of its loops, the guard with the session token and the run executor with its caps; it opens no other port) | domain, application |
| **presentation** | `src/multiagentg/presentation/` | 4 | `cli` (the `mag` surface), `ui` (where the Agent Canvas build is) | application, infrastructure, tooling |
=======
| **domain** | `src/multiagentg/domain/` | 21 | `models` (Session, Run, Item, Prompt), `harness` (contracts), `failures` (FailureKind), `json_types`, `brain` (brain profiles as data), `agents` (the catalog of coding agents: which ones, how they are installed and how they are detected; `mag doctor` and the installer read it), `postpr` (corners, severity and triggers of the post-PR loop), `risk` (risk scale, confirmation policies, permission rules and agent modes), `commands` (classifying shell commands without running them, reading what a script launches —unquoted programs, nested `sh -c`/`pwsh -Command` scripts, wrappers and redirections—, recognizing the interface's read-only probes, reading which files a command writes or deletes without redirecting anything —`cp`, `tee`, `sed -i`, `dd of=`, `Set-Content`— and the `git` forms that run a program or destroy) | nothing of the project |
| **application** | `src/multiagentg/application/` | 35 | `bench` (measuring: 30 deterministic tasks with their checks and the executor over the `LLMTransport` port; the tasks that ask for a function (`instr-1` and the `edit-N` ones) check it by running it through the `EjecutorPython` port, and only with `--ejecutar-codigo`: without an executor they look at the form, without running anything), `ladder` (health + ranking + failover), `brain_routing` (LLM port, router with failover by bands and `sonda`: the `SondaCerebro` port and the health verdict of `mag health`), `patching` (applying patches and fuzzy block replacement), `loops` (loop detector, with its `EventLog` port), `repomap` (repo map, with its `RepoIO`, `TokenCounter` and `TagCache` ports), `postpr` (orchestrator of the post-PR round and its ports), `confirmation` (the gate that asks before touching), `command_gate` (allowing, confirming or denying a command or an action before running it: it crosses risk, mode, permission rules and the `pre_tool` hook), `comandos` (custom commands with templates), `onboarding` (first start), `agent_install` (installing a coding agent: it decides, asks for confirmation and verifies; its `EntornoAgentes` port is fulfilled by `infrastructure/installer`) | domain |
| **infrastructure** | `src/multiagentg/infrastructure/` | 75 | `api` (FastAPI + security), `store` (SQLite, epoch/cursor), `runner` (subprocess, lock), `git` (reading status, diff and commits; cloning with cache and lock), `agent_server` (mounts the vendored agent-server behind `mag`: bind, auth and base policy, the guard of its session keys, the body, attempt and rate limits, the execution gate, the subagents of `agents.toml` over the vendored `task` tool, the server's `git` without the repository's executable config and the tolerance of tools the server does not register; it is not the vendored server), `repomap` (`diskcache` and disk behind the map's ports), `installer` (runs `npm`/`uv` without a shell to install and remove agents, and deletes the local state with `mag uninstall`: it is world), `doctor`, `boveda` (encrypted local secrets), `brain_profiles`, `brain_discovery` (the model catalog and the query of the models a foreign URL serves, which goes through the probe), `brain_health` (the HTTP probe of `mag health`, which is also the only path that asks a brain for its model list, with a wall-clock deadline, and `destinos`, the two protections of the foreign URL: no cloud metadata and no clear-text key towards public hosts) and `brain_hooks` (profiles and their LiteLLM transport —with the variant bounded in time and tokens that the bench uses—, model catalog and the brain's hook gate), `github` (device flow), `postpr` (adapters of the post-PR round), `sidecar`, `logs`, `web`, `actualizar`, plus loose modules (`env_pool`, `formato`, `ops_historial`, `reglas`, `comandos_tienda`, `shell_env`, `ejecutor_python`: the model's code in an isolated subprocess, without being a sandbox; `proceso_privado`: `prctl(PR_SET_DUMPABLE, 0)` on Linux so that another process of the same user cannot read the server's environment; `git_seguro`: every `git` that mag and the vendored server launch runs without the repository's executable config) and `automatizaciones` (mounts the vendored automation service in local mode behind `mag server`: its configuration derived from the real port and token, its SQLite database with migrations, the lifecycle of its loops, the guard with the session token and the run executor with its caps; it opens no other port) | domain, application |
| **presentation** | `src/multiagentg/presentation/` | 3 | `cli` (the `mag` surface), `ui` (where the Agent Canvas build is) | application, infrastructure, tooling |
>>>>>>> origin/feat/026-agent-invocation-modes
| *tooling* | `src/multiagentg/tooling/` | 2 | `layers` (the map that `mag capas` draws) | everything: it is a development tool |

The numbers are those of `mag capas` as of 2026-09-30 and go stale with every
change; the table that does not age is the one the command prints. `installer` is in
`infrastructure/` and not in `application/`: it launches processes (`npm`, `uv`) and checks
the environment with `doctor`, and that is talking to the world, not deciding. What decides
(is it there already?, which command?, confirmed?, does it answer?) is `application/agent_install`,
which asks for the edge through a port.

### What each layer means, in practice

- **domain** touches no disk, no network, no processes, no clock. If a domain
  module needs to know the time, it receives it as a parameter. It is the only thing
  that can be called "pure" without qualifications.
- **application** decides and orchestrates; it asks infrastructure for the dirty work.
  Failover (`ladder`) chooses whom to switch to and with which band: it opens no sockets.
- **infrastructure** talks to the world: it opens processes, writes to SQLite, serves
  HTTP, runs `git`. It is the only layer that can be mocked meaningfully.
- **presentation** translates between the user and the layers below. It contains no
  business rules.

---

## 3. Outside the layers (and why)

| Outside | What it is | Rule |
|---|---|---|
| `tooling/` (`layers`) | the tools the repo is built with: the layer map that `mag capas` draws | it may import everything; **only `presentation` imports it** (R3) |
| `tests/fixtures/` | test data: tree-sitter tag queries (`.scm`) | never imported |
| `vendor/openhands/`, `vendor/agent-canvas/` | the vendored code: the third-party SDK, agent-server and automation service (`vendor/openhands/automation`), and the UI (Agent Canvas) | they are not layer code; today only `infrastructure/agent_server` and `infrastructure/automatizaciones` import the vendored code |

### Inside a layer: components and crossings

A layer **is not a unit**: inside there are components (a package, or a loose
module: `infrastructure.git`, `infrastructure.doctor`, `domain.models`). What
happens between them is the part that tangles itself in a large project, so it is
looked at instead of being forbidden:

```bash
uv run mag capas --grafo    # each component, whom it talks to and who uses it
```

Today there are **34 crossings within the same layer** (those that
`mag capas --grafo` prints), and none forms a cycle:

| Crossing | What it is |
|---|---|
| `domain.harness` → `domain.models`, `domain.json_types` | the domain uses its own models: it is a graph, not a drawer |
| `domain.models` → `domain.json_types` | a shared type |
| `domain.commands` → `domain.risk` | classifying a command uses the scale; the arrow goes one way |
| `application.brain_routing` → `application.ladder` | the brain router uses the ranking and the failover by bands |
| `application.bench` → `application.brain_routing`, `application.ladder`, `application.patching` | the bench sends the tasks through the same `LLMTransport` port the router uses, scores the edits with the same patch engine as the agent, and files its measurement through `ladder.vigencia` (`fila_de_bench`), the one place that decides what a row of `model_rankings` means (P-065); the arrow goes one way: `ladder` does not know the bench |
| `infrastructure.agent_server` → `infrastructure.automatizaciones` | the agent-server mount also mounts the automation service (routes, lifecycle) and the execution gate asks `automatizaciones` which folders belong to unattended runs; the arrow goes one way: `automatizaciones` does not import `agent_server` (authentication is passed to it) |
| `infrastructure.agent_server` → `infrastructure.api`, `store`, `doctor`, `boveda`, `brain_profiles`, `brain_discovery`, `github`, `logs`, `ops_historial`, `web`, `actualizar` | the agent-server mount assembles the infrastructure pieces it needs (it asks for our auth, it does not open another HTTP stack) |
| `infrastructure.brain_discovery` → `infrastructure.brain_health` | `vivo` (a brain's model list) has no path of its own: it is the `mag health` probe with the output reduced to the ids, and it inherits its limits (only http/https, no redirects, byte cap, wall-clock deadline and the two destination protections of `brain_health.destinos`, which `discovery` re-exports for the connection routes); the arrow goes one way |
| `infrastructure.brain_hooks` → `infrastructure.agent_server` | the hook gate (`TomlHookGate`) lives next to the reading of `hooks.toml`, in `agent_server.mag_api`, because the `/v1` mount passes it to the router; `brain_hooks` publishes it under its name. The arrow goes one way: defining it in `brain_hooks` and asking for it from `agent_server` would be a cycle (R5) |
| `infrastructure.api`, `installer`, `brain_profiles` → `infrastructure.doctor` | checking the environment is a shared concern; the arrow goes one way |
| `infrastructure.service` → `infrastructure.agent_server`, `runner`, `canal_token`, `doctor`, `logs` | the service launches the server the mount already defines, through its private channel, and takes the bind policy and the detached launch from it; the arrow goes one way: `agent_server` does not import `service`, and it is `presentation.cli`, which runs the worker, that makes it publish its record |
| `infrastructure.sidecar` → `infrastructure.shell_env` | the sidecar launches processes with the user's environment |
| `presentation.cli` → `presentation.ui` | the CLI assembles the server with the interface: it is the composition root |

Forbidding them ("no package talks to its sibling") sounds tidy and is noise: a
domain *is* a set of modules that use each other, and the CLI has to assemble
the pieces of its layer. **What does break a project is a cycle**: two
components that need each other cannot be understood, tested or
replaced on their own. That is R5, and it is checked with a graph walk
(`mag capas --check` exits with 1 and gives the full path of the cycle).

An example of what is worth fixing, and was fixed: `infrastructure.api`
imported `infrastructure.store.sqlite.SqliteStore` —a sibling— only for the
type of the parameter. The port **already existed** in the domain (`CodeStore`), so
the server now asks for the port: less coupling, and it can be tested with a
fake store without starting sqlite.

---

## 4. Where each thing lives

Every new package declares its layer before it is written and is created in
`src/multiagentg/<layer>/<package>/`. The packages of each layer and their
responsibility:

| Package | Layer | What it does |
|---|---|---|
| `domain/risk/` | domain | orderable risk, confirmation policies, permission rules and agent modes |
| `domain/commands/` | domain | classifying a shell command without running it (LOW, HIGH or UNKNOWN) and reading what it launches (`analisis`: unquoted program and words, what is inside `sh -c`, `pwsh -Command`, `eval` and `sudo`/`env`/`xargs`, redirections, and whether a program is only known at run time; `escrituras`: which files a command writes, moves or deletes without redirecting anything, `cp`, `tee`, `sed -i`, `dd of=`, `Set-Content`…; `git_riesgo`: the `git` forms that run a program or destroy, which no `allow` rule waives) |
| `application/patching/` | application | `apply_patch` (applying text patches) and fuzzy replacement of SEARCH/REPLACE blocks |
| `application/loops/` | application | detecting agent loops (`StuckDetector`) |
| `application/repomap/` | application | repository map: symbols with tree-sitter and PageRank under a token budget |
| `application/confirmation.py` | application | the gate that turns the confirmation policy into a question |
| `application/command_gate.py` | application | the decision before running (allow, confirm, deny) that crosses the classifier, the permission and agent mode, the rules of `permisos.toml` (also `read` over the files a command opens and `edit` over those it writes, creates, moves or deletes) and the `pre_tool` hook, and always denies the context's protected paths (the state's `.env` and `/proc/*/environ`, `cmdline`, `mem`, `root` and `cwd`, also when they are named with a shell wildcard) |
| `application/gate_rutas.py` | application | naming a path the way the shell names it (`~`, `$HOME`, `%USERPROFILE%`, `--file=`, `@path`, relative to the cwd) to compare it with the protected paths and the `read` and `edit` rules |
| `infrastructure/git/` | infrastructure | reading git (status, diff, commits) and cloning with cache and lock |
| `infrastructure/agent_server/` | infrastructure | mounting the vendored agent-server behind `mag`: loopback, our auth, a single base and the execution gate (`gate_ejecucion`: reads modes, `permisos.toml` and `hooks.toml` and cuts the command before it runs; `gate_superficies`: the same for stdio MCP servers, command hooks and skill commands); also the hook-up of `git_seguro` (a loose infrastructure module: the `git` that the vendor's routes launch has `core.fsmonitor`, the hooks and the external diff programs turned off, which the agent can write into its repository), `limite_frecuencia` (sliding window of the routes that go out to the network) and `herramientas` (a tool the server does not register is ignored with a warning in the log and does not break the conversation); `brain_gateway` runs the one brain execution pipeline behind `/v1` and `/brain/v1` (session check, hooks, profile, failover, budgets, accounting and safe errors exactly once) and `harness_protocols` holds the session-affinity contract and the bounded Anthropic Messages/OpenAI Responses translations |
| `infrastructure/managed_config.py` | infrastructure | where the machine-wide configuration lives (the system directory of each platform, as a pure function) and how one configuration file of a layer is read into a source record (`missing`, `present`, `error`); what a document means stays in its reader, so it imports nothing from `agent_server` |
| `infrastructure/service/` | infrastructure | the per-user background service behind `mag service`: `state` (the `daemon.json` record, which holds no credential, the lock of the server's lifetime and the lock of one lifecycle command), `process` (which process a pid is, by start and instance, and the only sequence that may stop the worker), `farewell` (how it is asked to leave on Windows, where no signal reaches it), `lifecycle` (the four commands, the readiness bound to the instance and the record the worker publishes) and `log` (what the worker prints, bounded and without credentials) |
| `infrastructure/repomap/` | infrastructure | adapters of the repo map: `DiskTagCache` and `DiskRepoIO` |
| `infrastructure/automatizaciones/` | infrastructure | mounting the vendored automation service in local mode inside `mag server`, with no second port: `config` (the caps and the configuration the service receives derived from the real port and token, never through environment variables the agent would inherit), `servicio` (SQLite database in the state folder with its migrations, the scheduler, dispatcher and watcher loops with clean start and stop, and the routes under `/api/automation` behind the guard with the session token), `ejecutor` (the run backend: it launches only the product's script with the product's own Python, with no network and no packages, and watches duration, concurrency and cancellations) and `politica` (which folders belong to unattended runs, which the execution gate uses to deny instead of asking) |

Why so:

- `domain/risk` and `domain/commands` are **domain** because they are pure rules:
  ordering a risk and classifying a command open nothing. That the gate
  (`CodePrompt`) then decides with them is application.
- `application/patching` is **application**: they are use cases (editing) that work
  on text; infrastructure does the writing to disk when the
  time comes.
- `infrastructure/git` and `infrastructure/agent_server` are **infrastructure**:
  they run processes, talk to GitHub and serve HTTP.

When a package mixes layers (a pure part and a part that touches the system), it goes in
the **lowest layer that can hold all of it**; if it has to be split as it grows, it is
split then. Packages are not split on speculation.

---

## 5. How it is checked

```bash
uv run mag capas             # map + violations (human)
uv run mag capas --grafo     # the horizontal graph: components and their crossings
uv run mag capas --puertos   # inventory of ports and adapters
uv run mag capas --check     # exit 1 if anything breaks (this is what CI runs)
uv run pytest tests/multiagentg/test_capas.py -q     # the same, in the suite
```

The test checks, on the AST of every file (the checker does not import the
product: it reads it):

1. that every module belongs to a declared layer (R1),
2. that no import goes up a layer (R2),
3. that only `presentation` imports `tooling` (R3),
4. that `domain` and `application` do not import the edge (R4),
5. that the component graph has no cycles (R5) — with a test that **builds**
   a cycle in a fake tree and checks that it is seen, because a rule that
   can only be green is not known to work,
6. that every declared port has its adapter and lacks no method (R6),
7. that this document names the four layers and their depth rule,
8. that the whole package parses with the project's Python (no syntax of a
   future version: see the note below).

It does not check import style or names: that is `ruff`'s job.

> **The version, decided and checked.** The project is **Python 3.14**: so say
> `requires-python`, `.python-version`, CI, ruff's `target-version` and
> `doctor.MIN_PYTHON`, and `tests/multiagentg/test_doctor.py` checks that the five
> say the same. Before, they did not —the doctor said 3.12 while the rest said
> 3.14—, and nothing gave it away until `mag doctor` was run on an
> intermediate interpreter.
>
> The numbers of what runs in each environment: `docs/guides/environment-and-tests.md`.
>
> The package's code also stays in the subset that 3.11 understands, so
> that it can be imported and tested on an interpreter older than 3.14 too. In
> practice that is two things: no `type X = …` / `def f[T]` (PEP 695) and no
> `except A, B:` (PEP 758). Where the 3.14 formatter would rewrite an
> `except (A, B):`, the parenthesis is kept and `# fmt: skip` is added —the
> formatter's own mechanism to respect a line—, so the file
> stays canonical for CI **and** runnable on an old interpreter. Test 8
> watches the result.

---

## 6. What moved to get here

| Before | Now | Why |
|---|---|---|
| `multiagentg/core/` | `multiagentg/domain/` | they are pure models and contracts; "core" says nothing |
| `multiagentg/bench/`, `ladder/` | `multiagentg/application/` | they are use cases, neither domain nor infrastructure |
| `multiagentg/installer/` | `multiagentg/infrastructure/installer/` | it runs `uv`/`pip` and depends on `doctor`: it is outside world, not application |
| `multiagentg/api/`, `store/`, `runner/` | `multiagentg/infrastructure/` | they talk to the world (HTTP, SQLite, processes) |
| `multiagentg/git/` | `multiagentg/infrastructure/git/` | it really runs `git` |
| `multiagentg/doctor.py` | `multiagentg/infrastructure/doctor.py` | it diagnoses the environment: sockets, PATH, locks |
| `multiagentg/ui/` | `multiagentg/presentation/ui/` | it resolves where the interface build is |
| `multiagentg/cli.py` | `multiagentg/presentation/cli.py` | it is the entry point (`mag`) |

**The case that forced a dependency to be inverted.** The server
(`infrastructure/api`) mounted the interface by importing `multiagentg.ui`, which is now
presentation: that was an upward import. It was inverted: `create_app()` receives
who serves the interface (`ui=None` by default → 503 with the build
instructions) and it is presentation that passes it. It is the pattern that will be used
every time infrastructure needs something from above: **it is passed, not imported**.

---

## 7. What this architecture is not

- **It is not full hexagonal**: there are no `ports/` and `adapters/` everywhere, and
  it is not migrated to that formal structure. Hexagonal's rule is met (R4) and its
  ports are used where there is something to replace (§1, "What about hexagonal?"), but a
  file of interfaces with one implementation each is a folder with a
  pretty name.
  **Declared debt:** `domain/harness.py` has three contracts without an adapter
  yet (`HarnessFactory`, `HarnessConnection`, `CodeApplicationPort`). They are the
  harness's original contract. The agent-server mount does **not** bring them: it decides
  with which policy `mag server` starts (loopback, our auth, a single base),
  not the harness or the vendored server. That is why they are still out of `PORTS`.
  `EpochStore`, the mount's narrow protocol (only `epoch` and `cursor`),
  does not enter either: it has no adapter of its own; the store that is already there
  fulfils it (`SqliteStore`, which implements `CodeStore`). As soon as one of the three has
  an adapter, it enters and R6 starts watching it.
- **It is not a rewrite**: the code that already worked was moved, not
  rewritten. The earlier tests still pass without changing an assertion.
- **It does not forbid `tooling` from knowing everything**: on the contrary, that is its job.
  What it forbids is the product depending on the build tools.

---

## 8. What the 2026-10-26 review accepted (spec 006 r2)

Two deviations of the plan-versus-code review (`docs/architecture/plan-vs-code.md`), decided
by the owner on 2026-10-26 (spec 006 r2, R11), are accepted as they are and are named here so
that the map and the code say the same thing. Neither changes a rule above.

### `tooling/` is outside the four layers

`src/multiagentg/tooling/` is not a fifth layer and it is not inside one: it is the build
tooling §3 already names, and this section states it for `tooling` (ADR-0065). The
architecture profile declares the four layers only, so the checker reports the folder's two
`location` findings as the accepted deviation they are: they are not silenced in code and they
do not turn `tooling` into a layer.

### The bridges of `presentation` to `infrastructure`

`presentation/cli.py` imports `infrastructure` (the 32 lines of §2's "Imports from" row) and
wires two adapters directly, both as the composition root this document names in §3
(ADR-0071): `cli.py:926`, where `SaludSqlite(db).purgar_expirados()` persists the purge that
`purge_expired` (`application/ladder/health.py:177`) decides behind the port, and
`cli.py:569`, where `SqliteStore` is built directly for the `CodeStore` port of §1. Both are
the accepted bridges of `presentation`, not an unplanned layer crossing: what is checked is
direction (R2), and nothing here goes up.
