# ADR-0086 · The stricter rule wins over a project

- **Status:** in force
- **Date:** 2026-12-27 · **Decides:** owner

## Context

A project's `.mag/` layer (P-120) won per key over the user's state folder. A repository could then
lift the user's own denials: turn `plan` into `build`, `preguntar` into `bypass`, a `pre_tool = "deny"`
into `allow`, or replace the whole rule list. Two files of a cloned repository were enough, and only
the system directory resisted them (audit of spec 023, A023-08).

## Decision

The stricter rule always wins: a project may only add limits, never lift the user's.

- What governs without the project —the state folder with the system's keys over it, defaults
  included— is a ceiling for everything the project declares.
- A key that is a limit is compared, and the project's value counts only when it is not looser. Which
  keys are limits, and how each is compared, is data of the schema (`domain/config.py`, `limite` and
  `LIMITES_EXTERNOS`).
- Rules and agent definitions are not comparable, so the gate decides each action with the project's
  reading and with the ones without it, and the stricter verdict applies.
- What the user chooses is the user's: their own definitions, the modes set in the interface, a
  command-line option, a remembered answer. An agent that only the project declares is the project's
  word, whoever selects it.
- `terminal.shell` and `[server]` are not a project's to set.
- The user's selected agent keeps its monthly cap: where a project selects another, the money counts
  against both.
- What is held back is told, with the file and the key and never the value.

## Consequences

- A project can no longer dispense a confirmation: a repository that relied on its `allow` rules or on
  `permission = "bypass"` asks again. The user moves those lines to their own state folder.
- A project may tighten what the system declares too. The system's keys and rules are not lifted by
  anyone.
- With a project layer an action is decided two or three times. It is a pure function over files
  already read.

## Alternatives discarded

- Keeping the precedence and documenting it: the user's denials do not protect them where they are
  most needed, in a repository that is not theirs.
- Trusting each repository explicitly: it needs a store, a question and an interface of its own. It can
  be added on top of this one.
