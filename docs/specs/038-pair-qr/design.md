# Design · Spec 038 · Loopback pairing QR

- **Patterns:** none; the implementation adds one infrastructure rendering helper and calls it from the existing shared CLI pairing output.

## The problem

The route already emits the correct URL but the CLI offers only text and explicitly says no encoder exists. The encoder is a new owner-approved dependency, and a visual block pattern alone is not proof of a valid QR. Python and the independent decoder must consume the identical production artifact, and fallback must preserve startup even when every stream write fails.

## How it is solved

| Piece | File | Responsibility |
|---|---|---|
| QR helper | `infrastructure/agent_server/pair_qr.py` | Build the QR for one URL, expose its matrix and render ASCII/TTY text without image factories. |
| CLI mount | `presentation/cli.py`, `infrastructure/agent_server/emparejamiento.py` | Through the one shared pairing-output function used by both commands, print QR then URL and updated scan/open instructions; remove the no-encoder sentence and stale no-QR docstrings; preserve expiry/single-use instructions and best-effort text fallback. |
| Independent fixture | `tests/fixtures/pair-qr/matrix.json` | Sole committed fixed noncredential matrix, read by both Python and Vitest; no duplicate Canvas matrix. |
| Decoder test | `vendor/agent-canvas/src/fixtures/pair-qr/pair-qr.test.ts` | Read the root fixture by relative repository path, expand modules to RGBA, decode with jsQR and assert exact URL. |
| Release/docs | `pyproject.toml`, `uv.lock`, Canvas `package.json`/`package-lock.json`, `THIRD_PARTY_NOTICES.md`, `LICENSES/`, `tests/multiagentg/test_vendor_manifiesto.py`, `docs/guides/pair-signin.md`, all versioned release sources | Pin/audit both dependencies; add qrcode BSD and jsQR Apache-2.0 notices; declare the test in `CANVAS_PROPIOS`, retain package/lock in `CANVAS_MODIFICADOS`, leave `MANIFEST.sha256` free of product-owned files, and update terminal behavior/version sources together. |

The helper constructs `qrcode.QRCode(version=None, border=4)` with the library default `ERROR_CORRECT_M`, adds only the issued URL and calls `make(fit=True)`. It uses only `QRCode(...)`, `add_data`, `make(fit=True)`, `get_matrix` and `print_ascii`. It does not import `PIL` or `qrcode.image.*`, call top-level `qrcode.make` or call `QRCode.make_image`; no `qrcode[pil]` extra is added. Existing Pillow and `domain/media.py` are untouched.

For an interactive stream, `print_ascii(..., tty=True)` supplies the library's inverted TTY form; for non-TTY it uses `tty=False`, so no U+001B escape is introduced. UTF-8-capable Windows/POSIX stream doubles round-trip U+00A0, U+2580, U+2584 and U+2588. Legacy streams that raise `UnicodeEncodeError` use fallback and are not required to display blocks; no platform test skips.

The fixed fixture URL is exactly `http://127.0.0.1:8137/pair/0123456789abcdef0123456789abcdef`. `tests/fixtures/pair-qr/matrix.json` stores its production boolean matrix as JSON rows. Python regenerates through the production helper and compares the parsed rows. Vitest reads that same file, expands every boolean module to an 8×8 black or white nearest-neighbor RGBA block in a `Uint8ClampedArray` and calls `jsQR(pixels, width, height)`. It asserts the exact URL, square matrix, dimensions `matrix.length * 8` and four-module quiet zone. No second matrix copy is committed.

Encoder, rendering and QR-output exceptions are caught at the presentation boundary and never reach the server startup exception handler. The CLI then makes a best-effort attempt to write exactly `Aviso: QR no disponible; se conserva el enlace textual.\n`, the textual URL and normal instructions; exceptions from those writes are swallowed as well. A functioning stream receives text fallback. A permanently broken stream may receive nothing further, but `uvicorn.run` and route redemption still proceed.

The warning is constant. New code never interpolates the exception, URL, pairing code, session token or approval token into it and never logs the exception or traceback for this fallback. Fault injection uses secret-bearing exception messages and proves that only intentional textual pairing output contains the issued URL.

The existing Python dependency gate audits qrcode. A separate `cd vendor/agent-canvas && npm audit --json`, without `--omit=dev`, audits jsQR; its result is evaluated under the repository exception policy and recorded in final validation. The production-only npm audit is not jsQR evidence.

## Design decisions

- Use the owner-approved maintained encoder instead of handwriting the format.
- Prove decode with a separate decoder in the existing Canvas gate and one canonical fixture; do not add a camera dependency or physical-only test.
- Continue startup on every rendering/output failure while being honest that a permanently broken stream cannot receive visible fallback.
- Keep remote/`--yes` outside this local-only spec, exactly as the current pairing security decision requires.
