# ADR-0080 · Aggregate diagnostics with mandatory-token exemption

- **Status:** in force
- **Date:** 2026-12-06 · **Decides:** owner

## Context

ADR-0079 authorizes B-23 only as scoped, opt-in, redacted heap/CPU diagnostics that are refused while
secrets are resident. A literal refusal for every secret would make the feature unusable: the running
server must retain its session token and approval token in memory for authentication. Raw heap snapshots
could also expose provider credentials, prompts and file contents.

## Decision

B-23 uses **aggregate diagnostics with a mandatory-token exemption**:

- The only exempt secrets are the mandatory session and approval tokens. Their presence in application
  state does not itself block a capture, and diagnostic code must never inspect, serialize or traverse
  those token objects.
- Any provider credential or user secret loaded in environment, secret registries, request overlays or
  other credential stores refuses capture before profiling starts. Detection and refusal happen before
  reading the process heap or starting a CPU profile.
- Heap output is limited to allowlisted numeric allocation/GC aggregates and redacted source labels. CPU
  output is limited to allowlisted numeric timing/call aggregates and redacted function labels. No raw
  heap, object graph, arguments, locals, prompt, message, credential or arbitrary source path is emitted
  outside the scoped raw heap snapshot of the amendment below.
- Diagnostics remains scoped and opt-in, authenticated with the existing loopback/session mechanism.
  There is no unrestricted memory dump.

Amended 2026-12-22 (owner approval in session, parity rule: only paid-service features stay out): a raw
heap snapshot is captured only from an authenticated loopback request, into a protected path, with the
same resident-secret refusal, a documented redaction review and short retention; an unrestricted dump
remains prohibited.

## Consequences

The B-23 specification and tests must define the resident-secret detection matrix, the output allowlist,
redaction and the no-token-object-inspection boundary. A capture that cannot prove those boundaries is
refused, not degraded to raw output. ADR-0046's unrestricted non-dumpable policy remains superseded only
within ADR-0079's scoped exception and this narrower aggregate form.

## Alternatives discarded

- **Isolated diagnostics worker:** the owner did not choose substituting a credential-free worker's
  profile for the running server's diagnostic aggregates.
- **Literal all-secret refusal:** the owner did not choose making diagnostics permanently refuse on an
  authenticated server.
- **Raw heap snapshots or unrestricted CPU data with locals/arguments:** still prohibited.

## Sources

- Owner, 2026-12-06, selected **"Aggregate with token exemption (Recommended)"** when asked how B-23
  must handle the mandatory session/approval tokens.
- [ADR-0079](0079-build-the-optional-parity-scope.md): scoped opt-in, redaction and refusal while
  provider/user secrets are resident.
- [ADR-0046](0046-mag-server-is-not-dumpable.md): historical non-dumpable policy.
- [ADR-0077](0077-the-session-token-travels-through-a-private-ephemeral-channel.md): mandatory private
  session-token channel.
