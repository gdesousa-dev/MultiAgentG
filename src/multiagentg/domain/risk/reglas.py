"""Reglas de permiso por herramienta (motor nuestro).

Cada regla dice allow/ask/deny para una herramienta y un patrón fnmatch
(`*`, `?`) sobre la entrada. Gana la ÚLTIMA que coincida; sin coincidencia,
`ask`. Los patrones se escriben minúsculos y comparan sin mayúsculas.

`*` in the place of the tool means any tool, in a `deny` rule only: an `allow` or
an `ask` that names no tool would open more than whoever wrote it can see, so it
matches nothing.
"""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Regla:
    herramienta: str
    patron: str
    veredicto: str


VEREDICTOS = ("allow", "ask", "deny")

#: The tool of a `deny` rule that reaches every tool.
ANY_TOOL = "*"

#: Subcomandos de git que solo leen: lo único de git que se dispensa por defecto.
#: Un `git *` dispensaba `git config core.fsmonitor RUTA`, `git reset --hard` o
#: `git push --force` (P-076). Lo que ni así es de solo lectura (`git diff
#: --output=f`, `git -c …`, `git branch -D`) lo frena la puerta aunque una regla
#: lo dispense: `domain.commands.git_riesgo`. Un patrón con `*` al final cubre las
#: variantes de ese subcomando (`git diff*` incluye `git diff-tree`).
_GIT_DE_LECTURA = (
    "status",
    "log",
    "diff",
    "show",
    "rev-parse",
    "rev-list",
    "ls-files",
    "ls-tree",
    "cat-file",
    "blame",
    "describe",
    "shortlog",
    "for-each-ref",
    "grep",
    "name-rev",
    "merge-base",
    "check-ignore",
    "count-objects",
    "version",
)
#: Los que solo leen en ciertas formas, una regla por cada forma.
_GIT_DE_LECTURA_EN_FORMA = (
    "--version",
    "branch",
    "branch -*",
    "tag",
    "tag -l*",
    "tag --list*",
    "remote",
    "remote -v",
    "remote --verbose",
    "remote get-url *",
    "stash list*",
    "reflog",
    "reflog show*",
)

REGLAS_DEFECTO: tuple[Regla, ...] = (
    Regla("read", "*", "allow"),
    Regla("read", "*.env", "deny"),
    Regla("read", "*.env.*", "deny"),
    Regla("edit", "*", "ask"),
    Regla("bash", "*", "ask"),
    *(Regla("bash", f"git {sub}*", "allow") for sub in _GIT_DE_LECTURA),
    *(Regla("bash", f"git {forma}", "allow") for forma in _GIT_DE_LECTURA_EN_FORMA),
    Regla("bash", "npm test*", "allow"),
    Regla("bash", "pytest*", "allow"),
    Regla("bash", "rm *", "deny"),
    Regla("bash", "del *", "deny"),
    Regla("bash", "Remove-Item *", "deny"),
    Regla("bash", "winget install *", "ask"),
    Regla("bash", "winget uninstall *", "ask"),
)


def names_tool(regla: Regla, herramienta: str) -> bool:
    """Whether a rule is about this tool: by its name, or as a `*` deny."""
    if regla.herramienta == ANY_TOOL:
        return regla.veredicto == "deny"
    return regla.herramienta.lower() == herramienta


def regla_ganadora(
    reglas: tuple[Regla, ...], herramienta: str, *entradas: str
) -> Regla | None:
    """The last valid rule that matches, or None.

    Several `entradas` are several ways to write ONE operand (a path, absolute and
    relative): a rule that matches any of them matches the operand.
    """
    from fnmatch import fnmatchcase

    buscado = (herramienta or "").lower()
    textos = [(entrada or "").lower() for entrada in entradas]
    ganadora = None
    for regla in reglas:
        if regla.veredicto not in VEREDICTOS:
            continue
        if not names_tool(regla, buscado):
            continue
        patron = regla.patron.lower()
        if any(fnmatchcase(texto, patron) for texto in textos):
            ganadora = regla
    return ganadora


def veredicto(reglas: tuple[Regla, ...], herramienta: str, entrada: str) -> str:
    """allow/ask/deny: la última regla coincidente gana; si ninguna, ask."""
    ganadora = regla_ganadora(reglas, herramienta, entrada)
    return ganadora.veredicto if ganadora is not None else "ask"
