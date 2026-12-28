# ADR-0089 · A project only disables its own plugins

- **Status:** in force
- **Date:** 2026-12-27

## Context

Spec 033 (R3, R4) let a later layer re-enable a plugin, the project layer included. That
contradicts ADR-0086: a project may only add limits, never lift the user's.

## Decision

The `control` array of `<cwd>/.mag/plugins.toml` may only disable, and only the plugins the
project itself brings (those found in its own plugins folder). A plugin the state document
declares or the user's plugins folder holds is never touched by it, since switching one off would
lift what protects the user (ADR-0086); such an entry gets a warning. A positive entry never
enables or re-enables a plugin that the state layer disabled. Inside the project's own array the
last match still wins, so `["-*", "team.x"]` limits the project's plugins but `team.x`. The
state and system layers reach every plugin, and the system layer keeps its precedence.

A project plugin never replaces one of the user's or the system's either: a name that
`plugins.toml` declares or the plugins folder holds stays with the user, the project's
same-named plugin is reported as ignored, and the user's plugins are listed, and take the cap,
before the project's.

## Consequences

A repository can neither turn on a plugin the user turned off nor turn off one of the user's. An invalid project
document drops only its own layer, with a warning, so that a repository cannot use it to switch
off the whole plugin read.
