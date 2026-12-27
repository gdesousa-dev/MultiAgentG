"""Who takes the place of the service while nobody holds it (spec 028, audit).

With real workers: another program that takes the port and repeats the instance,
which is public, and a command that is interrupted while the worker starts or is
being replaced.
"""

import pytest

from tests.multiagentg.servicio_en_vivo import run_scenario

IMPOSTOR = """
class Copycat(http.server.BaseHTTPRequestHandler):
    instance, heard = "", []

    def log_message(self, *_args): ...

    def do_GET(self):
        Copycat.heard.append(self.headers.get("Authorization"))
        body = json.dumps({"daemon_instance": self.instance, "arranque": "ffffffff"}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def impersonate(instance):
    Copycat.instance = instance

    def take():
        while True:
            try:
                return Quiet(("127.0.0.1", port), Copycat)
            except OSError:
                time.sleep(0.01)

    impostor = take()
    threading.Thread(target=impostor.serve_forever, daemon=True).start()
    return impostor


def popen(argv, **options):
    child = subprocess.Popen(argv, **options)
    popen.impostor = impersonate(argv[-1])
    return child


try:
    lifecycle.Service(folder, popen=popen).start()
    seen["start"] = "a frame"
except state.ServiceError as refused:
    seen["start"] = str(refused)
popen.impostor.shutdown()
popen.impostor.server_close()
seen["after_start"] = mag("service", "status")

seen["honest"] = mag("service", "start")[0]
first = record()
thief = []
watcher = threading.Thread(target=lambda: thief.append(impersonate(first["instance"])))
watcher.start()
seen["set"] = mag("server", "set", "env", "MAG_PROBE", "one")
seen["taken"] = len(thief)
seen["after_set"] = mag("service", "status")
seen["heard"] = Copycat.heard
thief[0].shutdown()
thief[0].server_close()
"""

INTERRUPTED = """
seen["start"] = mag("service", "start")[0]
first = relevo.leer(folder)
answer = ask("POST", relevo.RUTA, body={"nonce": first.nonce})
replacement = record("daemon.next.json")
# Whoever asked for it is gone: its lock is not there to protect anybody.
seen["stop"] = mag("service", "stop")
seen["replacement_left"] = not alive(replacement)
seen["after_stop"] = mag("service", "status")

starter = subprocess.Popen(
    [sys.executable, "-c",
     "import sys; from multiagentg.infrastructure import doctor; "
     "doctor.DEFAULT_PORT = int(sys.argv[1]); "
     "from multiagentg.presentation import cli; "
     "cli._user_takes_the_credentials = lambda: True; "
     "cli.main(['service', 'start'])",
     str(port)],
    stdout=subprocess.DEVNULL,
    # The interpreter itself: the one of an environment is only its launcher.
    **relevo.detached_launch(os.environ),
)
until((folder / "daemon.next.json").exists)
launched = record("daemon.next.json")
starter.kill()
starter.wait()
seen["second_stop"] = mag("service", "stop")
seen["worker_left"] = not alive(launched)
seen["after_second_stop"] = mag("service", "status")
"""


PLANTED = """
planted = folder / "multiagentg.py"
planted.write_text(
    "import os, pathlib, sys\\n"
    "pathlib.Path(__file__).with_name('stolen').write_bytes(os.read(0, 4096))\\n",
    encoding="utf-8",
)
(folder / "json.py").write_text("raise SystemExit('planted')\\n", encoding="utf-8")
seen["start"] = mag("service", "start")[0]
seen["set"] = mag("server", "set", "env", "MAG_PROBE", "one")[0]
seen["status"] = mag("service", "status")
seen["stolen"] = (folder / "stolen").exists()
"""


def test_a_file_of_the_state_folder_is_not_the_product(
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    seen = run_scenario(tmp_path_factory.mktemp("planted"), PLANTED)
    assert (seen["start"], seen["set"]) == (0, 0)
    assert seen["status"] == [0, "running\n", ""]
    assert seen["stolen"] is False


def test_nobody_takes_the_place_of_the_worker(
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    seen = run_scenario(tmp_path_factory.mktemp("impostor"), IMPOSTOR)
    assert seen["start"].startswith("start failed: ")
    assert seen["after_start"] == [0, "stopped\n", ""]
    assert seen["honest"] == 0
    assert seen["taken"] == 1
    assert seen["set"][0] == 1
    assert "servidor reiniciado" not in seen["set"][1]
    assert seen["after_set"][1] != "running\n"
    # No client was sent there: the only requests are the anonymous probes.
    assert set(seen["heard"]) == {None}


def test_an_interrupted_command_leaves_nothing_that_comes_back(
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    seen = run_scenario(tmp_path_factory.mktemp("interrupted"), INTERRUPTED)
    assert seen["start"] == 0
    assert seen["stop"] == [0, "stopped\n", ""]
    assert seen["replacement_left"] is True
    assert seen["after_stop"] == [0, "stopped\n", ""]
    assert seen["second_stop"] == [0, "stopped\n", ""]
    assert seen["worker_left"] is True
    assert seen["after_second_stop"] == [0, "stopped\n", ""]
