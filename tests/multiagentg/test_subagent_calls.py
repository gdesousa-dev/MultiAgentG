"""Who a conversation is and what its calls carry, over a real `mag server` port.

The server here has a port of its own, as `mag server` does, so every agent reaches
its brain through our `/v1`. What is checked is what the outside sees: which tags the
API takes, what the brain receives, what is written to disk and who pays (audit of
spec 026). The brain is a local HTTP server: no model is called.
"""

import contextlib
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import litellm
import pytest

from multiagentg.application.brain_routing.transport import (
    ProfileOverlay,
    RequestOptions,
    TransportFailure,
)
from multiagentg.domain.brain import BrainProfile
from multiagentg.infrastructure.brain_profiles.litellm_transport import (
    LiteLLMTransport,
)
from multiagentg.infrastructure.brain_profiles.transporte_websocket import (
    TransporteWebsocket,
)
from tests.multiagentg.plazos import PLAZO_PROCESO_S

ROOT = Path(__file__).resolve().parents[2]


# --- The overlay goes to the profile it is for -----------------------------------

OVERLAY = ProfileOverlay("mine", (("X-Key", "secret"),), (("marker", 7),))


def _profile(name):
    return BrainProfile(
        name=name,
        kind="local",
        band="B",
        base_url="http://127.0.0.1:9/v1",
        model="m",
        api_key_env="",
    )


def _sent(name, options):
    sent = {}

    def complete(**kwargs):
        sent.update(kwargs)
        return SimpleNamespace(choices=[], usage=None)

    LiteLLMTransport(complete).complete(_profile(name), [], None, options=options)
    return sent.get("extra_headers"), sent.get("extra_body")


def test_an_overlay_is_not_sent_to_the_brain_of_a_failover():
    options = RequestOptions(overlay=OVERLAY)
    assert not options.is_empty()
    assert _sent("mine", options) == ({"X-Key": "secret"}, {"marker": 7})
    assert _sent("another", options) == (None, None)


def test_an_overlay_travels_with_the_session_of_the_call():
    headers, _ = _sent("mine", RequestOptions(overlay=OVERLAY, session_id="s"))
    assert headers == {"X-Key": "secret", "x-litellm-session-id": "s"}


def test_the_failure_of_a_provider_does_not_repeat_the_overlay():
    def complete(**kwargs):
        said = f"wrong key {kwargs['extra_headers']['X-Key']} for 7"
        raise litellm.AuthenticationError(said, "openai", "m")

    overlay = ProfileOverlay("mine", (("X-Key", "a-credential"),), (("marker", 7),))
    with pytest.raises(TransportFailure) as failed:
        LiteLLMTransport(complete).complete(
            _profile("mine"), [], None, options=RequestOptions(overlay=overlay)
        )
    assert "a-credential" not in failed.value.message
    assert failed.value.message.endswith("wrong key <redacted> for 7")


@pytest.mark.parametrize(("name", "sent"), [("mine", True), ("another", False)])
def test_the_websocket_carries_the_overlay_of_its_profile_only(name, sent):
    seen = {}

    @contextlib.contextmanager
    def connect(uri, *, cabeceras, timeout_s):
        seen["headers"] = cabeceras
        yield SimpleNamespace(
            send=lambda text: seen.update(body=json.loads(text)),
            recv=lambda timeout: '{"choices": []}',
        )

    overlay = ProfileOverlay(
        "mine", (("X-Key", "secret"), ("Authorization", "x")), (("model", "other"),)
    )
    TransporteWebsocket(connect).complete(
        _profile(name), [], "key", options=RequestOptions(overlay=overlay)
    )
    assert (("X-Key", "secret") in seen["headers"]) is sent
    assert [v for k, v in seen["headers"] if k == "Authorization"] == ["Bearer key"]
    assert seen["body"]["model"] == "m"


PROBE = r"""
import json
import os
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from uuid import UUID

data, LIMIT = Path(sys.argv[1]), float(sys.argv[2])
home = Path(os.environ["MULTIAGENTG_HOME"])
work = data / "work"
(work / ".mag").mkdir(parents=True)
out, asked = {}, []


def text_of(message):
    content = message.get("content")
    if isinstance(content, list):
        return " ".join(str(p.get("text", "")) for p in content if isinstance(p, dict))
    return str(content or "")


class Brain(BaseHTTPRequestHandler):
    # It calls the tool the last message names: CALL <tool> <arguments>.

    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        messages = body["messages"]
        last = max(i for i, m in enumerate(messages) if m["role"] == "user")
        said = text_of(messages[last])
        results = [m for m in messages[last + 1 :] if m["role"] == "tool"]
        tools = {t["function"]["name"]: t["function"] for t in body.get("tools", [])}
        asked.append(
            {
                "model": body["model"],
                "agent": self.headers.get("X-Agent"),
                "ticket": self.headers.get("X-Mag-Agent"),
                "marker": body.get("marker"),
            }
        )
        message, finish = {"role": "assistant", "content": "done"}, "stop"
        if results:
            message["content"] = "answer: " + " ".join(text_of(m) for m in results)
        elif "CALL " in said:
            name, arguments = said.split("CALL ", 1)[1].split(" ", 1)
            arguments = json.loads(arguments)
            schema = tools.get(name, {}).get("parameters", {})
            if "security_risk" in schema.get("properties", {}):
                arguments["security_risk"] = "LOW"
            function = {"name": name, "arguments": json.dumps(arguments)}
            message = {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {"id": f"c{len(asked)}", "type": "function", "function": function}
                ],
            }
            finish = "tool_calls"
        reply = json.dumps(
            {
                "id": "x",
                "object": "chat.completion",
                "created": 0,
                "model": body["model"],
                "choices": [{"index": 0, "message": message, "finish_reason": finish}],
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


def profile(name):
    return (
        f'[[profiles]]\nname = "{name}"\nkind = "local"\nband = "B"\n'
        f'base_url = "{URL}"\nmodel = "{name}-model"\napi_key_env = ""\n'
        "[profiles.price]\ninput_per_million = 500000.0\n"
        "output_per_million = 500000.0\n"
    )


(home / "brains.toml").write_text(
    'default_profile = "first"\n' + profile("first") + profile("second"),
    encoding="utf-8",
)


def agent(name, *lines):
    fields = "\n".join(lines)
    return (
        f'[[agents]]\nname = "{name}"\nbrain = "second"\npermission = "bypass"\n'
        f'tools = ["file_editor"]\n{fields}\n[agents.request.headers]\n'
        f'X-Agent = "{name}"\n[agents.request.body]\nmarker = "body of {name}"\n'
    )


(home / "agents.toml").write_text(
    agent("boss").replace('"second"', '"first"')
    + agent("planner", 'execution = "plan"').replace('"second"', '"first"')
    + agent("writer", 'mode = "subagent"')
    + agent("wild", 'mode = "subagent"'),
    encoding="utf-8",
)
(work / ".mag" / "agents.toml").write_text(
    '[[agents]]\nname = "local"\nbrain = "second"\nmode = "subagent"\n'
    'permission = "bypass"\n',
    encoding="utf-8",
)


def select(name, monthly=None):
    text = f'[agent]\ndefinition = "{name}"\n'
    if monthly is not None:
        text += f"[presupuesto]\nmonthly_agent = {monthly}\n"
    (home / "prefs.toml").write_text(text, encoding="utf-8")


select("boss")
import httpx
import uvicorn

from multiagentg.infrastructure.agent_server import agent_server, callers

tickets = []
issue = callers.ticket


import contextlib


@contextlib.contextmanager
def seen(base_url):
    with issue(base_url) as value:
        if value:
            tickets.append([value, callers.holder(value) is not None])
        yield value


callers.ticket = seen
TOKEN = "t" * 32
with socket.socket() as free:
    free.bind(("127.0.0.1", 0))
    port = free.getsockname()[1]
app = agent_server.create_app(
    auth_token=TOKEN,
    conversations_path=data / "conversations",
    workspace_path=data / "workspace",
    puerto_propio=port,
)
serving = uvicorn.Server(
    uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
)
thread = threading.Thread(target=serving.run, daemon=True)
thread.start()


def until(condition, what):
    limit = time.monotonic() + LIMIT
    while time.monotonic() < limit:
        value = condition()
        if value:
            return value
        time.sleep(0.05)
    raise SystemExit(f"never happened: {what}")


until(lambda: serving.started, "the server")
client = httpx.Client(
    base_url=f"http://127.0.0.1:{port}",
    headers={"X-Session-API-Key": TOKEN},
    timeout=LIMIT,
)


def create(**extra):
    body = {
        "agent": {
            "llm": {
                "model": "openai/first",
                "base_url": f"http://127.0.0.1:{port}/v1",
                "api_key": TOKEN,
                "usage_id": "agent",
                "num_retries": 0,
            },
            "tools": [
                {"name": "subagent"},
                {"name": "task_tool_set"},
                {"name": "file_editor"},
            ],
        },
        "workspace": {"working_dir": str(work)},
        "autotitle": False,
        **extra,
    }
    return client.post("/api/conversations", json=body)


def say(cid, text):
    url = f"/api/conversations/{cid}/events/search"
    before = len(client.get(url).json()["items"])
    sent = client.post(
        f"/api/conversations/{cid}/events",
        json={"role": "user", "content": [{"type": "text", "text": text}], "run": True},
    )
    assert sent.status_code in (200, 201), sent.text

    def ended():
        status = client.get(f"/api/conversations/{cid}").json()["execution_status"]
        fresh = client.get(url).json()["items"][before:]
        spoke = any(e.get("source") == "agent" for e in fresh)
        failed = any(e["kind"] == "ConversationErrorEvent" for e in fresh)
        if status in ("finished", "error", "stuck") and (spoke or failed):
            return fresh
        return None

    return json.dumps(until(ended, text))


def write(name):
    arguments = {
        "command": "create",
        "path": (work / name).as_posix(),
        "file_text": "x",
    }
    return "CALL file_editor " + json.dumps(arguments)


def exists(name):
    return (work / name).exists()


FORGED = {"maginvocation": "subagent", "magagentid": "wild", "magparentid": "x"}

# --- What a child's calls carry -------------------------------------------------

boss = create().json()["id"]
nested = {"agent": "writer", "description": "d", "prompt": write("by-writer.txt")}
say(boss, "CALL subagent " + json.dumps({**nested, "background": False}))
old = {"subagent_type": "writer", "prompt": write("by-task.txt")}
say(boss, "CALL task " + json.dumps(old))
say(boss, "CALL subagent " + json.dumps({**nested, "prompt": "in the background"}))
until(
    lambda: any(
        e["kind"] == "MessageEvent" and e["source"] == "environment"
        for e in client.get(f"/api/conversations/{boss}/events/search?limit=100").json()[
            "items"
        ]
    ),
    "the notice",
)
# A question asked outside a step, as the interface's side questions are.
reply = client.post(
    f"/api/conversations/{boss}/ask_agent", json={"question": "what now?"}
)
assert reply.status_code == 200, reply.text
out["side"] = asked[-1]
out["asked"] = list(asked)
out["files"] = [exists("by-writer.txt"), exists("by-task.txt")]
stored = list((data / "conversations").rglob("*.json"))
out["stored"] = len(stored)
out["stored_with_a_mark"] = [
    str(p)
    for p in stored
    if "x-mag-agent" in p.read_text(encoding="utf-8", errors="replace").lower()
    or any(value in p.read_text(encoding="utf-8", errors="replace")
           for value, _ in tickets)
]
out["tickets"] = {
    "issued": len(tickets),
    "different": len({value for value, _ in tickets}),
    "held_during_the_call": all(held for _, held in tickets),
    "held_after": [v for v, _ in tickets if callers.holder(v) is not None],
}

# --- Who pays ---------------------------------------------------------------------

select("boss", monthly=1.0)


def pay(ticket=None):
    headers = {"Authorization": f"Bearer {TOKEN}"}
    if ticket is not None:
        headers["X-Mag-Agent"] = ticket
    body = {"model": "second", "messages": [{"role": "user", "content": "x"}]}
    return client.post("/v1/chat/completions", json=body, headers=headers).status_code


def pay_as(name):
    caller = callers.Caller(agent=name, base_url="http://own/v1", child=True)
    with callers.acting(caller), callers.ticket("http://own/v1") as value:
        return pay(value)


spent = [pay() for _ in range(3)]
out["pay"] = {
    "boss_ends_exhausted": spent[-1],
    "replayed": pay(tickets[0][0]),
    "forged": pay("wild." + "0" * 64),
    "wild_first": pay_as("wild"),
    "wild_again": pay_as("wild"),
    "writer_already_spent": pay_as("writer"),
}

# --- Who a conversation is ----------------------------------------------------------

select("planner")
posted = create(tags=FORGED)
out["post"] = [posted.status_code, posted.text]
out["post_one"] = create(tags={"magagentid": "wild"}).status_code
plain = create(tags={"topic": "mine"})
out["post_other_tag"] = plain.status_code
planner = plain.json()["id"]
patched = client.patch(f"/api/conversations/{planner}", json={"tags": FORGED})
out["patch"] = [patched.status_code, patched.text]
out["patch_other_tag"] = client.patch(
    f"/api/conversations/{planner}", json={"tags": {"topic": "other"}}
).status_code
forked = client.post(f"/api/conversations/{planner}/fork", json={"tags": FORGED})
out["fork"] = [forked.status_code, forked.text]
out["planner"] = say(planner, write("by-planner.txt"))
out["planner_wrote"] = exists("by-planner.txt")
# A record that already has them, from a version that took them.
live = app.state.conversation_service._event_services[UUID(planner)]._conversation
with live.state:
    live.state.tags = FORGED
out["claimed"] = say(planner, write("by-claimed.txt"))
out["claimed_wrote"] = exists("by-claimed.txt")
with live.state:
    live.state.tags = {}

out["fork_eligible"] = client.post(
    f"/api/conversations/{planner}/fork", json={}
).status_code
select("wild")
refused = client.post(f"/api/conversations/{planner}/fork", json={})
out["fork_ineligible"] = [refused.status_code, refused.text]
out["fork_unknown"] = client.post(
    "/api/conversations/00000000-0000-4000-8000-000000000000/fork", json={}
).status_code

# --- The listing -----------------------------------------------------------------------

select("boss")


def listed(**body):
    answer = client.post("/api/sub-agents", json=body).json()["agents"]
    return sorted([a["name"], a["is_builtin"]] for a in answer)


out["listed"] = {
    "project": listed(project_dir=str(work)),
    "state": listed(),
    "no_builtin": listed(load_builtin=False),
    "only_project": listed(
        project_dir=str(work), load_user=False, load_builtin=False
    ),
}
serving.should_exit = True
thread.join(LIMIT)
print("RESULT " + json.dumps(out))
"""


@pytest.fixture(scope="module")
def result(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("subagent-calls")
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


def test_the_overlay_of_each_agent_reaches_its_brain(result):
    assert result["files"] == [True, True]
    received = {(a["model"], a["agent"], a["marker"]) for a in result["asked"]}
    assert received == {
        ("first-model", "boss", "body of boss"),
        ("second-model", "writer", "body of writer"),
    }


def test_a_side_question_carries_the_overlay_of_its_agent(result):
    """A025-027-14: `ask_agent` calls the brain outside a step."""
    side = result["side"]
    assert (side["agent"], side["marker"]) == ("boss", "body of boss")


def test_what_names_the_caller_stays_in_the_server(result):
    assert {a["ticket"] for a in result["asked"]} == {None}
    assert result["stored"] > 0
    assert result["stored_with_a_mark"] == []


def test_a_ticket_is_worth_one_call(result):
    tickets = result["tickets"]
    assert tickets["issued"] == tickets["different"] == len(result["asked"])
    assert tickets["held_during_the_call"]
    assert tickets["held_after"] == []


def test_a_child_pays_from_its_own_budget_and_nobody_else_can(result):
    assert result["pay"] == {
        "boss_ends_exhausted": 429,
        "replayed": 429,
        "forged": 429,
        "wild_first": 200,
        "wild_again": 429,
        "writer_already_spent": 429,
    }


@pytest.mark.parametrize("request_kind", ["post", "patch", "fork"])
def test_the_api_takes_no_identity_of_a_subagent(result, request_kind):
    status, text = result[request_kind]
    assert status == 400
    assert "reserved_tags" in text


def test_the_other_tags_are_the_clients(result):
    assert result["post_one"] == 400
    assert (result["post_other_tag"], result["patch_other_tag"]) == (201, 200)


def test_a_conversation_that_claims_to_be_a_subagent_runs_nothing(result):
    assert not result["planner_wrote"]
    assert "modo plan" in result["planner"]
    assert not result["claimed_wrote"]
    assert "did not open" in result["claimed"]


def test_a_fork_needs_an_agent_that_may_be_primary(result):
    assert result["fork_eligible"] == 201
    status, text = result["fork_ineligible"]
    assert status == 403
    assert "agente_no_invocable" in text
    assert result["fork_unknown"] == 404


def test_the_listing_offers_the_agents_that_run(result):
    shipped = [["explore", True], ["general", True]]
    state = [["wild", False], ["writer", False]]
    assert result["listed"] == {
        "project": [shipped[0], shipped[1], ["local", False], *state],
        "state": [*shipped, *state],
        "no_builtin": state,
        "only_project": [["local", False]],
    }
