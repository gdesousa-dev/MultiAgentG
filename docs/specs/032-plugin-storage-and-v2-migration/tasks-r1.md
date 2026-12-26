# Tasks r1 · Spec 032 · Plugin-scoped encrypted storage

- **Status:** pending base; becomes open when specs 018, 024, 030 and 031 merge
- **Spec:** `spec.md`, revision r1; design in `design.md`
- **Developer:** one; T2 mounts in the child host the adapter that T1 builds, so the tasks are sequential
- **Branch:** `feat/032-plugin-storage-and-v2-migration`, explicit base `origin/main` after all declared prerequisites merge, worktree `.claude/worktrees/plugin-storage-and-v2-migration`
- **Audit after this revision:** none; r2 remains not opened

## Tasks

| ID | Task | Files it touches | Zone | Requirements | Skills | Status | Commit |
|---|---|---|---|---|---|---|---|
| T1 | Implement the pure storage rules and the encrypted adapter: validation, serialization, index encoding, integrity check, whole-store lock, token refusal, limits and scan order | `src/multiagentg/domain/plugin_storage.py`, `src/multiagentg/infrastructure/plugins/storage.py`; `tests/multiagentg/test_plugin_storage.py`; `pyproject.toml`, `uv.lock`, `installer/install-mag-online.iss`, `desktop-tauri/Cargo.toml`, `desktop-tauri/Cargo.lock`, `desktop-tauri/tauri.conf.json`, `.github/ISSUE_TEMPLATE/bug-report.yml`, `tests/scripts/test_release_manifest.py` | Auth or security, API contract, Cross-cutting configuration | R2–R6 | test-driven-development, systematic-debugging, work-unit-commits | pending | — |
| T2 | Mount `ctx.storage` in the child host with child-side value validation, typed errors, cancellation reconciliation and frame-bounded scan pages; print the removal notice and document retention | `src/multiagentg/infrastructure/plugins/runtime.py`, `runtime_protocol.py`, `lifecycle.py`, `js-host/`; `tests/multiagentg/test_plugin_storage.py`, `test_plugin_runtime*.py`, `test_plugins_lifecycle.py`, `test_uninstall.py`, `tests/multiagentg/fixtures/js-plugins/`; `docs/guides/plugins.md`; `pyproject.toml`, `uv.lock`, `installer/install-mag-online.iss`, `desktop-tauri/Cargo.toml`, `desktop-tauri/Cargo.lock`, `desktop-tauri/tauri.conf.json`, `.github/ISSUE_TEMPLATE/bug-report.yml`, `tests/scripts/test_release_manifest.py` | Auth or security, API contract, Cross-cutting configuration | R1, R2, R4–R6, R9 | test-driven-development, systematic-debugging, work-unit-commits | pending | — |

Skills for the brief: `superpowers:test-driven-development`, `superpowers:systematic-debugging`, `work-unit-commits`.

Order: T1 before T2. Each task, test first. T1 and T2 each increment the patch and synchronize all eight release surfaces plus `uv.lock` in their own runtime commit. No audit or full CI runs between the revisions. Forecast: about 1100 written lines (T1 650, T2 450), above the indicative 400 because the corruption, concurrency and boundary matrices are substantial.

## Acceptance criteria

**T1**

- The store is `<state>/plugin-storage/secrets.json` with the server cipher; `<state>/agente` is never touched; no cipher means no directory and every operation refused; no `vendor/` diff.
- Wrong key, damaged ciphertext, plaintext entry, `{}` or broken JSON give a typed corrupt error on get, set, remove and scan, never "absent", with a byte-identical file.
- One `filelock` on `.plugin-storage.lock` with a 10-second timeout surrounds integrity check, quota check and vendor call; concurrent writers lose nothing and cannot exceed a quota.
- Key 256 bytes, value 262,144 bytes, 1,000 entries and 4,194,304 bytes are accepted exactly and refused one above; replacing or shrinking at the limit is allowed.
- Either token as a substring of the key, a string or a member name refuses before any file exists or changes.
- Scan order is code-point order; the committed index vector matches.

**T2**

- The four methods work from a real child with the official result shapes; missing differs from stored null and false.
- NaN, infinities, undefined, BigInt, cycles, class instances and `toJSON` objects are refused without calling user code.
- An oversize value fails its call, not the plugin; a scan page never exceeds the 1 MiB frame and reports `next`.
- Data survives reload, restart, disable and `remove`; `remove` always prints the retention line without opening the store; `uninstall` keeps or purges it as ADR-0032 says.

## Exploration

- `vendor/openhands/agent_server/persistence/store.py` `FileSecretsStore(persistence_dir, cipher, filename)`: one `.secrets.lock`, `set_secret`/`delete_secret` rewrite the whole map and take that lock themselves; `load()` takes none.
- `vendor/openhands/sdk/utils/cipher.py`: `decrypt` returns `None` on failure; `FERNET_TOKEN_PREFIX` lives there. `utils/pydantic_secrets.py` passes a non-token string through as plaintext.
- `persistence/models.py`: `SECRET_NAME_PATTERN` allows 64 characters; an index name uses 53.
- `filelock` and `jsonschema` are already runtime dependencies; no new dependency is needed.
- The Windows vendor lock raises `OSError` after about ten seconds of contention; map it to storage-busy.
- Spec 031 leaves `ctx.storage` as an explicit unavailable capability; T2 replaces that refusal and its test.
- The child host runs on spec 031's managed Node 26 LTS runtime; add no second runtime.

## How it is verified

Level 1, every delivery (each command goes in `## Commands` with its receipt):

```
touched tests: uv run --locked python -m pytest tests/multiagentg/test_plugin_storage.py tests/multiagentg/test_plugin_runtime*.py tests/multiagentg/test_plugins_lifecycle.py tests/multiagentg/test_uninstall.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
importers: uv run --locked python -m pytest tests/multiagentg/test_plugins*.py tests/multiagentg/test_secretos.py tests/multiagentg/test_clave_secretos.py tests/multiagentg/test_agent_server_mount.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
lint: uv run --locked ruff format --check && uv run --locked ruff check
type check: uv run --locked ty check --python-platform linux && uv run --locked mag capas --check
census tests: uv run --locked python -m pytest tests/scripts/test_gate_origenes.py tests/multiagentg/test_version_unica.py tests/scripts/test_release_manifest.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
```

Extended level 1, when a task touches a risk zone (its `Zone` cell in the task table):

| Zone | Paths that put a task in it | Commands |
|---|---|---|
| Migration | none in this repo | none |
| Auth or security | encrypted adapter, token refusal, child validation | Touched tests; sentinel scans of files, temps, logs and protocol captures; corruption matrix with byte-identical files |
| API contract | `ctx.storage` shapes, quota and busy errors | Pinned 2.4.5 declaration fixtures and real-child calls |
| Dependencies | `uv.lock` (version), host lock if touched | `uv lock --check` and `uv run --locked python scripts/auditar_dependencias.py` |
| CI workflows and the scripts they call | version/release fixture only | `tests/scripts/test_release_manifest.py`, `tests/multiagentg/test_version_unica.py`, suppressions grep |
| Cross-cutting configuration | product version sources | Version-consistency tests and `cargo metadata --locked --no-deps --format-version 1` |

Full suite (the CI runs it at the start of each round):

```
uv run --locked python -m pytest tests/multiagentg tests/scripts -o addopts="" -q --noconftest -p no:cacheprovider
```

The developer does not run the full suite. CI is the suite of record. 0 skips; platform assertions are written for both platforms.

## Requirement → tests

| Requirement | Tests |
|---|---|
| R1 | Real-child methods, scoping by state and id, reload/restart |
| R2 | Key and value grammar, coercion refusals, order, pagination, frame cut, rejected limits |
| R3 | Path, index vector, ciphertext inspection, corruption matrix, permissions per platform, no vendor diff |
| R4 | Substring and member-name sentinels for both tokens, no first file |
| R5 | Multiprocess writers, quota race, lock timeout, readers during replace, crash and cancellation |
| R6 | Each limit below/at/above, rollback, removal notice, both uninstall modes |
| R9 | No second engine or fetch, version/lock/layer/origin/dependency checks |

## Open problems folded in

None related: `PROBLEMS.md` was checked on 2026-12-26. P-124 is the aggregate parity tracker and remains open.

## Spec problems

None yet.

## Deviations accepted in the audit

None yet.

## Log

- 2026-12-26 · Every review-r1 finding applied; owner chose O-1 option A. Spec 032 approved under ADR-0078 and r1/r2 tasks drafted pending the integrated base.
