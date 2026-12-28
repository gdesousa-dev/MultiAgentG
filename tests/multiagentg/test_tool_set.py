"""The default tool set: what each entry offers and what narrows it."""

import importlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from multiagentg.domain import tool_set
from multiagentg.infrastructure.agent_server import (
    headless,
    tool_set_hook,
    tool_set_mount,
)
from multiagentg.infrastructure.agent_server.headless import _vendor_on_path
from multiagentg.infrastructure.automatizaciones import politica
from tests.multiagentg.plazos import PLAZO_PROCESO_S

BASE = list(tool_set.BASE)


@pytest.fixture
def machine(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """A workstation with Node and no search key."""
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path / "state"))
    for name in ("TAVILY_API_KEY", "TINYFISH_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(tool_set_mount.shutil, "which", lambda name: name)
    return tmp_path


def test_the_default_set_reads_web_pages() -> None:
    assert "webfetch" in tool_set.DEFAULT
    assert tool_set.offered(attended=True, search=True, node=True) == tool_set.DEFAULT


def test_the_base_request_is_completed_and_a_narrow_one_is_not(machine: Path) -> None:
    repo = str(machine)

    full = tool_set_mount.tools_for_conversation(BASE, repo, {}, ())
    planner = tool_set_mount.tools_for_conversation(["glob", "grep"], repo, {}, ())

    assert full == [*BASE, "glob", "grep", "webfetch", "pregunta", "execute"]
    assert planner == ["glob", "grep"]


def test_execute_needs_node(machine: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tool_set_mount.shutil, "which", lambda name: None)

    offered = tool_set_mount.offered_here(str(machine), attended=True)

    assert "execute" not in offered


def test_websearch_needs_a_provider_that_can_answer(
    machine: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = str(machine)
    assert "websearch" not in tool_set_mount.offered_here(repo, attended=True)

    monkeypatch.setenv("TAVILY_API_KEY", "test-key")

    assert "websearch" in tool_set_mount.offered_here(repo, attended=True)


@pytest.mark.parametrize(
    ("prefs", "offered"),
    [
        ('[websearch]\nprovider = "tinyfish"\n', True),
        ('[websearch]\nprovider = "tinyfish"\nenabled = false\n', False),
    ],
)
def test_a_keyless_provider_counts_when_the_user_names_it(
    machine: Path, prefs: str, offered: bool
) -> None:
    state = machine / "state"
    state.mkdir()
    (state / "prefs.toml").write_text(prefs, encoding="utf-8")

    seen = tool_set_mount.offered_here(str(machine), attended=True)

    assert ("websearch" in seen) is offered


def test_a_project_cannot_name_the_provider(machine: Path) -> None:
    (machine / ".mag").mkdir()
    (machine / ".mag" / "prefs.toml").write_text(
        '[websearch]\nprovider = "tinyfish"\n', encoding="utf-8"
    )

    assert "websearch" not in tool_set_mount.offered_here(str(machine), attended=True)


def test_an_automation_run_is_left_as_it_asked(machine: Path) -> None:
    politica.registrar_raiz_de_corridas(machine)
    try:
        seen = tool_set_mount.tools_for_conversation(BASE, str(machine), {}, ())
    finally:
        politica.retirar_raiz_de_corridas(machine)

    assert seen == BASE


def test_an_entry_that_chose_its_set_gets_exactly_it(machine: Path) -> None:
    tags = {tool_set_mount.TAG: ",".join(BASE)}

    seen = tool_set_mount.tools_for_conversation(BASE, str(machine), tags, ())

    assert seen == BASE


def test_a_headless_run_declares_the_default_set_without_the_question(
    machine: Path,
) -> None:
    available = tool_set_mount.offered_here(str(machine), attended=False)

    chosen = headless._herramientas_de_la_corrida(None, available)

    assert chosen == (*tool_set.BASE, "glob", "grep", "webfetch", "execute")


def test_a_subagent_keeps_the_base_tools() -> None:
    assert headless.TOOLS == tool_set.BASE


def test_a_server_conversation_is_created_with_the_default_set(
    machine: Path,
) -> None:
    """Canvas sends the base tools; the server builds the agent with the set."""
    _vendor_on_path()
    importlib.import_module("openhands.sdk.agent")
    request = importlib.import_module(
        "openhands.sdk.conversation.request"
    ).StartConversationRequest(
        agent={
            "kind": "Agent",
            "llm": {"model": "test/model"},
            "tools": [{"name": name} for name in BASE],
        },
        workspace={"kind": "LocalWorkspace", "working_dir": str(machine)},
    )

    with tool_set_hook.creating(request, str(machine), ()) as started:
        names = [tool.name for tool in started.agent.tools]

    assert names == [*BASE, "glob", "grep", "webfetch", "pregunta", "execute"]


#: `POST /api/conversations` in a process of its own, with `vendor/` on the path
#: from the start, as the server has it. It prints the tools of each creation.
_PROBE = """
import json, sys
from pathlib import Path
from fastapi.testclient import TestClient
from multiagentg.infrastructure.agent_server import agent_server, tool_set_mount

tool_set_mount.shutil.which = lambda name: name
repo = Path(sys.argv[1])
app = agent_server.create_app(
    auth_token="token",
    conversations_path=repo / "conversations",
    workspace_path=repo / "workspace",
)
base = ["terminal", "file_editor", "task_tracker"]
body = {
    "agent": {"llm": {"model": "test/model"}, "tools": [{"name": n} for n in base]},
    "workspace": {"working_dir": str(repo)},
}
seen = []
with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as c:
    for tags in ({}, {tool_set_mount.TAG: "terminal,grep"}):
        made = c.post(
            "/api/conversations",
            headers={"X-Session-API-Key": "token"},
            json={**body, "tags": tags},
        )
        seen.append([tool["name"] for tool in made.json()["agent"]["tools"]])
print(json.dumps(seen))
"""


def test_the_server_creates_a_conversation_with_the_set(machine: Path) -> None:
    root = Path(__file__).resolve().parents[2]
    environment = dict(os.environ)
    environment["PYTHONPATH"] = os.pathsep.join(
        [str(root / "src"), str(root / "vendor")]
    )

    ran = subprocess.run(
        [sys.executable, "-c", _PROBE, str(machine)],
        env=environment,
        capture_output=True,
        text=True,
        errors="replace",
        timeout=PLAZO_PROCESO_S,
    )

    assert ran.returncode == 0, ran.stderr[-3000:]
    full, narrowed = json.loads(ran.stdout.strip().splitlines()[-1])
    assert full == [*BASE, "glob", "grep", "webfetch", "pregunta", "execute"]
    assert narrowed == ["terminal", "grep"]


def test_a_profile_without_a_list_gets_the_set_and_a_written_list_stays(
    machine: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The path of `mag tui`: the server builds the agent from a profile."""
    _vendor_on_path()
    importlib.import_module("openhands.sdk.agent")
    tool = importlib.import_module("openhands.sdk.tool").Tool
    service = importlib.import_module("openhands.agent_server.conversation_service")
    resolver = importlib.import_module("openhands.sdk.profiles.resolver")

    class Built:
        def __init__(self, tools):
            self.tools = tools

        def model_copy(self, update):
            return Built(update["tools"])

    monkeypatch.setattr(resolver, "resolve_agent_profile", lambda profile: profile)

    def build(profile):
        resolver.resolve_agent_profile(profile)
        return Built([tool(name=name) for name in BASE]), "launched", None

    monkeypatch.setattr(service, "_resolve_agent_from_profile", build)
    tool_set_hook.install_profile_tools()

    seen = []
    for written in (None, list(BASE)):
        profile = type("Profile", (), {"tools": written})()
        request = type("Request", (), {"agent": None, "tags": {}})()
        with tool_set_hook.creating(request, str(machine), ()):
            agent, *_ = service._resolve_agent_from_profile(profile)
        seen.append([item.name for item in agent.tools])

    assert seen == [[*BASE, "glob", "grep", "webfetch", "pregunta", "execute"], BASE]
