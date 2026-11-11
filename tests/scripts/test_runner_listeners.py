"""The runner's ghost state is several Listeners, not one dead one (P-107).

The probe (`scripts/runner-listeners.ps1`) lists the `Runner.Listener.exe`
processes of the machine and tells which ones belong to this installation by
executable path, never by process name (this PC runs the runners of other
projects). `scripts/instalar-runner.ps1` uses its functions to leave exactly
one Listener before registering. Nothing real is ever ended: the tests inject
simulated processes and the cleanup runs with -QueHacer.
"""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PROBE = ROOT / "scripts" / "runner-listeners.ps1"
INSTALLER = ROOT / "scripts" / "instalar-runner.ps1"
GUIDE = ROOT / "docs" / "guides" / "runner.md"

# Simulated machine: this repo's installation, another project's runner on the
# same PC, and a directory whose name only starts like ours.
INSTALL_DIR = r"D:\ci\runners\mag"
OTHER_INSTALL_DIR = r"D:\ci\runners\claude"
NEAR_MISS_DIR = r"D:\ci\runners\mag-other"

LISTENER_EXE = "Runner.Listener.exe"


def _listener(
    pid: int, started: str, path: str | None, command: str | None = None
) -> str:
    """One simulated Listener, shaped like Win32_Process (a path of None is an
    unreadable one: a process of another principal)."""
    exe = "$null" if path is None else f"'{path}'"
    cmd = "$null" if command is None else f"'{command}'"
    return (
        f"[pscustomobject]@{{ ProcessId = {pid}; CreationDate = [datetime]'{started}'; "
        f"ExecutablePath = {exe}; CommandLine = {cmd} }}"
    )


def _own(pid: int, started: str) -> str:
    return _listener(pid, started, f"{INSTALL_DIR}\\{LISTENER_EXE}")


def _other(pid: int, started: str) -> str:
    return _listener(pid, started, f"{OTHER_INSTALL_DIR}\\{LISTENER_EXE}")


def _run_pwsh(script: Path) -> subprocess.CompletedProcess[str]:
    pwsh = shutil.which("pwsh")
    assert pwsh, "the environment must bring PowerShell 7 (pwsh)"
    return subprocess.run(
        [pwsh, "-NoProfile", "-NonInteractive", "-File", str(script)],
        capture_output=True,
        text=True,
        errors="replace",
        timeout=120,
        check=False,
    )


def _snippet(tmp_path: Path, body: str) -> subprocess.CompletedProcess[str]:
    """Runs a snippet with the probe dot-sourced: only its functions load."""
    script = tmp_path / "snippet.ps1"
    script.write_text(
        f"$ErrorActionPreference = 'Stop'\n$sonda = '{PROBE}'\n. $sonda\n{body}\n",
        encoding="utf-8",
    )
    return _run_pwsh(script)


def _probe(
    tmp_path: Path, processes: str, directory: str = INSTALL_DIR
) -> subprocess.CompletedProcess[str]:
    """Runs the real probe with an injected Listener list: it ends nothing."""
    script = tmp_path / "probe.ps1"
    script.write_text(
        f"$procesos = @({processes})\n"
        f"& '{PROBE}' -Directorio '{directory}' -Procesos $procesos\n"
        "exit $LASTEXITCODE\n",
        encoding="utf-8",
    )
    return _run_pwsh(script)


def _function(text: str, name: str) -> str:
    match = re.search(rf"^function {name} \{{.*?^\}}", text, re.S | re.M)
    assert match, f"the function {name} is missing"
    return match.group(0)


def _fields(result: subprocess.CompletedProcess[str]) -> dict[str, str]:
    return dict(
        line.split("=", 1) for line in result.stdout.splitlines() if "=" in line
    )


def _cleanup(tmp_path: Path, processes: str) -> subprocess.CompletedProcess[str]:
    """The real cleanup function with -QueHacer: it reports and ends nothing."""
    body = (
        "$procesos = @(" + processes + ")\n"
        "$r = Stop-DuplicateListeners -Directorio '"
        + INSTALL_DIR
        + "' -Procesos $procesos -QueHacer\n"
        "Write-Output ('kept=' + $r.Kept)\n"
        "Write-Output ('killed=' + (($r.Killed | ForEach-Object { \"$_\" }) -join ','))\n"
        "Write-Output ('failed=' + (($r.Failed | ForEach-Object { \"$_\" }) -join ','))\n"
        "Write-Output ('undetermined=' + (($r.Undetermined | ForEach-Object { \"$_\" }) -join ','))\n"
        "Write-Output ('another=' + (($r.AnotherInstallation | ForEach-Object { \"$_\" }) -join ','))\n"
    )
    return _snippet(tmp_path, body)


def test_the_probe_classifies_by_install_path_and_never_by_name(tmp_path: Path):
    procesos = ", ".join(
        [
            _own(100, "2026-11-08 02:32:10"),
            _other(400, "2026-11-08 02:33:00"),
            _listener(500, "2026-11-08 02:34:00", f"{NEAR_MISS_DIR}\\{LISTENER_EXE}"),
            _listener(600, "2026-11-08 02:35:00", None),
            _listener(
                700, "2026-11-08 02:36:00", None, f'"{INSTALL_DIR}\\{LISTENER_EXE}" run'
            ),
        ]
    )
    body = (
        "$procesos = @(" + procesos + ")\n"
        "foreach ($p in $procesos) {\n"
        f"  Write-Output ('{{0}}={{1}}' -f $p.ProcessId, (Get-ListenerOrigin -Proceso $p -Directorio '{INSTALL_DIR}'))\n"
        "}\n"
    )
    result = _snippet(tmp_path, body)
    assert result.returncode == 0, result.stderr
    found = dict(
        line.split("=", 1) for line in result.stdout.splitlines() if "=" in line
    )
    assert found["100"] == "own"
    assert found["400"] == "other"
    assert found["500"] == "other", "mag-other is not under D:\\ci\\runners\\mag"
    assert found["600"] == "unknown", (
        "a Listener without a readable path is never guessed"
    )
    assert found["700"] == "own", (
        "the command line identifies it when the path cannot be read"
    )


def test_the_cleanup_ends_only_the_duplicates_of_this_installation(tmp_path: Path):
    procesos = ", ".join(
        [
            _own(100, "2026-11-08 02:32:10"),
            _own(200, "2026-11-08 02:40:00"),
            _own(300, "2026-11-08 02:41:00"),
            _other(400, "2026-11-08 02:33:00"),
            _other(500, "2026-11-08 02:34:00"),
            _listener(600, "2026-11-08 02:35:00", None),
            _listener(
                700, "2026-11-08 02:36:00", None, f'"{INSTALL_DIR}\\{LISTENER_EXE}" run'
            ),
        ]
    )
    result = _cleanup(tmp_path, procesos)
    assert result.returncode == 0, result.stderr
    fields = _fields(result)
    assert fields["kept"] == "100", "the oldest Listener stays: it holds the session"
    assert fields["killed"] == "700,200,300", (
        "only the duplicates of this installation end"
    )
    assert fields["failed"] == ""
    assert fields["undetermined"] == "600"
    assert fields["another"] == "400,500"
    for pid in ("400", "500", "600"):
        assert pid not in fields["killed"].split(","), (
            "a foreign or unreadable Listener is never ended"
        )


def test_the_cleanup_ends_nothing_when_there_is_one_own_listener(tmp_path: Path):
    procesos = ", ".join(
        [_own(100, "2026-11-08 02:32:10"), _other(400, "2026-11-08 02:33:00")]
    )
    result = _cleanup(tmp_path, procesos)
    assert result.returncode == 0, result.stderr
    fields = _fields(result)
    assert fields["kept"] == "100"
    assert fields["killed"] == ""
    assert fields["another"] == "400"


def test_the_cleanup_reports_nothing_without_listeners(tmp_path: Path):
    result = _cleanup(tmp_path, "")
    assert result.returncode == 0, result.stderr
    fields = _fields(result)
    assert fields["kept"] == ""
    assert fields["killed"] == ""


@pytest.mark.parametrize(
    "procesos,codigo,fragmento",
    [
        (
            [_own(100, "2026-11-08 02:32:10"), _own(200, "2026-11-08 02:40:00")],
            1,
            "GHOST STATE",
        ),
        (
            [_own(100, "2026-11-08 02:32:10"), _other(400, "2026-11-08 02:33:00")],
            0,
            "No duplicated Listener",
        ),
        ([_listener(600, "2026-11-08 02:35:00", None)], 2, "cannot be ruled out"),
    ],
    ids=[
        "duplicates-of-this-installation",
        "one-of-ours-one-of-another",
        "unreadable-path",
    ],
)
def test_the_probe_exit_code_separates_healthy_from_ghost_state(
    tmp_path: Path, procesos: list[str], codigo: int, fragmento: str
):
    result = _probe(tmp_path, ", ".join(procesos))
    assert result.returncode == codigo, result.stdout + result.stderr
    assert fragmento in result.stdout


def test_the_probe_lists_the_path_of_every_listener(tmp_path: Path):
    procesos = ", ".join(
        [_own(100, "2026-11-08 02:32:10"), _other(400, "2026-11-08 02:33:00")]
    )
    result = _probe(tmp_path, procesos)
    assert result.returncode == 0, result.stderr
    assert "100" in result.stdout
    assert f"{INSTALL_DIR}\\{LISTENER_EXE}" in result.stdout
    assert "this installation" in result.stdout
    assert "another installation" in result.stdout


def test_only_the_cleanup_function_ends_a_process():
    texto = PROBE.read_text(encoding="utf-8")
    limpieza = _function(texto, "Stop-DuplicateListeners")
    resto = texto.replace(limpieza, "")
    assert "Stop-Process" not in resto
    assert "taskkill" not in resto.lower(), "the probe never ends a process by name"


def test_the_installer_leaves_one_listener_before_registering():
    texto = INSTALLER.read_text(encoding="utf-8")
    assert "runner-listeners.ps1" in texto, "the installer must bring the probe"
    assert "Stop-DuplicateListeners" in texto
    limpieza = texto.index("Sanitize-RunnerListeners -Directorio")
    registro = texto.index("& .\\config.cmd @argumentos")
    assert limpieza < registro, "the Listeners are cleaned before registering"
    assert "Stop-Process -Name" not in texto, (
        "never by process name: this PC has other runners"
    )
    assert "-QueHacer" not in texto, "the real cleanup is the one that ends them"


def test_the_guide_documents_the_ghost_state_as_several_listeners():
    doc = GUIDE.read_text(encoding="utf-8").lower()
    assert "ghost state" in doc
    assert "runner-listeners.ps1" in doc
    assert "several" in doc and "listener" in doc
    assert "schtasks /end" in doc
    assert "does not work" in doc, "the /End plus /Run remedy must be corrected"
