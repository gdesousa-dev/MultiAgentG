# When Engram stops accepting writes

Engram is the persistent memory that survives sessions and compactions. It degrades in two
different ways and they have different fixes, so the first thing is to tell them apart.

## Symptom 1: "session registration was not acknowledged"

```
gentle-engram could not confirm Engram session registration for engram_mem_save:
session registration was not acknowledged; verify that the Engram server is available and retry
```

The store is fine and the reads work. What is missing is the **session**: the runtime the MCP
server expected disappeared (an app or server restart kills it), and every write then fails on
an unregistered session instead of on the store.

**Fix, in one call:** `mem_session_start` with a caller-provided `id` and the repo's `directory`.
The tool does not generate an id, and `directory` is what resolves the project:

```
tools.engram.mem_session_start({
  id: "opencode-<repo>-<date>",
  directory: "<path-to-your-project>"
})
```

Then retry the write. Keep writing with an explicit `project` on every save: it is what keeps
an observation out of the wrong project scope when the directory alone is ambiguous.

## Symptom 2: "Engram degraded"

The server itself is degraded (transport or readiness). Here nothing can be written: memory
operations fail closed and **the answer to the user is never blocked by them**. Deliver the
answer anyway, say that memory could not be written, and write it once the server recovers —
the content of what has to be saved lives in the repo and in `HANDOFF.md`, so nothing is lost.

## Tell them apart in one probe

1. `mem_doctor({})` — if it answers, the server is alive and it is symptom 1 if the checks pass;
   look at the `session_project_directory_mismatch` warning, which is a store-hygiene drift and
   not an outage.
2. A `mem_search` — if it answers and a `mem_save` does not, it is symptom 1 with certainty.
3. If `mem_doctor` itself fails or times out, it is symptom 2: stop trying, do not block the
   turn, and note it in the final answer.

## After fixing it, leave no pending judgment

A write that comes back with `judgment_required: true` has candidates that contradict or
supersede it. Resolve them with `mem_judge_many` using each candidate's own `judgment_id`
(never the top-level one). A pending judgment is not a failure, but an unresolved one makes the
next session see a contradictory memory.

## Where the durable things live

Memory is bookkeeping, never the answer. The things a session cannot lose are in the repo:
`HANDOFF.md` for the state, `PROBLEMS.md` for the open problems, `docs/adr/` for the decisions
and `docs/specs/` for the queue. If Engram is down, the work continues; only the cross-session
recall is missing until it is back.
