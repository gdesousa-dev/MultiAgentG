"""Who may let a read made for the model reach a private address, and what an
entry of that list opens.

The list is the user's: the `[web]` section of the `prefs.toml` of the state
folder. A project, whatever else it may configure, cannot declare it; the
machine's administrator can only take away from it.
"""

import ipaddress
import logging

import pytest

from multiagentg.application.command_gate import Accion, decidir_herramienta
from multiagentg.domain.private_destinations import (
    KEY,
    MAX_ENTRIES,
    NOTHING,
    PrivateDestinations,
    PrivateDestinationsError,
)
from multiagentg.domain.risk import SecurityRisk
from multiagentg.infrastructure import managed_config
from multiagentg.infrastructure.agent_server import (
    gate_ejecucion,
    mag_api,
    web_destinations,
)
from multiagentg.infrastructure.managed_config import ManagedConfigError

LOOPBACK = ipaddress.ip_network("127.0.0.0/8")
LINK_LOCAL = ipaddress.ip_network("169.254.0.0/16")
LAN = ipaddress.ip_address("192.168.1.20")


def allowed(*entries: str) -> PrivateDestinations:
    return PrivateDestinations.from_dict({KEY: list(entries)})


# --- What an entry opens -------------------------------------------------------


def test_nothing_is_allowed_unless_it_is_written():
    assert not NOTHING.allows(LAN, "nas.test")
    assert PrivateDestinations.from_dict({}) == NOTHING
    assert allowed() == NOTHING


def test_an_address_opens_itself_and_a_network_its_addresses():
    assert allowed("192.168.1.20").allows(LAN)
    assert not allowed("192.168.1.21").allows(LAN)
    assert allowed("192.168.1.0/24").allows(LAN)
    assert not allowed("10.0.0.0/8").allows(LAN)
    unique_local = ipaddress.ip_address("fd12::5")
    assert allowed("fd12::/16").allows(unique_local)
    assert not allowed("192.168.1.0/24").allows(unique_local)


@pytest.mark.parametrize("asked", ["nas.test", "NAS.Test", "nas.test."])
def test_a_name_opens_the_private_addresses_of_that_name_only(asked):
    mine = allowed("Nas.Test")
    assert mine.allows(LAN, asked)
    assert not mine.allows(LAN, "otro.nas.test")
    assert not mine.allows(LAN, "nas.test.example")
    assert not mine.allows(LAN)


def test_an_international_name_is_the_same_in_both_forms():
    assert allowed("ñas.test").allows(LAN, "xn--as-yja.test")
    assert allowed("xn--as-yja.test").allows(LAN, "ÑAS.test")


def test_a_name_or_a_wide_network_does_not_open_this_machine_or_the_metadata():
    """Whoever answers for the name could point it there."""
    this_machine = ipaddress.ip_address("127.0.0.1")
    metadata = ipaddress.ip_address("169.254.169.254")
    for mine in (allowed("nas.test"), allowed("0.0.0.0/0")):
        assert not mine.allows(this_machine, "nas.test", sensitive=LOOPBACK)
        assert not mine.allows(metadata, "nas.test", sensitive=LINK_LOCAL)
    assert allowed("0.0.0.0/0").allows(LAN)


def test_this_machine_and_the_metadata_open_by_their_own_address():
    this_machine = ipaddress.ip_address("127.0.0.1")
    metadata = ipaddress.ip_address("169.254.169.254")
    for entry in ("127.0.0.1", "127.0.0.0/8", "localhost", "LOCALHOST."):
        assert allowed(entry).allows(this_machine, sensitive=LOOPBACK), entry
    assert allowed("169.254.169.254").allows(metadata, sensitive=LINK_LOCAL)
    assert allowed("169.254.0.0/16").allows(metadata, sensitive=LINK_LOCAL)
    assert allowed("localhost").allows(
        ipaddress.ip_address("::1"), sensitive=ipaddress.ip_network("::1/128")
    )


@pytest.mark.parametrize(
    "entry",
    [
        "http://192.168.1.20",
        "nas.test:8080",
        "nas.test/docs",
        "*.nas.test",
        "10.8.0.5/24",
        "user@nas.test",
        "nas test",
        "0x7f000001",
        "2130706433",
        "127.1",
        "::ffff:10.0.0.1",
        "",
        "   ",
        "a" * 64 + ".test",
        7,
        None,
    ],
)
def test_an_entry_that_is_not_a_host_an_address_or_a_network_is_refused(entry):
    with pytest.raises(PrivateDestinationsError, match=r"web\.private_destinations"):
        PrivateDestinations.from_dict({KEY: ["192.168.1.20", entry]})


def test_the_section_has_one_key_and_it_is_a_list():
    with pytest.raises(PrivateDestinationsError, match="must be a list"):
        PrivateDestinations.from_dict({KEY: "192.168.1.20"})
    with pytest.raises(PrivateDestinationsError, match=r"unknown key: web\.hosts"):
        PrivateDestinations.from_dict({"hosts": []})
    with pytest.raises(PrivateDestinationsError, match="more than"):
        allowed(*["192.168.1.20"] * (MAX_ENTRIES + 1))


def test_a_cap_takes_away_and_never_adds():
    mine = allowed("192.168.1.20", "nas.test")
    assert mine.capped_by(allowed("192.168.0.0/16")).allows(LAN)
    assert not mine.capped_by(allowed()).allows(LAN)
    assert not mine.capped_by(allowed("10.0.0.0/8")).allows(LAN, "nas.test")
    assert not allowed().capped_by(allowed("192.168.0.0/16")).allows(LAN)


# --- Whose list it is ----------------------------------------------------------


@pytest.fixture
def folders(tmp_path, monkeypatch):
    """The state, project and system folders of a machine of the test."""
    made = {name: tmp_path / name for name in ("state", "project", "system")}
    for folder in made.values():
        folder.mkdir()
    (made["project"] / ".mag").mkdir()
    monkeypatch.setenv("MULTIAGENTG_HOME", str(made["state"]))
    monkeypatch.setattr(
        managed_config, "current_system_directory", lambda: made["system"]
    )
    # A conversation runs inside the project: that must not make it a source.
    monkeypatch.chdir(made["project"])
    return made


def section(*entries: str) -> str:
    listed = ", ".join(f'"{entry}"' for entry in entries)
    return f"[web]\n{KEY} = [{listed}]\n"


def test_the_users_own_file_allows(folders):
    assert web_destinations.of_the_user() == NOTHING
    (folders["state"] / "prefs.toml").write_text(
        section("192.168.1.20"), encoding="utf-8"
    )
    assert web_destinations.of_the_user().allows(LAN)


def test_a_project_cannot_allow_and_declaring_it_is_refused(folders):
    (folders["project"] / ".mag" / "prefs.toml").write_text(
        section("192.168.1.20"), encoding="utf-8"
    )
    cwd = str(folders["project"])
    assert web_destinations.of_the_user() == NOTHING
    with pytest.raises(mag_api.MagApiError, match=r"\[web\].*only the user"):
        mag_api.leer_prefs(cwd)
    assert "[web]" in str(gate_ejecucion.leer_contexto(cwd))


def test_the_administrator_only_takes_away(folders):
    system = folders["system"] / "prefs.toml"
    system.write_text(section("192.168.0.0/16"), encoding="utf-8")
    assert not web_destinations.of_the_user().allows(LAN)

    (folders["state"] / "prefs.toml").write_text(
        section("192.168.1.20", "10.0.0.5"), encoding="utf-8"
    )
    assert web_destinations.of_the_user().allows(LAN)
    assert not web_destinations.of_the_user().allows(ipaddress.ip_address("10.0.0.5"))

    system.write_text(section(), encoding="utf-8")
    assert not web_destinations.of_the_user().allows(LAN)


@pytest.mark.parametrize(
    "text",
    [
        '[web]\nprivate_destinations = "192.168.1.20"\n',
        '[web]\nprivate_destinations = ["192.168.1.20", "http://nas"]\n',
        '[web]\nprivate_destinations = ["192.168.1.20"]\nother = 1\n',
        'web = "192.168.1.20"\n',
        "[web\n",
    ],
)
def test_a_list_that_cannot_be_honoured_allows_nothing_and_says_so(
    folders, caplog, text
):
    (folders["state"] / "prefs.toml").write_text(text, encoding="utf-8")
    with caplog.at_level(logging.WARNING):
        assert web_destinations.of_the_user() == NOTHING
    assert caplog.records


def test_a_system_file_that_cannot_be_honoured_allows_nothing(folders, caplog):
    (folders["state"] / "prefs.toml").write_text(
        section("192.168.1.20"), encoding="utf-8"
    )
    (folders["system"] / "prefs.toml").write_text(
        section("http://nas"), encoding="utf-8"
    )
    with caplog.at_level(logging.WARNING):
        assert web_destinations.of_the_user() == NOTHING
    _, reason = mag_api.revisar_fuente_de_sistema("prefs.toml")
    assert "[web]" in reason

    (folders["system"] / "prefs.toml").write_text(
        "[web]\nhosts = []\n", encoding="utf-8"
    )
    with pytest.raises(ManagedConfigError, match=r"web\.hosts"):
        mag_api.leer_prefs()
    assert web_destinations.of_the_user() == NOTHING


def test_the_api_does_not_write_the_list(folders):
    with pytest.raises(mag_api.MagApiError, match="web"):
        mag_api.guardar_prefs({"web": {KEY: ["192.168.1.20"]}})
    assert not (folders["state"] / "prefs.toml").exists()


@pytest.mark.parametrize("name", ["prefs.toml", "agente/settings.json", "elsewhere"])
def test_the_model_cannot_touch_the_files_that_allow(folders, monkeypatch, name):
    """In any mode: with the first the model would open the user's network, and
    with the others it would declare an MCP server as if the user had."""
    (folders["state"] / "prefs.toml").write_text(
        '[agent]\nmode = "build"\npermission = "bypass"\n', encoding="utf-8"
    )
    monkeypatch.delenv("OH_PERSISTENCE_DIR", raising=False)
    target = folders["state"] / name
    if name == "elsewhere":
        monkeypatch.setenv("OH_PERSISTENCE_DIR", str(folders["state"].parent / name))
        target = folders["state"].parent / name / "settings.json"
    cwd = str(folders["project"])
    for command in ("cat {}", "echo x > {}", "echo x >> {}"):
        with pytest.raises(gate_ejecucion.EjecucionNoAutorizada) as error:
            gate_ejecucion.autorizar_comando(command.format(target.as_posix()), cwd)
        assert "protegida" in error.value.detalle["motivo"], command
    for tool in ("read", "edit"):
        decision = decidir_herramienta(
            solo_lectura=tool == "read",
            riesgo=SecurityRisk.LOW,
            contexto=gate_ejecucion.leer_contexto(cwd),
            recurso=(tool, str(target)),
            cwd=cwd,
        )
        assert decision.accion is Accion.DENEGAR, (tool, decision.motivo)
        assert "protegida" in decision.motivo


@pytest.mark.parametrize("value", ["~/own-store", "relative-store"])
def test_the_settings_of_the_store_are_protected_where_the_store_writes_them(
    folders, monkeypatch, value
):
    """The store expands `~` and anchors a relative value to the folder the
    process started in, not to the one it is in now."""
    from multiagentg.infrastructure.agent_server.headless import _vendor_on_path

    _vendor_on_path()
    from openhands.sdk.utils import path as sdk_path

    (folders["state"] / "prefs.toml").write_text(
        '[agent]\nmode = "build"\npermission = "bypass"\n', encoding="utf-8"
    )
    home = folders["state"].parent / "home"
    anchor = folders["state"].parent / "anchor"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setattr(sdk_path, "_INITIAL_CWD", anchor)
    monkeypatch.setenv("OH_PERSISTENCE_DIR", value)
    base = home if value.startswith("~") else anchor
    target = base / value.removeprefix("~/") / "settings.json"
    with pytest.raises(gate_ejecucion.EjecucionNoAutorizada) as error:
        gate_ejecucion.autorizar_comando(
            f"echo x > {target.as_posix()}", str(folders["project"])
        )
    assert "protegida" in error.value.detalle["motivo"]


@pytest.mark.parametrize(
    "command",
    [
        "mag mcp add x --url https://example.com/mcp",
        "mag mcp remove x",
        "mag mcp auth x",
        "mag mcp logout x",
        "mag mcp --state-dir somewhere add x",
        "mag.exe mcp remove x",
        "uv run mag mcp add x",
        "bash -c 'mag mcp add x'",
        "python -m multiagentg.presentation.cli mcp add x",
        "py -3.14 -m multiagentg.presentation.cli mcp logout x",
    ],
)
def test_the_model_cannot_change_the_users_mcp_servers(folders, command):
    (folders["state"] / "prefs.toml").write_text(
        '[agent]\nmode = "build"\npermission = "bypass"\n', encoding="utf-8"
    )
    with pytest.raises(gate_ejecucion.EjecucionNoAutorizada) as error:
        gate_ejecucion.autorizar_comando(command, str(folders["project"]))
    assert "MCP" in error.value.detalle["motivo"]


@pytest.mark.parametrize(
    "command",
    ["mag mcp list", "git commit -m 'mag mcp add'", "mag doctor", "npm run mcp add"],
)
def test_reading_the_mcp_servers_is_not_refused(folders, command):
    (folders["state"] / "prefs.toml").write_text(
        '[agent]\nmode = "build"\npermission = "bypass"\n', encoding="utf-8"
    )
    gate_ejecucion.autorizar_comando(command, str(folders["project"]))


@pytest.mark.parametrize(
    "command",
    [
        "mag service start",
        "mag service restart",
        "mag.exe service start",
        "uv run mag service restart",
        "bash -c 'mag service start'",
        "python -m multiagentg.presentation.cli service start",
        "py -3.14 -m multiagentg.presentation.cli service restart",
    ],
)
def test_the_model_cannot_start_the_users_service(folders, command):
    (folders["state"] / "prefs.toml").write_text(
        '[agent]\nmode = "build"\npermission = "bypass"\n', encoding="utf-8"
    )
    with pytest.raises(gate_ejecucion.EjecucionNoAutorizada) as error:
        gate_ejecucion.autorizar_comando(command, str(folders["project"]))
    assert "service" in error.value.detalle["motivo"]


@pytest.mark.parametrize(
    "command",
    ["mag service status", "mag service stop", "npm run service start"],
)
def test_the_other_service_commands_are_not_refused(folders, command):
    (folders["state"] / "prefs.toml").write_text(
        '[agent]\nmode = "build"\npermission = "bypass"\n', encoding="utf-8"
    )
    gate_ejecucion.autorizar_comando(command, str(folders["project"]))


@pytest.mark.parametrize(
    "command",
    [
        "mag pair",
        "mag.exe pair --ttl 5",
        "uv run mag pair",
        "bash -c 'mag pair'",
        "python -m multiagentg.presentation.cli pair",
        "mag claves crear --name laptop",
        "mag.exe claves crear --name laptop",
        "bash -c 'mag claves crear'",
        "mag server",
        "mag server --port 9000",
        "uv run mag server set env X 1",
        "py -3.14 -m multiagentg.presentation.cli server",
    ],
)
def test_the_model_cannot_obtain_credentials_from_the_product(folders, command):
    """P-132: `pair`, `claves crear` and `server` hand out credentials."""
    (folders["state"] / "prefs.toml").write_text(
        '[agent]\nmode = "build"\npermission = "bypass"\n', encoding="utf-8"
    )
    with pytest.raises(gate_ejecucion.EjecucionNoAutorizada) as error:
        gate_ejecucion.autorizar_comando(command, str(folders["project"]))
    assert "credentials" in error.value.detalle["motivo"]


@pytest.mark.parametrize(
    "command",
    [
        "mag claves list",
        "mag claves revocar otra",
        "mag doctor",
        'mag run "the server is down"',
        "mag run pair",
        "npm run server",
    ],
)
def test_other_product_commands_are_not_refused(folders, command):
    (folders["state"] / "prefs.toml").write_text(
        '[agent]\nmode = "build"\npermission = "bypass"\n', encoding="utf-8"
    )
    gate_ejecucion.autorizar_comando(command, str(folders["project"]))
