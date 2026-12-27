"""What happens to the conversations when the server goes away (spec 028, audit).

With a real server and a real conversation whose model does not answer: the case
in which a server that has stopped serving is still a living process.
"""

import json

import pytest

from tests.multiagentg.servicio_en_vivo import run_scenario

STOPPED = """
token = credentials(mag("service", "start")[1])[0]
quiet = talk(token, "hello")
until(lambda: doing(token, quiet) == "finished")
held = busy(token)
seen["before"] = doing(token, held)
worker = record()
seen["stop"] = mag("service", "stop")
seen["forced_by_stop"] = list(forced)
seen["worker_left"] = not alive(worker)
seen["leases"] = [str(p.name) for p in folder.rglob("owner_lease.json")]
token = credentials(mag("service", "start")[1])[0]
# At once: whoever comes back opens the conversation they left.
seen["events"] = events(token, quiet), events(token, held)
seen["after"] = doing(token, held)
seen["again"] = ask("POST", f"/api/conversations/{quiet}/events", token, message("more"))[0]
until(lambda: doing(token, quiet) == "finished")
"""

KILLED = """
token = credentials(mag("service", "start")[1])[0]
held = busy(token)
worker = record()
really_kill(worker["pid"], system)
until(lambda: not alive(worker))
seen["leases"] = len(list(folder.rglob("owner_lease.json")))
token = credentials(mag("service", "start")[1])[0]
seen["events"] = events(token, held)
seen["after"] = doing(token, held)
"""

RELAYED = """
token = credentials(mag("service", "start")[1])[0]
held = busy(token)
first = record()
seen["set"] = mag("server", "set", "env", "MAG_PROBE", "one")
second = record()
seen["same_service"] = first["instance"] == second["instance"]
seen["another_process"] = first["start_identity"] != second["start_identity"]
seen["first_left"] = not alive(first)
seen["status"] = mag("service", "status")
seen["events"] = events(token, held)
seen["after"] = doing(token, held)
"""

FOREGROUND = """
token = "a-token-of-the-foreground"
child = foreground(token)
until(lambda: relevo.leer(folder) and relevo.responde(f"http://127.0.0.1:{port}/api/server_info"))
held = busy(token)
first = relevo.leer(folder)
seen["set"] = mag("server", "set", "env", "MAG_PROBE", "one")
second = relevo.leer(folder)
seen["another_process"] = first.arranque != second.arranque
seen["child_left"] = child.wait(LONG) is not None
seen["events"] = events(token, held)
seen["after"] = doing(token, held)
"""


@pytest.fixture(scope="module")
def stopped(tmp_path_factory: pytest.TempPathFactory) -> dict:
    return run_scenario(tmp_path_factory.mktemp("stopped"), STOPPED)


def test_stop_ends_the_server_in_order_during_a_model_call(stopped: dict) -> None:
    assert stopped["before"] == "running"
    assert stopped["stop"] == [0, "stopped\n", ""]
    assert stopped["forced_by_stop"] == []
    assert stopped["worker_left"] is True
    assert "Application shutdown complete" in stopped["log"]


def test_the_conversations_are_there_right_after_a_restart(stopped: dict) -> None:
    assert stopped["leases"] == []
    assert stopped["events"] == [200, 200]
    # The turn that was cut is not shown as if somebody were working on it.
    assert stopped["after"] != "running"
    assert stopped["again"] == 200


def test_the_conversations_are_there_right_after_a_crash(
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    seen = run_scenario(tmp_path_factory.mktemp("killed"), KILLED)
    assert seen["leases"] == 1
    assert seen["events"] == 200
    assert seen["after"] != "running"


def test_a_relay_during_a_model_call_leaves_the_service_serving(
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    seen = run_scenario(tmp_path_factory.mktemp("relayed"), RELAYED)
    assert seen["set"][0] == 0, seen["set"]
    assert "servidor reiniciado" in seen["set"][1]
    assert seen["same_service"] is True
    assert seen["another_process"] is True
    assert seen["first_left"] is True
    assert seen["status"] == [0, "running\n", ""]
    assert seen["events"] == 200
    assert seen["after"] != "running"
    assert "Traceback" not in json.dumps(seen["set"])


def test_a_relay_during_a_model_call_leaves_the_foreground_server_serving(
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    seen = run_scenario(tmp_path_factory.mktemp("foreground"), FOREGROUND)
    assert seen["set"][0] == 0, seen["set"]
    assert "servidor reiniciado" in seen["set"][1]
    assert seen["another_process"] is True
    assert seen["child_left"] is True
    assert seen["events"] == 200
    assert seen["after"] != "running"
