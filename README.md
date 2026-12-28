# MultiAgentG

MultiAgentG is a coding agent that runs on your machine and is directed by a language model you choose,
remote or local. The model proposes actions; the local program decides whether each one runs, asks
you, or is refused.

## In one minute

- **Local execution, configurable model.** Commands and file edits happen on your computer. The model
  is any OpenAI-compatible endpoint, or a local one such as Ollama.
- **A permission gate.** The agent's actions go through one policy before they run. Deny rules win in
  every mode, including the one that asks nothing.
- **An architecture that is checked, not drawn.** Four layers and six rules, verified on the syntax
  tree by a command of the project itself.
- **Tested.** 10,077 Python tests passed and none was skipped in the CI run this page was written from.

It is written in Python 3.14, with a desktop window in Rust (Tauri) and a web interface in TypeScript
(React).

**What is third-party.** The agent server in `vendor/openhands/` (agent loop, tools, conversations)
and the web canvas in `vendor/agent-canvas/` come from a third-party MIT project, with local changes.
The holders and licences are in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). The product's own
code is in `src/multiagentg/`, and its desktop window in `desktop-tauri/`.

## What it does

| Part | What there is |
|---|---|
| Interfaces | Desktop window, web canvas, terminal interface (`mag tui`), headless run (`mag run`), editor integration over ACP (`mag acp`) |
| Models | Several profiles, health checks, failover between models of the same band |
| Permission gate | Three modes, rules per tool and pattern, single-use confirmations that expire in five minutes |
| Plugins | Local folders declared in a manifest; hooks before and after tools and messages. Nothing is downloaded |
| Web search | Five providers, off switch, rate limit and optional cost per query |
| Memory | Optional. Connects to an Engram server over MCP; the memory store itself is not part of this project |
| API | OpenAI-compatible `/v1/*` and the product's own `/api/*`, on `127.0.0.1` by default |

Guides: [agents](docs/guides/agents.md), [plugins](docs/guides/plugins.md),
[web search](docs/guides/web-search.md), [terminal interface](docs/guides/tui.md),
[editor integration](docs/guides/acp-server.md), [configuration](docs/guides/config-schema.md).

## Architecture

```mermaid
flowchart TB
    subgraph product["src/multiagentg"]
        P["<b>presentation</b><br/>command line, terminal interface, UI location"]
        I["<b>infrastructure</b><br/>API, processes, network, git, storage"]
        A["<b>application</b><br/>use cases: gate decision, model routing, patching"]
        D["<b>domain</b><br/>models, contracts, pure rules"]
        T["tooling<br/>layer checker"]
    end
    W["desktop-tauri<br/>desktop window"]
    V["vendor<br/>third-party agent server"]
    U["vendor<br/>third-party web canvas"]
    M["Language model<br/>remote or local"]

    P --> I
    P --> A
    P --> D
    P -.-> T
    I --> A
    I --> D
    A --> D

    W ==>|starts| P
    W ==>|shows| U
    I ==>|mounts behind the gate| V
    I ==>|HTTP| M
```

Thin arrows are allowed imports. Thick arrows are what happens at run time.

An import never goes up a layer. `domain` and `application` import no process, network or database
module: they declare ports, and `infrastructure` implements them. The component graph has no cycles.
`mag capas --check` verifies this on the syntax tree and exits with 1 on a violation.

More: [layers](docs/architecture/layers.md), [orchestration](docs/architecture/orchestration.md) and
the [decision records](docs/adr/README.md).

### Security choices

- The server listens on `127.0.0.1` by default and always requires a token.
- The desktop window hands its token to the server through a pipe, not through a file, the
  environment or the command line.
- Provider keys are stored with DPAPI on Windows. On other systems they are files readable only by
  their owner, and are not encrypted.
- The project sends no telemetry. It talks to the model and to the services you configure. The
  Preferences screen also asks GitHub whether there is a newer release.
- The gate is not a sandbox. The agent runs with your user's permissions, and a script can do things
  that a command-line policy cannot see.

## Install and run

### Windows installer script

It installs what is missing (Git, uv, Python, Node and, if you choose a local model, Ollama) and asks
which model to use. See what it would do first:

```powershell
git clone https://github.com/gdesousa-dev/MultiAgentG.git
cd MultiAgentG
powershell -ExecutionPolicy Bypass -File scripts\install-mag.ps1 -DryRun
powershell -ExecutionPolicy Bypass -File scripts\install-mag.ps1
```

### From source

You need Git and [uv](https://docs.astral.sh/uv/) 0.12.13 or later. uv installs Python 3.14.

```bash
git clone https://github.com/gdesousa-dev/MultiAgentG.git
cd MultiAgentG
uv sync --locked
uv run mag doctor
```

Connect a model. This example uses a local Ollama that already has `qwen3:8b`:

```bash
uv run mag brain connect ollama --kind local --base-url http://127.0.0.1:11434/v1
uv run mag brain use ollama qwen3:8b
uv run mag health
```

Give Ollama a context of at least 16,384 tokens (`OLLAMA_CONTEXT_LENGTH=16384`). The agent's prompt
does not fit in 4,096. For a remote provider, `uv run mag brain providers` lists the known ones.

Give the agent a task in a folder:

```bash
uv run mag run --repo path/to/your/project "List the files of this folder"
```

A headless run has nobody to ask, so whatever would need a confirmation is refused.

### Update and uninstall

Close the server first. With the installer script, run it again to update. From source:

```bash
git checkout -- vendor/agent-canvas/public/locales   # the interface build rewrites them
git pull --ff-only
uv sync --locked
```

To uninstall, delete the state folder with `uv run mag uninstall --purge`, then delete the program
folder (`MultiAgentG`). Your project folders stay, and so do the tools the install used (Git, uv,
Node, Ollama).

The `Install smoke` workflow runs this whole cycle on GitHub-hosted Windows and Linux runners, with a
fake local model. It does not cover the setup program, the desktop window or Ollama itself.

### Desktop window from source

You also need Node 24 or later and Rust. Build the interface once, then start the window:

```powershell
cd vendor\agent-canvas
npm ci
npm run build
cd ..\..
$env:MAG_TAURI_PYTHON = "$PWD\.venv\Scripts\python.exe"
$env:MAG_TAURI_REPO = "$PWD"
cargo run --release --locked --manifest-path desktop-tauri\Cargo.toml
```

The first start can take more than a minute.

If something fails, start with [troubleshooting](docs/guides/troubleshooting.md).

## Quality

Every pull request from this repository and every push to `main` runs seven gates on GitHub-hosted
Windows runners:

| Gate | What it checks |
|---|---|
| Suppressions | No comment that silences the type checker |
| `ruff-format` | Formatting |
| `ruff-check` | Lint |
| `ty` | Types |
| `pytest` | The Python test suite, warnings treated as errors |
| `canvas` | Types, tests and lint of the web interface |
| `dependencias` | Known vulnerabilities in the Python, npm and Rust locks |

Measured in CI on 2026-12-26, version 6.2.300: 10,077 Python tests passed, 0 failed, 0 skipped; 927
web interface tests passed. The desktop window has 22 Rust tests, run locally on Windows; they are
not a CI gate.

Skipping a test is not accepted as a way to pass. The few skip guards left cover a tool or a system
that is not present; in CI none of them fires.

## Status

In development. What to know before trying it:

- **Windows is the platform in use.** The seven gates run only there, and the setup program is unsigned.
- **The setup program on a clean Windows is not yet proven.** The installer script and the install
  from source are tested on fresh runners (see "Update and uninstall"); the setup program is not.
- **Linux is not verified for the desktop window.** The code has a branch for it, but there is no
  package and no recorded run.
- **A small local model is slow.** On a laptop with a 6 GB GPU, `qwen3:8b` took almost eight minutes
  to list a folder and answer. The agent also depends on the model calling tools correctly.
- **The command-line help is in Spanish**, and so are many identifiers and comments. The documents
  are in English.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md).

## Licence

MIT. [LICENSE](LICENSE) names the copyright holder. The code in `vendor/` is apart: it keeps its own
licences, listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
