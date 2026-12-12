# ADR-0081 · Product-managed Node runtime for local JavaScript plugins

- **Status:** accepted
- **Date:** 2026-12-12 · **Decides:** owner

## Context

K-9/K-10 require actual V2 JavaScript/TypeScript plugin setup and callbacks. This is arbitrary user code, not a declarative hook, and the current product has no JavaScript plugin host. Code Mode already uses Node on PATH, while ADR-0062 says the base installed product needs no Node/npm prerequisite. Reusing whatever runtime happens to be on PATH would leave installation and updates outside the product's autonomous workflow.

## Decision

1. Ship and manage a pinned Node 24 runtime per supported platform through the product's installer and updater. Its acquisition, version upgrade, integrity verification, rollback and removal are autonomous product operations; the installed product does not depend on an ambient Node on PATH.
2. Only `runtime="javascript"` in an explicit local `plugins.toml` declaration authorizes server setup. Discovery and lifecycle reads stay inert. Runtime trust means trusted user code, not a sandbox.
3. Use one scrubbed-environment Node child per plugin and private JSON-lines RPC. Never pass session/approval tokens in argv, environment or protocol. Preserve all parent-side permission and protected-secret invariants.
4. Pin `@opencode/plugin` 2.4.5 and `tsx` 4.23.15 in a product-owned lock and ship those dependencies without runtime npm installation. Do not use Canvas devDependencies or reimplement the official SDK.
5. If the managed runtime cannot be installed or verified, only JavaScript runtime plugins are unavailable and the base application keeps working with a bounded diagnostic. The failure never falls back silently to an unverified PATH runtime.

## Consequences

Spec 031 must include the managed-runtime distribution, Windows/Linux installation and update flows, supply-chain verification and failure behavior before implementation. Installer changes run on Windows PowerShell 5.1 as ADR-0064 requires. Runtime packaging, version sources and lockfiles change together. Neither runtime installation nor plugin discovery grants execution trust by itself.

## Alternatives discarded

- **Reuse Node on PATH:** rejected by the owner's requirement for a runtime the product can install and update autonomously.
- **Custom compatibility shim:** rejected as a drifting imitation of the official SDK.
- **Auto-trust discovered plugins:** rejected because opening a repository must not execute its code.
- **Runtime npm installation:** rejected in favor of shipped, locked dependencies and an offline-verifiable package.

## Sources

- Active completion goal and deep parity rows K-9/K-10.
- Owner, 2026-12-12, literal decision: "usar el runtime que se pueda instalar y actualizar de forma autonoma".
- ADR-0062 base installer prerequisite; ADR-0064 installer verification; ADR-0077 private token channel; ADR-0078 autonomous workflow limits.
- Official `@opencode/plugin@2.4.5` declarations and V2 server/migration docs; Node 24 TypeScript docs.
