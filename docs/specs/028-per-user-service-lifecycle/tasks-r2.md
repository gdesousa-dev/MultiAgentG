# Tasks r2 · Spec 028 · The desktop window with the service running

- **Status:** developed, review pending
- **Spec:** `spec.md`, revision r1 (R4: a conflict on the state folder is reported and nobody is killed)
- **Branch:** `feat/028-user-service`
- **Origin:** audit finding A028-behaviour-04

## Problem

With the service running, the desktop window started its own engine, which refused the state
folder, and the window showed only an exit code. The window cannot attach to the service: its
credentials were handed once to whoever ran `mag service start`.

## Decision

The window says that the service is running and offers to stop it. It stops nothing until the
user asks. Attaching the window to a running service needs a private handover of credentials and
is not part of this spec.

## Tasks

| ID | Task | Files it touches | Requirements | Status |
|---|---|---|---|---|
| T1 | Before starting its engine, the window reads `daemon.json` and asks that port for the same instance; if it answers, the loading page offers "stop the service and open", which runs `mag service stop` | `desktop-tauri/src/servicio.rs` (new), `main.rs`, `desktop-tauri/ui/` | R4 | done |
| T2 | When the engine exits during startup, the error page shows the last `Error:` line of that start | `desktop-tauri/src/motor.rs`, `main.rs` | R4 | done |
| T3 | A second `mag server` takes the folder lock before loading the agent server, so the refusal is immediate | `src/multiagentg/presentation/cli.py` | R4 | done |
| T4 | The window chooses its port and credentials once there is nothing left to wait for, and goes to its engine only if the responder publishes the value of that launch and the child is still alive | `desktop-tauri/src/main.rs`, `motor.rs`, `servicio.rs`; `src/multiagentg/infrastructure/agent_server/agent_server.py` | R4 | done |
| T5 | The gate refuses the model `mag service start` and `restart`, which print the credentials | `src/multiagentg/application/command_gate.py`; `docs/guides/network-and-tls.md` | R8 | done |

## How it is verified

```
cargo test --locked --manifest-path desktop-tauri/Cargo.toml
uv run --locked python -m pytest tests/multiagentg/test_service_lifecycle.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
```

Not covered by a test: the click in a real window.
