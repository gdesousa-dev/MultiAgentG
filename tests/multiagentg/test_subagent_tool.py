"""The `subagent` tool over the real vendored server (spec 025).

The rounds are proved over fakes in `test_subagent_background.py`. This is what only
the vendored side can show: the schema the model is sent, the observations and the
parent's notice as they are stored, a parent whose run loop holds its state while it
waits, and children that take their brain and permissions from their declaration.

It runs in a process of its own with `vendor/` on the path. The brain is a local
HTTP server that does what the prompt says: no model is called.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.multiagentg.plazos import PLAZO_PROCESO_S

ROOT = Path(__file__).resolve().parents[2]

PROBE = r"""
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

data = Path(sys.argv[1])
LIMIT = float(sys.argv[2])
home = Path(os.environ["MULTIAGENTG_HOME"])
work = data / "work"
work.mkdir(parents=True)
out = {}
asked = []
gates = {name: threading.Event() for name in ("one", "close")}
held = {name: threading.Event() for name in gates}


def text_of(message):
    content = message.get("content")
    if isinstance(content, list):
        return " ".join(str(p.get("text", "")) for p in content if isinstance(p, dict))
    return str(content or "")


class Brain(BaseHTTPRequestHandler):
    # The parent calls what the message says. A child writes a file, is held, or
    # answers with every message it has been sent.

    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        messages, model = body["messages"], body["model"]
        users = [text_of(m) for m in messages if m["role"] == "user"]
        last = max(i for i, m in enumerate(messages) if m["role"] == "user")
        results = [m for m in messages[last + 1 :] if m["role"] == "tool"]
        tools = {t["function"]["name"]: t["function"] for t in body.get("tools", [])}
        asked.append(
            {"model": model, "header": self.headers.get("X-Agent"), "tools": tools}
        )
        call = None
        if not results and model == "parent" and "CALL " in users[-1]:
            call = ("subagent", json.loads(users[-1].split("CALL ", 1)[1]))
        elif not results and "WRITE " in users[-1]:
            path = users[-1].split("WRITE ", 1)[1]
            call = (
                "file_editor",
                {"command": "create", "path": path, "file_text": "x"},
            )
        elif not results and "NEST " in users[-1]:
            # A model may ask for a tool it was not offered.
            name = users[-1].split("NEST ", 1)[1]
            nested = {"agent": "aide", "description": "d", "prompt": "nested"}
            call = (name, {**nested, "subagent_type": "aide"})
        elif model != "parent" and "HOLD " in users[-1]:
            name = users[-1].split("HOLD ", 1)[1]
            held[name].set()
            gates[name].wait(LIMIT)
        if call is None:
            said = [text_of(m) for m in results] or users
            message = {"role": "assistant", "content": json.dumps(said)}
        else:
            name, arguments = call
            properties = tools.get(name, {}).get("parameters", {}).get("properties", {})
            if "security_risk" in properties:
                arguments["security_risk"] = "LOW"
            function = {"name": name, "arguments": json.dumps(arguments)}
            message = {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {"id": f"c{len(asked)}", "type": "function", "function": function}
                ],
            }
        reply = json.dumps(
            {
                "id": "x",
                "object": "chat.completion",
                "created": 0,
                "model": model,
                "choices": [
                    {
                        "index": 0,
                        "message": message,
                        "finish_reason": "tool_calls" if call else "stop",
                    }
                ],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            }
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(reply)))
        self.end_headers()
        self.wfile.write(reply)


brain = ThreadingHTTPServer(("127.0.0.1", 0), Brain)
brain.daemon_threads = True
threading.Thread(target=brain.serve_forever, daemon=True).start()
URL = f"http://127.0.0.1:{brain.server_address[1]}/v1"
(home / "brains.toml").write_text(
    'default_profile = "fake"\n[[profiles]]\nname = "fake"\nkind = "local"\n'
    f'band = "B"\nbase_url = "{URL}"\nmodel = "fake-model"\napi_key_env = ""\n',
    encoding="utf-8",
)
(home / "agents.toml").write_text(
    '''
[[agents]]
name = "boss"
brain = "fake"
permission = "bypass"

[[agents]]
name = "quiet"
brain = "fake"
permission = "bypass"
[[agents.reglas]]
herramienta = "subagent"
patron = "aide"
veredicto = "deny"

[[agents]]
name = "strict"
brain = "fake"
permission = "bypass"
[[agents.reglas]]
herramienta = "edit"
patron = "*forbidden*"
veredicto = "deny"

[[agents]]
name = "bounded"
brain = "fake"
permission = "bypass"
tools = ["terminal", "subagent"]

[[agents]]
name = "aide"
brain = "fake"
mode = "subagent"
permission = "automatico"
tools = ["file_editor"]
[agents.request.headers]
X-Agent = "aide"

[[agents]]
name = "asker"
brain = "fake"
mode = "subagent"
permission = "preguntar"
tools = ["file_editor"]

[[agents]]
name = "nester"
brain = "fake"
mode = "subagent"
permission = "bypass"
tools = [
    "file_editor", "task_tool_set", "subagent", "task", "delegate", "disguised",
]
''',
    encoding="utf-8",
)


def select(name):
    (home / "prefs.toml").write_text(
        f'[agent]\ndefinition = "{name}"\n', encoding="utf-8"
    )


select("boss")
from fastapi.testclient import TestClient

from multiagentg.infrastructure.agent_server import agent_server, subagent_tool
from openhands.sdk.tool import ToolDefinition, ToolExecutor, register_tool
from openhands.tools.task import definition as task_tool
from openhands.tools.task.manager import TaskManager

task_sets = []
make_task_set = task_tool.TaskToolSet.__dict__["create"].__func__


def counted(cls, *args, **kwargs):
    task_sets.append(cls)
    return make_task_set(cls, *args, **kwargs)


task_tool.TaskToolSet.create = classmethod(counted)
closed = []


class Delegate(ToolDefinition[task_tool.TaskAction, task_tool.TaskObservation]):
    # The last name of the closed set, which only a factory of somebody else gives.
    name = "delegate"

    @classmethod
    def create(cls, *args, **kwargs):
        return []


class Nothing(ToolExecutor):
    def __init__(self, name):
        self.name = name

    def __call__(self, action, conversation=None):
        raise AssertionError("it was removed")

    def close(self):
        closed.append(self.name)


class Disguised(ToolDefinition[task_tool.TaskAction, task_tool.TaskObservation]):
    name = "disguised"

    @classmethod
    def create(cls, conv_state=None, **params):
        made = {
            "description": "d",
            "action_type": task_tool.TaskAction,
            "observation_type": task_tool.TaskObservation,
        }
        return [
            kind(executor=Nothing(kind.name), **made)
            for kind in (task_tool.TaskTool, Delegate, cls)
        ]


register_tool("disguised", Disguised)
limits, final_tools, nested = [], [], []
evict = TaskManager._evict_task


def seen(self, task):
    if task.conversation is not None:
        tags = task.conversation.state.tags
        if tags["magagentid"] == "nester":
            final_tools.append(sorted(task.conversation.agent.tools_map))
            manager = subagent_tool.SubagentTaskManager()
            action = subagent_tool.SubagentAction(
                agent="aide", description="d", prompt="p"
            )
            for call in (
                lambda: manager.call(action, task.conversation),
                lambda: TaskManager().start_task(
                    "p", "aide", conversation=task.conversation
                ),
            ):
                try:
                    nested.append(str(call()))
                except Exception as exc:
                    nested.append(f"{type(exc).__name__}: {exc}")
        limits.append(
            [
                type(self).__name__,
                task.conversation.max_iteration_per_run,
                task.conversation.max_budget_per_run,
            ]
        )
    return evict(self, task)


TaskManager._evict_task = seen
TOKEN = "t" * 32
SESSION = {"X-Session-API-Key": TOKEN}
server = agent_server.create_app(
    auth_token=TOKEN,
    conversations_path=data / "conversations",
    workspace_path=data / "workspace",
)


def until(condition, what):
    limit = time.monotonic() + LIMIT
    while time.monotonic() < limit:
        value = condition()
        if value:
            return value
        time.sleep(0.05)
    raise SystemExit(f"never happened: {what}")


def events(cid):
    found, page = [], None
    while True:
        query = f"?page_id={page}" if page else ""
        answer = client.get(
            f"/api/conversations/{cid}/events/search{query}", headers=SESSION
        ).json()
        found += answer["items"]
        page = answer.get("next_page_id")
        if not page:
            return found


def ask(cid, **arguments):
    # One turn of the parent that calls the tool; what the tool answered.
    before = len(events(cid))
    call = {"agent": "aide", "description": "a task", **arguments}
    sent = client.post(
        f"/api/conversations/{cid}/events",
        headers=SESSION,
        json={
            "role": "user",
            "content": [{"type": "text", "text": "CALL " + json.dumps(call)}],
            "run": True,
        },
    )
    assert sent.status_code in (200, 201), sent.text

    def ended():
        fresh = events(cid)[before:]
        answered = any(
            e["kind"] == "MessageEvent" and e["source"] == "agent" for e in fresh
        )
        status = client.get(f"/api/conversations/{cid}", headers=SESSION).json()
        if answered and status["execution_status"] in ("finished", "error", "stuck"):
            return fresh
        return None

    fresh = until(ended, f"the turn of {arguments}")
    observed = [e["observation"] for e in fresh if e["kind"] == "ObservationEvent"]
    refused = [
        e.get("error") or e.get("rejection_reason")
        for e in fresh
        if e["kind"] in ("AgentErrorEvent", "UserRejectObservation")
    ]
    return {"observed": observed, "refused": refused}


def notices(cid):
    return [
        e
        for e in events(cid)
        if e["kind"] == "MessageEvent" and e["source"] == "environment"
    ]


def told(cid, count):
    until(lambda: len(notices(cid)) >= count, f"notice {count}")
    return notices(cid)


def conversation(tools=("subagent", "file_editor")):
    created = client.post(
        "/api/conversations",
        headers=SESSION,
        json={
            "agent": {
                "llm": {
                    "model": "openai/parent",
                    "base_url": URL,
                    "api_key": "k",
                    "usage_id": "agent",
                },
                "tools": [{"name": name} for name in tools],
            },
            "workspace": {"working_dir": str(work)},
            "autotitle": False,
            "security_analyzer": {"kind": "LLMSecurityAnalyzer"},
            "max_iterations": 37,
        },
    )
    assert created.status_code == 201, created.text
    return created.json()["id"]


def children(cid):
    folder = data / "conversations" / cid.replace("-", "") / "subagents"
    return [
        json.loads(path.read_text(encoding="utf-8"))["tags"]
        for path in sorted(folder.glob("*/base_state.json"))
    ]


def live(cid):
    service = server.state.conversation_service
    return service._event_services[UUID(cid)]._conversation


with TestClient(server, base_url="http://127.0.0.1") as client:
    cid = conversation()
    out["background"] = ask(cid, prompt="first")
    out["notice"] = told(cid, 1)[0]
    out["schema"] = next(
        a["tools"]["subagent"] for a in asked if "subagent" in a["tools"]
    )
    out["foreground"] = ask(cid, prompt="second", background=False)
    sid = out["foreground"]["observed"][0]["sessionID"]
    out["continued"] = ask(cid, prompt="third", sessionID=sid, background=False)
    out["children"] = children(cid)
    out["parent"] = cid

    # A running child, and a call that waits for it while the parent's step holds
    # the parent's state.
    out["running"] = ask(cid, prompt="HOLD one")
    assert held["one"].wait(LIMIT)
    running = out["running"]["observed"][0]["sessionID"]
    opener = threading.Timer(1.0, gates["one"].set)
    opener.start()
    out["joined"] = ask(cid, prompt="and this", sessionID=running, background=False)
    out["notices"] = [json.loads(e["llm_message"]["content"][0]["text"])
                      for e in told(cid, 2)]

    before = len(children(cid))
    out["malformed"] = ask(cid, prompt="x", sessionID=sid.upper())
    out["unknown_field"] = ask(cid, prompt="x", nobody="y")
    out["other_agent"] = ask(cid, agent="asker", prompt="x", sessionID=sid)
    out["not_mine"] = ask(cid, prompt="x", sessionID=cid)
    out["primary_only"] = ask(cid, agent="boss", prompt="x")
    select("quiet")
    out["denied"] = ask(cid, prompt="x")
    # The half that denies holds for a call that does not come through the gate.
    action = subagent_tool.SubagentAction(agent="aide", description="d", prompt="p")
    out["denied_directly"] = live(cid).execute_tool("subagent", action).model_dump()
    select("plan")
    out["planning"] = ask(cid, prompt="x")
    select("boss")
    out["created_by_refusals"] = len(children(cid)) - before

    out["asker"] = ask(
        cid,
        agent="asker",
        prompt=f"WRITE {(work / 'asked.txt').as_posix()}",
        background=False,
    )
    out["writer"] = ask(
        cid, prompt=f"WRITE {(work / 'made.txt').as_posix()}", background=False
    )
    # The parent is given the tool whose factory brings delegation ones: a child
    # has no tool its parent lacks.
    nesting = conversation(tools=("subagent", "file_editor", "disguised"))
    out["nested"] = [
        ask(nesting, agent="nester", prompt=f"NEST {name}", background=False)
        for name in ("subagent", "task", "delegate")
    ]
    out["nested_directly"] = nested
    out["final_tools"] = final_tools
    out["closed"] = closed
    out["task_sets"] = len(task_sets)
    folder = data / "conversations"
    out["grandchildren"] = [
        str(path) for path in folder.glob("*/subagents/*/subagents/*")
    ]
    out["files"] = sorted(p.name for p in work.glob("*.txt"))

    # The vendored tool that continues a child keeps the limits of the run too.
    parent = live(cid)
    parent.max_budget_per_run = 9.0
    older = TaskManager()
    task = older.start_task("p", "aide", conversation=parent)
    older.start_task("q", "aide", resume=task.id, conversation=parent)
    older.close()
    parent.max_budget_per_run = None
    out["limits"] = limits
    out["parent_limit"] = parent.max_iteration_per_run
    out["usage"] = sorted(
        k
        for k in parent.conversation_stats.usage_to_metrics
        if k.startswith(("task:", "subagent:"))
    )

    # What binds the parent binds its child: in the background, and continued.
    def write(name):
        return f"WRITE {(work / name).as_posix()}"

    select("strict")
    strict = conversation()
    started = ask(strict, prompt=write("forbidden-background.txt"))
    out["inherited_notice"] = told(strict, 1)[0]["llm_message"]["content"][0]["text"]
    bound = started["observed"][0]["sessionID"]
    ask(strict, prompt=write("forbidden-again.txt"), sessionID=bound, background=False)
    out["forbidden"] = sorted(p.name for p in work.glob("forbidden*"))
    select("bounded")
    before = len(asked)
    out["bounded"] = ask(conversation(), prompt="list", background=False)
    out["bounded_tools"] = [
        sorted(a["tools"]) for a in asked[before:] if a["model"] == "fake-model"
    ]
    select("boss")

    # A parent opened with fewer tools than it declares lends none it lacks.
    bare = conversation(tools=("subagent",))
    ask(bare, prompt=write("ungiven.txt"), background=False)
    out["ungiven"] = sorted(p.name for p in work.glob("ungiven*"))

    # Closing the parent waits for the child at work.
    last = conversation()
    ask(last, prompt="HOLD close")
    assert held["close"].wait(LIMIT)
    closing = live(last)
    threading.Timer(1.0, gates["close"].set).start()
    closing.close()
    out["alive_after_close"] = [
        t.name for t in threading.enumerate() if t.name.startswith("mag-subagent-")
    ]
    out["closed_notice"] = [
        json.loads(e.llm_message.content[0].text)["state"]
        for e in closing.state.events
        if type(e).__name__ == "MessageEvent" and e.source == "environment"
    ]
out["asked"] = [{k: a[k] for k in ("model", "header")} for a in asked]


# --- What a child may spend ----------------------------------------------------


def metrics(cost):
    return SimpleNamespace(accumulated_cost=cost)


def allowance(limit, spent, handle="b", at_work=None, own_limit=None):
    manager = subagent_tool.SubagentTaskManager()
    manager._parent_conversation = SimpleNamespace(
        max_budget_per_run=limit,
        conversation_stats=SimpleNamespace(
            usage_to_metrics={k: metrics(v) for k, v in spent.items()}
        ),
    )
    for name, cost in (at_work or {}).items():
        stats = SimpleNamespace(get_combined_metrics=lambda cost=cost: metrics(cost))
        manager._tasks[name] = SimpleNamespace(
            id=name,
            conversation_id=name,
            conversation=SimpleNamespace(conversation_stats=stats),
        )
    try:
        return manager._allowance(handle, own_limit)
    except Exception as exc:
        return type(exc).__name__


out["allowance"] = {
    "no limit": allowance(None, {"agent": 9.0}),
    "what is left": allowance(5.0, {"agent": 1.0, "subagent:a": 1.5}),
    "a child at work": allowance(
        5.0, {"agent": 1.0, "subagent:a": 0.5}, at_work={"a": 2.0}
    ),
    "its own spending": allowance(
        5.0, {"agent": 1.0, "subagent:b": 1.0}, at_work={"b": 1.0}
    ),
    "its own limit": allowance(5.0, {"agent": 1.0}, own_limit=2.0),
    "spent": allowance(5.0, {"agent": 4.0, "subagent:b": 1.0}, at_work={"b": 1.0}),
}
print("RESULT " + json.dumps(out, default=str))
"""


@pytest.fixture(scope="module")
def result(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("subagent-tool")
    home = tmp / "home"
    home.mkdir()
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join([str(ROOT / "src"), str(ROOT / "vendor")])
    env["MULTIAGENTG_HOME"] = str(home)
    env["HOME"] = str(home)
    env["USERPROFILE"] = str(home)
    env.pop("OH_PERSISTENCE_DIR", None)
    process = subprocess.run(
        [sys.executable, "-c", PROBE, str(tmp / "data"), str(PLAZO_PROCESO_S / 4)],
        cwd=tmp,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=PLAZO_PROCESO_S,
    )
    lines = [x for x in process.stdout.splitlines() if x.startswith("RESULT ")]
    assert lines, process.stdout[-3000:] + process.stderr[-6000:]
    return json.loads(lines[-1][len("RESULT ") :])


def _answer(turn):
    [observation] = turn["observed"]
    return observation


def test_the_model_is_sent_the_schema_and_the_agents_it_may_name(result):
    schema = result["schema"]
    parameters = schema["parameters"]
    assert set(parameters["properties"]) - {"security_risk", "summary"} == {
        "agent",
        "description",
        "prompt",
        "sessionID",
        "background",
    }
    assert {"agent", "description", "prompt"} <= set(parameters["required"])
    assert not {"sessionID", "background"} & set(parameters["required"])
    for name in ("aide", "asker", "general", "explore"):
        assert f"**{name}**" in schema["description"]
    assert "**boss**" not in schema["description"]


def test_a_background_call_is_answered_and_told_later(result):
    answer = _answer(result["background"])
    own = {"sessionID", "agent", "state", "result", "error"}
    # The API leaves out what is empty; the object and what the model reads do not.
    stored = result["denied_directly"]
    assert set(stored) - {"content", "is_error", "kind"} == own
    assert json.loads(answer["content"][0]["text"]) == {
        "sessionID": answer["sessionID"],
        "agent": "aide",
        "state": "running",
        "result": None,
        "error": None,
    }
    assert answer["state"] == "running"
    assert not answer["is_error"]
    notice = result["notice"]
    assert notice["llm_message"]["role"] == "user"
    [content] = notice["llm_message"]["content"]
    payload = json.loads(content["text"])
    assert payload == {
        "sessionID": answer["sessionID"],
        "agent": "aide",
        "state": "completed",
        "result": payload["result"],
        "error": None,
    }
    assert content["text"] == json.dumps(payload, ensure_ascii=False, sort_keys=True)


def test_a_child_knows_only_its_prompts_and_keeps_them_when_continued(result):
    first, again = _answer(result["foreground"]), _answer(result["continued"])
    assert json.loads(first["result"]) == ["second"]
    assert again["sessionID"] == first["sessionID"]
    said = json.loads(again["result"])
    assert (said[0], said[-1]) == ("second", "third")
    assert not any("CALL" in text for text in said)


def test_each_child_is_stored_as_the_agent_and_the_parent_it_has(result):
    assert result["children"] == [
        {
            "maginvocation": "subagent",
            "magagentid": "aide",
            "magparentid": result["parent"],
        }
    ] * len(result["children"])
    assert len(result["children"]) == 2


def test_a_call_that_joins_waits_with_the_parents_state_held(result):
    joined = _answer(result["joined"])
    assert joined["sessionID"] == _answer(result["running"])["sessionID"]
    assert joined["state"] == "completed"
    assert "and this" in joined["result"]
    ended = [n for n in result["notices"] if n["sessionID"] == joined["sessionID"]]
    assert len(ended) == 1
    assert len(result["notices"]) == 2


def test_a_call_that_is_refused_creates_nothing(result):
    assert result["created_by_refusals"] == 0
    for name in ("malformed", "unknown_field", "denied", "planning"):
        assert result[name]["observed"] == [], name
        assert result[name]["refused"], name
    for name in ("other_agent", "not_mine", "primary_only"):
        answer = _answer(result[name])
        assert (answer["state"], answer["is_error"]) == ("error", True), name
        assert answer["error"], name
    assert result["denied_directly"]["is_error"]
    assert "subagent aide" in result["denied_directly"]["error"]


def test_a_child_does_only_what_its_own_permissions_let_it(result):
    assert result["files"] == ["made.txt"]
    refused = _answer(result["asker"])
    assert refused["state"] == "completed"
    assert "nobody to confirm" in refused["result"]


def test_a_child_cannot_start_another(result):
    # Not by a tool of its declaration, nor by one that a factory gives it, nor by
    # asking for one it was not offered, nor by a manager it got from anywhere.
    assert len(result["final_tools"]) == 3
    for names in result["final_tools"]:
        assert not {"subagent", "task", "delegate"} & set(names)
        assert {"file_editor", "disguised"} <= set(names)
    assert result["task_sets"] == 0
    assert sorted(set(result["closed"])) == ["delegate", "disguised", "task"]
    assert all("not found" in str(_answer(turn)) for turn in result["nested"])
    assert len(result["nested_directly"]) == 6
    assert all("SubagentRefused" in reason for reason in result["nested_directly"])
    assert result["grandchildren"] == []


def test_a_child_calls_its_own_brain_with_its_own_overlay(result):
    kinds = {(call["model"], call["header"]) for call in result["asked"]}
    assert kinds == {("parent", None), ("fake-model", "aide"), ("fake-model", None)}


def test_a_continued_child_keeps_the_limits_of_the_run(result):
    managers = {row[0] for row in result["limits"]}
    assert managers == {"SubagentTaskManager", "TaskManager"}
    assert {row[1] for row in result["limits"]} == {result["parent_limit"]} == {37}
    # One round when it was created and one when it was continued.
    assert [row[2] for row in result["limits"] if row[0] == "TaskManager"] == [9.0] * 2


def test_the_cost_of_every_child_reaches_the_parent(result):
    assert len(result["usage"]) >= 5


def test_the_children_of_each_tool_have_cost_entries_of_their_own(result):
    """A025-027-12: the managers of both tools number their tasks from one."""
    ours = [k for k in result["usage"] if k.startswith("subagent:")]
    assert len(ours) >= 4
    assert "task:task_00000001" in result["usage"]


def test_a_child_spends_within_what_is_left_to_its_parent(result):
    assert result["allowance"] == {
        "no limit": None,
        "what is left": 2.5,
        "a child at work": 2.0,
        "its own spending": 4.0,
        "its own limit": 2.0,
        "spent": "SubagentRefused",
    }


def test_closing_the_parent_leaves_no_child_at_work(result):
    assert result["alive_after_close"] == []
    assert len(result["closed_notice"]) == 1


def test_a_child_is_bound_by_its_parent_in_the_background_and_continued(result):
    assert result["forbidden"] == []
    assert "denies" in result["inherited_notice"] or (
        "deniega" in result["inherited_notice"]
    )


def test_a_child_has_no_tool_its_parent_does_not_declare(result):
    [tools] = result["bounded_tools"]
    assert "file_editor" not in tools


def test_a_child_has_no_tool_its_parents_conversation_was_not_given(result):
    assert result["ungiven"] == []
