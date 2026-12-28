# Spec 033 · Ordered plugin selection

- **Status:** approved; r1 opening waits for the declared dependencies to merge
- **Approval:** approved autonomously under ADR-0078 on 2026-12-17 after independent review, all B-1–B-9/I-1–I-2 corrections, and targeted recheck PASS for INSP-1/2/3; no owner decision required
- **Topic:** Add ordered `-id`, `*` and prefix-wildcard controls across configuration layers without turning selection into runtime trust.
- **Ticket:** K-5 / active completion goal
- **Decisions:** Uses ADR-0002, ADR-0007, ADR-0013, ADR-0037 and ADR-0078. Selection and options remain distinct from spec 031's explicit runtime grant and from managed-policy authority.
- **Design:** `design.md` fixes control grammar, layer concatenation, default states, ordering, option retention and server/terminal differences.
- **Depends on:** `fix/sesion-reinicio-pc` and specs 018, 023 and 024 merged first; spec 031 consumes this selection before starting any trusted runtime.

## Revisions

| Rev | Date | What it delivers or changes | Tasks | Status |
|---|---|---|---|---|
| r1 | 2026-12-11 | Shared exact matching, layered server controls, terminal parity and additive status output | `tasks-r1.md` | not opened |

## Why

The terminal already implements last-entry-wins controls, but the server has no equivalent and plugin ids for the general family cannot express dotted namespaces. The official contract composes plugin arrays from lower to higher precedence and lets a later id re-enable a plugin. Mag must add that behavior without allowing a project layer to grant JavaScript execution or silently changing the terminal's explicit-inventory rule.

## Requirements

### R1

**Rev:** r1

**Requirement:** The grammar is literal and closed; no input is trimmed or normalized. A plugin id is exactly a full match of `[a-z0-9][a-z0-9_.-]{0,63}` (1–64 characters). A prefix wildcard is exactly a full match of `[a-z0-9][a-z0-9_.-]{0,62}\.\*` (3–65 characters). A string control is one of `id`, `*`, `prefix.*`, or exactly one immediately leading `-` followed by one of those three forms. `-*` is therefore the negative-all control. There is no whitespace between `-` and its pattern. Uppercase, non-ASCII, whitespace/control characters anywhere, empty/whitespace-only input, bare `-`, repeated leading `-`, slashes, braces, embedded whitespace, `**`, `*.`, `*.*`, `.*`, `a*`, `a.*b`, and overlength ids/prefix wildcards are invalid. Non-string control entries are invalid at the document parser. These regexes, not DNS-style segment rules, are normative: existing terminal values `a..b` and `a.` remain valid. General declarations and terminal object `name` values use the same id fullmatch without stripping.

Matching is case-sensitive. Exact `team` matches only `team`; `team.*` matches exactly the ids beginning with `team.`, so it matches `team.x` and the valid legacy id `team.`, but not `team` or `teamwork`; `*` and `-*` match every id. Evaluation keeps the candidate's supplied default when no entry matches and otherwise applies the last matching entry, so `["-*", "team.x"]` disables every other matched candidate and re-enables `team.x`. Evaluation never reorders or deduplicates controls.

`domain/plugin_selection.py` contains no I/O or trust policy and exposes exactly: `is_plugin_id(text: str) -> bool`; `parse_control(text: str, *, origin: str) -> Control`, raising `ValueError` with a value-free reason for a non-string/malformed input; `matches(pattern: str, plugin_id: str) -> bool`; and `select(plugin_id: str, controls: Iterable[Control], *, default_enabled: bool) -> SelectionDecision`. `Control` is frozen/slotted with `text: str`, `pattern: str`, `disabled: bool`, `origin: str`; `text` is the exact control string, `pattern` omits the leading `-`, and `origin` is opaque adapter metadata. `SelectionDecision` is frozen/slotted with `enabled: bool` and `deciding: Control | None`; `select` returns the original winning `Control` object, including its origin, or `None` when no entry matches. Infrastructure translates parse failures to `PluginNoDeclarado` without copying the grammar.

**Test:** Table-driven tests cover both families; exact/all/negative-all; positive and negative prefix forms; `team`, `team.x`, `team.` and `teamwork`; repeated ids/patterns; `-*` followed by exact re-enable; default state with unrelated controls; 64/65-character ids; 65/66-character prefix wildcards; every invalid form enumerated above; `a..b`/`a.` compatibility; and proof that selecting one candidate neither consumes nor reorders another candidate's entries.

### R2

**Rev:** r1

**Requirement:** State uses `<state>/plugins.toml`; project uses `<cwd>/.mag/plugins.toml`; system uses `plugins.toml` in the exact platform system directory supplied by Spec 023; managed uses an additive optional `plugins` dictionary in the selected Spec 023 macOS plist. The managed `plugins` dictionary contains only `control`. Spec 033 additively extends Spec 023's closed managed root with `plugins`; it does not add a second managed file or change machine/user selection. Non-macOS has no managed plugin layer and performs no MDM probe. Project cwd propagation remains Spec 024's: live-session workspace for `/api/plugins`, invocation cwd for list/check/update, and no project discovery/read for add/remove.

The state TOML root permits only `control` and `plugins`; the project/system TOML root permits only `control`. In every TOML document `control` is an optional array of strings parsed by R1. It contains no object/table entries, nested arrays, numbers or options. In state, top-level `control` appears before the first `[[plugins]]`, for example: `control = ["*", "-team.*", "team.x"]`, followed by the declarations. Only state may contain `[[plugins]]` declarations and their `name`, `source`, `hooks`, `options`, `runtime` fields. A project/system document containing `plugins`, `source`, `hooks`, `options`, `runtime`, or any other root key is invalid. A managed document containing any key under `plugins` other than `control`, or attempting declarations/source/hooks/options/runtime inside it, is invalid. Every such violation rejects that document before any source load or control application; no declaration, hook, source, option or runtime grant is synthesized from it.

Only explicit state declarations are hook-authorizing or runtime-trust inventory; discovered candidates contribute their existing inert source candidate and `origin`, never hooks or a grant.

Reuse and additively extend `infrastructure/managed_config.py` and its ordered source records; do not create `infrastructure/plugins/managed_config.py`. `infrastructure/plugins/selection.py` is only the plugin-schema/concatenation adapter. Missing optional documents contribute no controls. A present unreadable, malformed, substitution-failing, secret-failing or schema-failing system/managed document preserves Spec 023's explicit managed-configuration failure and never falls back to a lower layer. State files with no `control` retain byte-identical read/load behavior; state malformed `control` fails the whole manifest before source loading. No higher-layer writer is added.

**Test:** Manifest tests cover additive parsing, state declaration+control, every higher-layer refusal, malformed arrays and byte-identical behavior for files without control. They include every document location/root above, control entries that are objects/tables, nested arrays, numbers or options, declaration/source/hooks/options/runtime attempts in each non-state document, top-level TOML placement before `[[plugins]]`, missing optional documents, present unreadable/malformed sources and proof that no source load or control application occurs after a schema failure.

### R3

**Rev:** r1

**Requirement:** Applicable control arrays concatenate in state → project → system → managed order; they do not replace one another. The last matching entry decides active state, preserving each array's own order and keeping managed last.

“State inventory” for matching means the ordered eligible metadata inventory after Spec 024 explicit/project/global name precedence and resolved-source deduplication, before source loading and the active-plugin cap. It includes both explicit declarations and discovered-only candidates. A higher layer may re-enable only under R4's matrix: the source and any runtime grant must already exist in that inventory, and a non-state control cannot create either.

`MAG_PLUGINS=0` retains the current global-off behavior: selection, `/api/plugins` and terminal resolution perform no manifest/discovery/control read, emit no unmatched warnings or source loads, and make no new supervisor start/restart; previously active trusted generations receive only their required cleanup call before the disabled result is published. Spec 018's separate disabled-mode lifecycle contract remains unchanged: `mag plugin list` may read valid declarations to mark them disabled and add/remove may strictly edit the state file, but none loads sources or starts a runtime.

**Test:** Layer tests prove concatenation/order, cross-layer disable/re-enable, managed-last behavior, global off and zero runtime grant/source creation from every non-state document. They also cover merged explicit-plus-discovery matching, per-candidate defaults with unrelated controls, cleanup of previously active trusted generations, no new start/restart while off, and Spec 018's distinct disabled-mode list/add/remove file behavior.

### R4

**Rev:** r1

**Requirement:** A candidate that matches no control keeps its current default even when other control entries exist: explicit declarations default to `enabled=true`; Spec 024 discoveries default to `enabled=true` with their passive behavior.

Exact and wildcard controls use the same per-candidate matrix; a wildcard merely applies that row to every matching name:

| Candidate | No matching control | Last match negative | Last match positive | Hooks/source/runtime effect |
|---|---|---|---|---|
| Explicit declaration without `runtime` | Enabled with current load/hook behavior | `enabled=false`, listed with declaration metadata and reason | `enabled=true`, listed with the exact deciding control/origin | Only already-declared hooks are eligible while enabled; no JavaScript supervisor `start`/`restart` occurs, and any previously requested trusted generation still receives the cleanup required by the transition contract. |
| Explicit declaration with `runtime="javascript"` | Enabled; the valid plan alone is eligible for the fake/real supervisor | `enabled=false`, reported stopped and cleaned up through the port | Re-enabled only if the same state declaration, valid source and grant still exist | Source/options/grant come only from that declaration; non-state controls cannot create or replace them. |
| Spec 024 discovered-only candidate | `enabled=true` with the existing passive load/list behavior and every hook refused | `enabled=false`, still listed with discovery origin/reason, with no active source load, hook registration or cap consumption | `enabled=true` with deciding control/origin and the same passive behavior | The existing source remains subject to Spec 024/030 containment and inert loading; every hook remains refused and no supervisor start/restart occurs, regardless of layer or wildcard. |

Disabled candidates remain visible as metadata but are not source-loaded/evaluated, do not consume the active cap and receive no active hook/transform registration. A positive control on a discovery is a match, not an unmatched warning, and never creates a source, options, hooks or runtime trust. If an explicit trusted declaration disappears but discovery supplies the same name, any prior trusted generation is cleaned up and the candidate follows only the discovered row.

`infrastructure/plugins/selection.py` owns the consumer-side port; it is not registered as an unimplemented architecture port. `RuntimePlan` is `@dataclass(frozen=True, slots=True)` with `name: str`, `source: Path`, `options: Mapping[str, JsonValue]`, and `runtime: Literal["javascript"]`. `source` is the validated absolute resolved declaration path (directory or direct file), and `options` is the original unredacted declaration mapping for internal use only. The port is:

`class PluginSupervisor(Protocol): async def start(self, plan: RuntimePlan) -> None: ...; async def cleanup(self, name: str) -> None: ...; async def restart(self, plan: RuntimePlan) -> None: ...`.

Only the long-lived server's existing plugin read/reload reconciliation path, including its `/api/plugins` registry reload path, receives the real supervisor in Spec 031. Every `mag plugin add/list/check/update/remove` operation remains inert with respect to JavaScript and the supervisor: its Spec 018/024 SDK inspection behavior is unchanged, but it receives no `PluginSupervisor`, makes no start/cleanup/restart call and evaluates no JavaScript. The existing long-lived plugin registry retains only process-lifetime last-requested plan/error state for reconciliation; this is not a second persisted declaration store. A valid enabled trusted plan with no previous request produces one awaited `start(plan)`. An unchanged enabled plan on later reads produces no call. A still-enabled declaration whose resolved source or options changes, while retaining `runtime="javascript"`, produces one awaited `restart(new_plan)` and no separate cleanup for that restart. Adding the grant to an enabled declaration produces `start`; changing enabled→disabled, removing the declaration/source validity, removing/changing the grant, replacing an explicit candidate with a discovered same-name candidate, setting `MAG_PLUGINS=0`, or shutting down produces awaited `cleanup(name)` for the previously requested generation and no start/restart. Cleanup is idempotent. If a read both changes a plan and disables/removes it, only cleanup occurs. Discovered and untrusted candidates never produce start/restart; a candidate with no previously requested trusted generation produces no supervisor call, while replacement of a previously trusted generation still requires its cleanup.

The last-requested plan is recorded for each start/restart attempt so a failed call is reported once with a bounded redacted reason and is not retried by every status read; a later declaration/control change reconciles again. Spec 031 owns restart candidate preparation, old-generation cleanup and last-good behavior inside `restart`; Spec 033 adds no second cleanup after it. A cleanup failure is likewise reported without blocking sibling cleanup. Shutdown cleans every outstanding name once in original activation order. `supervisor: PluginSupervisor | None = None` is accepted by the selection consumer; `None` performs no calls and emits no claim that JavaScript is running before Spec 031 installs the real adapter.

Spec 033 owns additive parsing, retention and redacted status display of the declaration grant; Spec 031 alone consumes it for execution. `PluginDeclarado` finally has fields in this order: existing `name: str`, `source: str`, `hooks: tuple[tuple[str, str], ...] = ()`, then additive `options: Mapping[str, JsonValue] = field(default_factory=dict)`, then `runtime: Literal["javascript"] | None = None`. Existing three-positional-argument construction remains valid. `CAMPOS` adds exactly `options` and `runtime`.

Only an explicit state declaration may contain `runtime`; its only accepted non-absent value is the exact case-sensitive string `"javascript"`. Any other string, uppercase variant, boolean, number, array or table is a manifest error before source loading. Absence means `None`, never an inferred grant. Discovered candidates, `mag plugin add`, terminal plugins and every project/system/managed control retain `runtime=None`; controls cannot alter it. Public status names the field `runtime_grant` and emits exactly `"javascript"` or `null`, separately from `origin`, `options` and `enabled`. Terminal-family entries always emit `runtime_grant=null`; a server declaration never leaks this field into `plugins_terminal.toml`. Spec 033 implements no runtime module or running-status success claim.

**Test:** Compatibility/selection tests cover absent controls, disable/re-enable, discovered passive entries, no added hooks/grants and exact calls to the fake supervisor; spec 031 owns real managed-child activation and canary `setup(ctx)` evidence. Spec 033 tests use only an async fake implementing those exact methods and assert the complete ordered call/argument matrix for initial start, no-op reread, disable, re-enable, source/options restart, grant loss, manifest→discovery replacement, global-off, removal, shutdown and per-plugin failure isolation. No `runtime.py`, JavaScript, Node child, canary `setup(ctx)` or real activation exists in Spec 033; Spec 031 supplies and tests those behind this port. Manifest tests also cover the exact grant literal, every invalid grant type/value and constructor compatibility.

### R5

**Rev:** r1

**Requirement:** A state declaration's `options` must be a TOML table. Recursively, its values may only be strings, booleans, signed 64-bit TOML integers, finite floats, arrays of valid values, or tables with string keys whose values are valid. TOML datetime/date/time values, NaN, positive/negative infinity, non-string keys, non-table top-level options, and every other TOML/Python object are manifest errors naming the dotted key and rejected type, never the value. Validation converts TOML containers to ordinary dict/list/scalar values before constructing `PluginDeclarado`; `options={}` is valid. The final dataclass signature is the one in B-5, preserving existing construction and defaulting to a fresh empty mapping per declaration.

Server options belong to the declaration, not to selection. Disable/re-enable and all state→project→system→managed evaluations retain the same declaration mapping and source without merge/replacement; non-state documents cannot supply them. Removing a declaration removes its options with it; `mag plugin add` recreates only name/source and does not secretly restore options, while a manual redeclaration may supply them again. Runtime plans receive the original mapping, and only public output uses B-8 redaction.

Except for the closed parsing and no-trim grammar changes expressly required by R1, terminal inventory, ordering, last-match, and option behavior retain their current behavior exactly as specified below. First mention alone creates a terminal inventory item and fixes its position; an unmentioned discovered plugin is never mounted, even though server discovery defaults to passive enabled. An object entry supplies that entry's options and enables its exact id. A later bare id or `-id`/bare-id transition restores the options retained from the previous state. As in `terminal.py:334-336`, any incoming empty options mapping copies prior options when a previous item exists; consequently `{ name = "x", options = {} }` after nonempty options does not clear them. A first mention with empty options yields `{}`. The shared selector changes no terminal inventory policy or option values.

**Test:** Option tests cover nested/scalar values, invalid/non-table forms, preservation across layers/transitions, terminal bare-id restoration and unmentioned terminal plugins. They recursively cover every accepted JSON-compatible type and reject TOML datetime/date/time, NaN, positive/negative infinity, non-string keys and non-table top-level options without printing rejected values. Constructor tests cover existing positional construction and independent empty defaults. Terminal tests include explicit empty objects after nonempty options, first-mention empty options and proof that unmentioned discoveries remain unmounted.

### R6

**Rev:** r1

**Requirement:** Matching is evaluated against the complete B-3 metadata inventory before source loading/cap decisions. A valid control is unmatched only when its pattern matches no name in that inventory; matching a candidate that is later disabled, cap-refused or load-refused is still a match. Each unmatched array entry produces exactly one warning in state → project → system → managed concatenation order, preserving each array's own order and every duplicate literal. There is no sorting, set conversion or literal-pattern deduplication, and no warning changes any sibling's enabled/default state, source, hooks, options or runtime grant. Warnings are recomputed on each read and are not persisted.

For server selection, let `ids` be the merged inventory names in their existing order and `suffix = f" (inventario: {', '.join(ids)})" if ids else ""`. The exact reason is `f"ningún plugin del inventario se nombra así{suffix}"`. Append `(control.text, reason)` to `Resultado.avisos` after the existing reload notices, retaining their current relative order. `/api/plugins` serializes these through the existing `avisos` objects `{name, motivo}` in the same order. After existing plugin/status/notice rows, `mag plugin list` prints each as `aviso: <control.text> — <reason>`; valid-manifest warning output retains Spec 018's exit matrix.

Terminal `Resultado.rechazados` and `mag plugins-terminal list` retain current behavior exactly: invalid discovery-name refusals first, then one `(entrada.texto, reason)` per unmatched manifest entry in entry order, where `conocido = f" (descubiertos: {', '.join(ids)})" if ids else ""` and reason is `f"ningún plugin descubierto se nombra así{conocido}"`; the CLI prefix remains `rechazado: `. The TUI panel now renders every one of those existing `rechazados` after the plugin rows in the same order with that same prefix/reason instead of dropping them. An object entry retains its current `entrada.texto` representation (`<name> con opciones`).

Server processing has four ordered stages. First build the complete Spec 024 metadata inventory in explicit → sorted project-discovery → sorted global-discovery order after name/source precedence; never sort it by control. Second evaluate every concatenated control independently against that fixed inventory, attaching only enabled/reason/deciding-control metadata. Third process enabled candidates in that same inventory order: disabled candidates are not source-loaded and do not consume the cap; enabled candidates use the existing successful-load cap accounting, so a failed load consumes no slot and an excess enabled candidate receives the existing cap refusal without hook registration or supervisor start. Cap refusal does not erase its selection metadata or `deciding_control`; it is reported separately as the load/admission failure. Fourth register admitted hooks/transforms only from enabled, successfully admitted candidates in that same inventory order, retaining each plugin's existing internal hook order. Re-enable restores the candidate's original position, never the position of its winning control.

Terminal processing remains distinct. Discovery ids retain their current sorted order. An exact entry or wildcard expansion creates only previously unmentioned items, appending them at first mention in encounter/discovery order. Later matches replace only active state, `motivo` and retained options; dict/list order never changes. A negative first mention creates a disabled item at that position, while an unmentioned discovery remains absent.

**Test:** Tests assert complete literal reasons and arrays, including the empty/nonempty inventory suffix; two or more identical unmatched strings in one layer and across layers; interleaved state/project/system/managed entries; wildcards matching zero versus one/many; a matched but cap/load-refused candidate; unaffected siblings; and B-9 removal/re-add transitions. No source update or JavaScript evaluation is used to decide whether a control matches. Tests use cap=1 with an early disabled candidate, an early enabled candidate and a load failure; assert loader/cap calls and complete hook/transform order; then re-enable and prove original-position restoration. Terminal tests combine exact/wildcard first mentions, repeated last matches, negative first mention and unmentioned discoveries.

### R7

**Rev:** r1

**Requirement:** Only an explicit state declaration may contain `runtime`; its only accepted non-absent value is the exact case-sensitive string `"javascript"`. Any other string, uppercase variant, boolean, number, array or table is a manifest error before source loading. Absence means `None`, never an inferred grant. Discovered candidates, `mag plugin add`, terminal plugins and every project/system/managed control retain `runtime=None`; controls cannot alter it. Public status names the field `runtime_grant` and emits exactly `"javascript"` or `null`, separately from `origin`, `options` and `enabled`. Terminal-family entries always emit `runtime_grant=null`; a server declaration never leaks this field into `plugins_terminal.toml`. Spec 033 implements no runtime module or running-status success claim.

Existing fields and existing loaded/refused partitioning remain compatible; no failure is moved between collections. Every server plugin status object adds exactly `enabled: bool`, `origin: Literal["manifest", "project-discovery", "global-discovery"]`, `deciding_control: str | None`, `control_origin: Literal["state", "project", "system", "managed"] | None`, `motivo: str`, `options: object`, and `runtime_grant: Literal["javascript"] | None`. `origin` is only Spec 024's discovery source. `deciding_control` is the exact winning `Control.text`, including a leading `-`; both it and `control_origin` are null when no control matches. With a match, `motivo` is exactly `apagado por '<deciding_control>'` when disabled and `activado por '<deciding_control>'` when enabled; with no match it is `activado por defecto`. `options` and `runtime_grant` are separate fields and are never folded into either origin or `motivo`. A disabled, not-loaded candidate remains a status object with declaration/discovery metadata, `version=""`, `hooks=[]`, its redacted options/grant and its selection reason.

Terminal compatibility is explicit. `PluginTerminal` retains `nombre`, `activo`, `motivo`, `opciones`, `carpeta` and their constructor order, then adds defaulted `origin: Literal["global-discovery"] = "global-discovery"`, `deciding_control: str | None = None`, `control_origin: Literal["terminal"] | None = None`, and `runtime_grant: None = None`. Views expose `enabled` as the boolean value of `activo`; no second mutable state field is introduced. `deciding_control` is the winning `Entrada.texto`, `control_origin="terminal"` when one matched and null otherwise, and existing Spanish `activo`/`motivo` text remains unchanged. Terminal `origin=global-discovery` and `runtime_grant=null` describe this family's existing global folder/non-JavaScript policy rather than consuming server state. `mag plugins-terminal list` and the TUI panel add the exact labels `enabled`, `origin`, `deciding_control`, `control_origin`, `options`, `runtime_grant`; the TUI additionally displays the retained `motivo` and B-7 warnings. “Terminal view” means these two existing surfaces, not the out-of-scope JavaScript TUI plugin part.

One shared `redacted_options(value)` helper is used by API, both CLI families and TUI; internal runtime/context options are not modified. It recursively walks arrays and tables in their existing order. For a table key, normalize with `casefold().replace("-", "_")`; if the normalized key fully matches `(^|_)(api_key|apikey|token|secret|password|passwd|clave)(_|$)`, replace that key's entire value/subtree with `<hidden value: credential option>`, regardless of value length or type. For every other string, apply `domain.secretos.hallazgos`; a nonempty result replaces the string with the existing `<hidden value: <kind or kinds>>` form. Other scalar values and all key names remain unchanged. This closed rule covers nested arrays/tables, one-character credentials and known token shapes; Tests assert that the applicable `<hidden value: ...>` marker is present and that the raw secret and unique secret-test sentinel value are absent from every surface, while ordinary nonsecret options retain their values. Option-validation diagnostics name only the dotted key and rejected type, never the raw value.

`mag plugin remove` strictly edits only the target `[[plugins]]` declaration in the state document, preserving the top-level `control` array, sibling declarations, comments and source directories; it rewrites no project/system/managed document and performs no source load, SDK evaluation, JavaScript evaluation, update or network operation. Spec 018's `MAG_PLUGINS=0` editing behavior remains unchanged. Lifecycle `add/check/update` remains inert under R4's no-supervisor boundary.

On the next ordinary read, retained controls are evaluated against the rebuilt B-3 inventory rather than being forced to become unmatched. If Spec 024 discovery still supplies the removed name, they continue to match: no unmatched warning is emitted, `origin` becomes the applicable discovery value, hooks/runtime grant are removed, the discovered row governs enabled/passive display, and any prior trusted generation is cleaned up without a new start. If no explicit or discovered candidate with that name remains, each retained unmatched entry emits exactly the B-7 warning in concatenated order, duplicates included. No control is rewritten in either case.

Re-adding an explicit declaration re-evaluates the same retained controls: any previous unmatched warnings disappear, `origin` becomes `manifest`, and declaration hooks/options/runtime are restored only from the new declaration. `mag plugin add` supplies only name/source, so options/runtime are absent unless manually redeclared. A discovered fallback that remains after remove still does not acquire declaration options, hooks or trust on re-add until the explicit declaration actually wins precedence again.

**Test:** `/api/plugins` emits those names in JSON and `mag plugin list` prints the same field labels/values after the existing Spec 018/024 row fields. Tests cover no-control defaults for all three discovery origins; every control layer; exact and wildcard winners; negative winners; disabled metadata; `MAG_PLUGINS=0`; and proof that `origin` never changes meaning. Route/CLI/TUI tests cover all fields/redaction and transition output. Lifecycle tests cover both remaining-discovery and no-candidate removal, exact and wildcard controls, duplicate warning counts/order, no source evaluation during the mutation, trusted cleanup, and both manual and CLI re-add outcomes, with no child evaluation in any lifecycle operation.

### R8

**Rev:** r1

**Requirement:** Share matching/control evaluation rather than fork two wildcard implementations, while keeping separate server and terminal inventory policies. Add no remote plugin source, automatic runtime trust, second declaration store or configuration writer for higher layers. Runtime/version sources change together and plugin/managed-config guides document grammar, precedence, trust and retention. Runtime code and release metadata change in the same commit using the next free patch, never a guessed version in this design. Synchronize exactly `pyproject.toml`, `uv.lock`, `installer/install-mag-online.iss`, `desktop-tauri/Cargo.toml`, `desktop-tauri/Cargo.lock`, `desktop-tauri/tauri.conf.json`, `.github/ISSUE_TEMPLATE/bug-report.yml`, and `tests/scripts/test_release_manifest.py`; run `uv lock --check`, the named version/release tests and the dependency/layer gates. No real runtime implementation is added merely to satisfy a version or suite label.

**Test:** New r1 tests and every existing test modified by r1 introduce no `skip`, `skipif`, `xfail` or deselection and complete every required focused run with zero skipped tests and recorded pass counts. The seven repository gates and `mag capas --check` run on the exact final head. Pre-existing unrelated skips remain owned by spec 019, are reported separately in Final validation, and are not claimed as a whole-suite zero-skip receipt until that spec merges. Spec 033 runtime evidence is limited to the B-4 fake-supervisor matrix; real Node children and canary `setup(ctx)` are Spec 031 receipts and are neither run nor claimed here.

Focused acceptance covers `test_plugin_selection.py` and every touched plugin/terminal/managed/reload/lifecycle/output test, including the prerequisite discovery suites once their bases are integrated, plus `tests/multiagentg/test_version_unica.py` and `tests/scripts/test_release_manifest.py`; their summaries explicitly report `0 skipped` for new/modified coverage. Documentation checks cover `docs/guides/plugins.md`, `docs/guides/managed-config.md`, and `docs/guides/terminal-plugins.md`, including the exact grammar, all four layer locations/order, managed-last/global-off behavior, discovered/trust matrix, option retention/redaction, warning/schema examples and the fake-versus-real runtime ownership boundary. `uv lock --check`, the named version/release tests and the dependency/layer gates verify the synchronized release surfaces named in `design.md`.

## Official contracts checked

- `https://opencode.ai/docs/plugins/` — ordered controls, `-id`, `*`, prefix wildcards, later re-enable, array precedence and terminal-only distinction.
- Existing `infrastructure/plugins/terminal.py` behavior — first-mention order, last-match state and option retention.

## Problems this spec closes

None directly: P-124 remains the aggregate parity tracker. `PROBLEMS.md`, K-5 and the current terminal selection implementation were checked on 2026-12-11.

## Out of scope

- Remote packages, configuration-driven runtime grants, project/system/managed declaration writers and deletion of retained options/storage.
- JavaScript execution itself (031), storage (032), TUI/GUI/RPC parts and desktop-only switches (K-11).

## Final validation

Pending.

## Amendments (2026-12-27)

These override the requirements above.

- **R3, R4 ([ADR-0088](../../adr/0088-a-project-only-disables-plugins.md)):** the project layer may
  only disable, and only the plugins the project itself brings. It never enables or re-enables
  what the state layer disabled, nor disables a plugin of the user or system layers.
- **Layers:** r1 ships state, project and system. The managed layer is a later revision.
- **R1:** no name that works today is refused. General declarations accept the new ids and the
  previous names (blanks around those still stripped); terminal entries keep stripping. Discovery
  keeps its grammar.
- **Project document:** an invalid one drops only its layer, with a bounded warning.
- **`.jsonc`:** project and system read the `.jsonc` twin as spec 023's readers do.
- **R6:** controls match loadable candidates; refused candidates stay listed as before; `check` and
  `update` take warnings from the whole inventory.
- **R7:** `rechazados` keeps its `{name, motivo}` shape. Text outputs omit null fields, write
  booleans in lowercase and tables as compact JSON, and name the state `disabled`. `check` and
  `update` of a disabled plugin say so and it is not a failure.
- **R4:** one read reconciles at a time; cleanup at server shutdown. Supervisor failures go to
  `avisos`, redacted, at most 200 characters, once per process. Direct files stay refused as
  declared sources (spec 031).
- **R7 (replaces its redaction rule and "ordinary nonsecret options retain their values"):** no
  output shows the value of an option. Every surface shows the keys and the type of each value
  (`<string>`, `<integer>`, ...); only booleans show as they are.
