# ADR-0062 · The installer ships the window built and pins the version

- **Status:** accepted
- **Date:** 2026-11-07 · **Decides:** owner

## Context

Taken by the agent under the owner's order of 2026-10-05: «tener una aplicación de escritorio funcional con todas las funcionalidades andando, arregla todos los problemas en curso y ejecución de los planes pendientes hasta que quede todo listo para hacer la primera prueba de instalación». Where a decision was pending, the agent took the option recorded here and left it with a test; the owner accepted it on 2026-11-07 (`docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0062).

## Decision

The window is delivered compiled inside the setup (`[Files]`) and the installation engine goes inside it (it is not downloaded from `main`); nothing is compiled on the user's machine (no Rust nor Build Tools). The version that F1 clones is pinned to a commit or tag (`/DMagRef`); `scripts/build-setup.ps1` builds it. Updating neither asks nor deletes (`/UPGRADE=1`); uninstalling deletes nothing by default and only removes the program folder if the installer created it.

## Consequences

It changes in a few lines. The acceptance of 2026-11-07 carries a condition: the distribution ships compiled artifacts: app, compiled canvas, server, resources, version, tag and provenance commit; the end user needs no Git, Node.js, npm, Rust, Build Tools, repo clone or canvas build; Windows: a self-contained installer; Linux: reproducible packages or artifacts (AppImage, `.deb` or another Tauri-compatible format are possible examples; the agent studies the current setup and proposes the format); updates keep data; the uninstall takes no user content by default. Known risk: the repo is private, and F1's clone on a clean machine needs git credentials.

## Alternatives discarded

Downloading the installation engine from `main` and compiling on the user's machine; the source gives no reason beyond excluding them.

## Sources

- `MEMORIA.md:194-200` at the base commit `4247b06d` (section heading and the owner's order).
- `MEMORIA.md:230-236` at the base commit `4247b06d`.
- First recorded in commit `ca16b29a` (2026-10-05): evidence of the date.
- Owner's decision of 2026-11-07: `docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0062 (the verdict, the status it becomes and the condition that comes with it).
