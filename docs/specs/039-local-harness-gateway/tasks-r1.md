# Tasks r1 · Spec 039 · Local harness gateway and recipes

- **Status:** open
- **Spec:** `spec.md`, revision r1; design in `design.md`
- **Developer:** one; protocol tasks share the gateway, translator, mount and route-test files, so they run sequentially.
- **Branch:** `feat/039-local-harness-gateway`, explicit base `origin/main` at `213e484235abb538c33835e6c0a2931a3972b9ea`, worktree `.claude/worktrees/local-harness-gateway`
- **Audit after this revision:** final

## Tasks

| ID | Task | Files it touches | Zone | Requirements | Skills | Status | Commit |
|---|---|---|---|---|---|---|---|
| T1 | Extract the shared execution pipeline and secure route foundation; add immutable request options, optional finish_reason propagation and ephemeral session mapping, with Chat/models/vendor regression and auth/transport tests. | `src/multiagentg/application/brain_routing/transport.py`, `src/multiagentg/application/brain_routing/router.py`, `src/multiagentg/infrastructure/brain_profiles/litellm_transport.py`, `src/multiagentg/infrastructure/brain_profiles/transporte_websocket.py`, `src/multiagentg/infrastructure/agent_server/brain_gateway.py`, `src/multiagentg/infrastructure/agent_server/harness_protocols.py`, `src/multiagentg/infrastructure/agent_server/agent_server.py`, `tests/multiagentg/test_brain_request_options.py`, `tests/multiagentg/test_harness_routes.py`, `tests/multiagentg/test_brain_v1_endpoints.py`, `tests/multiagentg/test_agent_server_mount.py`, `tests/multiagentg/test_vendor_auth.py`, `tests/multiagentg/test_auth_antes_del_cuerpo.py`, `tests/multiagentg/test_host_origen.py`, `tests/multiagentg/test_claves_con_permiso.py`, `tests/multiagentg/test_b35_claves_en_vivo.py`, `tests/multiagentg/test_brain_routing.py`, `tests/multiagentg/test_router_resultado.py`, `tests/multiagentg/test_litellm_transport.py`, `tests/multiagentg/test_transporte_websocket.py`, `pyproject.toml`, `uv.lock`, `installer/install-mag-online.iss`, `.github/ISSUE_TEMPLATE/bug-report.yml`, `desktop-tauri/tauri.conf.json`, `desktop-tauri/Cargo.toml`, `desktop-tauri/Cargo.lock`, `tests/scripts/test_release_manifest.py` | Auth or security, API contract, Dependencies, Cross-cutting configuration | R1, R4, R5, R6 | test-driven-development, work-unit-commits | done | `1ed87883` |
| T2 | Add the bounded Anthropic translator: runtime validation, structured history/tools/images, exact usage/stop semantics and buffered JSON/SSE, with negative and SDK-shaped fixtures. | `src/multiagentg/infrastructure/agent_server/harness_protocols.py`, `src/multiagentg/infrastructure/agent_server/brain_gateway.py`, `src/multiagentg/infrastructure/agent_server/agent_server.py`, `tests/multiagentg/test_harness_protocols.py`, `tests/multiagentg/test_harness_routes.py`, `pyproject.toml`, `uv.lock`, `installer/install-mag-online.iss`, `.github/ISSUE_TEMPLATE/bug-report.yml`, `desktop-tauri/tauri.conf.json`, `desktop-tauri/Cargo.toml`, `desktop-tauri/Cargo.lock`, `tests/scripts/test_release_manifest.py` | Auth or security, API contract, Dependencies, Cross-cutting configuration | R2 | test-driven-development, work-unit-commits | done | `d19a93cc` |
| T3 | Add the locked-bridge Responses adapter: closed Codex field policy, readable-only reasoning replay, opaque-compaction refusal, honest usage/incomplete status and buffered JSON/SSE fixtures. | `src/multiagentg/infrastructure/agent_server/harness_protocols.py`, `src/multiagentg/infrastructure/agent_server/brain_gateway.py`, `src/multiagentg/infrastructure/agent_server/agent_server.py`, `tests/multiagentg/test_harness_protocols.py`, `tests/multiagentg/test_harness_routes.py`, `pyproject.toml`, `uv.lock`, `installer/install-mag-online.iss`, `.github/ISSUE_TEMPLATE/bug-report.yml`, `desktop-tauri/tauri.conf.json`, `desktop-tauri/Cargo.toml`, `desktop-tauri/Cargo.lock`, `tests/scripts/test_release_manifest.py` | Auth or security, API contract, Dependencies, Cross-cutting configuration | R3 | test-driven-development, work-unit-commits | done | `d3226517` |
| T4 | Add four recipes and guide tests, architecture/parity/release records and C-14 gateway evidence without completing C-14. Correct ADR-0083's discarded-alternative evidence: the locked bridge covers structured content/tools and readable/decodable reasoning only; opaque compaction is explicitly rejected in r1, preserving the owner decision. | `docs/guides/harnesses.md`, `docs/architecture/layers.md`, `docs/architecture/orchestration.md`, `docs/architecture/reports/2026-11-12-parity-audit-deep.md`, `docs/adr/0083-stateless-local-harness-protocols-and-raycast-extension.md`, `pyproject.toml`, `uv.lock`, `installer/install-mag-online.iss`, `.github/ISSUE_TEMPLATE/bug-report.yml`, `desktop-tauri/tauri.conf.json`, `desktop-tauri/Cargo.toml`, `desktop-tauri/Cargo.lock`, `tests/scripts/test_release_manifest.py`, `tests/multiagentg/test_harness_guide.py` | API contract, Dependencies, Cross-cutting configuration | R7, R8, R9 | test-driven-development, work-unit-commits | done | `58c018a1` |
| TA | Rounds 1 and 2: audits 1 and 2. **The auditor does it** | — | — | all | — | done | `36101374`, `7230a33a` |

Skills for the brief: `test-driven-development` (TDD) and `work-unit-commits` for T1–T4.
Order: T1 → T2 → T3 → T4 → TA; shared files and protocol dependencies require one sequential developer. T1, T2 and T3 each carry the eight release surfaces and bump the patch in their own runtime commit; T4 preserves and validates T3's synchronized version unless its own runtime/install change requires another bump. Forecast: T1 ~500, T2 ~400, T3 ~450, T4 ~250 lines; indicative, never a reason to remove tests or correctness.
Orchestrator records, never developer edit surfaces: `HANDOFF.md` for final-SHA/validation evidence and `PROBLEMS.md` for P-124 Waiting on/developing evidence only.

## Exploration

- `design.md:15-23` fixes source/test/document surfaces; `design.md:90-98` fixes focused zero-skip verification.
- `src/multiagentg/application/brain_routing/transport.py:24,87` holds TextChunk/Completion; `router.py:68,198-241` holds RouterResult and its flattening.
- `review-r1.md:12-18` verifies own/vendor routes, restricted-key support, locked protocol types and Codex boundaries.
- `tests/multiagentg/test_agent_server_mount.py:118-141` and `test_vendor_auth.py:321-329` lock loopback/auth and vendor `/v1/responses` behavior.
- `tests/multiagentg/test_brain_v1_endpoints.py:15-22`, `test_brain_routing.py:439-488`, `test_transporte_websocket.py:28-34` are current route/transport seams.
- `tests/multiagentg/test_version_unica.py:29-85` checks pyproject, installer, desktop and issue-template versions together.
- `PROBLEMS.md:67-74` keeps P-124 open; `docs/architecture/reports/2026-11-12-parity-audit-deep.md:109` owns C-14.
- `docs/adr/0083-stateless-local-harness-protocols-and-raycast-extension.md:24-34` contains the compaction evidence requiring factual correction.

## How it is verified

Level 1 runs on every delivery; every command receipt is recorded under `## Commands`. The four new harness modules add no `skip`/`xfail` and run on both Windows and Linux.
- touched tests: C1 and C2, with each new behavior red before its implementation and green after.
- importers: `rg -l 'multiagentg\.application\.brain_routing\.(transport|router)|multiagentg\.infrastructure\.brain_profiles\.(litellm_transport|transporte_websocket)' tests/multiagentg`; add every returned test file to C2.
- lint: C3 ruff format/check; type check: C3 ty; layers: C3 `mag capas --check`.
- census tests: C3 layer/project/version/origin/dependency-usage/pytest-annotation/release-manifest checks.

Extended level 1 applies to each matching task Zone:

| Zone | Paths that put a task in it | Commands |
|---|---|---|
| Migration | none in this repo | — |
| Auth or security | agent_server gateway/mount/translator and HTTP/WebSocket affinity transports | C1, C2, C3; include auth-before-body, loopback/Host/Origin, restricted-key revocation/expiry/scope and secret scans. |
| API contract | agent_server routes/translators, harness guide and orchestration API documentation | C1–C3; SDK-shaped fixtures, legacy Chat/vendor regression and version compatibility; no generated client types exist. |
| Dependencies | `pyproject.toml`, `uv.lock` | C3, C4; no protocol SDK or harness runtime may be added. |
| CI workflows and the scripts they call | no task touches `.github/workflows/` or their scripts | C5 remains CI-only. |
| Cross-cutting configuration | `pyproject.toml`, `.github/ISSUE_TEMPLATE/bug-report.yml`, desktop-Tauri version files | C3, C4, including collection and one named test file per top-level test directory. |

The full suite and seven-gate run are CI-only on the final head SHA, not local level-1 work.

## Commands

- **C1 · focused harness, mandatory, receipt pending; executed summary must say `0 skipped`:** `uv run --locked python -m pytest tests/multiagentg/test_harness_protocols.py tests/multiagentg/test_harness_routes.py tests/multiagentg/test_brain_request_options.py tests/multiagentg/test_harness_guide.py -o addopts="" -q --noconftest -p no:cacheprovider`
- **C2 · current route/transport/security regression, receipt pending:** `uv run --locked python -m pytest tests/multiagentg/test_brain_v1_endpoints.py tests/multiagentg/test_agent_server_mount.py tests/multiagentg/test_vendor_auth.py tests/multiagentg/test_auth_antes_del_cuerpo.py tests/multiagentg/test_auth_no_ascii.py tests/multiagentg/test_b11_agent_server_401.py tests/multiagentg/test_host_origen.py tests/multiagentg/test_aprobacion_credencial.py tests/multiagentg/test_secretos.py tests/multiagentg/test_clave_secretos.py tests/multiagentg/test_slice3_security.py tests/multiagentg/test_claves_con_permiso.py tests/multiagentg/test_b35_claves_en_vivo.py tests/multiagentg/test_brain_routing.py tests/multiagentg/test_router_resultado.py tests/multiagentg/test_litellm_transport.py tests/multiagentg/test_transporte_websocket.py tests/multiagentg/test_hook_mensajes_v1.py tests/multiagentg/test_b34_presupuesto_mensual.py tests/multiagentg/test_b36_usage_csv.py -o addopts="" -q --noconftest -p no:cacheprovider`
- **C3 · lint/type/layers/census, every receipt pending:**
  - `uv run --locked ruff format --check`
  - `uv run --locked ruff check`
  - `uv run --locked ty check --python-platform linux`
  - `uv run --locked mag capas --check`
  - `uv run --locked python -m pytest tests/multiagentg/test_capas.py tests/multiagentg/test_capa_proyecto.py tests/multiagentg/test_version_unica.py tests/scripts/test_gate_origenes.py tests/scripts/test_dependencias_usadas.py tests/scripts/test_pytest_annotations.py tests/scripts/test_release_manifest.py -o addopts="" -q --noconftest -p no:cacheprovider`
  - `git grep -nE '# type: ignore|# ty: ignore|from __future__ import annotations' -- '*.py' ':(exclude)vendor'` — clean receipt is exit 1 with no match.
  - `uv run --locked python scripts/gate_origenes.py`
  - `uv lock --check`
- **C4 · dependency/cross-cutting extended gates, receipts pending:**
  - `uv run --locked python scripts/auditar_dependencias.py`
  - `uv run --locked python -m pytest --collect-only -q`
  - `uv run --locked python -m pytest tests/multiagentg/test_version_unica.py tests/scripts/test_gate_origenes.py tests/scripts/test_topes_de_dependencias.py -o addopts="" -q --noconftest -p no:cacheprovider`
- **C5 · CI-only full suite and canvas gate, receipts pending on final SHA:** `uv run --locked python -m pytest tests/multiagentg tests/scripts -o addopts="" -q --noconftest -p no:cacheprovider`; `cd vendor/agent-canvas && npm ci && npm run typecheck && npx vitest run`.

## Requirement → tests

| Requirement | Tests |
|---|---|
| R1 | C1/C2: shared-pipeline route equivalence, one router/accounting entry, declared-only context_window, legacy Chat/models and vendor `/v1/responses` preservation. |
| R2 | C1 Anthropic validation/translation fixtures, JSON/SSE order, exact ids/stops/usage, capped output, invalid input and SDK-shaped parsing. |
| R3 | C1 Responses locked-bridge fixtures, closed fields, every opaque-history refusal, null/partial usage, completed/incomplete JSON/SSE and SDK parsing. |
| R4 | C1 `test_brain_request_options.py` plus C2 router/HTTP/WebSocket tests: caps, failover propagation and byte-identical omission. |
| R5 | C1 header matrix and `test_brain_request_options.py`: precedence, bounded values, exact HTTP/WebSocket affinity and no persistence/logging/echo. |
| R6 | C1/C2 auth-before-body, loopback/Host/Origin, restricted-key scope/revocation/expiry and no-upstream assertions; C1 guide secret scans. |
| R7 | C1 `test_harness_guide.py`: parsed Claude/Codex/Hermes/Pi snippets, exact endpoints/credentials/model selection and captured requests. |
| R8 | C1 stock-Raycast non-compatibility/downstream-contract checks; T4 parity evidence leaves C-14 and P-124 open for the separate extension. |
| R9 | C1 with `0 skipped`, C3/C4 release/lint/type/layers/census/dependency gates, and C5 seven gates on the CI-final SHA; spec 019 debt stays separate. |

## Open problems folded in

| ID | File that relates it | Task and disposition |
|---|---|---|
| P-124 | `docs/architecture/reports/2026-11-12-parity-audit-deep.md` C-14 | T4 supplies gateway evidence; the orchestrator updates only Waiting on/developing evidence. Never delete/close P-124 or claim C-14 complete until the separate Raycast spec and every other parity row close. |

## Spec problems

None yet.

## Deviations accepted in the audit

Fields accepted and ignored beyond the first text of R2 and R3 (commit `36101374`, plus the item keys
closed after audit 2). None of them is forwarded to the brain:

- Anthropic: top-level `metadata` (`user_id`, at most 1024 characters) and `output_config`
  (`effort` only); `tool_result.is_error`.
- Responses: `include: ["reasoning.encrypted_content"]`; `reasoning.summary: "auto"`; the
  `message_user` namespace tool.
- Responses input items: `id`, `status`, `phase`, the `name` of a `function_call_output`, a null
  `namespace`, `caller` or `file_id`, the `annotations` and `logprobs` of `output_text`, and an
  opaque `encrypted_content` beside readable reasoning.

Also accepted and, unlike the list above, forwarded: `developer` and `system` messages. Current
Codex sends its instructions that way; their text reaches the brain as history under that role.

## Log

- 2026-12-13 · Spec approved autonomously under ADR-0078 after all review-r1 findings; r1 opened with one sequential developer and final audits declared. Planning only: no implementation or verification run.
