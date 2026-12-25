# Spec 038 · Loopback pairing QR

- **Status:** in progress
- **Approval:** orchestrator, 2026-12-12 (autonomous approval under ADR-0078 after applying every review-r1 finding); ADR-0082 owner decision accepted on 2026-12-12
- **Topic:** Render the existing one-time loopback pairing link as a decodable terminal QR on `mag pair` and `mag server --pair`.
- **Ticket:** N-4 / B-37 / pair-signin guide's explicit missing dependency
- **Decisions:** Uses ADR-0002, ADR-0007, ADR-0013, ADR-0037, ADR-0077 and ADR-0082 (`docs/adr/0082-pair-qr-with-independent-decoding.md`).
- **Design:** `design.md` fixes terminal rendering, one independent decode artifact, secret-free output and total fallback behavior.
- **Depends on:** `fix/sesion-reinicio-pc`, merged at `dd0f0f75`; open the implementation branch from that integrated base or a later `origin/main`.

## Revisions

| Rev | Date | What it delivers or changes | Tasks | Status |
|---|---|---|---|---|
| r1 | 2026-12-12 | Terminal QR, independent decode fixture and pairing documentation | `tasks-r1.md` | open |

## Why

The pairing route already issues a one-time five-minute loopback URL, but its CLI explicitly says no QR encoder is available. N-4/B-37 requires the QR, and the guide states that the remaining change is one function and one owner-approved dependency. The link itself is the only payload; no session token, remote tunnel or new pairing flow is needed.

## Requirements

| ID | Rev | Requirement | Test |
|---|---|---|---|
| R1 | r1 | Both `mag pair` and `mag server --pair` use the existing shared pairing-output function to print a QR encoding exactly `Emparejamiento.emitir(...).url`, followed by the textual URL and the single-use/five-minute instructions. Replace the current “no QR encoder” sentence with an instruction to scan the QR or open the URL on this machine. Update stale no-QR statements in `presentation/cli.py` and `infrastructure/agent_server/emparejamiento.py`; fallback output retains the textual URL and pairing instructions. Code, expiry, single use, loopback cookie and existing routes do not change. The QR contains no session or approval token. | CLI tests capture both paths, compare the encoded payload with the issued URL, reject stale no-QR copy and rerun existing pairing/security suites. |
| R2 | r1 | Use `qrcode` 8.2 with automatic fit, its default `ERROR_CORRECT_M` correction and four-module quiet zone. Interactive terminals use its TTY/inverted rendering; non-TTY output contains no ANSI escapes. On UTF-8-capable Windows and POSIX streams, output round-trips every character used by `print_ascii`, including U+00A0, U+2580, U+2584 and U+2588; non-TTY output contains no U+001B. A stream raising `UnicodeEncodeError` follows R4 rather than being required to display blocks. The new `pair_qr.py` must not import `PIL` or any `qrcode.image.*` module, call top-level `qrcode.make`, or call `QRCode.make_image`; it uses only `QRCode(...)`, `add_data`, `make(fit=True)`, `get_matrix` and `print_ascii`. Do not add the `qrcode[pil]` extra; existing Pillow/media code stays unchanged. | Matrix/quiet-zone/stream tests cover fit, border, TTY/non-TTY, exact Unicode code points and platform-independent Windows/POSIX stream doubles with zero skips. Import/call tests apply specifically to the new helper, not transitive qrcode imports or unrelated production modules. |
| R3 | r1 | `tests/fixtures/pair-qr/matrix.json` is the sole committed matrix fixture, with fixed URL exactly `http://127.0.0.1:8137/pair/0123456789abcdef0123456789abcdef`; its 32-character code is nonsecret. Python regenerates the matrix through the production helper and compares it with the parsed JSON boolean rows. `vendor/agent-canvas/src/fixtures/pair-qr/pair-qr.test.ts` reads this same root fixture through its relative repository path, expands every module to an 8×8 RGBA block and decodes it with `jsQR` 1.4.0, asserting the exact fixed URL. No second matrix copy exists under Canvas. | Python proves producer/fixture identity; Vitest independently decodes the identical artifact and asserts exact URL, square dimensions and the four-module quiet zone. |
| R4 | r1 | Encoder, QR-rendering and QR-output exceptions must not reach the server startup exception handler or prevent `uvicorn.run` from being called. After such a failure, the CLI makes a best-effort attempt to write exactly `Aviso: QR no disponible; se conserva el enlace textual.\n` and the normal textual URL/instructions; fallback-write exceptions are swallowed too. A functioning stream receives the textual fallback; a permanently broken stream may receive no further output, but startup and redemption still proceed. The warning is constant and ASCII-only apart from its existing Spanish letter accents, and new code never interpolates or logs the exception, URL, pairing code, session token, approval token or a traceback for this fallback. The issued URL appears only in intentional textual pairing output. | Fault-injection tests cover encoder failure, `UnicodeEncodeError`, one-time write failure and an always-failing stream, asserting continued startup and successful redemption. Exception messages contain secret sentinels and tests prove they never reach warning/logs; intentional URL output remains exact. |
| R5 | r1 | Pin and audit `qrcode` 8.2 and Canvas dev-only `jsqr` 1.4.0, update both lockfiles, third-party notices/license files and versioned release sources. Audit qrcode through the existing Python dependency gate; additionally run Canvas `npm audit --json` without `--omit=dev`, evaluate jsQR advisories under the existing exception policy and record the result. Declare `src/fixtures/pair-qr/pair-qr.test.ts` in `CANVAS_PROPIOS`; keep Canvas package/lock in `CANVAS_MODIFICADOS`; never add product-owned files to `MANIFEST.sha256`. Replace the guide's no-QR text with exact terminal/fallback behavior. | Version/lock/Python dependency/full npm dependency/origin/manifest/documentation checks pass on Python 3.14 and the full Canvas gate; production-only npm audit alone is not accepted as jsQR evidence. |
| R6 | r1 | Add no remote tunnel, public bind, `--remote`/`--yes` behavior, new credential, QR image service or second pairing flow. ADR-0002's loopback exclusion remains unchanged. | Parser/route tests prove no new remote surface and existing loopback refusal stays green. |

## Official contracts checked

- `https://opencode.ai/docs/cli/commands` and `/docs/cli/web` — local pairing QR and the separate remote/`--yes` behavior excluded here.
- `qrcode` 8.2 tagged implementation and package metadata — automatic fit, default correction/border, `get_matrix`, `print_ascii`, optional Pillow extras and Python support.
- `jsQR` 1.4.0 package metadata, declarations and raw-RGBA API — independent dev-only decoding.

## Problems this spec closes

None directly: P-124 remains the aggregate parity tracker. `PROBLEMS.md`, N-4 and `docs/guides/pair-signin.md` were checked on 2026-12-12.

## Out of scope

- Remote tunnel/public exposure, remote `--yes`, another pairing credential or token payload.
- A handwritten QR encoder, physical-camera-only acceptance, a new Pillow dependency or unrelated media changes.
- The start banner and the other `_run_server` writes (`presentation/cli.py`) just before the pairing output. They predate this spec and are not contained, so they are out of scope of R4: R4 starts at the pairing output, and a stream that already fails before it stops the start as it did before this spec.

## Final validation

Pending. Record the Python qrcode audit, the additional full Canvas npm audit including devDependencies, the exact-head Python/Canvas gate totals with zero skips, and both CLI forms' independent decode/fallback receipts.
