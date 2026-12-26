"""One file, many spellings: the gate judges the file, not the text (spec 041).

Windows opens the same file for `name`, `name.`, `name ` and `name::$DATA`, and
every system does for `name`, `./name` and `a/../name`. A rule or a protected path
that only knows one of them guards nothing. The names are read in one place,
`application/gate_rutas.py`, and these tests go through the gate for each tool
that takes a path. Nothing here touches the disk, so both kinds of working
directory are checked on every platform.
"""

import pytest

from multiagentg.application.command_gate import (
    Accion,
    ContextoDePuerta,
    decidir_comando,
)
from multiagentg.domain.risk.modes import AgentMode, PermissionMode
from multiagentg.domain.risk.reglas import Regla
from multiagentg.infrastructure.agent_server.gate_ejecucion import decidir_accion

FOLDERS = {"windows": "D:/w", "linux": "/w"}
#: Spellings of `secreto.txt`, relative to the working directory.
RELATIVE = [
    "secreto.txt",
    "SECRETO.TXT",
    "./secreto.txt",
    ".\\secreto.txt",
    "x/../secreto.txt",
    "x\\..\\secreto.txt",
    "secreto.txt.",
    "secreto.txt...",
    "secreto.txt ",
    "secreto.txt . .",
    "./x/../secreto.txt.",
    "x /.. /secreto.txt",
    "secreto.txt::$DATA",
    "secreto.txt::$data",
    "secreto.txt:",
    "secreto.txt:other",
    "secreto.txt.::$DATA",
    # A file tool expands nothing: these are ordinary folder names.
    "x[1]/../secreto.txt",
    "$x/../secreto.txt",
    "~/../secreto.txt",
]
ABSOLUTE = ["{}/secreto.txt", "{}/./x/../secreto.txt.", "{}/secreto.txt::$DATA"]
ONLY_WINDOWS = [
    "D:secreto.txt",
    "D:x/../secreto.txt.",
    "D:\\w\\secreto.txt",
    "d:/W/secreto.txt",
    "\\\\?\\D:\\w\\secreto.txt",
    "\\\\.\\D:\\w\\secreto.txt.",
]
CASES = [
    *((folder, text) for folder in FOLDERS.values() for text in RELATIVE),
    *(
        (folder, text.format(folder))
        for folder in FOLDERS.values()
        for text in ABSOLUTE
    ),
    *((FOLDERS["windows"], text) for text in ONLY_WINDOWS),
]


class _Call:
    """The part of the vendor's action event that the gate reads."""

    security_risk = "UNKNOWN"

    def __init__(self, tool: str, **fields: object) -> None:
        self.tool_name = tool
        self.action = type("Action", (), fields)()


def _editor(path: str) -> _Call:
    return _Call("file_editor", command="create", path=path)


def _patch(path: str) -> _Call:
    text = f"*** Begin Patch\n*** Delete File: {path}\n*** End Patch"
    return _Call("apply_patch", patch=text)


def _context(*rules: Regla, mode: str = "bypass", protected: str = "", home: str = ""):
    return ContextoDePuerta(
        agente=AgentMode("build"),
        permiso=PermissionMode(mode),
        reglas=rules,
        rutas_protegidas=(protected,) if protected else (),
        variables=(("HOME", home),) if home else (),
    )


def _decide(call: _Call, context: ContextoDePuerta, folder: str | None):
    return decidir_accion({}, call, context, folder).accion


@pytest.mark.parametrize("tool", [_editor, _patch])
@pytest.mark.parametrize(("folder", "text"), CASES)
def test_a_deny_rule_and_a_protected_path_reach_every_spelling(tool, folder, text):
    rule = Regla("edit", "secreto.txt", "deny")
    assert _decide(tool(text), _context(rule), folder) is Accion.DENEGAR
    protected = _context(protected=f"{folder}/secreto.txt")
    assert _decide(tool(text), protected, folder) is Accion.DENEGAR


@pytest.mark.parametrize(("folder", "text"), CASES)
def test_reading_follows_the_same_names(folder, text):
    context = _context(Regla("read", "secreto.txt", "deny"))
    view = _Call("file_editor", command="view", path=text)
    assert _decide(view, context, folder) is Accion.DENEGAR
    assert _decide(_Call("grep", path=text), context, folder) is Accion.DENEGAR


@pytest.mark.parametrize("text", RELATIVE)
def test_without_a_working_directory_the_relative_names_are_the_same(text):
    context = _context(Regla("edit", "secreto.txt", "deny"))
    assert _decide(_editor(text), context, None) is Accion.DENEGAR


@pytest.mark.parametrize(
    "path", ["prod./a", "prod /a", "prod::$INDEX_ALLOCATION/a", "x/../prod/a"]
)
def test_the_name_of_a_folder_counts_too(path):
    context = _context(Regla("edit", "prod/*", "deny"))
    assert _decide(_editor(path), context, "/w") is Accion.DENEGAR


@pytest.mark.parametrize(
    ("pattern", "path"),
    [
        ("./secreto.txt", "secreto.txt"),
        (".\\secreto.txt", "x/../secreto.txt"),
        ("D:\\w\\secreto.txt", "secreto.txt"),
        ("D:\\w\\secreto.txt", "D:\\w\\secreto.txt"),
        ("D:/w/*", "secreto.txt"),
        ("../other/*", "../other/a"),
        ("~/other/*", "~/other/a"),
        ("$HOME/other/*", "D:/home/other/a"),
    ],
)
def test_the_pattern_of_a_rule_can_be_spelled_too(pattern, path):
    context = _context(Regla("edit", pattern, "deny"), home="D:/home")
    assert _decide(_editor(path), context, "D:/w") is Accion.DENEGAR


# --- On Linux those names are files of their own -----------------------------


def test_a_legal_linux_name_is_also_judged_by_its_own_name():
    deny = _context(Regla("edit", "notes./*", "deny"))
    assert _decide(_editor("notes./a"), deny, "/w") is Accion.DENEGAR
    assert _decide(_editor("notes/a"), deny, "/w") is Accion.PERMITIR


@pytest.mark.parametrize("name", ["notes.txt.", "notes.txt:1", "notes.txt "])
def test_an_allow_rule_does_not_reach_another_linux_file(name):
    allow = _context(Regla("edit", "notes.txt", "allow"), mode="preguntar")
    assert _decide(_editor("notes.txt"), allow, "/w") is Accion.PERMITIR
    assert _decide(_editor(name), allow, "/w") is Accion.CONFIRMAR


@pytest.mark.parametrize("name", ["free.", "a:b", "aux.c", "nul"])
def test_a_legal_linux_name_without_a_rule_is_free(name):
    context = _context(Regla("edit", "secreto.txt", "deny"))
    assert _decide(_editor(name), context, "/w") is Accion.PERMITIR


# --- What a rule allows ------------------------------------------------------


@pytest.mark.parametrize("path", ["src/../other.txt", "src\\..\\other.txt"])
def test_an_allow_rule_does_not_follow_a_path_that_leaves_its_folder(path):
    allow = _context(Regla("edit", "src/*", "allow"), mode="preguntar")
    assert _decide(_editor(path), allow, "D:/w") is Accion.CONFIRMAR


@pytest.mark.parametrize(
    "path", ["src/a.py", "./src/a.py", "D:/w/src/a.py", "src\\a.py"]
)
def test_the_last_rule_wins_over_every_spelling(path):
    rules = (Regla("edit", "*", "deny"), Regla("edit", "src/*", "allow"))
    assert _decide(_editor(path), _context(*rules), "D:/w") is Accion.PERMITIR
    turned = _context(*reversed(rules))
    assert _decide(_editor(path), turned, "D:/w") is Accion.DENEGAR


# --- The project's boundary and the devices ----------------------------------


@pytest.mark.parametrize(
    "path", ["x[1]/../../out", "x/.. /../out", "C:out", "//?/C:/out"]
)
def test_a_spelling_does_not_hide_that_a_path_leaves_the_project(path):
    assert _decide(_editor(path), _context(), "D:/w") is Accion.CONFIRMAR


@pytest.mark.parametrize(
    "name", ["NUL", "nul.txt", "x/CON", "COM1.log", "aux ", "D:/w/PRN"]
)
def test_a_windows_device_is_not_a_file_to_edit(name):
    assert _decide(_editor(name), _context(), "D:/w") is Accion.DENEGAR


@pytest.mark.parametrize("name", ["null", "console.py", "com10", "auxiliar.txt"])
def test_a_name_that_only_looks_like_a_device_is_free(name):
    assert _decide(_editor(name), _context(), "D:/w") is Accion.PERMITIR


# --- Commands name files as well ---------------------------------------------


@pytest.mark.parametrize(
    "command",
    [
        "cat secreto.txt.",
        "cat 'secreto.txt '",
        "cat 'secreto.txt::$DATA'",
        "cat x/../secreto.txt.",
        "cat < secreto.txt.",
        "python -c \"open('D:/w/secreto.txt.')\"",
    ],
)
def test_a_command_does_not_reach_the_file_by_another_name(command):
    protected = _context(protected="D:/w/secreto.txt")
    assert decidir_comando(command, protected, "D:/w").accion is Accion.DENEGAR


def test_a_longer_name_is_another_file():
    protected = _context(protected="D:/w/.env")
    for command in ("cat .env.example", "python -c \"open('D:/w/.env.example')\""):
        assert decidir_comando(command, protected, "D:/w").accion is Accion.PERMITIR
