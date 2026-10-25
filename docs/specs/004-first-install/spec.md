# Spec 004 · First install

- **Status:** approved
- **Approval:** not recorded (pre-workflow); the plan answers the owner's goal of 2026-10-05
- **Origin:** written on 2026-10-25 from `docs/plans/PLAN-PRIMERA-INSTALACION.md`; nothing in it is new
- **Decisions:** ADR-0007 (requirement R6), ADR-0012 (the installer downloads Ollama for a local brain) and ADR-0055 to ADR-0064 (the agents' decisions under the owner's order of 2026-10-05, §4 of the plan); block E reverses ADR-0063 (commit 6401ea58)

## Revisions

| Rev | Date | What it delivers or changes | Tasks | Status |
|---|---|---|---|---|
| r1 | 2026-10-05 | from the current branch to the first installation test: the desktop window (A), the installer (B), end-to-end features (C), the open problems that weigh on the test (D) and the automation service (E) | `tasks-r1.md` | open |
| r2 | — | installer leftovers: P-030 (the provider key in plaintext in `{tmp}\mag-answers.txt` until F6; the `MAG_BRAIN_*` variables and `.env` left by earlier installs), P-029 part a (the sha256 of uv, Ollama and Git pinned to fixed versions instead of "latest"), P-084 (the owner's interactive `pwsh` sends telemetry, as the owner decides at step 3) | `tasks-r2.md` | not opened |
| r3 | — | the owner's clean-Windows run: P-025 (first full install, with the A leftovers: the error screen in the window and the Ollama conversation with the final `.exe`), P-036 (reinstall, update and uninstall on a clean machine) | `tasks-r3.md` | not opened |

## Why

The owner's goal of 2026-10-05: a working desktop application, with all its features running, the ongoing problems fixed and the pending plans executed, until everything is ready for the first installation test. The plan is the checklist: each line is ticked with the evidence of its verification (command and result), not with an opinion.

## Requirements

The owner runs the test on a clean Windows (or on the owner's machine) with the installer `setup-MultiAgentG-online-<version>.exe`. It is ready when:

| ID | Requirement |
|---|---|
| R1 | The installer is built from the repo and states the product version. |
| R2 | It installs with no intervention beyond its own questions, and every phase can be resumed. |
| R3 | It leaves a "MultiAgentG" shortcut that opens the application window (not a browser), with the engine started and the interface authenticated. |
| R4 | Inside the window, end to end: choose a brain (local or OpenAI-compatible), open a folder, send an instruction, watch the agent work live and approve or deny its actions. |
| R5 | Closing the window leaves no orphan processes; opening it again works; reinstalling or updating loses no data; uninstalling removes only what was installed. |
| R6 | No telemetry goes to third parties; no secret stays in clear text in the registry, in persistent variables or in logs. |

The automation service (block E, the owner's decision of 2026-10-05) is integrated before the first install, in local mode: one fixed local agent, SQLite in the state folder, no cloud sandboxes. Its design, what stays inert and the run caps are in spec 005.

## Out of scope

The plan states none.

## Final validation

- Closing (plan §6): every gate green locally and in the CI of the phase's PR, `HANDOFF.md` and the project memory file up to date, the installer built and the checklist ticked.
- The owner's first test (plan §5), after the phase's PR is merged: build the setup with `scripts\build-setup.ps1` from an up-to-date `main`; run it; open the "MultiAgentG" shortcut, which must open the window with the engine ready in about 20 s and the canvas authenticated with the chosen brain; ask the agent to create a file and show its content, watching it work live and ask for permission; close the window and check that no MultiAgentG `python` or `mag` process remains; open it again; open a second copy, which must focus the first; run the setup again on top (it updates without asking and keeps the brain and the keys) and uninstall, answering "no" and then "yes" to keeping the configuration.
