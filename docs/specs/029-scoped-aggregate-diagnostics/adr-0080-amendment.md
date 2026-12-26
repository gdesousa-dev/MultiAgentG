# Amendment text for ADR-0080

To be applied to `docs/adr/0080-aggregate-diagnostics-with-mandatory-token-exemption.md` by task T1 of
`tasks-r1.md`, with the matching line of `docs/adr/README.md` if the index summarizes the exemption.

Append to "Decision":

> Amended 2026-12-26 (owner decision, spec 029 O-1): the server's own secrets key (`OH_SECRET_KEY`),
> which every running server holds, is exempt from the resident-secret refusal together with the
> session and approval tokens. This replaces "The only exempt secrets are the mandatory session and
> approval tokens" in the first bullet. Diagnostic code never reads, serializes, traverses or compares
> any of the three, whether it is in the environment or in the settings that load it. Every provider
> credential and user secret still refuses the capture, stored provider keys loaded into the server
> environment included.

Append to "Sources":

> - Owner, 2026-12-26, selected option A of spec 029 O-1: the server's own key is exempt.
