# Spec 009 · Auth token hardening

- **Status:** draft
- **Approval:** pending (queued in spec 006's Steps index, step 12; needs the owner's approval before work)
- **Topic:** the server's session token can be read neither by the agent through a path it assembles at run time nor by another process of the same user through the process list.
- **Ticket:** —
- **Decisions:** [ADR-0002](../../adr/0002-loopback-by-default-and-authentication-always-on.md), [ADR-0046](../../adr/0046-mag-server-is-not-dumpable.md), [ADR-0055](../../adr/0055-desktop-window-starts-the-engine-with-a-private-token.md); creates none
- **Design:** none
- **Depends on:** the owner's decisions of step 3 of spec 006's Steps index

## Revisions

| Rev | Date | What it delivers or changes | Tasks | Status |
|---|---|---|---|---|
| r1 | — | P-075 (ephemeral token over a private channel and a separate approval credential), P-092 (`--auth-token` visible in `ps`) | `tasks-r1.md` | not opened |

## Why

- **The agent can still read the session token (P-075).** In `bypass`, `python3 -c "print(open(home + '/.e' + 'nv').read())"` (a path assembled at run time) still reads the state's `.env`, which holds the token; a previous `cd $D` is not followed; the superuser with `CAP_SYS_PTRACE` always reads `/proc`; `ps` shows the `--auth-token` flag (P-092). Everything the agent reads goes to the remote LLM. Already done on 2026-09-30 (`4dcfc6a`): `/proc/*/environ`, `cmdline`, `mem`, `root` and `cwd` are protected paths in every mode, wildcards and previous `cd`/`pushd`/`Set-Location` towards the state's `.env` no longer get around it, `mag server` calls `prctl(PR_SET_DUMPABLE, 0)` at startup on Linux and removes `MAG_AUTH_TOKEN` from its environment after reading it; with an assembled path the gate does not see, the kernel answers `Permission denied` when the server runs as `nobody`.
- **The process list shows the token (P-092).** A live probe with `mag server --auth-token …` as user `nobody`: after `prctl(PR_SET_DUMPABLE, 0)`, another process of the same user still reads `/proc/<pid>/cmdline` and `ps -o args= -p <pid>` (the `prctl` does not cover `cmdline`). The gate denies the `/proc` path, but it cannot deny `ps`.

## Requirements

| ID | Rev | Requirement | Test |
|---|---|---|---|
| R1 | r1 | P-075: as the owner decides at step 3, the token leaves disk, environment and argv (an ephemeral token over a private channel: an inherited fd or pipe); `/api/confirmaciones` and `/api/modos` take an approval credential distinct from it; and the documentation says the terminal cannot be closed completely (`python -c`, `awk`). | the live probe with the assembled path does not return the token. |
| R2 | r1 | P-092: as the owner decides at step 3: the `--auth-token` flag is no longer accepted (environment or file only; the installer already uses the environment, `install-mag.ps1`), a warning is given when it is used, or argv is overwritten at startup. | the same live probe with `ps -o args=` shows no token. |

## Out of scope

- Closing the agent's terminal completely: R1 only documents it (`python -c`, `awk`).
- The provider keys the installer leaves in plaintext (P-030, spec 004 r2).

## Final validation

Pending.
