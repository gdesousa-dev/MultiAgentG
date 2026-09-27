"""Reglas de permiso por herramienta (sobres en ExternalAgent, motor nuestro).

Cada regla dice allow/ask/deny para una herramienta y un patrón fnmatch
(`*`, `?`) sobre la entrada. Gana la ÚLTIMA que coincida; sin coincidencia,
`ask`. Los patrones se escriben minúsculos y comparan sin mayúsculas.
"""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Regla:
    herramienta: str
    patron: str
    veredicto: str


VEREDICTOS = ("allow", "ask", "deny")

REGLAS_DEFECTO: tuple[Regla, ...] = (
    Regla("read", "*", "allow"),
    Regla("read", "*.env", "deny"),
    Regla("read", "*.env.*", "deny"),
    Regla("edit", "*", "ask"),
    Regla("bash", "*", "ask"),
    Regla("bash", "git *", "allow"),
    Regla("bash", "npm test*", "allow"),
    Regla("bash", "pytest*", "allow"),
    Regla("bash", "rm *", "deny"),
    Regla("bash", "del *", "deny"),
    Regla("bash", "Remove-Item *", "deny"),
    Regla("bash", "winget install *", "ask"),
    Regla("bash", "winget uninstall *", "ask"),
)


def veredicto(reglas: tuple[Regla, ...], herramienta: str, entrada: str) -> str:
    """allow/ask/deny: la última regla coincidente gana; si ninguna, ask."""
    from fnmatch import fnmatchcase

    buscado = (herramienta or "").lower()
    texto = (entrada or "").lower()
    fallo = "ask"
    for regla in reglas:
        if regla.herramienta.lower() != buscado:
            continue
        if regla.veredicto not in VEREDICTOS:
            continue
        if fnmatchcase(texto, regla.patron.lower()):
            fallo = regla.veredicto
    return fallo
