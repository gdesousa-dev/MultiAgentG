# Design · Spec 023 · System and managed configuration

- **Patterns:** none; the implementation centralizes existing layer discovery and leaves domain validation unchanged.

## The problem

`mag_api.leer_prefs` and `presupuesto.section_in_force` independently implement state→project merging. Agents, hooks and permissions add their own project reads. Adding only a third path to one reader would let auxiliary sections and execution policy ignore the administrator. The source sequence must therefore be shared while each existing model keeps its own merge and validation rules.

## How it is solved

| Piece | File | Responsibility |
|---|---|---|
| Source discovery | `infrastructure/managed_config.py` | Resolve platform paths, read optional TOML/JSONC and MDM plist documents, return ordered source records with their substitution folder and status. |
| Published contract | `domain/config.py` | Publish state → project → system → managed precedence and source names without performing I/O. |
| Main readers | `infrastructure/agent_server/mag_api.py` | Apply system/managed documents to prefs, hooks, permissions and agents through existing validation/fusion; keep writes state-only. |
| Auxiliary sections | `infrastructure/agent_server/presupuesto.py`, `websearch_route.py`, `codemode_body.py`, `imagegen_body.py`, `entorno_servidor.py` | Migrate every current direct two-file `prefs.toml` section reader to the same ordered source records. |
| Policy consumers | `infrastructure/agent_server/gate_ejecucion.py`, `media_limits.py`, `runtime_settings.py` plus the five auxiliary readers | Preserve managed-configuration failures as explicit errors/deny-everything decisions instead of defaults, default rules, no agent or `ask`. |
| Diagnostics | Existing doctor configuration surface | List every source/status and the merged result without exposing resolved values. |
| Tests | `tests/multiagentg/test_managed_config.py`, `test_b18_config_schema.py`, `test_doctor_config.py`, `test_b34_presupuesto_mensual.py`, `test_websearch_prefs_layers.py`, `test_codemode_body.py`, `test_image_generation.py`, `test_media_topes_config.py`, `test_ajustes_config.py`, `test_b15_server_env.py`, `test_agentes.py`, `test_agentes_extension.py` | Injected-root cross-platform precedence, public-consumer errors, MDM, secrets, writes and existing contracts. |
| Guides | `docs/guides/config-schema.md`, `docs/guides/managed-config.md` | Publish all source paths, precedence, plist schema, substitution and failure behavior. |
| Release | Eight existing version-bearing files | Next free patch, synchronized versions and regenerated `uv.lock`. |

A source record carries `kind` (`state`, `project`, `system`, `managed`), its path, parsed data, substitution folder and status. It also retains the raw winning declaration (or a substituted flag) alongside the resolved value so doctor can hide every substituted value by provenance, not by secret-pattern matching. Source read, parse, substitution, schema and secret-validation errors retain their managed-configuration error kind through every public consumer instead of becoming defaults. Readers receive state/project roots explicitly and optional system/managed roots for tests. Production path resolution is pure: Windows uses `PROGRAMDATA`, Linux/POSIX `/etc/multiagentg`, macOS `/Library/Application Support/multiagentg`. No machine directory is created by a read.

The TOML sequence is state → project → system. Managed selection checks the user path first. If the user plist is present, only that document is read and validated; the machine document is `superseded`, its content is not parsed, and a corrupt/unreadable machine file cannot block the selected user document. Only an absent user plist selects the machine plist. A read, parse, or schema failure in the selected document fails closed and never falls back to the other managed document or a lower layer. Tests include valid-user/corrupt-machine and valid-user/unreadable-machine fixtures, and doctor reports the unselected machine file as superseded rather than using it as the merged source. Non-macOS never probes these paths.

The managed root is closed:

```text
{
  "prefs": { ... exactly prefs.toml sections ... },
  "hooks": { ... exactly hooks.toml entries ... },
  "permisos": {"reglas": [ ... existing rule tables ... ]},
  "agents": [ ... exactly the items of [[agents]] ... ]
}
```

Every root is optional and unknown roots fail. `plistlib` reads XML and binary forms. System and managed `permisos` accept exactly one root key, `reglas`; `recordadas` and every other root key are refused as unknown. Remembered approvals remain state-only: `leer_recordadas`, renewal, and revocation never consume a system or managed list. Tests prove that a high-layer `recordadas` key fails closed and cannot authorize an operation. This holds for the system `permisos.toml`/`.jsonc` file and for the managed `permisos` table alike.

The plist substitution folder is `/Library/Managed Preferences` for the machine document and `/Library/Managed Preferences/<user>` for the user document. System TOML substitution is relative to the system directory. Substitution in system/managed sources is limited to the `prefs` keys that the existing schema already marks substitutable. Hooks, permissions, agents, and externally modelled `prefs` sections do not gain reference resolution in this spec; their strings follow their existing literal-value validation. R7's substitution and redaction tests name at least one eligible projected preference and do not imply support in other roots. No resolved value is logged.

`mag_api` keeps its format-specific merge operations: `_aplicar` for preferences; per-name replacement for hooks with `_validar_hook` applied to every system/managed declaration; whole-list replacement for `permisos.reglas`; and `fusionar` for same-name agents in sequence. Hook tests cover a partial high-layer override, an undeclared hook retaining its lower mode, an unknown hook name, and an invalid mode. System and managed unknown keys are strict like project keys. Agent rules appended later retain precedence, so a managed deny follows and overrides a conflicting lower allow under the existing rule evaluator.

For system/managed `prefs`, the closed section set is the sections in `domain.config.SECCIONES` plus `presupuesto`, `websearch`, `code_mode`, `image_gen`, and `server`. `leer_prefs` validates and projects only the former and leaves the five named external sections to their domain readers; it does not reject those known external sections in a system/managed document. Any other section is unknown and fails closed. A future section becomes valid only by being added explicitly to this published union and routed through the shared reader.

High-layer discovery does not reuse `_leer_toml`'s blanket `OSError` fallback: it distinguishes absence from a selected read failure and preserves that failure in the source record. Permission-error tests cover every system file family and the selected plist. System/managed malformed, unreadable or secret-bearing documents fail closed; no lower layer or default document replaces them.

Besides the consumers named below, four more call sites catch `MagApiError` around `leer_prefs` and substitute a default: `presupuesto._agent_in_force`, `headless._stored_permission`, the preference read of `presentation/tui.py` and `gate_ejecucion._aplicar_superposicion_al_llm`. Each one lets the managed-configuration failure through; their state/project degradation is unchanged.

`domain.config.esquema` publishes the four layers (state, project, system, managed) and `domain.config.PRECEDENCIA` states their order.

`section_in_force` no longer performs its own two-file discovery. It selects the named section from the same ordered source records and merges in sequence. The r1 migration expressly includes `codemode_body.politica_de_ejecucion` (`code_mode`), `imagegen_body.politica_de_generacion` (`image_gen`), and `entorno_servidor.seccion_en_fuerza` (`server`), as well as `presupuesto.section_in_force` and `websearch_route.politica_de_busqueda`; no direct two-file discovery remains in those functions. State/project behavior is unchanged when no higher source exists; an explicitly declared invalid system/managed section raises instead of contributing no keys.

A system/managed read, parse, substitution, schema, or secret-validation failure remains an explicit managed-configuration failure at every public consumer boundary. `budget_in_force`, `websearch_route.politica_de_busqueda`, `codemode_body.politica_de_ejecucion`, `imagegen_body.politica_de_generacion`, `media_limits.read_limits`, `runtime_settings._leer`, and `entorno_servidor.leer` must not convert it to defaults. `gate_ejecucion.leer_contexto` must produce an explicit deny-everything managed-configuration error rather than default modes, default rules, or no agent, and `modo_de_hook` must not convert it to `ask`. Existing state/project degradation remains unchanged. Acceptance tests call each named public consumer and the gate, not only the shared readers, and assert the explicit error/denial.

`guardar_prefs`, `guardar_agentes` and all other writers still read/write only the state document. The doctor source list includes missing and present sources in precedence order. Source records retain the raw winning declaration (or a substituted flag) alongside the resolved value so doctor renders every substituted value as `<hidden: substituted>` by provenance, never its resolved text; literal credential-shaped values continue to use the existing secret-kind redaction. Doctor never writes to system or MDM paths.

## Design decisions

- The managed identifier is the existing desktop identifier, `dev.multiagentg.app`, producing `dev.multiagentg.app.plist`; no second product identifier is introduced.
- Plugin discovery/storage, command/skill directories and remote console workspaces are separate parity units and do not receive an invented implementation here.
- Production obtains the macOS `<user>` as the current real account's short login name with `pwd.getpwuid(os.getuid()).pw_name`, never `$USER`, `LOGNAME`, the home basename, display name or numeric UID. The Unix-only `pwd` module is imported lazily inside that macOS lookup, so importing the shared module on Windows/Linux never requires `pwd` and non-macOS still performs no account/MDM probe. A lookup failure is a managed-configuration error, not an absent-user fallback.
- Tests inject/stub the successful account name and lookup failure, and inject platform, home and source roots, so every path and MDM branch executes on CI without elevated access, real MDM profiles or platform skips.
- No new dependency, credential store, configuration writer or code-origin statement is added.
