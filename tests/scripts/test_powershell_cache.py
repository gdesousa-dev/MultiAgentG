"""PowerShell keeps its module cache where `PSModuleAnalysisCachePath` says.

`conftest.py` relies on it to keep the checkout clean, and nothing there would notice
that the variable had stopped working.
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

if str(Path(__file__).resolve().parents[2]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tests.multiagentg.plazos import PLAZO_PROCESO_S

INSTALLED_HERE = ["powershell", "pwsh"] if os.name == "nt" else ["pwsh"]

# Looking for a command that nobody provides makes PowerShell analyse its modules. The
# cache is written later, in the background, so leaving at once would lose it.
ANALYSE_AND_WAIT = """
Get-Command Find-NothingWithThisName -ErrorAction SilentlyContinue
$cache = $env:PSModuleAnalysisCachePath
$giveUp = [DateTime]::UtcNow.AddSeconds(20)
while ([DateTime]::UtcNow -lt $giveUp) {
    if ((Test-Path -LiteralPath $cache) -and (Get-Item -LiteralPath $cache).Length) {
        break
    }
    Start-Sleep -Milliseconds 100
}
exit 0
"""


@pytest.mark.parametrize("name", INSTALLED_HERE)
def test_the_module_cache_goes_to_the_named_file_and_nowhere_else(name, tmp_path):
    powershell = shutil.which(name)
    if powershell is None:
        pytest.skip(f"{name} is not installed")
    current = tmp_path / "current"
    current.mkdir()
    environment = os.environ | {"POWERSHELL_TELEMETRY_OPTOUT": "1"}
    for variable in ("USERPROFILE", "HOME", "LOCALAPPDATA"):
        redirected = tmp_path / variable.lower()
        redirected.mkdir()
        environment[variable] = str(redirected)
    cache = tmp_path / "kept" / "modules"
    cache.parent.mkdir()
    environment["PSModuleAnalysisCachePath"] = str(cache)

    child = subprocess.run(
        [powershell, "-NoProfile", "-NonInteractive", "-Command", ANALYSE_AND_WAIT],
        cwd=current,
        env=environment,
        capture_output=True,
        text=True,
        errors="replace",
        check=False,
        timeout=PLAZO_PROCESO_S,
    )

    assert child.returncode == 0, child.stderr
    assert list(current.iterdir()) == []
    assert cache.is_file(), "PowerShell wrote no cache at all"
    assert cache.stat().st_size > 0
