# Design · Spec 032 · Plugin storage and V1→V2 migration

- **Patterns:** none; the implementation adds a narrow storage adapter over the vendored encrypted store and executable migration documentation.

## The problem

`ctx.storage` accepts arbitrary JSON and must survive host restarts, but plugin values can contain credentials. A separate plaintext registry would violate the product's persistence boundary, while the vendored secret-name grammar cannot directly represent plugin ids and slash-containing keys. Scan/cursor semantics and concurrent unrelated writes must be deterministic.

## How it is solved

| Piece | File | Responsibility |
|---|---|---|
| Storage contract | `domain/plugin_storage.py` | Pure key/value/cursor validation, value serialization, quotas and deterministic index encoding. |
| Encrypted adapter | `infrastructure/plugins/storage.py` | State/plugin isolation, existing-cipher `FileSecretsStore`, integrity check, payload validation and the whole-store lock. |
| Host capability | `infrastructure/plugins/runtime.py`, `js-host/` | Validate values in the child, mount exact `ctx.storage` methods and propagate bounded typed errors/results. |
| Migration detector | `infrastructure/plugins/runtime.py`, `js-host/` | Inspect only the default export and refuse anything that is not a V2 definition with a guide-linked reason, calling no export. |
| Removal notice | `infrastructure/plugins/lifecycle.py` | After a successful `remove`, print one fixed line saying that any data the plugin stored is kept under the state directory. Always printed; the store is not opened. |
| Migration artifacts | `docs/guides/plugin-migration-v1-v2.md`, `tests/multiagentg/fixtures/js-plugins/migration/` | Exact config/code mapping and manually ported executable before/after fixtures. |
| Tests | `tests/multiagentg/test_plugin_storage.py`, `test_plugin_migration_v2.py` | JSON/cursor/security/restart/concurrency/migration matrices. |
| Guide/release | plugin/uninstall guides and the version/lock/audit sources | Retention, trust and synchronized release evidence. |

### Scope and encoding

Storage identity is `(resolved server state directory, validated stable plugin id)`. Workspaces and runtime generations deliberately do not add another namespace: the official contract scopes by plugin, and a reloaded V2 definition keeps its durable state. A different state directory is a different store.

An index name is `p` + unpadded Base32 of SHA-256 over the 4-byte big-endian length of the UTF-8 plugin id, the UTF-8 plugin id and the UTF-8 key, in that order. One fixed test vector is committed. The 53-character result satisfies the vendored secret-name grammar without truncating the digest. The value passed to `set_secret` is JSON `{version,plugin,key,value}`. Original key/value therefore exist only inside the encrypted payload, not in the index or description.

The adapter constructs a separate `FileSecretsStore` with `persistence_dir=<state>/plugin-storage`, the default filename `secrets.json` and the cipher of the running server's `Config`. `<state>` is the server state directory that holds `plugins.toml`. The directory is never `<state>/agente`, so neither the file nor `.secrets.lock` is shared with the server's own secrets. A `None` cipher refuses every operation before the directory is created. The adapter never edits vendor code or constructs a plaintext fallback.

Before every operation, under the adapter lock (see "Secret and failure boundary"), the adapter checks the backing file itself. An absent file is an empty store. If the file exists, it must be a JSON object with a `custom_secrets` object whose every `secret` is a string starting with the vendor's `FERNET_TOKEN_PREFIX`, and `load()` must return a `Secrets` in which no entry has `secret=None`. Any other state is a storage-corrupt error: no operation returns "absent" and no mutation is attempted, because the vendor rewrites the whole map and would replace an undecryptable entry with null. Tests write with key A, then with key B run get, set, remove and scan on the same and on another plugin id, and assert the typed error and a byte-identical file; the same for one damaged ciphertext, one plaintext entry and a file containing `{}`.

Every decoded payload is checked for schema, exact plugin/key/index agreement and valid JSON before use.

### Value validation

The child host validates the value before serializing it. It accepts null, booleans, finite numbers, strings without lone surrogates, arrays without holes, and plain objects (prototype `Object.prototype` or null) with string keys and accepted values. It rejects undefined at any depth, NaN, infinities, BigInt, symbols, functions, cycles, class instances and objects with `toJSON`, without calling user code. Python validates again and serializes with `json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)`. Object member order is preserved, not sorted. That text is the serialized value measured by the limits. The child also checks the value limit before writing the frame, so an oversize value fails that call with a quota error and never reaches spec 031's frame limit.

### API, pagination and limits

A key is 1 to 256 UTF-8 bytes. A serialized value is at most 262,144 bytes. A plugin has at most 1,000 entries and 4,194,304 aggregate bytes. `scan` returns 100 entries by default and accepts a limit from 1 to 1000.

Scan reads under the lock, filters exact plugin and prefix by code points, sorts in Python in code-point order, applies exclusive `after`, then takes entries up to the limit or up to the 1 MiB response frame. `next` equals the last returned key only if another matching entry remains.

`get` distinguishes absent from stored null. `remove` is idempotent. Failures leave the prior state untouched. No mutation returns before its lock/replace outcome is known, including when the caller cancels.

### Secret and failure boundary

Before set, the adapter receives the two mandatory token values only for the substring check of R4 against the key, every string and every object member name. Any match rejects with a fixed reason and no file/temp/log mutation. The values are not retained by the storage object or included in errors. Other JSON is encrypted by the existing cipher.

Set, remove, get and scan use the adapter-owned whole-store lock of R5 around the vendor's whole-map operations. Scans fail on any malformed relevant payload. Runtime unload and `mag plugin remove` retain data; removing a declaration never deletes source or storage.

### Migration

The guide first shows the official JSONC normalization and then its mag destination: local directory declaration, explicit `runtime="javascript"`, options in the existing terminal/configuration entry, stable id and protected storage. It maps returned V1 maps/hooks to V2 domain transforms/hooks and explicitly rejects configured single-file paths and V1 function execution. Its rows are those of R7.

The V1 fixture is evidence for refusal only; importing it runs its top level, and its exported function is never called. A fixture exporting both versions loads as V2. The manually ported V2 fixture proves equivalent declared tool/hook/options/event/cleanup behavior and durable storage across two separate host processes. Documentation examples are parsed by tests so their shapes cannot drift.

## Design decisions

- Reuse the existing cipher and vendored encrypted-store mechanics instead of adding another cryptographic format.
- One whole-store lock, because the vendor reads and writes the whole map and has one lock per directory.
- Keep storage across reload/remove/restart; data deletion is not a side effect of declaration lifecycle.
- Do not invent a V1 compatibility runtime or source rewriter: the official migration requires manual code porting.
- TUI/GUI storage APIs belong to their own parts and are not silently aliased to server `ctx.storage`.
