# Spec 041 r1 · Tasks

- **Spec:** [`spec.md`](spec.md). The clean-room rule applies to every task from T1 to T9.
- **Branch:** `feat/041-own-code-rewrite`.
- **Status:** not opened.
- **Done before the tasks:** the contract tests `tests/multiagentg/test_contract_*.py`, green on the measured code.

Order: first the two that depend on nobody and are read by others (T1, T2), then the rest. No two tasks touch the same
source file, so any of them can be done alone and by a different developer. T10 is last.

| Task | Delivers | Spec | Tests it must keep green | Test changes in the same commit | Track |
|---|---|---|---|---|---|
| T1 | `domain/failures.py`, `domain/models.py`, `domain/harness.py` | H | `test_contract_domain_records`, `test_contract_store`, `test_slice1_core` | none | A |
| T2 | `domain/risk/risk.py`, `domain/risk/policy.py` | G | `test_contract_commands_and_risk`, `test_safety_risk`, `test_command_gate` | remove the header test of `test_safety_risk.py` | B |
| T3 | `domain/commands/shell.py`, `domain/commands/views.py` | F | `test_contract_commands_and_risk`, `test_safety_shell`, `test_command_gate`, `test_gate_proc` | remove the header test of `test_safety_shell.py` | B |
| T4 | `infrastructure/store/sqlite.py` | K | `test_contract_store`, `test_slice1_core`, `test_agent_server_mount`, `test_health_cli`, `test_bench_rankings` | add K-D1, K-D2 | A |
| T5 | `infrastructure/runner/{lock,registry,spawn}.py` | J | `test_contract_runner`, `test_slice2_runner` | add J-D1 to J-D5 | A |
| T6 | `infrastructure/api/security.py` | I | `test_contract_api_security`, `test_slice3_security`, `test_host_origen`, `test_auth_no_ascii`, `test_aprobacion_credencial`, `test_emparejamiento` | none | B |
| T7 | `application/patching/patch.py`, `application/patching/replace.py` | A, B | `test_contract_edit_engines`, `test_edit_patch`, `test_edit_replace`, `test_vendor_patch`, `test_slice6_bench` | remove the header test of `test_edit_replace.py`; add A-D1, A-D2, B-D1 | C |
| T8 | `application/repomap/repomap.py`, `application/repomap/important.py` | C, D | `test_contract_repomap`, `test_contract_tag_queries`, `test_context_repomap` | remove the header test of `test_context_repomap.py` and its `CON_AVISO_DE_TERCEROS`; add C-D1 | C |
| T9 | `application/repomap/queries/` | E | `test_contract_tag_queries`, `test_context_repomap` | add E-D1; remove `tests/fixtures/grammars/`, which no test reads, and its sentence in `docs/guides/environment-and-tests.md` | C |
| T10 | Notices and gate | L1 | `test_avisos_de_terceros`, `tests/scripts/test_gate_origenes.py` | `test_avisos_de_terceros.py` demands at least one header in `src/` and an Apache-2.0 section: turn it into "no file in `src/multiagentg` has a third-party header" and keep the MIT check for `vendor/` | orchestrator's choice |

With three developers, one per track (A, B, C). With one, the order of the table.

## Steps of each task from T1 to T9

- [ ] `git rm` the originals of the task without opening them, and only then create the new files.
- [ ] Write the module from its section of the spec. Read callers and tests as needed.
- [ ] For each "Defect not to carry", write its test. The original is gone, so its failure is the one the spec describes.
- [ ] Run the tests of the row with `-n0`, then `ruff format`, `ruff check`, `ty check --python-platform linux` and `mag capas --check`.
- [ ] Bump the patch version in `pyproject.toml` and every surface that the version test checks, and update `uv.lock`, in the same commit. Tracks that run in parallel take the version numbers the orchestrator assigns.
- [ ] Commit once per task, without any AI signature. Neither the message nor a comment says where code comes from (ADR-0013).
- [ ] Report the sources read, the statement of the clean-room rule, and any answer received that is now in the spec.

T7 has two independent engines and may be split between two authors, one per file. So may T8, and T9 by language.

## Notes for the auditor

- The auditor is the only role that reads old and new. Look for the same private names, the same order of helpers, the same comments and the same free messages. Quoted words, signatures, column names and grammar node names are interface and will match.
- Some docstrings of the existing tests name internals of the measured code (`ok_err`, `definers`, `best_ratio`). A match with those words is a finding too.
- On T9, node names and the shape of a pattern are dictated by the grammar. Judge the arrangement, the predicates and the comments.
