# ADR-0088 · A project only disables plugins

- **Status:** in force
- **Date:** 2026-12-27

## Context

Spec 033 (R3, R4) let a later layer re-enable a plugin, the project layer included. That
contradicts ADR-0086: a project may only add limits, never lift the user's.

## Decision

The `control` array of `<cwd>/.mag/plugins.toml` may only disable. A positive entry there never
enables or re-enables a plugin that the state layer disabled. Inside the project's own array the
last match still wins, so `["-*", "team.x"]` limits everything but `team.x`; its net effect over
the lower layers is only to disable. The system layer keeps its precedence over both.

## Consequences

A plugin the user turned off cannot be turned on by opening a repository. An invalid project
document drops only its own layer, with a warning, so that a repository cannot use it to switch
off the whole plugin read.
