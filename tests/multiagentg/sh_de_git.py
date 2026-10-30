"""The `sh` that this workstation keeps off `PATH` (P-104).

Git for Windows ships `sh`, but a workstation whose `PATH` carries only
`C:\\Program Files\\Git\\cmd` cannot resolve it: `shutil.which("sh")` returns
`None` and every test that spawns `sh -c ...` dies with
`[WinError 2] The system cannot find the file specified`. The CI runner never
hits this because `scripts/instalar-runner.ps1` prepends
`C:\\Program Files\\Git\\bin` to the runner's task, so the tests must not depend
on the caller's `PATH`.
"""

import shutil
from pathlib import Path

# Where Git for Windows installs its `sh`, in the order they are tried. Only
# the file names differ between the 32-bit and the 64-bit install.
_RUTAS_SH_DE_GIT = (
    r"C:\Program Files\Git\bin\sh.exe",
    r"C:\Program Files (x86)\Git\bin\sh.exe",
    r"C:\Program Files\Git\usr\bin\sh.exe",
)


def sh_del_sistema() -> str | None:
    """Return the path of a usable `sh`, or `None` when there is none.

    `shutil.which("sh")` comes first so that a `sh` which really is on `PATH`
    always wins; when it is not, the known Git for Windows locations are tried
    in order. Standard library only: this module is imported by tests, never by
    the product.
    """
    en_ruta = shutil.which("sh")
    if en_ruta is not None:
        return en_ruta
    for ruta in _RUTAS_SH_DE_GIT:
        if Path(ruta).is_file():
            return ruta
    return None
