# Design · Spec 031 · Trusted local JavaScript server plugins

- **Patterns:** none; the implementation adds an infrastructure subprocess adapter around the existing plugin, tool, hook, agent, command and integration ports.

## The problem

A V2 server definition is executable user code with asynchronous callbacks, not a declarative manifest. Loading it changes the trust boundary and needs lifecycle, registration and cancellation semantics. The host must not silently turn discovery into execution, inherit credentials, imitate the official SDK, depend on ambient Node, invent missing registries/executors or leave stale registrations after reload/failure.

## How it is solved

| Piece | File | Responsibility |
|---|---|---|
| Trust declaration | `infrastructure/plugins/manifiesto.py`, `registro.py` | Add optional `runtime="javascript"`; directory/manual direct-file declarations, stable id equality and inert defaults. |
| Python runtime supervisor | `infrastructure/plugins/runtime.py` | Real implementation of spec 033's supervisor port: trusted plans, one child per plugin, readiness/deadlines, last-good reload and shutdown. |
| Private protocol | `infrastructure/plugins/runtime_protocol.py` | Versioned bounded JSON-lines frames, generation/request ids, cancellation, errors and redacted diagnostics. |
| Child host | `src/multiagentg/infrastructure/plugins/js-host/` | Product-owned Node entry, official SDK imports, context domains and callback registry; own production lock and shipped dependencies. |
| Managed runtime | `scripts/install-mag.ps1`, `scripts/build-setup.ps1`, `installer/`, runtime package manifests | Closed win-x64/linux-x64 artifacts, signature/hash verification, staged activation, rollback/removal and managed absolute executable resolution. |
| Tool bridge | `infrastructure/plugins/tools.py`, existing agent tool mount | Ordered definitions/snapshots, normal permission gate, progress/results/cancellation. |
| Hook bridge | `infrastructure/plugins/hooks.py`, mounts below | Mutable draft round trips in registration order followed by stronger product invariants. |
| Agent composition | `infrastructure/plugins/domains.py`, existing composite agent read path | In-memory transforms over one composite snapshot; no second persisted inventory. |
| Prompt admission | shared application admission service, ACP/slash/palette/`ctx.session.prompt` adapters | One durable admission path for every caller; callback execution never auto-submits. |
| Integration/credentials | `infrastructure/plugins/domains.py`, existing protected stores | Exact closed methods, private credential frames, common sentinel redaction and transactional publication. |
| Tests/fixtures | `tests/multiagentg/test_plugin_runtime*.py`, `tests/multiagentg/fixtures/js-plugins/` | Protocol matrices and real controlled JS/TS/TSX plugins on both operating systems. |
| Guide/release | `docs/guides/plugins.md`, `docs/guides/plugin-runtime-security.md`, version/lock/audit sources | Trust/runtime instructions and synchronized release/dependency evidence. |

### Trust and direct entries

The new manifest field is an explicit owner grant for arbitrary JavaScript setup. It is never inferred from `package.json`, hooks, discovery or a TUI entry. `mag plugin add` remains directory-only; only a manual state declaration may name a direct `.ts`/`.js` file contained by an allowed source root. The existing loader's directory check is therefore extended only for that explicit declaration path, not for discovery or `plugin add`.

Every evaluated definition's stable id must equal its declaration `name`; mismatch/duplicates refuse before publication. That id keys selection, options, status and reload. The child is process isolation for reliability and credential minimization, **not** a filesystem/network sandbox.

### Managed runtime distribution and transactions

The initial target is exactly Node 26.15.1 (LTS) on `win-x64` and `linux-x64`, using the official Windows portable ZIP and Linux tar.xz with exact URLs/SHA-256 in a new managed-runtime entry of `installer/third_party.toml`. The existing `[tool.node]` 24.14.1 entry builds the Canvas and stays as it is, as does the `canvas` CI gate. Other architectures fail closed. A product-pinned Node release keyring under `installer/` verifies the official SHASUMS and detached signature before hash comparison; missing keys/signatures/hashes and mismatches refuse activation. The runtime host resolves the managed executable by absolute product path, never PATH, even when POSIX PATH is inherited for other OS behavior.

Release packaging runs `npm ci --omit=dev` from the host lock separately for each target and ships the complete host and production `node_modules`, including native optional dependencies such as the target's esbuild binary. `npm ci` runs with the npm 11.21.3 that ships with that Node. Plugin startup never calls npm or consumes Canvas devDependencies. Local support modules and already-present dependencies load as trusted code; no package installation or remote lifecycle exists.

The existing update check and `/api/actualizaciones` remain notify-only. Only explicit product install/upgrade/uninstall phases mutate the managed runtime. Each mutation uses a per-user lock and a sibling staging directory, verifies every artifact, runs a managed-child smoke fixture and atomically activates the candidate. One previous verified generation is retained and restored on activation/smoke failure; the candidate is removed. Uninstall first stops plugin children, then removes only product-owned runtime/host generations while preserving plugin source, declarations, options and unrelated application state.

One runtime serves the server children of this spec, the TUI children of spec 035 and the GUI children of spec 036. The part decides the arguments, never the plugin or its options:

| Child | FFI argument | Reason |
|---|---|---|
| Server, GUI | `--no-experimental-ffi` | Node 26.15.1 enables `node:ffi` by default; these parts do not need it. |
| TUI | `--experimental-ffi` | The OpenTUI renderer loads its native library through it. Spec 035 fixes the other TUI arguments. |

Turning FFI off is not a sandbox: a trusted plugin still has the user's filesystem, network and native addons.

### Protocol, environment and redaction

Parent-created anonymous stdin/stdout pipes inherited only by the intended child authenticate the channel; generation/request ids reject stale frames. No additional bearer/session/approval credential is introduced. Limits are 1 MiB/frame, 64 pending requests, 10-second startup, 30-second callback/request, 5-second graceful cleanup and 64 KiB retained stderr/generation. Stdout/stderr drain independently. Excess stderr is discarded with one bounded truncation diagnostic; malformed/oversized frames and request floods fail only that plugin.

The environment starts empty. Windows inherits only `SystemRoot`, `WINDIR`, `ComSpec`, `PATHEXT`, `TEMP`, `TMP`, `LOCALAPPDATA`, `USERPROFILE`, `HOMEDRIVE`, `HOMEPATH`, `LANG`, `LC_ALL`, `LC_CTYPE`, `TZ`. POSIX inherits only `HOME`, `PATH`, `LANG`, `LC_ALL`, `LC_CTYPE`, `TMPDIR`, `TZ`. Every other name, including all `MAG_*`, `OH_*`, `NODE_OPTIONS`, provider/session/approval/proxy/unknown variables, is omitted. Admitted values also pass the secret-shape check; suspicious values abort only that launch with the variable name, never its value.

Plugin/integration credentials have a separate process-lifetime sentinel registry from the heuristic overlay list. Every nonempty credential is registered before any RPC or diagnostic, with no minimum length or count-based eviction. Capacity is 1024 live sentinels; the next credential operation is refused before its value is processed. Uvicorn filters, plugin diagnostics, exceptions and `infrastructure/logs/bitacora.escribir` all call the same redactor before writing. Tests include one-character secrets, more than 64 secrets, structured logs, child stderr and late logs after replacement.

### Lifecycle and event delivery

A runtime generation owns every registration, subscription and callback it creates. Public registries point only at the active generation. Reload quiesces old work, creates one ordered 256-event pending queue per plugin and prepares a candidate privately. Neither old nor candidate subscribers receive pending events. Successful activation transfers/replays the queue once in original order; candidate failure resumes last-good and replays the same queue once to it. Disable/removal discards only after cleanup. A candidate waiting for a queued event reaches startup deadline; overflow fails the candidate/resumes last-good rather than dropping silently.

`ctx.storage` and `ctx.rpc` are explicit unavailable capabilities until their own specs; calling them rejects rather than returning fabricated success.

### Tools and hook mounts

Tool definitions contain JSON Schema and callback handles, never serialized functions. Python owns the model-visible snapshot and permission decision. Calls return to the same generation with abort/progress frames; protected-secret and nested-agent invariants remain in Python.

| Hook | Product mount and operation |
|---|---|
| Prompt | Shared durable admission before persistence; prompt-hook replay cannot duplicate admission. |
| Context | Pre-model context assembly. |
| Compaction | Existing compaction draft pipeline. |
| Model request | Semantic model request construction. |
| HTTP request/response | Native provider HTTP wrappers, before send and after response. |
| Permission | Existing execution-gate evaluation. |
| Tool before/after | Existing tool invocation wrappers around authorization and result publication. |
| Shell create before | Existing shell-command construction wrapper. |

All wrappers live outside `vendor/`, execute in registration order, validate returned drafts and then apply stronger product invariants. `ctx.session.hook("retry")` is outside r2. Every mount has an invocation test proving that deleting/bypassing the wrapper fails that test.

### Agent, command and integration composition

The single composite agent read path established by specs 026/027 remains authoritative for built-in/state/project definitions. The runtime owns only an in-memory ordered transform list, replays it onto a fresh draft, validates and atomically publishes the snapshot to existing listings, primary selection, gate and subagent factory readers. `editor.default` uses the existing selection service in that transaction. Disposal removes only its transform and republishes the remainder; maintenance-only profiles are filtered before every plugin draft.

One shared application prompt-admission service is extracted for ACP, slash/palette invocation and `ctx.session.prompt`. Plugin invocation calls only `execute({sessionID,prompt,delivery})`; it never auto-submits. Any callback `ctx.session.prompt` uses that same durable admission, hooks and permissions. Tests require one admission for one prompt call and zero for a callback that submits none.

The integration/credential surface is exactly `integration.list/get/transform/reload`; editor `list/get/update/remove` and `method.list/update/remove`; `connect.key`; OAuth `connect/status/complete/cancel`; command `connect/status/cancel` with no command `complete`; `connection.active/resolve/status`; and `credential.activate`. Secret values may exist only in the named in-memory credential request/response frames. Logs, metadata, ordinary status output, unrelated frames and plaintext state never contain them; persistent state may contain only the existing protected store's ciphertext.

### Validation and normative contract

Windows CI runs real managed-child JS/TS/TSX with deliberately invalid/empty Node PATH and audits the production host lock. Real Windows PowerShell 5.1 executes install, upgrade, forced activation failure/rollback, offline install, corrupt hash/signature refusal and removal against local versioned artifacts. A real Linux kernel, explicitly identified as WSL2 when used, runs the same managed-runtime and lifecycle cases with ambient Node unavailable. Every receipt records command, platform, runtime version, pass/fail counts and zero skips. The seven existing gates remain mandatory.

The declaration set shipped in `@opencode/plugin` 2.4.5 is normative. Documentation links are explanatory; discrepancies are recorded in implementation notes. Upgrading that API requires a new lock/runtime revision and fresh contract fixtures.

## Design decisions

- Explicit `runtime="javascript"` is stronger and more honest than treating discovery as consent to arbitrary code.
- Spec 033 owns only selection and a fake supervisor port; this spec supplies the real runtime behind that port.
- The official SDK is used; no locally invented `Plugin.define` compatibility surface.
- One child per plugin bounds crashes and gives deterministic cleanup; it is not claimed to confine trusted filesystem/network behavior.
- No real credentials, provider calls or remote package downloads are used in tests.
- TUI, GUI, typed RPC and K-10 storage are separate implementable contracts rather than stub success in this spec.
