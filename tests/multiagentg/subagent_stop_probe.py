"""A real server, a scripted brain and one scenario of stopping or ordering.

Run by `test_subagent_stop.py` in a process of its own:
`python -c <this file> <data> <limit> <scenario>`. It prints one `RESULT` line.
"""

import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from uuid import UUID

from fastapi.testclient import TestClient

from multiagentg.infrastructure.agent_server import agent_server, gate_ejecucion
from multiagentg.infrastructure.automatizaciones import politica

data = Path(sys.argv[1])
LIMIT = float(sys.argv[2])
SCENARIO = sys.argv[3]
home = Path(os.environ["MULTIAGENTG_HOME"])
work = data / "work"
work.mkdir(parents=True)
out = {}
#: The requests whose tool calls are not followed at once by their results.
broken = []
asked = []
gates = {name: threading.Event() for name in ("one", "two")}
held = {name: threading.Event() for name in gates}


def text_of(message):
    content = message.get("content")
    if isinstance(content, list):
        return " ".join(str(p.get("text", "")) for p in content if isinstance(p, dict))
    return str(content or "")


def in_order(messages):
    waiting = set()
    for message in messages:
        if message["role"] == "tool":
            waiting.discard(message["tool_call_id"])
        elif waiting:
            return False
        waiting |= {call["id"] for call in message.get("tool_calls") or []}
    return True


def hold(name):
    held[name].set()
    gates[name].wait(LIMIT)


def write(name):
    path = str(work / name)
    return ("file_editor", {"command": "create", "path": path, "file_text": "x"})


def child_call(said, done):
    # `STEPS g`: a file in each of three steps, the second model call held on `g`.
    # `READ n`: n different reads. `HOLD g`: held, then one file.
    # `WRITE f`: one file. `TWICE p`: two files, one in each step.
    word, _, rest = said.partition(" ")
    if word == "WRITE" and done == 0:
        return write(rest)
    if word == "TWICE" and done < 2:
        return write(f"{rest}{done + 1}")
    if word == "STEPS" and done < 3:
        if done == 1:
            hold(rest)
        return write(f"f{done + 1}")
    if word == "READ" and done < int(rest):
        return ("file_editor", {"command": "view", "path": str(work / f"r{done}")})
    if word == "HOLD" and done == 0:
        hold(rest)
        return write(f"held_{rest}")
    return None


class Brain(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        messages, model = body["messages"], body["model"]
        if not in_order(messages):
            broken.append([m["role"] for m in messages])
        users = [(i, text_of(m)) for i, m in enumerate(messages) if m["role"] == "user"]
        tools = {t["function"]["name"]: t["function"] for t in body.get("tools", [])}
        asked.append(model)
        call = None
        if model == "parent":
            last, said = users[-1]
            if not any(m["role"] == "tool" for m in messages[last + 1 :]):
                if "TASK " in said:
                    call = ("task", json.loads(said.split("TASK ", 1)[1]))
                elif "CALL " in said:
                    call = ("subagent", json.loads(said.split("CALL ", 1)[1]))
                elif said.startswith("WRITE "):
                    call = write(said.split(" ", 1)[1])
        elif users:
            done = sum(m["role"] == "tool" for m in messages)
            call = child_call(users[0][1], done)
        message = {"role": "assistant", "content": "done"}
        if call is not None:
            name, arguments = call
            properties = tools.get(name, {}).get("parameters", {}).get("properties", {})
            if "security_risk" in properties:
                arguments["security_risk"] = "LOW"
            function = {"name": name, "arguments": json.dumps(arguments)}
            calls = [{"id": f"c{len(asked)}", "type": "function", "function": function}]
            message = {"role": "assistant", "content": None, "tool_calls": calls}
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
                "usage": {
                    "prompt_tokens": 1,
                    "completion_tokens": 1,
                    "total_tokens": 2,
                },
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
AGENTS = {
    "boss": ("primary", "bypass"),
    "careful": ("primary", "preguntar"),
    "aide": ("subagent", "bypass"),
    "asker": ("subagent", "preguntar"),
    "writer": ("subagent", "preguntar"),
}
(home / "agents.toml").write_text(
    "".join(
        f'[[agents]]\nname = "{name}"\nbrain = "fake"\nmode = "{mode}"\n'
        f'permission = "{permission}"\ntools = ["file_editor"]\n'
        + (
            '[[agents.reglas]]\nherramienta = "edit"\npatron = "*"\n'
            'veredicto = "allow"\n'
            if name == "asker"
            else ""
        )
        for name, (mode, permission) in AGENTS.items()
    ),
    encoding="utf-8",
)


def select(name):
    (home / "prefs.toml").write_text(
        f'[agent]\ndefinition = "{name}"\n', encoding="utf-8"
    )


select("boss")
# A server a user reaches has a port of its own; here it is the scripted brain's,
# so a child's `/v1` is answered by it.
PORT = brain.server_address[1] if SCENARIO.startswith("user-") else None
server = agent_server.create_app(
    puerto_propio=PORT,
    auth_token="t" * 32,
    conversations_path=data / "conversations",
    workspace_path=data / "server-work",
)
SESSION = {"X-Session-API-Key": "t" * 32}


def until(condition, what):
    limit = time.monotonic() + LIMIT
    while time.monotonic() < limit:
        value = condition()
        if value:
            return value
        time.sleep(0.05)
    raise SystemExit(f"never happened: {what}")


def settle():
    # Until no model has been asked anything for a while.
    seen, since = len(asked), time.monotonic()
    while time.monotonic() - since < LIMIT / 20:
        time.sleep(0.1)
        if len(asked) != seen or any(
            t.name.startswith("mag-subagent-") for t in threading.enumerate()
        ):
            seen, since = len(asked), time.monotonic()


def conversation(**extra):
    body = {
        "agent": {
            "llm": {
                "model": "openai/parent",
                "base_url": URL,
                "api_key": "k",
                "usage_id": "agent",
            },
            "tools": [
                {"name": "subagent"},
                {"name": "task_tool_set"},
                {"name": "file_editor"},
            ],
        },
        "workspace": {"working_dir": str(work)},
        "autotitle": False,
        "security_analyzer": {"kind": "LLMSecurityAnalyzer"},
        **extra,
    }
    created = client.post("/api/conversations", headers=SESSION, json=body)
    assert created.status_code == 201, created.text
    return created.json()["id"]


def post(cid, path, **body):
    answer = client.post(f"/api/conversations/{cid}/{path}", headers=SESSION, json=body)
    assert answer.status_code in (200, 201), answer.text


def say(cid, text):
    content = [{"type": "text", "text": text}]
    post(cid, "events", role="user", content=content, run=True)


def call(cid, **arguments):
    arguments = {"agent": "aide", "description": "a task", **arguments}
    say(cid, "CALL " + json.dumps(arguments))


def events(cid):
    page = client.get(
        f"/api/conversations/{cid}/events/search?limit=100", headers=SESSION
    )
    return page.json()["items"]


def status(cid):
    answer = client.get(f"/api/conversations/{cid}", headers=SESSION)
    return answer.json()["execution_status"]


def notices(cid):
    return [
        json.loads(e["llm_message"]["content"][0]["text"])
        for e in events(cid)
        if e["kind"] == "MessageEvent" and e["source"] == "environment"
    ]


def observed(cid):
    return [e["observation"] for e in events(cid) if e["kind"] == "ObservationEvent"]


def files():
    return sorted(path.name for path in work.iterdir() if path.is_file())


def folder(cid):
    return data / "conversations" / cid.replace("-", "")


def later(seconds, action):
    timer = threading.Timer(seconds, action)
    timer.start()


def stop_background(how):
    cid = conversation()
    call(cid, prompt="STEPS one")
    assert held["one"].wait(LIMIT)
    until(lambda: status(cid) == "finished", "the parent's turn")
    post(cid, how)
    gates["one"].set()
    settle()
    out.update(files=files(), notices=notices(cid))


def stop_foreground(how):
    cid = conversation()
    call(cid, prompt="STEPS one", background=False)
    assert held["one"].wait(LIMIT)
    # `pause` answers when the parent's step ends, so the model is let go apart.
    later(1.0, gates["one"].set)
    post(cid, how)
    settle()
    out.update(files=files(), notices=notices(cid), observed=observed(cid))


def stop_task_child():
    cid = conversation()
    asked_for = {"subagent_type": "aide", "description": "d", "prompt": "STEPS one"}
    say(cid, "TASK " + json.dumps(asked_for))
    assert held["one"].wait(LIMIT)
    later(1.0, gates["one"].set)
    post(cid, "interrupt")
    settle()
    out.update(files=files())


def confirm(cid, accept):
    until(lambda: status(cid) == "waiting_for_confirmation", "the question")
    post(cid, "events/respond_to_confirmation", accept=accept)


def notice_while_confirming(accept):
    select("careful")
    cid = conversation()
    call(cid, prompt="HOLD two")
    confirm(cid, True)
    assert held["two"].wait(LIMIT)
    until(lambda: status(cid) == "finished", "the parent's turn")
    say(cid, "WRITE asked")
    until(lambda: status(cid) == "waiting_for_confirmation", "the question")
    gates["two"].set()
    settle()
    early = notices(cid)
    confirm(cid, accept)
    until(lambda: notices(cid), "the notice")
    until(lambda: status(cid) in ("finished", "idle"), "the end of the turn")
    say(cid, "anything else")
    until(lambda: status(cid) == "finished", "the next turn")
    settle()
    out.update(early=early, notices=notices(cid), files=files())


def limit_of_an_asking_child():
    cid = conversation(max_iterations=5)
    call(cid, agent="asker", prompt="READ 12", background=False)
    until(lambda: observed(cid), "the child's end")
    out.update(observed=observed(cid))


def follow_up_of_an_asking_child():
    cid = conversation()
    call(cid, agent="asker", prompt="HOLD one")
    assert held["one"].wait(LIMIT)
    until(lambda: status(cid) == "finished", "the parent's turn")
    sid = observed(cid)[0]["sessionID"]
    later(2.0, gates["one"].set)
    call(cid, agent="asker", prompt="and this", sessionID=sid)
    until(lambda: notices(cid), "the notice")
    settle()
    out.update(notices=notices(cid))


def pending():
    listed = client.get("/api/confirmaciones", headers=SESSION).json()["pendientes"]
    return [entry for entry in listed if entry["origen"] == "subagent"]


def answer(entry, approve):
    route = entry["confirmar" if approve else "denegar"]["ruta"]
    response = client.post(route, headers=SESSION)
    assert response.status_code == 200, response.text


def asked_to_user(cid, prompt, agent="writer", background=True):
    call(cid, agent=agent, prompt=prompt, background=background)
    [entry] = until(pending, "the question to the user")
    out.update(entry=entry, before=files(), parent_status=status(cid))
    return entry


def user_background():
    cid = conversation()
    entry = asked_to_user(cid, "WRITE made")
    until(lambda: status(cid) == "finished", "the parent's turn")
    out["parent_status"] = status(cid)
    answer(entry, True)
    until(lambda: notices(cid), "the notice")
    settle()
    out.update(files=files(), notices=notices(cid), pending=pending())


def user_foreground(approve):
    cid = conversation()
    answer(asked_to_user(cid, "WRITE made", background=False), approve)
    until(lambda: observed(cid), "the child's end")
    settle()
    out.update(files=files(), observed=observed(cid), pending=pending())


def user_twice():
    cid = conversation()
    first = asked_to_user(cid, "TWICE f", background=False)
    answer(first, True)
    [second] = until(
        lambda: [e for e in pending() if e["id"] != first["id"]], "the second"
    )
    answer(second, False)
    until(lambda: observed(cid), "the child's end")
    out.update(files=files())


def user_stops(how, background):
    cid = conversation()
    asked_to_user(cid, "WRITE made", background=background)
    if how == "delete":
        response = client.delete(f"/api/conversations/{cid}", headers=SESSION)
        assert response.status_code == 200, response.text
    else:
        post(cid, how)
    until(lambda: not pending(), "the question withdrawn")
    settle()
    out.update(files=files())


def user_follow_up():
    cid = conversation()
    entry = asked_to_user(cid, "WRITE made")
    until(lambda: status(cid) == "finished", "the parent's turn")
    sid = observed(cid)[0]["sessionID"]
    call(cid, agent="writer", prompt="and this", sessionID=sid)
    until(lambda: len(observed(cid)) == 2, "the follow-up's answer")
    out["follow_up"] = observed(cid)[1]
    answer(entry, True)
    until(lambda: notices(cid), "the notice")
    settle()
    out.update(files=files())


def user_task_tool():
    cid = conversation()
    asked_for = {"subagent_type": "writer", "description": "d", "prompt": "WRITE made"}
    say(cid, "TASK " + json.dumps(asked_for))
    [entry] = until(pending, "the question to the user")
    answer(entry, True)
    until(lambda: status(cid) == "finished", "the end of the turn")
    out.update(entry=entry, files=files())


def user_gate_fails():
    cid = conversation()
    asked_to_user(cid, "WRITE made", background=False)
    tray = gate_ejecucion.CONFIRMACIONES
    real = tray.veredicto

    def fail(key):
        tray.veredicto = real
        raise RuntimeError("the gate broke")

    tray.veredicto = fail
    until(lambda: observed(cid), "the child's end")
    sid = observed(cid)[0]["sessionID"]
    call(cid, agent="writer", prompt="go on", sessionID=sid, background=False)
    until(lambda: len(observed(cid)) == 2, "the follow-up's end")
    settle()
    out.update(files=files(), pending=pending())


def user_many():
    # As many waiting as would take every thread of the loop's default pool.
    waiting = min(32, (os.process_cpu_count() or 1) + 4) // 2 + 1
    for number in range(waiting):
        cid = conversation()
        call(cid, agent="writer", prompt=f"WRITE m{number}", background=False)
    until(lambda: len(pending()) == waiting, "every question")

    def another():
        say(conversation(), "hello")
        out["another_was_taken"] = True

    thread = threading.Thread(target=another, daemon=True)
    thread.start()
    thread.join(LIMIT)
    out.setdefault("another_was_taken", False)
    for entry in pending():
        answer(entry, True)
    until(lambda: len(files()) == waiting, "every child's file")
    out.update(waiting=waiting, files=files())


def user_unattended():
    politica.registrar_raiz_de_corridas(work)
    cid = conversation()
    call(cid, agent="writer", prompt="WRITE made", background=False)
    until(lambda: observed(cid), "the child's end")
    out.update(files=files(), pending=pending())


def eviction():
    cid = conversation()
    call(cid, prompt="HOLD one")
    assert held["one"].wait(LIMIT)
    until(lambda: status(cid) == "finished", "the parent's turn")
    service = server.state.conversation_service._event_services[UUID(cid)]
    out["while_working"] = service.is_idle_evictable()
    gates["one"].set()
    until(lambda: notices(cid), "the notice")
    settle()
    out["after"] = service.is_idle_evictable()


def delete(background, agent="aide"):
    cid = conversation()
    call(cid, agent=agent, prompt="STEPS one", background=background)
    assert held["one"].wait(LIMIT)
    # The child's model has not answered: the delete must not wait for it.
    later(LIMIT / 2, gates["one"].set)
    answer = client.delete(f"/api/conversations/{cid}", headers=SESSION)
    out.update(deleted=answer.status_code, model_still_held=not gates["one"].is_set())
    gates["one"].set()
    settle()
    out.update(files=files(), folder=folder(cid).exists())


SCENARIOS = {
    "interrupt-background": lambda: stop_background("interrupt"),
    "interrupt-foreground": lambda: stop_foreground("interrupt"),
    "interrupt-task": stop_task_child,
    "pause-foreground": lambda: stop_foreground("pause"),
    "delete-foreground": lambda: delete(False),
    "notice-accepted": lambda: notice_while_confirming(True),
    "notice-rejected": lambda: notice_while_confirming(False),
    "delete-background": lambda: delete(True),
    "delete-asking": lambda: delete(True, "asker"),
    "eviction": eviction,
    "user-background": user_background,
    "user-approves": lambda: user_foreground(True),
    "user-denies": lambda: user_foreground(False),
    "user-twice": user_twice,
    "user-interrupt-foreground": lambda: user_stops("interrupt", False),
    "user-interrupt-background": lambda: user_stops("interrupt", True),
    "user-pause-foreground": lambda: user_stops("pause", False),
    "user-delete-foreground": lambda: user_stops("delete", False),
    "user-follow-up": user_follow_up,
    "user-task": user_task_tool,
    "user-gate-fails": user_gate_fails,
    "user-many": user_many,
    "user-unattended": user_unattended,
    "limit-asking": limit_of_an_asking_child,
    "follow-up-asking": follow_up_of_an_asking_child,
}

BASE = "http://127.0.0.1" + (f":{PORT}" if PORT else "")
with TestClient(server, base_url=BASE, client=("127.0.0.1", 50000)) as client:
    SCENARIOS[SCENARIO]()
    for gate in gates.values():
        gate.set()
    out["broken"] = broken
    out["calls_of_children"] = sum(model != "parent" for model in asked)

brain.shutdown()
print("RESULT " + json.dumps(out), flush=True)
os._exit(0)
