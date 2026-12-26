"""The subagent factory bridge, over the real vendored task tool.

The suite runs without the vendor on the path, so this runs in a process of its
own with `vendor/` on it, like the other `test_vendor_*.py` files. The probe
first calls the bridge directly (registry, factory, catalog, context) and then
starts the real server, where a parent agent with a fake brain delegates to
declared subagents through the vendored `task` tool.

Nothing here talks to a model or to a person: the brain is a local HTTP server.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

PROBE = r"""
import json
import os
import socket
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

data = Path(sys.argv[1])
home = Path(os.environ["MULTIAGENTG_HOME"])
here = data / "here"
there = data / "there"
for folder in (here / ".mag", there / ".mag"):
    folder.mkdir(parents=True)
out = {}
asked = []


def text_of(message):
    content = message.get("content")
    if isinstance(content, list):
        return " ".join(
            str(part.get("text", "")) for part in content if isinstance(part, dict)
        )
    return str(content or "")


class Brain(BaseHTTPRequestHandler):
    # The parent delegates what the message says; a child writes the file it is
    # asked to and then repeats what its tool answered.

    def log_message(self, *args):
        pass

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(length) or b"{}")
        messages = body.get("messages", [])
        model = body.get("model", "")
        last = max(
            (i for i, m in enumerate(messages) if m.get("role") == "user"), default=-1
        )
        said = text_of(messages[last]) if last >= 0 else ""
        results = [m for m in messages[last + 1 :] if m.get("role") == "tool"]
        tools = body.get("tools", [])
        asked.append(
            {
                "system": text_of(messages[0]),
                "model": model,
                "agent": self.headers.get("X-Agent"),
                "project": self.headers.get("X-Project"),
                "parent": self.headers.get("X-Parent"),
                "marker": body.get("marker"),
                "task_tool": " ".join(
                    t["function"].get("description", "")
                    for t in tools
                    if t["function"]["name"] == "task"
                ),
            }
        )
        call = None
        parameters = {
            t["function"]["name"]: t["function"].get("parameters", {}) for t in tools
        }

        def rated(name, arguments):
            # A risk is declared only when the tool asks for one, which it does
            # in a conversation that has a security analyzer.
            if "security_risk" in parameters.get(name, {}).get("properties", {}):
                arguments["security_risk"] = "LOW"
            return json.dumps(arguments)

        if not results and model == "parent" and "DELEGATE " in said:
            wanted = json.loads(said.split("DELEGATE ", 1)[1])
            call = ("task", rated("task", wanted))
        elif not results and model == "fake-model" and "WRITE " in said:
            path = said.split("WRITE ", 1)[1].strip()
            arguments = {"command": "create", "path": path, "file_text": "x"}
            call = ("file_editor", rated("file_editor", arguments))
        if call is None:
            answer = "answer: " + " ".join(text_of(m) for m in results)
            message, finish = {"role": "assistant", "content": answer[:900]}, "stop"
        else:
            message = {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "call_%d" % len(asked),
                        "type": "function",
                        "function": {"name": call[0], "arguments": call[1]},
                    }
                ],
            }
            finish = "tool_calls"
        answered = json.dumps(
            {
                "id": "x",
                "object": "chat.completion",
                "created": 0,
                "model": model,
                "choices": [{"index": 0, "message": message, "finish_reason": finish}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            }
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(answered)))
        self.end_headers()
        self.wfile.write(answered)


brain = ThreadingHTTPServer(("127.0.0.1", 0), Brain)
threading.Thread(target=brain.serve_forever, daemon=True).start()
URL = f"http://127.0.0.1:{brain.server_address[1]}/v1"

(home / "brains.toml").write_text(
    f'''default_profile = "fake"

[[profiles]]
name = "fake"
kind = "local"
band = "B"
base_url = "{URL}"
model = "fake-model"
api_key_env = ""
[profiles.price]
input_per_million = 500000.0
output_per_million = 500000.0
''',
    encoding="utf-8",
)


def declare(folder, *agents):
    lines = []
    for agent in agents:
        lines.append("[[agents]]")
        for key, value in agent.items():
            if key in ("header", "marker"):
                continue
            lines.append(f"{key} = {json.dumps(value)}")
        if "header" in agent:
            lines.append("[agents.request.headers]")
            for key, value in agent["header"].items():
                lines.append(f"{key} = {json.dumps(value)}")
        if "marker" in agent:
            lines.append("[agents.request.body]")
            lines.append(f"marker = {json.dumps(agent['marker'])}")
        lines.append("")
    (folder / "agents.toml").write_text("\n".join(lines), encoding="utf-8")


def agent(name, mode="subagent", permission="automatico", **extra):
    base = {
        "name": name,
        "brain": "fake",
        "mode": mode,
        "permission": permission,
        "tools": ["file_editor"],
    }
    return {**base, **extra}


SECRET = "overlay-credential-of-the-aide-1234"

STATE = [
    agent("boss", "primary", "bypass"),
    agent("aide", execution="plan", header={"X-Agent": "aide"}, marker=SECRET),
    agent("writer", header={"X-Agent": "writer"}),
    agent("asker", "all", "preguntar"),
    agent("ghost", "all", hidden=True),
    agent("gone", "all", disabled=True),
    agent("general-purpose"),
]
declare(home, *STATE)
declare(
    here / ".mag",
    agent("local"),
    {"name": "aide", "header": {"X-Project": "here"}},
)
declare(
    there / ".mag",
    agent("sibling"),
    {"name": "aide", "header": {"X-Project": "there"}},
)

import uvicorn

from multiagentg.infrastructure.agent_server import (
    agent_server,
    guardia,
    mag_api,
    subagentes,
)
from openhands.sdk import LLM, Message, TextContent
from openhands.sdk.subagent import registry
from openhands.tools.preset.default import register_builtins_agents
from openhands.tools.task import definition as task_tool

register_builtins_agents(enable_browser=False)
builtin = registry._agent_factories["general-purpose"]
app = SimpleNamespace(state=SimpleNamespace())
subagentes.instalar(app, subagentes.DIRECT)
first = dict(registry._agent_factories)
subagentes.instalar(app, subagentes.DIRECT)
out["registry_stable"] = dict(registry._agent_factories) == first
out["registered"] = sorted(
    set(first) & {a["name"] for a in STATE + [{"name": "local"}]}
)
out["builtin_entry_kept"] = registry._agent_factories["general-purpose"] is builtin

parent_llm = LLM(
    model="openai/parent",
    api_key="parent-key",
    base_url=URL,
    usage_id="parent",
    extra_headers={"X-Parent": "1"},
)


def build(name, folder, destination=subagentes.DIRECT):
    with subagentes.invocation_context(str(folder), destination):
        factory = subagentes.factory_for(name)
        return factory, factory.factory_func(parent_llm)


def described(child):
    llm, summary = child.llm, child.condenser.llm
    return {
        "model": llm.model,
        "base_url": llm.base_url,
        "api_key": llm.api_key.get_secret_value(),
        "headers": llm.extra_headers,
        "body": llm.litellm_extra_body,
        "usage_id": llm.usage_id,
        "tools": [tool.name for tool in child.tools],
        "condenser": [summary.model, summary.base_url, summary.usage_id],
        "condenser_headers": summary.extra_headers,
        "shared_metrics": llm.metrics is summary.metrics
        or llm.metrics is parent_llm.metrics,
    }


def refused(call):
    try:
        call()
    except subagentes.SubagentRefused as exc:
        return str(exc)
    return ""


out["here"] = described(build("aide", here)[1])
out["there"] = described(build("aide", there)[1])
out["routed"] = described(build("aide", here, (4321, "token-1"))[1])
out["logged"] = guardia._tapar(f"a traceback repeating {SECRET}")
out["ghost"] = described(build("ghost", here)[1])
out["own_general"] = described(build("general-purpose", here)[1])
out["shipped"] = {
    name: described(build(name, here)[1]) for name in ("general", "explore")
}
out["literal"] = {
    repr(name): refused(lambda: build(name, here))
    for name in (
        None,
        "",
        "  ",
        "default",
        "default cli mode",
        "bash",
        "nobody",
        "gone",
        "boss",
        "Aide",
    )
}
out["scope"] = {
    "local_here": refused(lambda: build("local", here)),
    "local_there": refused(lambda: build("local", there)),
    "sibling_here": refused(lambda: build("sibling", here)),
    "sibling_there": refused(lambda: build("sibling", there)),
}


def without(cwd, destination):
    with subagentes.invocation_context(cwd, destination):
        subagentes.factory_for("aide")


with subagentes.invocation_context(str(here), subagentes.DIRECT):
    kept = subagentes.factory_for("aide")
in_thread = []
with subagentes.invocation_context(str(here), subagentes.DIRECT):
    thread = threading.Thread(
        target=lambda: in_thread.append(
            refused(lambda: subagentes.factory_for("aide"))
        )
    )
    thread.start()
    thread.join()
    try:
        with subagentes.invocation_context(str(there), (9, "t")):
            raise RuntimeError("boom")
    except RuntimeError:
        pass
    restored = subagentes.current_invocation() == (str(here), subagentes.DIRECT)
out["context"] = {
    "none": refused(lambda: subagentes.factory_for("aide")),
    "no_cwd": refused(lambda: without("", subagentes.DIRECT)),
    "no_destination": refused(lambda: without(str(here), None)),
    "kept_closure": refused(lambda: kept.factory_func(parent_llm)),
    "new_thread": in_thread[0],
    "restored": restored,
    "after": refused(subagentes.current_invocation),
}

barrier = threading.Barrier(2)
seen = {"here": set(), "there": set()}


def parent(name, folder, destination):
    for _ in range(5):
        barrier.wait(timeout=60)
        llm = build("aide", folder, destination)[1].llm
        seen[name].add(
            (
                llm.base_url,
                llm.api_key.get_secret_value(),
                llm.extra_headers["X-Project"],
            )
        )


threads = [
    threading.Thread(target=parent, args=("here", here, (1111, "token-here"))),
    threading.Thread(target=parent, args=("there", there, (2222, "token-there"))),
]
for thread in threads:
    thread.start()
for thread in threads:
    thread.join()
out["parents"] = {name: sorted(values) for name, values in seen.items()}


def catalog(folder):
    with subagentes.catalog_of(folder and str(folder)):
        return {
            "names": sorted(d.name for d in registry.get_registered_agent_definitions()),
            "info": task_tool.get_factory_info(),
        }


out["catalog_here"] = catalog(here)
out["catalog_state"] = catalog(None)

conv_state = SimpleNamespace(workspace=SimpleNamespace(working_dir=str(here)))
tool = task_tool.TaskToolSet.create(conv_state)[0]


def described_tool():
    return tool.to_openai_tool()["function"]["description"]


out["tool_before"] = described_tool()
declare(here / ".mag", agent("local", disabled=True))
out["tool_after"] = described_tool()

with subagentes.invocation_context(str(here), subagentes.DIRECT):
    old = subagentes.factory_for("writer")
    out["policy_before"] = subagentes.factory_for("asker").definition.model_dump(
        include={"permission_mode", "hooks", "max_iteration_per_run", "tools"}
    )
changed = [a for a in STATE if a["name"] != "writer"]
changed[2] = agent("asker", "all", "automatico", tools=["terminal"])
declare(home, *changed)
with subagentes.invocation_context(str(here), subagentes.DIRECT):
    out["removed"] = refused(lambda: subagentes.factory_for("writer"))
    out["removed_closure"] = refused(lambda: old.factory_func(parent_llm))
    out["policy_after"] = subagentes.factory_for("asker").definition.model_dump(
        include={"permission_mode", "hooks", "max_iteration_per_run", "tools"}
    )
out["catalog_after"] = catalog(here)
changed[changed.index(agent("general-purpose"))] = agent("general-purpose", "primary")
declare(home, *changed)
out["mode_change"] = refused(lambda: build("general-purpose", here))

declare(home, *STATE)
child_id = uuid.uuid4()
record = data / "records" / child_id.hex / "base_state.json"
record.parent.mkdir(parents=True)
manager = SimpleNamespace(
    _persistence_dir=data / "records",
    parent_conversation=SimpleNamespace(state=SimpleNamespace(id="parent-1")),
)
GOOD = {"maginvocation": "subagent", "magagentid": "aide", "magparentid": "parent-1"}


def follow_up(tags, agent_id="aide"):
    record.write_text(json.dumps({"tags": tags}), encoding="utf-8")
    with subagentes.invocation_context(str(here), subagentes.DIRECT):
        return refused(
            lambda: subagentes._check_resume(manager, child_id, agent_id)
        )


out["accepted"] = follow_up(GOOD)
out["refused_resumes"] = {
    "other parent": follow_up({**GOOD, "magparentid": "parent-2"}),
    "other agent": follow_up(GOOD, "writer"),
    "no agent argument": follow_up(GOOD, "general-purpose"),
    "no tags": follow_up({}),
    "no invocation": follow_up({k: v for k, v in GOOD.items() if k != "maginvocation"}),
    "no agent tag": follow_up({k: v for k, v in GOOD.items() if k != "magagentid"}),
    "no parent tag": follow_up({k: v for k, v in GOOD.items() if k != "magparentid"}),
    "unknown invocation": follow_up({**GOOD, "maginvocation": "primary"}),
    "removed agent": follow_up({**GOOD, "magagentid": "nobody"}, "nobody"),
}
record.unlink()
with subagentes.invocation_context(str(here), subagentes.DIRECT):
    out["refused_resumes"]["no record"] = refused(
        lambda: subagentes._check_resume(manager, child_id, "aide")
    )

# --- The real server ----------------------------------------------------------

declare(
    here / ".mag",
    agent("local"),
    {"name": "aide", "header": {"X-Project": "here"}},
)
mag_api.guardar_prefs({"agent": {"definition": "boss"}})
from fastapi.testclient import TestClient

TOKEN = "t" * 32
SESSION = {"X-Session-API-Key": TOKEN}
server = agent_server.create_app(
    auth_token=TOKEN,
    conversations_path=data / "conversations",
    workspace_path=data / "workspace",
)


def run(client, conversation, text):
    before = client.get(
        f"/api/conversations/{conversation}/events/search", headers=SESSION
    ).json()["items"]
    sent = client.post(
        f"/api/conversations/{conversation}/events",
        headers=SESSION,
        json={
            "role": "user",
            "content": [{"type": "text", "text": text}],
            "run": True,
        },
    )
    assert sent.status_code in (200, 201), sent.text
    return settle(client, conversation, len(before))


def settle(client, conversation, seen_before):
    for _ in range(1800):
        time.sleep(0.1)
        items = client.get(
            f"/api/conversations/{conversation}/events/search", headers=SESSION
        ).json()["items"]
        status = client.get(
            f"/api/conversations/{conversation}", headers=SESSION
        ).json()["execution_status"]
        fresh = items[seen_before:]
        answered = any(
            e.get("kind") == "MessageEvent" and e.get("source") == "agent"
            for e in fresh
        )
        if answered and status in ("finished", "error", "stuck"):
            observed = [
                e["observation"] for e in fresh if e.get("kind") == "ObservationEvent"
            ]
            return json.dumps(observed)
    return "TIMED OUT " + json.dumps(items[-4:])


def delegate(agent_id, target, resume=None):
    arguments = {"subagent_type": agent_id, "prompt": f"WRITE {target.as_posix()}"}
    if resume:
        arguments["resume"] = resume
    return "DELEGATE " + json.dumps(arguments)


declare(home, *STATE, {"name": "plan", "mode": "all"})
context = build("plan", here)[1].agent_context
out["plan_child"] = context.system_message_suffix
out["plan_others"] = [
    build(name, here)[1].agent_context for name in ("explore", "aide")
]
out["plan_directory"] = mag_api.plan_directory()
declare(home, *STATE)
work = here
asked.clear()
with TestClient(server, base_url="http://127.0.0.1") as client:
    created = client.post(
        "/api/conversations",
        headers=SESSION,
        json={
            "agent": {
                "llm": {
                    "model": "openai/parent",
                    "base_url": URL,
                    "api_key": "parent-key",
                    "usage_id": "agent",
                    "extra_headers": {"X-Parent": "1"},
                },
                "tools": [{"name": "task_tool_set"}, {"name": "file_editor"}],
            },
            "workspace": {"working_dir": str(work)},
            "autotitle": False,
            "security_analyzer": {"kind": "LLMSecurityAnalyzer"},
        },
    )
    assert created.status_code == 201, created.text
    cid = created.json()["id"]
    out["run_writer"] = run(client, cid, delegate("writer", work / "by-writer.txt"))
    out["run_aide"] = run(client, cid, delegate("aide", work / "by-aide.txt"))
    out["run_asker"] = run(client, cid, delegate("asker", work / "by-asker.txt"))
    out["run_boss"] = run(client, cid, delegate("boss", work / "by-boss.txt"))
    out["resume_other"] = run(
        client, cid, delegate("writer", work / "by-other.txt", "task_00000002")
    )
    out["resume_same"] = run(
        client, cid, delegate("aide", work / "by-resume.txt", "task_00000002")
    )
    children = data / "conversations" / cid.replace("-", "") / "subagents"
    out["parent_id"] = cid
    out["children"] = [
        json.loads(path.read_text(encoding="utf-8"))["tags"]
        for path in sorted(children.glob("*/base_state.json"))
    ]
    out["asked"] = list(asked)
    (home / "prefs.toml").write_text('[agent]\nmode = "plan"\n', encoding="utf-8")
    asked.clear()
    planning = client.post(
        "/api/conversations",
        headers=SESSION,
        json={
            "agent": {
                "llm": {
                    "model": "openai/planner",
                    "base_url": URL,
                    "api_key": "k",
                    "usage_id": "agent",
                },
                "tools": [{"name": "file_editor"}],
                "agent_context": {"system_message_suffix": "KEEP THIS"},
            },
            "workspace": {"working_dir": str(work)},
            "autotitle": False,
            "agent_launch_additions": {"system_message_suffix_append": "AND THIS"},
        },
    )
    assert planning.status_code == 201, planning.text
    run(client, planning.json()["id"], "hello")
    out["plan_server"] = [a["system"] for a in asked]
out["files"] = sorted(p.name for p in work.glob("by-*.txt"))

# --- The monthly budget of a routed child -------------------------------------

# One call of the fake brain costs 1 USD, which is all one agent may spend.
(home / "prefs.toml").write_text(
    '[agent]\nmode = "build"\npermission = "bypass"\ndefinition = "boss"\n'
    "[presupuesto]\nmonthly_agent = 1.0\n",
    encoding="utf-8",
)
with socket.socket() as probe:
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
routed_app = agent_server.create_app(
    auth_token=TOKEN,
    conversations_path=data / "routed",
    workspace_path=data / "workspace",
    puerto_propio=port,
)
served = uvicorn.Server(
    uvicorn.Config(routed_app, host="127.0.0.1", port=port, log_level="warning")
)
serving = threading.Thread(target=served.run, daemon=True)
serving.start()
for _ in range(600):
    if served.started:
        break
    time.sleep(0.1)


def ask(llm):
    try:
        llm.completion(messages=[Message(role="user", content=[TextContent(text="x")])])
    except Exception as exc:
        return f"{type(exc).__name__}: {exc}"[:400]
    return "answered"


def primary(**extra):
    return LLM(
        model="openai/fake",
        base_url=f"http://127.0.0.1:{port}/v1",
        api_key=TOKEN,
        usage_id="primary",
        num_retries=0,
        **extra,
    )


child = build("aide", here, (port, TOKEN))[1]
out["budget"] = {
    "child_first": ask(child.llm),
    "child_second": ask(child.llm),
    "child_summary": ask(child.condenser.llm),
    "forged": ask(primary(extra_headers={"X-Mag-Agent": "aide.0000"})),
    "primary": ask(primary()),
}
declare(
    here / ".mag",
    agent("local", header={"x-mag-agent": "boss"}),
)
spoofed = build("local", here, (port, TOKEN))[1].llm.extra_headers
out["spoofed_header"] = [k for k in spoofed if k.lower() == "x-mag-agent"]
out["spoofed_value"] = spoofed.get("X-Mag-Agent", "")
served.should_exit = True
serving.join(timeout=30)
out["url"] = URL
print("RESULT " + json.dumps(out))
"""


@pytest.fixture(scope="module")
def result(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("subagents")
    home = tmp / "home"
    home.mkdir()
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join([str(ROOT / "src"), str(ROOT / "vendor")])
    env["MULTIAGENTG_HOME"] = str(home)
    env["HOME"] = str(home)
    env["USERPROFILE"] = str(home)
    env.pop("OH_PERSISTENCE_DIR", None)
    process = subprocess.run(
        [sys.executable, "-c", PROBE, str(tmp / "data")],
        cwd=tmp,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=900,
    )
    lines = [x for x in process.stdout.splitlines() if x.startswith("RESULT ")]
    assert lines, process.stdout[-3000:] + process.stderr[-6000:]
    return json.loads(lines[-1][len("RESULT ") :])


def test_installing_twice_registers_each_name_once(result):
    assert result["registry_stable"]
    # The hidden one is not here: it is registered when a call addresses it.
    assert result["registered"] == ["aide", "asker", "general-purpose", "writer"]
    assert result["builtin_entry_kept"]


def test_a_child_has_its_own_brain_overlay_and_nothing_of_its_parent(result):
    here, there = result["here"], result["there"]

    assert here["model"] == "openai/fake-model"
    assert here["base_url"] == result["url"]
    assert here["api_key"] != "parent-key"
    assert here["headers"] == {"X-Agent": "aide", "X-Project": "here"}
    assert there["headers"] == {"X-Agent": "aide", "X-Project": "there"}
    assert here["body"] == {"marker": "overlay-credential-of-the-aide-1234"}
    assert "overlay-credential" not in result["logged"]
    assert here["tools"] == ["file_editor"]
    assert here["condenser"] == ["openai/fake-model", result["url"], "condenser"]
    assert here["condenser_headers"] == here["headers"]
    assert not here["shared_metrics"]


def test_a_server_with_a_port_sends_its_child_through_v1(result):
    routed = result["routed"]

    assert routed["model"] == "openai/fake"
    assert routed["base_url"] == "http://127.0.0.1:4321/v1"
    assert routed["api_key"] == "token-1"


def test_a_name_is_literal_and_only_a_declaration_runs(result):
    assert all(result["literal"].values()), result["literal"]
    assert result["own_general"]["model"] == "openai/fake-model"
    assert result["ghost"]["model"] == "openai/fake-model"


def test_the_shipped_subagents_run_on_the_default_brain(result):
    shipped = result["shipped"]

    assert {name: child["model"] for name, child in shipped.items()} == {
        "general": "openai/fake-model",
        "explore": "openai/fake-model",
    }
    assert shipped["explore"]["usage_id"] == "subagent:explore"


def test_a_projects_agents_run_only_from_that_project(result):
    scope = result["scope"]

    assert scope["local_here"] == ""
    assert scope["local_there"]
    assert scope["sibling_here"]
    assert scope["sibling_there"] == ""


def test_the_factory_needs_the_context_of_its_call(result):
    context = result["context"]

    assert context.pop("restored")
    assert all(context.values()), context


def test_two_parents_never_exchange_project_destination_or_credential(result):
    assert result["parents"] == {
        "here": [["http://127.0.0.1:1111/v1", "token-here", "here"]],
        "there": [["http://127.0.0.1:2222/v1", "token-there", "there"]],
    }


def test_a_change_after_registration_is_the_one_that_applies(result):
    assert result["removed"]
    assert result["removed_closure"]
    assert result["mode_change"]
    assert result["policy_before"] == {
        "permission_mode": "always_confirm",
        "hooks": None,
        "max_iteration_per_run": None,
        "tools": ["file_editor"],
    }
    assert result["policy_after"] == {
        "permission_mode": "never_confirm",
        "hooks": None,
        "max_iteration_per_run": None,
        "tools": ["terminal"],
    }


def test_the_catalog_offers_the_visible_eligible_agents_of_the_directory(result):
    visible = ["aide", "asker", "explore", "general", "general-purpose", "writer"]

    assert result["catalog_state"]["names"] == visible
    assert result["catalog_here"]["names"] == sorted([*visible, "local"])
    assert result["catalog_after"]["names"] == [
        name for name in visible if name != "writer"
    ]
    for absent in ("ghost", "gone", "boss", "sibling", "bash-runner", "code-explorer"):
        assert absent not in result["catalog_here"]["info"]


def test_the_task_tool_is_described_again_on_each_call(result):
    assert "**local**" in result["tool_before"]
    assert "**ghost**" not in result["tool_before"]
    assert "**local**" not in result["tool_after"]
    assert "**aide**" in result["tool_after"]


def test_a_delegated_child_runs_under_its_own_definition(result):
    assert "by-writer.txt" in result["files"], result["run_writer"]
    assert "plan" in result["run_aide"]
    assert "confirm" in result["run_asker"]
    assert "boss" in result["run_boss"] and "subagent" in result["run_boss"]
    assert result["files"] == ["by-writer.txt"]


def test_plan_is_told_where_its_files_go_and_keeps_its_prompt(result):
    told = f"a plan file under the {result['plan_directory']} directory"

    assert told in result["plan_child"]
    assert result["plan_others"] == [None, None]
    system = result["plan_server"][0]
    assert system.count(told) == 1
    assert "KEEP THIS" in system and "AND THIS" in system
    assert not any("Create or update a plan" in a["system"] for a in result["asked"])


def test_a_delegated_child_calls_its_own_brain(result):
    children = [a for a in result["asked"] if a["model"] == "fake-model"]
    parents = [a for a in result["asked"] if a["model"] == "parent"]

    assert {a["agent"] for a in children} >= {"writer", "aide"}
    assert all(a["parent"] is None for a in children)
    assert all(a["project"] == "here" for a in children if a["agent"] == "aide")
    assert all(a["agent"] is None for a in parents)
    assert "**local**" in parents[0]["task_tool"]
    assert "**boss**" not in parents[0]["task_tool"]


def test_a_child_is_tagged_with_who_it_is_and_whose_it_is(result):
    tags = sorted(result["children"], key=lambda t: t["magagentid"])

    assert [t["magagentid"] for t in tags] == ["aide", "asker", "writer"]
    assert {t["maginvocation"] for t in tags} == {"subagent"}
    assert {t["magparentid"] for t in tags} == {result["parent_id"]}


def test_a_childs_calls_count_against_its_own_agent_budget(result):
    budget = result["budget"]

    assert budget["child_first"] == "answered"
    for refused_call in ("child_second", "child_summary"):
        assert "agent 'aide'" in budget[refused_call], budget
    # A mark nobody signed changes nothing: that call and the next one are the
    # primary's, whose own budget they spend.
    assert budget["forged"] == "answered", budget
    assert "agent 'boss'" in budget["primary"], budget


def test_an_overlay_cannot_name_the_budget_of_a_child(result):
    assert result["spoofed_header"] == ["X-Mag-Agent"]
    assert result["spoofed_value"].startswith("local.")


def test_a_follow_up_is_refused_before_any_work(result):
    assert result["accepted"] == ""
    assert all(result["refused_resumes"].values()), result["refused_resumes"]


def test_a_follow_up_keeps_its_agent(result):
    assert "follow-up names that agent" in result["resume_other"]
    assert "plan" in result["resume_same"]
    assert "follow-up names" not in result["resume_same"]
