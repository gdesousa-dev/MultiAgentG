# ADR-0082 · Pairing QR with independent decoding evidence

- **Status:** accepted
- **Date:** 2026-12-12 · **Decides:** owner

## Context

N-4/B-37 requires a QR for the existing one-time loopback pairing link. `docs/guides/pair-signin.md` explicitly leaves the encoder out because a new dependency is an owner decision. No QR encoder/decoder existed in the Python or Canvas locks, and a visual block-pattern assertion alone would not prove that the result is decodable.

## Decision

Approve `qrcode` 8.2 as the production encoder and `jsQR` 1.4.0 as a Canvas dev-only independent decoder. Pin both in their respective lockfiles and audit them. The QR encodes only the existing one-time loopback URL, using automatic fit, the library's default `ERROR_CORRECT_M` and a four-module quiet zone; no session token, remote tunnel, image service or Pillow dependency is added.

A committed fixed noncredential matrix comes from the production helper. CI expands each module to an 8×8 RGBA block, decodes it with jsQR and requires the exact URL. Text output remains available, non-TTY output has no ANSI escapes, and encoder/stream failures fall back to the textual URL without preventing pairing or server readiness.

## Consequences

Spec 038 can proceed through independent review and implementation. Python and Canvas versions/locks/notices change together. The pairing route, five-minute expiry, single use and loopback cookie remain unchanged. Remote `--yes`, public bind and a second pairing credential stay outside this decision.

## Alternatives discarded

- **No new dependencies:** leaves N-4's QR half unbuilt and cannot close the active parity goal.
- **Handwritten QR encoder/decoder:** unnecessary standards-critical code with worse assurance.
- **Encoder-only visual assertions:** do not prove decodability.
- **Camera/native decoder dependency:** unnecessary for deterministic zero-skip CI on Windows/Linux.
- **Remote tunnel or public bind:** remains prohibited by ADR-0002.

## Sources

- Owner, 2026-12-12, selected option: "Aprobar qrcode + jsQR (Recommended)".
- Deep parity rows N-4/B-37 and `docs/guides/pair-signin.md:54-61`.
- `qrcode` 8.2 and `jsQR` 1.4.0 public package documentation and registry metadata.
- ADR-0002, ADR-0007, ADR-0013, ADR-0026 and ADR-0077.
