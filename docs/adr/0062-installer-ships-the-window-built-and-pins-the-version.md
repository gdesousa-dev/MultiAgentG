# ADR-0062 · The installer ships the window built and pins the version

- **Status:** proposed
- **Date:** 2026-10-05 (first recorded) · **Decides:** owner, pending: taken by the agent under the owner's order of 2026-10-05, awaiting the owner's validation

## Context

Taken by the agent under the owner's order of 2026-10-05: «tener una aplicación de escritorio funcional con todas las funcionalidades andando, arregla todos los problemas en curso y ejecución de los planes pendientes hasta que quede todo listo para hacer la primera prueba de instalación». Where a decision was pending, the agent took the option recorded here and left it with a test.

## Decision

The window is delivered compiled inside the setup (`[Files]`) and the installation engine goes inside it (it is not downloaded from `main`); nothing is compiled on the user's machine (no Rust nor Build Tools). The version that F1 clones is pinned to a commit or tag (`/DMagRef`); `scripts/build-setup.ps1` builds it. Updating neither asks nor deletes (`/UPGRADE=1`); uninstalling deletes nothing by default and only removes the program folder if the installer created it.

## Consequences

It changes in a few lines; the owner can validate it or revert it. Known risk: the repo is private, and F1's clone on a clean machine needs git credentials.

## Alternatives discarded

Downloading the installation engine from `main` and compiling on the user's machine; the source gives no reason beyond excluding them.

## Sources

- `MEMORIA.md:194-200` at the base commit `4247b06d` (section heading and the owner's order).
- `MEMORIA.md:230-236` at the base commit `4247b06d`.
- First recorded in commit `ca16b29a` (2026-10-05): evidence of the date.
