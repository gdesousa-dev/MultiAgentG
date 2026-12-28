# ADRs of this repo

An ADR (*Architecture Decision Record*) documents a decision about the product, its
architecture or the way of working in this repo.

ADRs 0001–0064 were written by spec 006 (R5) from the decisions recorded in
`MEMORIA.md` (lines 47–253) and the closed decisions of `AGENTS.md` (line 105) at the
base commit `4247b06d`. They translate the source's wording and add nothing it does not
say; their `Sources` section cites the lines.

ADRs 0065–0072 are the owner's decisions of 2026-10-26 on the rows of the plan-versus-code
review (`docs/architecture/plan-vs-code.md`, spec 006 r2, R11): one ADR per group of rows
decided the same way, and each row of the report cites the ADR it became.

ADR-0073 records P-063 (each agent pins its version and its hash): a decision whose code
reached `main` on 2026-11-07 through PR #48 (`d0e23f58`) without its ADR ever being
written, while four comments in the code already cited it. It fills that gap.

ADRs 0074–0077 are the replacements the owner ordered on 2026-11-07 for ADR-0036, ADR-0041,
ADR-0063 and the token transport of ADR-0055 (record:
`docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1); each one declares
which ADR it replaces, and the replaced ADR is kept with `superseded` for traceability
instead of being deleted.

ADR-0078 records the owner's standing autonomy order of 2026-12-05: routine spec approval,
pull-request opening and merging are delegated, while current green gates, closed review findings
and the safety limits remain mandatory.

ADR-0079 records the owner's verdicts of 2026-12-05 that make seven formerly optional, excluded or
decision-pending parity rows required implementation and test scopes. It also supersedes ADR-0046's
blanket non-dumpable policy, authorizing only B-23's scoped opt-in diagnostics with redaction and
refusal while secrets are resident.

The same record settles the 29 ADRs that spec 006 left `proposed`: 25 become `accepted`
(five of them with a condition that travels with the acceptance and changes their text),
three are rejected and replaced, and ADR-0033 stays `proposed` until the hermes/dsh/grok
investigation exists (Part 4 of the same record).

## Format

Each ADR is a file `NNNN-title-in-kebab-case.md` with this structure:

```markdown
# ADR-NNNN · Short title

- **Status:** <one of those below>
- **Date:** YYYY-MM-DD · **Decides:** owner

## Context
## Decision
## Consequences
## Alternatives discarded
## Sources
```

- **Date:** the date of the decision. When the source does not date it, the date of the
  first commit that recorded it, written `YYYY-MM-DD (first recorded)`.
- **Decides:** the owner. A decision the agents took and the owner has not validated yet
  says so (`owner, pending: …`) and is `proposed`; the owner decides it one by one.
- **Alternatives discarded:** only those the source names; otherwise "Not recorded."

## Possible states

- **proposed** — under discussion, undecided.
- **accepted** — decided, but its effect is not yet in force. The ADR says when it starts to apply.
- **in force** — decided and in effect today.
- **superseded** — replaced by a later ADR, which is referenced.

## Index

| ADR | Title | Status | Date |
|---|---|---|---|
| [0001](0001-python-3-14.md) | Python 3.14 | in force | 2026-09-17 |
| [0002](0002-loopback-by-default-and-authentication-always-on.md) | Loopback by default and authentication always on | in force | 2026-09-17 |
| [0003](0003-hop-policy-turn-boundary.md) | Hop policy at the turn boundary | in force | 2026-09-17 |
| [0004](0004-the-answering-model-is-always-stated.md) | The answering model is always stated | in force | 2026-09-17 |
| [0005](0005-installer-does-not-install-third-party-clis.md) | The installer does not install third-party CLIs | superseded by 0012 | 2026-09-17 |
| [0006](0006-brain-bands-s-a-b-c.md) | Brain bands S/A/B/C | in force | 2026-09-17 |
| [0007](0007-no-telemetry.md) | No telemetry | in force | 2026-09-17 |
| [0008](0008-no-future-annotations-and-no-suppression-comments.md) | No future annotations and no comments that silence errors | in force | 2026-09-17 |
| [0009](0009-hexagonal-substance-through-r4-r6.md) | Hexagonal substance through layer rules R4–R6 | in force | 2026-09-18 |
| [0010](0010-three-first-class-brains-through-litellm.md) | Three first-class brains through LiteLLM | in force | 2026-09-21 |
| [0011](0011-vendored-agent-server-behind-mag.md) | Vendored agent server mounted behind mag | in force | 2026-09-21 |
| [0012](0012-installer-installs-needed-third-party-clis-asking-first.md) | The installer installs the third-party CLIs the configuration needs, asking first | in force | 2026-09-22 |
| [0013](0013-nothing-in-the-repo-says-code-is-a-copy.md) | Nothing in the repo says something is a copy of another project | in force | 2026-09-30 |
| [0015](0015-vendor-keeps-license-notices-without-its-narrative.md) | The vendor keeps its license notices and loses its narrative | in force | 2026-09-30 |
| [0017](0017-canvas-brand-changes-visible-texts-only.md) | Canvas brand: only the visible texts change | in force | 2026-09-30 |
| [0021](0021-wire-the-confirmation-controls.md) | Wire the confirmation controls (P-021) | in force | 2026-09-30 |
| [0022](0022-disable-remote-public-skills.md) | Disable the remote public skills (P-039) | in force | 2026-09-30 |
| [0023](0023-remove-the-agent-browser-from-the-preset.md) | Remove the agent's browser from the preset (P-028) | in force | 2026-09-30 |
| [0024](0024-implement-the-simulated-commands.md) | Implement the simulated commands for real (P-031) | in force | 2026-09-30 |
| [0026](0026-zero-skipped-tests.md) | Zero skipped tests | in force | 2026-09-30 |
| [0027](0027-original-canvas-lock-verified-by-hash.md) | The original canvas lock, verified by hash | in force | 2026-09-30 |
| [0028](0028-execution-gate-default-rules.md) | Execution gate default rules (P-021) | accepted | 2026-11-07 |
| [0029](0029-chat-completions-without-stream-returns-json.md) | Chat completions without stream returns JSON | accepted | 2026-11-07 |
| [0030](0030-default-limits-for-brain-profiles-body-and-vault.md) | Default limits for brain profiles, request bodies and the vault | accepted | 2026-11-07 |
| [0031](0031-agent-server-mount-authorize-removed.md) | AgentServerMount.authorize() removed | accepted | 2026-11-07 |
| [0032](0032-mag-uninstall-without-agent-cleans-mag-state.md) | mag uninstall without an agent cleans mag's state | accepted | 2026-11-07 |
| [0033](0033-agents-without-a-verifiable-package-left-out-of-the-catalog.md) | Agents without a verifiable package are left out of the catalog (P-062) | proposed | 2026-09-30 |
| [0034](0034-mag-bench-runs-model-code-only-on-request.md) | mag bench runs the model's code only on request | accepted | 2026-11-07 |
| [0035](0035-rate-limits-and-discovery-restrictions.md) | Rate limits and discovery restrictions | accepted | 2026-11-07 |
| [0036](0036-unregistered-tools-ignored-with-a-warning.md) | Tools the server does not register are ignored with a warning | superseded by 0074 | 2026-11-07 |
| [0037](0037-agent-surfaces-go-through-the-gate.md) | Agent surfaces go through the gate | accepted | 2026-11-07 |
| [0038](0038-litellm-exceptions-map-to-failure-kinds.md) | LiteLLM exceptions map to failure kinds | accepted | 2026-11-07 |
| [0039](0039-own-routes-authenticate-before-validating-the-body.md) | Own routes authenticate before validating the body | accepted | 2026-11-07 |
| [0040](0040-default-git-rule-allows-read-only-commands.md) | The default git rule waives read-only commands only | accepted | 2026-11-07 |
| [0041](0041-bypass-mode-asks-nothing.md) | Bypass mode still asks nothing | superseded by 0075 | 2026-11-07 |
| [0042](0042-find-delete-tar-chmod-and-git-filters.md) | find -delete, tar, chmod and git filters in the gate | accepted | 2026-11-07 |
| [0043](0043-read-rules-match-relative-paths-and-directory-contents.md) | Read rules match relative paths and directory contents | accepted | 2026-11-07 |
| [0044](0044-git-launched-by-mag-and-the-vendor-runs-no-repo-config.md) | The git that mag and the vendor launch runs no repository config | accepted | 2026-11-07 |
| [0045](0045-conversation-worktrees-under-the-state-folder.md) | Conversation worktrees under the state folder | accepted | 2026-11-07 |
| [0046](0046-mag-server-is-not-dumpable.md) | mag server is not dumpable | accepted | 2026-11-07 |
| [0050](0050-canvas-as-the-sixth-ci-gate.md) | Canvas as the sixth CI gate (P-046) | in force | 2026-10-01 |
| [0051](0051-patch-and-git-apply-ask-when-edit-deny-rules-exist.md) | patch and git apply ask when edit deny rules exist (P-095) | in force | 2026-10-01 |
| [0052](0052-vendor-server-info-reports-the-product-version.md) | The vendor's /server_info reports the product version (P-073) | in force | 2026-10-01 |
| [0053](0053-scores-on-a-0-100-scale.md) | A 0–100 scale everywhere (P-068) | in force | 2026-10-01 |
| [0054](0054-no-dependabot-ci-audits-dependencies.md) | No Dependabot: CI audits the dependencies as the seventh gate | in force | 2026-10-01 |
| [0055](0055-desktop-window-starts-the-engine-with-a-private-token.md) | The desktop window starts the engine with a private token | accepted (transport replaced by 0077) | 2026-11-07 |
| [0056](0056-server-root-and-app-open-static.md) | The server root and --app open /static/ | accepted | 2026-11-07 |
| [0057](0057-server-works-from-its-state-folder.md) | The server works from its state folder | accepted | 2026-11-07 |
| [0058](0058-single-product-version-in-the-desktop-app.md) | A single product version in the desktop app (P-037) | accepted | 2026-11-07 |
| [0059](0059-the-brain-chosen-in-mag-is-the-agent-llm.md) | The brain chosen in mag is the agent's LLM (P-053) | accepted | 2026-11-07 |
| [0060](0060-no-telemetry-or-third-party-traffic-in-the-canvas.md) | No telemetry or third-party traffic in the canvas | accepted | 2026-11-07 |
| [0061](0061-secrets-in-the-protected-store.md) | Secrets in the protected store (P-030) | accepted | 2026-11-07 |
| [0062](0062-installer-ships-the-window-built-and-pins-the-version.md) | The installer ships the window built and pins the version | accepted | 2026-11-07 |
| [0063](0063-canvas-hides-the-automations.md) | The canvas does not offer automations | superseded by 0076 | 2026-11-07 |
| [0064](0064-installer-changes-tested-on-windows-powershell-5-1.md) | Installer changes are tested by running them on Windows PowerShell 5.1 | accepted | 2026-11-07 |
| [0065](0065-tooling-stays-outside-the-four-layers.md) | tooling stays outside the four layers (PC-01) | in force | 2026-10-26 |
| [0066](0066-the-installer-ships-one-unsigned-windows-channel.md) | The installer ships one channel, the Windows setup, unsigned (PC-04) | in force | 2026-10-26 |
| [0070](0070-the-purge-of-expired-reset-at-runs-on-request.md) | The purge of expired reset_at runs on request, the recovery at read time (PC-10) | in force | 2026-10-26 |
| [0071](0071-presentations-bridges-to-infrastructure-are-accepted.md) | Presentation's bridges to infrastructure are accepted (PC-11) | in force | 2026-10-26 |
| [0073](0073-each-agent-pins-its-version-and-hash.md) | Each agent pins its version and its hash (P-063) | accepted | 2026-11-07 |
| [0074](0074-a-tool-the-server-does-not-register-degrades-explicitly.md) | A tool the server does not register degrades explicitly (replaces 0036) | accepted | 2026-11-07 |
| [0075](0075-bypass-drops-the-confirmations-not-the-barriers.md) | bypass drops the confirmations, not the barriers (replaces 0041) | accepted | 2026-11-07 |
| [0076](0076-local-automations-are-official-functionality.md) | Local automations are official functionality (replaces 0063) | accepted | 2026-11-07 |
| [0077](0077-the-session-token-travels-through-a-private-ephemeral-channel.md) | The session token travels through a private ephemeral channel (replaces 0055's transport) | accepted | 2026-11-07 |
| [0079](0079-build-the-optional-parity-scope.md) | Build the optional parity scope | in force | 2026-12-05 |
| [0080](0080-aggregate-diagnostics-with-mandatory-token-exemption.md) | Aggregate diagnostics with mandatory-token exemption | in force | 2026-12-06 |
| [0081](0081-managed-node-runtime-for-local-javascript-plugins.md) | Product-managed Node runtime for local JavaScript plugins | accepted | 2026-12-12 |
| [0082](0082-pair-qr-with-independent-decoding.md) | Pairing QR with independent decoding evidence | accepted | 2026-12-12 |
| [0083](0083-stateless-local-harness-protocols-and-raycast-extension.md) | Stateless local harness protocols and a local Raycast extension | accepted | 2026-12-12 |
| [0085](0085-local-brains-without-thinking-use-no-reasoning-effort.md) | Local brains without thinking use no reasoning effort | accepted | 2026-12-15 |
| [0086](0086-the-stricter-rule-wins-over-a-project.md) | The stricter rule wins over a project (P-120) | in force | 2026-12-27 |
| [0087](0087-a-subagent-never-does-more-than-whoever-launched-it.md) | A subagent never does more than whoever launched it | in force | 2026-12-27 |
| [0088](0088-the-default-tool-set-of-the-agent.md) | The default tool set of the agent | in force | 2026-12-27 |
| [0089](0089-a-project-only-disables-plugins.md) | A project only disables its own plugins | in force | 2026-12-27 |
| [0090](0090-writing-what-runs-code-asks-first.md) | Writing what runs code or instructs the agent asks first | in force | 2026-12-28 |
