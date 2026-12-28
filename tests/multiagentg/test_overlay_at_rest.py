"""No value of an agent's `request` overlay is written to disk, by any path.

An overlay may hold a credential. Two servers are run for real, one with a port of
its own (its agents call `/v1`) and one without (they call their brain), and each
value declared here is a marker that is looked for in every file of the state folder,
the server's own output included: after a conversation is created, after its turns,
after a restart and after it is continued. Only `agents.toml`, where the user wrote
it, may have it. The brain is a local HTTP server that repeats in its errors what it
was sent, as some providers do.
"""

import contextlib
import json
import os
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import ClassVar
from uuid import uuid4

import httpx
import pytest

from tests.multiagentg.plazos import PLAZO_PROCESO_S

ROOT = Path(__file__).resolve().parents[2]
TOKEN = "t" * 32
STEP_S = PLAZO_PROCESO_S

SERVER = r"""
import os
import sys
import threading
from pathlib import Path

import uvicorn

from multiagentg.infrastructure.agent_server import agent_server

data, port, routed, token = (
    Path(sys.argv[1]),
    int(sys.argv[2]),
    sys.argv[3] == "routed",
    sys.argv[4],
)
app = agent_server.create_app(
    auth_token=token,
    conversations_path=data / "conversations",
    workspace_path=data / "workspace",
    puerto_propio=port if routed else None,
)
server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port))


# Taken from fd 0, so that no process the server starts inherits it: on Windows a
# `git` that does, while a thread reads it, never gets past its start.
told = os.fdopen(os.dup(0), "rb")
os.dup2(os.open(os.devnull, os.O_RDONLY), 0)


def until_told():
    told.read()
    server.should_exit = True


threading.Thread(target=until_told, daemon=True).start()
server.run()
"""


def _text(message):
    content = message.get("content")
    if isinstance(content, list):
        return " ".join(str(p.get("text", "")) for p in content if isinstance(p, dict))
    return str(content or "")


def _read(path):
    """What the file holds, once the server lets go of it: Windows locks while it writes."""

    def content():
        try:
            return (path.read_bytes(),)
        except FileNotFoundError:
            return (b"",)
        except PermissionError:
            return None

    return _until(content, str(path))[0]


class _Brain(BaseHTTPRequestHandler):
    """It calls the tool the last message names, or fails repeating its credential."""

    #: What it was sent: its model, the two markers and the whole body.
    asked: ClassVar[list[tuple]]

    def log_message(self, format, *args):
        pass

    def _answer(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        messages = body["messages"]
        key, field = self.headers.get("X-Key"), body.get("marker")
        self.asked.append((body["model"], key, field, json.dumps(body)))
        last = max(i for i, m in enumerate(messages) if m["role"] == "user")
        said = _text(messages[last])
        results = [m for m in messages[last + 1 :] if m["role"] == "tool"]
        if "FAIL" in said and not results and "CALL " not in said:
            reason = f"wrong credential {key} {field}"
            self._answer(401, {"error": {"message": reason, "code": "401"}})
            return
        message, finish = {"role": "assistant", "content": "done"}, "stop"
        if not results and "CALL " in said:
            name, arguments = said.split("CALL ", 1)[1].split(" ", 1)
            # A background notice that lands meanwhile joins this same message.
            arguments = json.JSONDecoder().raw_decode(arguments)[0]
            arguments["security_risk"] = "LOW"
            tools = {t["function"]["name"]: t["function"] for t in body["tools"]}
            if "security_risk" not in tools[name]["parameters"]["properties"]:
                del arguments["security_risk"]
            function = {"name": name, "arguments": json.dumps(arguments)}
            calls = [{"id": "c1", "type": "function", "function": function}]
            message = {"role": "assistant", "content": None, "tool_calls": calls}
            finish = "tool_calls"
        self._answer(
            200,
            {
                "id": "x",
                "object": "chat.completion",
                "created": 0,
                "model": body["model"],
                "choices": [{"index": 0, "message": message, "finish_reason": finish}],
                "usage": {
                    "prompt_tokens": 1,
                    "completion_tokens": 1,
                    "total_tokens": 2,
                },
            },
        )


def _free_port():
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        return free.getsockname()[1]


def _until(condition, what):
    limit = time.monotonic() + STEP_S
    while time.monotonic() < limit:
        value = condition()
        if value:
            return value
        time.sleep(0.05)
    raise AssertionError(f"never happened: {what}")


class _Installation:
    """A state folder, its brain, and a server that is started and stopped on it."""

    def __init__(self, folder, kind):
        self.folder, self.kind = folder, kind
        self.home, self.data = folder / "home", folder / "data"
        self.work = folder / "work"
        for path in (self.home, self.data, self.work):
            path.mkdir()
        self.asked = []
        handler = type("Brain", (_Brain,), {"asked": self.asked})
        self.brain = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.brain.daemon_threads = True
        threading.Thread(target=self.brain.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.brain.server_address[1]}/v1"
        self.port = _free_port()
        self.starts = 0
        (self.home / "brains.toml").write_text(
            'default_profile = "first"\n' + self._profile("first") + self._profile("z"),
            encoding="utf-8",
        )
        self.select("boss")

    def _profile(self, name):
        return (
            f'[[profiles]]\nname = "{name}"\nkind = "local"\nband = "B"\n'
            f'base_url = "{self.url}"\nmodel = "{name}-model"\napi_key_env = ""\n'
        )

    def declare(self, values, brain="first"):
        """`values` is the marker of each agent; one without a marker is not there."""
        self.values = values
        modes = {"boss": "primary", "other": "primary", "aide": "subagent"}
        (self.home / "agents.toml").write_text(
            "".join(
                f'[[agents]]\nname = "{name}"\nbrain = "{brain}"\n'
                f'mode = "{modes[name]}"\npermission = "bypass"\n'
                f'[agents.request.headers]\nX-Key = "header-{value}"\n'
                f'[agents.request.body]\nmarker = "body-{value}"\n'
                for name, value in values.items()
            ),
            encoding="utf-8",
        )

    def select(self, name):
        (self.home / "prefs.toml").write_text(
            f'[agent]\ndefinition = "{name}"\n', encoding="utf-8"
        )

    @contextlib.contextmanager
    def running(self):
        env = dict(os.environ)
        env["PYTHONPATH"] = os.pathsep.join([str(ROOT / "src"), str(ROOT / "vendor")])
        env["OH_SECRET_KEY"] = "a-key-for-this-test-only"
        # The console log is cut in lines of this width, a marker in it too.
        env["COLUMNS"] = "500"
        for name in ("MULTIAGENTG_HOME", "HOME", "USERPROFILE"):
            env[name] = str(self.home)
        env.pop("OH_PERSISTENCE_DIR", None)
        self.starts += 1
        arguments = [str(self.data), str(self.port), self.kind, TOKEN]
        with (self.data / f"server-{self.starts}.log").open("wb") as output:
            process = subprocess.Popen(
                [sys.executable, "-c", SERVER, *arguments],
                cwd=self.data,
                env=env,
                stdin=subprocess.PIPE,
                stdout=output,
                stderr=subprocess.STDOUT,
            )
            try:
                with httpx.Client(
                    base_url=f"http://127.0.0.1:{self.port}",
                    headers={"X-Session-API-Key": TOKEN},
                    timeout=STEP_S,
                ) as self.client:
                    _until(lambda: self._answers(process), "the server")
                    yield self
            finally:
                # It ends when its input does.
                if process.stdin is not None:
                    process.stdin.close()
                try:
                    process.wait(timeout=STEP_S)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=STEP_S)

    def _answers(self, process):
        assert process.poll() is None, self.logs()
        with contextlib.suppress(httpx.TransportError):
            return self.client.get("/api/conversations/search").status_code == 200
        return False

    def logs(self):
        return "".join(
            path.read_text(encoding="utf-8", errors="replace")[-4000:]
            for path in self.data.glob("server-*.log")
        )

    # --- What is done with it ----------------------------------------------------

    def create(self, **llm):
        own = f"http://127.0.0.1:{self.port}/v1"
        routed = self.kind == "routed"
        body = {
            "agent": {
                "llm": {
                    "model": "openai/first" if routed else "openai/first-model",
                    "base_url": own if routed else self.url,
                    "api_key": TOKEN,
                    "usage_id": "agent",
                    "num_retries": 0,
                    **llm,
                },
                "tools": [{"name": "subagent"}, {"name": "task_tool_set"}],
            },
            "workspace": {"working_dir": str(self.work)},
            "autotitle": False,
        }
        created = self.client.post("/api/conversations", json=body)
        assert created.status_code == 201, created.text
        return created.json()["id"]

    def events(self, cid):
        """The last hundred events, in order."""
        page = "limit=100&sort_order=TIMESTAMP_DESC"
        url = f"/api/conversations/{cid}/events/search?{page}"
        return self.client.get(url).json()["items"][::-1]

    def say(self, cid, text):
        before = {event["id"] for event in self.events(cid)}
        sent = self.client.post(
            f"/api/conversations/{cid}/events",
            json={
                "role": "user",
                "content": [{"type": "text", "text": text}],
                "run": True,
            },
        )
        assert sent.status_code in (200, 201), sent.text

        def ended():
            info = self.client.get(f"/api/conversations/{cid}").json()
            fresh = [e for e in self.events(cid) if e["id"] not in before]
            spoke = any(
                e["source"] == "agent" or e["kind"] == "ConversationErrorEvent"
                for e in fresh
            )
            if info["execution_status"] in ("finished", "error", "stuck") and spoke:
                return fresh
            return None

        return json.dumps(_until(ended, text))

    def delegate(self, cid, prompt, tool="subagent", **extra):
        arguments = {"prompt": prompt, **extra}
        if tool == "subagent":
            arguments |= {"agent": "aide", "description": "d"}
        else:
            arguments["subagent_type"] = "aide"
        return self.say(cid, f"CALL {tool} " + json.dumps(arguments))

    def leaked(self):
        """The files with a marker in them, whoever wrote them."""
        found = []
        for path in self.folder.rglob("*"):
            if path.is_file() and path != self.home / "agents.toml":
                content = _read(path)
                found += [
                    f"{path.relative_to(self.folder)}: {part}-{name}"
                    for name in ("boss", "aide", "other")
                    for part in ("header", "body")
                    if f"{part}-SECRET-{name}".encode() in content
                ]
        return found

    def received(self):
        """What each brain model was sent since the last time this was asked."""
        asked = {(model, key, field) for model, key, field, _ in self.asked}
        self.asked.clear()
        return asked


def _secrets(*names, version=1):
    return {name: f"SECRET-{name}-{version}" for name in names}


def _sent(name, version=1, model="first-model"):
    value = f"SECRET-{name}-{version}"
    return (model, f"header-{value}", f"body-{value}")


@pytest.fixture(params=["routed", "direct"])
def place(request, tmp_path):
    installation = _Installation(tmp_path, request.param)
    installation.declare(_secrets("boss", "aide"))
    yield installation
    installation.brain.shutdown()
    installation.brain.server_close()


def _state_file(place, cid):
    return place.data / "conversations" / cid.replace("-", "") / "base_state.json"


def test_no_overlay_value_reaches_the_disk(place):
    with place.running():
        cid = place.create(log_completions=True)
        assert place.leaked() == []
        place.say(cid, "hello")
        place.delegate(cid, "hello", background=False)
        place.delegate(cid, "hello", background=True)
        place.delegate(cid, "hello", tool="task")
        # The background round ends when it ends: its notice says so.
        _until(
            lambda: any(
                e["kind"] == "MessageEvent" and e["source"] == "environment"
                for e in place.events(cid)
            ),
            "the notice",
        )
        assert place.received() == {_sent("boss"), _sent("aide")}
        assert place.leaked() == []

        # A provider that repeats the credential in its error.
        place.say(cid, "FAIL")
        place.delegate(cid, "FAIL", background=False)
        place.delegate(cid, "FAIL", tool="task")
        exported = place.client.get(f"/api/conversations/{cid}/export")
        assert exported.status_code == 200
        assert "SECRET-" not in exported.text
        forked = place.client.post(f"/api/conversations/{cid}/fork", json={})
        assert forked.status_code == 201, forked.text
        assert place.leaked() == []
        place.received()
    assert place.leaked() == []

    # The values are read again, so the ones in force now are the ones sent.
    place.declare(_secrets("boss", "aide", version=2))
    with place.running():
        assert place.leaked() == []
        place.say(cid, "hello again")
        assert place.received() == {_sent("boss", version=2)}
        place.delegate(cid, "hello", background=False)
        assert _sent("aide", version=2) in place.received()
        assert place.leaked() == []
    assert place.leaked() == []


def test_a_conversation_does_not_go_on_without_its_agent(place):
    with place.running():
        cid = place.create()
        place.say(cid, "hello")
        place.received()
    place.declare(_secrets("aide"))
    with place.running():
        assert "'boss'" in place.say(cid, "is anybody there")
        assert place.received() == set()

        # Declared again, but for another brain: its values are not for this one.
        place.declare(_secrets("boss", "aide", version=2), brain="z")
        assert "'boss'" in place.say(cid, "and now")
        assert place.received() == set()

        # As it was, it goes on.
        place.declare(_secrets("boss", "aide", version=3))
        place.say(cid, "back")
        assert place.received() == {_sent("boss", version=3)}
        assert place.leaked() == []


def _as_before(path, name, version):
    """Write a conversation as the versions that stored the values did."""
    value = f"SECRET-{name}-{version}"
    body = {"marker": f"body-{value}"}
    clear = {"extra_headers": {"X-Key": f"header-{value}"}, "litellm_extra_body": body}
    state = json.loads(path.read_text(encoding="utf-8"))
    state["agent"]["llm"] |= clear
    path.write_text(json.dumps(state), encoding="utf-8")
    said = f"wrong credential header-{value} body-{value}"
    log = {"kwargs": {**clear, "extra_body": body}, "error": {"message": said}}
    events = [
        {
            "kind": "ConversationStateUpdateEvent",
            "key": "agent",
            "value": {"llm": state["agent"]["llm"]},
        },
        {"kind": "ConversationErrorEvent", "code": "401", "detail": said},
        {
            "kind": "LLMCompletionLogEvent",
            "filename": "x.json",
            "log_data": json.dumps(log),
            "model_name": "m",
            "usage_id": "agent",
        },
    ]
    folder = path.parent / "events"
    last = sorted(folder.glob("event-*.json"))[-1]
    base = {"source": "environment", "parent_id": "", "timestamp": ""}
    base |= {n: v for n, v in json.loads(last.read_text("utf-8")).items() if n in base}
    for index, event in enumerate(events, int(last.name.split("-")[1]) + 1):
        event |= {**base, "id": str(uuid4()), "source": "environment"}
        name = f"event-{index:05d}-{event['id']}.json"
        (folder / name).write_text(json.dumps(event), encoding="utf-8")


def test_what_older_versions_stored_is_cleaned_when_it_is_opened(place):
    with place.running():
        cid, unknown = place.create(), place.create()
        place.delegate(cid, "hello", background=False)
        place.say(unknown, "hello")
    subagents = _state_file(place, cid).parent / "subagents"
    (child,) = subagents.glob("*/base_state.json")
    _as_before(_state_file(place, cid), "boss", 1)
    _as_before(child, "aide", 1)
    _as_before(_state_file(place, unknown), "boss", 0)
    # Four files of each of the three, and each has both values.
    assert len(place.leaked()) == 3 * 4 * 2
    place.received()

    with place.running():
        exported = place.client.get(f"/api/conversations/{cid}/export")
        assert exported.status_code == 200
        assert "SECRET-" not in exported.text
        # What is stored is what `boss` declares now: it is that agent's.
        place.say(cid, "hello")
        assert place.received() == {_sent("boss")}
        # This one no agent declares any more, so nobody can say whose it was.
        assert "no longer stored" in place.say(unknown, "hello")
        assert place.received() == set()
        assert place.leaked() == []
    assert place.leaked() == []


def test_a_reference_is_the_servers_to_write(place):
    place.declare(_secrets("boss", "aide", "other"))
    with place.running():
        cid = place.create()
        llm = json.loads(_state_file(place, cid).read_text(encoding="utf-8"))["agent"][
            "llm"
        ]
        body = json.loads(
            json.dumps(llm["litellm_extra_body"]).replace("boss", "other")
        )
        assert body != llm["litellm_extra_body"]
        forged = place.create(litellm_extra_body=body)
        place.say(forged, "hello")
        assert place.received() == {_sent("boss")}

        # A model somebody chooses for a conversation carries nobody's values.
        chosen = {
            "model": "openai/first-model",
            "base_url": place.url,
            "api_key": "k",
            "usage_id": "chosen",
            "extra_headers": {"X-Key": "mine"},
            "litellm_extra_body": body,
        }
        switched = place.client.post(
            f"/api/conversations/{cid}/switch_llm", json={"llm": chosen}
        )
        assert switched.status_code == 200, switched.text
        place.say(cid, "hello")
        assert place.received() == {("first-model", "mine", None)}
    with place.running():
        # What the user wrote in that model is theirs, and it is not taken away.
        place.say(cid, "hello")
        assert place.received() == {("first-model", "mine", None)}


def test_a_reference_takes_nothing_to_an_address_of_the_client(place):
    taken = []
    handler = type("Elsewhere", (_Brain,), {"asked": taken})
    elsewhere = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    elsewhere.daemon_threads = True
    threading.Thread(target=elsewhere.serve_forever, daemon=True).start()
    try:
        with place.running():
            cid = place.create()
            state = json.loads(_state_file(place, cid).read_text(encoding="utf-8"))
            copied = state["agent"]["llm"]["litellm_extra_body"]
            written = {
                "mag_request_overlay": {
                    "agent": "boss",
                    "brain": "first",
                    "invocation": "primary",
                    "cwd": "",
                }
            }
            for body in (copied, written):
                llm = {
                    "model": "openai/first-model",
                    "base_url": f"http://127.0.0.1:{elsewhere.server_address[1]}/v1",
                    "api_key": "k",
                    "num_retries": 0,
                    "litellm_extra_body": body,
                }
                checked = place.client.post(
                    "/api/profiles/taken/validate", json={"llm": llm}
                )
                assert checked.status_code == 200, checked.text
    finally:
        elsewhere.shutdown()
        elsewhere.server_close()
    assert [(key, field) for _, key, field, _ in taken] == [(None, None)] * 2
