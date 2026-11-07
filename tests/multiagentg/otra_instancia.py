"""Otra instancia de MultiAgentG que retiene el candado, como proceso de verdad.

Con un segundo descriptor del mismo proceso, msvcrt no ve contención (sus
candados no van por descriptor) y la prueba solo servía en POSIX. Un proceso
hijo que toma el candado con la primitiva de su plataforma se ve igual que
otra instancia real en Windows y en Linux.
"""

import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

_RETENER = """
import os, sys
fd = os.open(sys.argv[1], os.O_CREAT | os.O_RDWR, 0o600)
if os.name == "nt":
    import msvcrt
    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
else:
    import fcntl
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
print("listo", flush=True)
sys.stdin.read()
"""


@contextmanager
def retiene_el_candado(candado: Path) -> Iterator[None]:
    """Mientras dura el bloque, otro proceso tiene tomado `candado`."""
    otra = subprocess.Popen(
        [sys.executable, "-c", _RETENER, str(candado)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    try:
        assert otra.stdout is not None
        assert otra.stdout.readline().strip() == "listo"
        yield
    finally:
        otra.communicate(timeout=30)
