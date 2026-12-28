"""The default profile stores live where `OH_PERSISTENCE_DIR` says when they are
built, not where it said when their module was imported: `mag server` sets it to
its state folder, and `mag uninstall --purge` removes only that folder.

It runs in a subprocess because the vendored tree is not on the suite's path."""

import os
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]

# `openhands.sdk.agent` first: the stores cannot open the import chain.
_PROBE = """
import os, sys
import openhands.sdk.agent
from openhands.sdk.llm.llm_profile_store import LLMProfileStore
from openhands.sdk.llm.provider_connection_store import ProviderConnectionStore
from openhands.sdk.profiles.agent_profile_store import AgentProfileStore

os.environ["OH_PERSISTENCE_DIR"] = sys.argv[1]
for store in (LLMProfileStore, ProviderConnectionStore, AgentProfileStore):
    print(store().base_dir)
"""


def test_default_stores_follow_the_state_folder_set_after_import(tmp_path):
    home = tmp_path / "home"
    state = tmp_path / "state"
    env = {k: v for k, v in os.environ.items() if k != "OH_PERSISTENCE_DIR"}
    env["HOME"] = env["USERPROFILE"] = str(home)
    env["PYTHONPATH"] = os.pathsep.join([str(RAIZ / "vendor"), str(RAIZ / "src")])

    result = subprocess.run(
        [sys.executable, "-c", _PROBE, str(state)],
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert [Path(line) for line in result.stdout.splitlines()[-3:]] == [
        state / "profiles",
        state / "provider-connections",
        state / "agent-profiles",
    ]
    assert not (home / ".openhands").exists()
