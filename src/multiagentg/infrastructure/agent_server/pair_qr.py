"""Terminal QR of the one-time pairing link.

The pairing URL is the whole payload: the drawing encodes exactly the text the
launcher already prints. The pairing code inside it is a secret that works once
(`emparejamiento.py`), so the drawing deserves the same care as the link. It
carries no session or approval token.

Rendering is the library's own: automatic fit, its default medium correction
and the standard's four-module quiet zone; half blocks on a plain stream and
the inverted ANSI form on a terminal. No image factory is used, so no Pillow is
needed for this.
"""

import qrcode

#: Quiet zone of the code, in modules (the standard's minimum).
BORDE = 4


def codigo(url: str) -> qrcode.QRCode:
    """The QR of `url`: fitted to it, medium correction, four-module border."""
    qr = qrcode.QRCode(version=None, border=BORDE)
    qr.add_data(url)
    qr.make(fit=True)
    return qr


def matriz(url: str) -> list[list[bool]]:
    """The modules of the QR of `url`, quiet zone included, row by row."""
    return codigo(url).get_matrix()


def escribir(url: str, stream) -> None:
    """Write the QR of `url` to `stream`, in the terminal's form when it is one.

    Raises whatever the encoder or the stream raises: the presentation
    boundary (`presentation/cli.py`) is the one that decides what a failure
    means for the pairing output.
    """
    qr = codigo(url)
    qr.print_ascii(out=stream, tty=_es_terminal(stream))


def _es_terminal(stream) -> bool:
    """Whether `stream` is an interactive terminal, stream doubles included."""
    isatty = getattr(stream, "isatty", None)
    return bool(isatty()) if callable(isatty) else False
