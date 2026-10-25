# Spec 005 · Automations

- **Status:** implemented
- **Approval:** owner's decision, 2026-10-05 (plan: "integradas el 2026-10-05, decisión del dueño")
- **Origin:** written on 2026-10-25 from `docs/plans/PLAN-AUTOMATIZACIONES.md`; nothing in it is new
- **Decisions:** ADR-0002 (loopback only, so incoming webhooks stay off), ADR-0007 (no telemetry), ADR-0028 and ADR-0037 (the execution gate and its surfaces), ADR-0057 (the state folder); the plan reverses ADR-0063 (commit 6401ea58)

## Revisions

| Rev | Date | What it delivers or changes | Tasks | Status |
|---|---|---|---|---|
| r1 | 2026-10-05 | the automation service mounted inside `mag server`, its execution policy for unattended runs and its default caps; the end-to-end test from the built canvas with Ollama (P-103); the open risks of plan §7 | `tasks-r1.md` | open |
| r2 | — | as the owner decides at step 3, inventory item 7: the run's command hooks do not run under `preguntar` (plan §7.2: let through the hooks the product itself writes, by fingerprint, or keep them under the gate) and runs share the user's permission mode, with no automations mode of their own (plan §7.3) | `tasks-r2.md` | not opened |

## Why

The canvas "Automate" screen needs its service, which `mag server` did not have. The owner decided on 2026-10-05 to integrate it, in local mode, before the first install (spec 004, block E). It is P-103.

## Requirements

| ID | Requirement |
|---|---|
| R1 | The canvas "Automate" screen works end to end with the user's brain: create a scheduled (cron) automation from a written task, see it, run it by hand or on schedule and see its history (plan §1). |
| R2 | The vendored service is mounted inside `mag server`, with no second port: its routes under `/api/automation`, behind the guard; its lifecycle (database, migrations and four loops: scheduler, dispatcher, watcher and process watcher) starts and stops with `mag server` (plan §1). |
| R3 | Its state lives under `<state>/automatizaciones/` (`MULTIAGENTG_HOME` or `~/.multiagentg`): the SQLite database in WAL mode, the package store, one isolated folder per run, which is also the agent's, and one log per run outside the agent's folder; the folders of finished runs are deleted after 7 days (plan §1). |
| R4 | The whole service can be switched off with `MAG_AUTOMATIZACIONES=0`: no route is mounted and the canvas shows its "not available" screen (plan §2). |
| R5 | Changes to the vendored code are minimal, each file with its two-line header and declared in `PARCHEADOS` of `tests/multiagentg/test_vendor_manifiesto.py`; `test_automat_vendor.py` fails if one is lost (plan §3). |
| R6 | Only the product's scripts run: `guiones.py` compares each script's sha256 with the vendored one and extracts only known files; `setup.sh` is neither written nor run; any other package is rejected and the automation is disabled with the reason, so a custom automation does not run locally (plan §4). |
| R7 | The run process is the product's own Python with `vendor/` on `PYTHONPATH`: it installs nothing and uses the vendored SDK, in a minimal environment (no model provider keys, no user proxies, `NO_PROXY=127.0.0.1`), and talks only to the server itself, through its real port and token (plan §4). |
| R8 | What the agent does inside a run goes through the execution gate as in any conversation; in a run folder, what the gate would ask to confirm is denied with its reason instead of waiting. Allowed stays allowed and denied stays denied; the run's command hooks go through the gate too (plan §4). |
| R9 | The default caps of plan §5 (run duration, maximum duration, runs at a time, wait for a slot, active automations, failures in a row and their window, retention of a run's folder) are configurable with `MAG_AUTOMATIZACIONES_*` variables, and a value out of range is a startup error. Past the deadline the runner kills the process and the server interrupts the agent's conversation of that folder, also on cancel and on server stop; the cap on creating or enabling more automations answers 409 with the reason (plan §5). |

## Out of scope

What plan §2 leaves switched off, and why: incoming webhooks and provider events, git sync, Slack, the key-value store, uploading own packages and custom automations, S3 and GCS stores, Postgres, Cloud SQL, the cloud backend and per-user keys, the service's analytics and the service's cloud API. The vendored `app.py` is not used: it would open another port (plan §3).

## Final validation

The tests of plan §6 (`tests/multiagentg/test_automat_config.py`, `test_automat_politica.py`, `test_automat_guiones.py`, `test_automat_ejecutor.py`, `test_automat_vendor.py`, `test_automat_servicio.py` with `automat_sonda.py`, and the canvas test `vendor/agent-canvas/src/hooks/query/automation-con-servicio.test.tsx`), plus the end-to-end run by hand with Ollama and the built canvas "Automate" screen, which the plan points to as §8, a section the plan does not contain.
