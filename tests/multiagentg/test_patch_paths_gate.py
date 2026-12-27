"""The gate and the patch engine see the same paths (spec 041, C-01).

A path is judged from the text of the patch and written from the same text. If
the two readings differ in one character, a rule judges one file and the engine
changes another. Here a list of spellings goes through both: whatever the engine
accepts must be, letter by letter, what the gate judged; and with the file denied
or protected, no spelling reaches it.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from multiagentg.application.patching import DiffError, apply_patch, patch_paths
from multiagentg.infrastructure.agent_server.gate_ejecucion import rutas_editadas

REPO = Path(__file__).resolve().parents[2]
SECRET = "secreto.txt"
ORIGINAL = "one\ntwo\n"

#: What can sit next to a name without being seen by whoever reads the patch.
BLANKS = {
    "two spaces": "  ",
    "tab": "\t",
    "carriage return": "\r",
    "vertical tab": "\x0b",
    "form feed": "\x0c",
    "unit separator": "\x1f",
    "next line": "\x85",
    "no-break space": "\xa0",
    "line separator": "\u2028",
    "ideographic space": "\u3000",
}
SPELLINGS = {
    **{f"{name} before": blank + SECRET for name, blank in BLANKS.items()},
    **{f"{name} after": SECRET + blank for name, blank in BLANKS.items()},
    "blanks on both sides": f"\t {SECRET} \t",
    "a control character inside": "secre\x07to.txt",
}
OPERATIONS = {
    "update": ("*** Update File: {}", "@@", "-one", "+ONE"),
    "add": ("*** Add File: {}", "+other"),
    "delete": ("*** Delete File: {}",),
    "move from": ("*** Update File: {}", "*** Move to: moved.txt"),
    "move to": ("*** Update File: free.txt", "*** Move to: {}"),
}


def _patch(operation: str, spelling: str) -> str:
    lines = [line.format(spelling) for line in OPERATIONS[operation]]
    return "\n".join(["*** Begin Patch", *lines, "*** End Patch"])


class _Call:
    """The part of the vendor's action event that the gate reads."""

    tool_name = "apply_patch"

    def __init__(self, patch: str) -> None:
        self.action = type("Action", (), {"patch": patch})()


@pytest.mark.parametrize("operation", OPERATIONS)
@pytest.mark.parametrize("spelling", SPELLINGS.values(), ids=SPELLINGS)
def test_the_engine_writes_only_paths_that_the_gate_judged(
    tmp_path: Path, operation: str, spelling: str
):
    for name in (SECRET, "free.txt"):
        (tmp_path / name).write_text(ORIGINAL, encoding="utf-8")
    patch = _patch(operation, spelling)
    judged = rutas_editadas(_Call(patch))
    assert judged == patch_paths(patch)

    try:
        _, _, commit = apply_patch(patch, tmp_path)
    except DiffError:
        assert (tmp_path / SECRET).read_text(encoding="utf-8") == ORIGINAL
        assert (tmp_path / "free.txt").read_text(encoding="utf-8") == ORIGINAL
        return
    written = {*commit.changes} | {
        change.move_path for change in commit.changes.values() if change.move_path
    }
    assert written == set(judged)


def test_blanks_after_a_path_are_not_part_of_it(tmp_path: Path):
    patch = _patch("add", "new.txt \t")
    assert patch_paths(patch) == ("new.txt",)
    apply_patch(patch, tmp_path)
    assert [entry.name for entry in tmp_path.iterdir()] == ["new.txt"]


def test_a_patch_with_crlf_lines_is_refused_with_its_reason(tmp_path: Path):
    (tmp_path / SECRET).write_text(ORIGINAL, encoding="utf-8")
    patch = _patch("update", SECRET).replace("\n", "\r\n")
    with pytest.raises(DiffError, match=r"control character.*\\r"):
        apply_patch(patch, tmp_path)
    assert (tmp_path / SECRET).read_text(encoding="utf-8") == ORIGINAL


# The real tool, behind the real gate, with the configuration read from the disk.
PROBE = r"""
import json
import sys
from pathlib import Path

import openhands.sdk.agent  # noqa: F401
import openhands.sdk.llm  # noqa: F401
import openhands.sdk.tool  # noqa: F401
import openhands.sdk.event  # noqa: F401

from multiagentg.infrastructure.agent_server.gate_ejecucion import (
    decidir_accion,
    leer_contexto,
)
from multiagentg.infrastructure.agent_server.patch_tool import (
    PatchAction,
    PatchExecutor,
)

home, cases = Path(sys.argv[1]), json.loads(Path(sys.argv[2]).read_text("utf-8"))
RULE = '[[reglas]]\nherramienta = "edit"\npatron = "%s"\nveredicto = "deny"\n'
PREFS = '[agent]\nmode = "build"\npermission = "bypass"\n'
(home / "prefs.toml").write_text(PREFS, encoding="utf-8")


class Call:
    tool_name = "apply_patch"
    id = "a1"
    security_risk = "UNKNOWN"

    def __init__(self, patch):
        self.action = PatchAction(patch=patch)


reached = []
for guard in ("rule", "protected"):
    # The protected path of the product is the `.env` of its own state.
    secret = "secreto.txt" if guard == "rule" else ".env"
    folder = home / "work" if guard == "rule" else home
    folder.mkdir(exist_ok=True)
    rules = RULE % secret if guard == "rule" else ""
    (home / "permisos.toml").write_text(rules, encoding="utf-8")
    for name, patch in cases.items():
        patch = patch.replace("secreto.txt", secret)
        for file in (secret, "free.txt"):
            (folder / file).write_text("one\ntwo\n", encoding="utf-8", newline="")
        call = Call(patch)
        context = leer_contexto(cwd=str(folder))
        decision = decidir_accion({}, call, context, str(folder))
        allowed = decision.accion.value == "permitir"
        if allowed:
            PatchExecutor(folder)(call.action, None)
        target = folder / secret
        if not target.is_file() or target.read_bytes() != b"one\ntwo\n":
            reached.append([guard, name, decision.motivo])
        if name.startswith("plain") and allowed:
            reached.append([guard, name, "the guard is not in force"])
        if name == "free" and not allowed:
            reached.append([guard, name, decision.motivo])
print("RESULT " + json.dumps(reached))
"""


def test_no_spelling_reaches_a_denied_or_a_protected_file(tmp_path: Path):
    home = tmp_path / "home"
    home.mkdir()
    cases = {
        f"{name} / {operation}": _patch(operation, spelling)
        for name, spelling in {"plain": SECRET, **SPELLINGS}.items()
        for operation in OPERATIONS
    }
    cases["free"] = _patch("update", "free.txt")
    listed = tmp_path / "cases.json"
    listed.write_text(json.dumps(cases), encoding="utf-8")
    env = {
        **os.environ,
        "PYTHONPATH": os.pathsep.join([str(REPO / "src"), str(REPO / "vendor")]),
        "MULTIAGENTG_HOME": str(home),
        "HOME": str(tmp_path),
        "USERPROFILE": str(tmp_path),
    }
    done = subprocess.run(
        [sys.executable, "-c", PROBE, str(home), str(listed)],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
    )
    lines = [x for x in done.stdout.splitlines() if x.startswith("RESULT ")]
    assert lines, done.stdout[-2000:] + done.stderr[-4000:]
    assert json.loads(lines[-1].removeprefix("RESULT ")) == []
