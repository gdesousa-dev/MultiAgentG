"""The system layer of the configuration, over the state and project layers.

The system directory is the machine administrator's. These tests never write a
machine directory: `managed_config.current_system_directory` is replaced by a
folder of the test, and the path rules are tested as pure functions of a
platform and an environment, so every platform branch runs on every platform.
"""

import importlib
import json
import logging
import re
from pathlib import Path, PurePosixPath, PureWindowsPath

import pytest

from multiagentg.domain import config
from multiagentg.domain.agent_def import AgentDefinitionError
from multiagentg.domain.risk.modes import AgentMode, PermissionMode
from multiagentg.infrastructure import managed_config
from multiagentg.infrastructure.agent_server import (
    codemode_body,
    entorno_servidor,
    gate_ejecucion,
    headless,
    imagegen_body,
    mag_api,
    media_limits,
    presupuesto,
    runtime_settings,
    websearch_route,
)
from multiagentg.infrastructure.managed_config import ManagedConfigError
from multiagentg.presentation import cli, tui

BRAINS = """\
default_profile = "falso"

[[profiles]]
name = "falso"
kind = "local"
band = "B"
base_url = "http://127.0.0.1:9/v1"
model = "modelo-falso"
api_key_env = ""

[[profiles]]
name = "otro"
kind = "local"
band = "B"
base_url = "http://127.0.0.1:9/v1"
model = "modelo-falso"
api_key_env = ""
"""


class Layers:
    """The three folders a read merges, written by name."""

    def __init__(self, tmp_path: Path) -> None:
        self.state = tmp_path / "state"
        self.project = tmp_path / "project"
        # Spaces and a non-ASCII letter: paths with them are ordinary ones.
        self.system = tmp_path / "system dir \u00f1"
        for folder in (self.state, self.project, self.system):
            folder.mkdir()

    @property
    def cwd(self) -> str:
        return str(self.project)

    def write_state(self, name: str, text: str) -> Path:
        return _write(self.state / name, text)

    def write_project(self, name: str, text: str) -> Path:
        return _write(self.project / mag_api.CARPETA_MAG / name, text)

    def write_system(self, name: str, text: str) -> Path:
        return _write(self.system / name, text)


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


@pytest.fixture
def layers(tmp_path, monkeypatch) -> Layers:
    made = Layers(tmp_path)
    monkeypatch.setenv("MULTIAGENTG_HOME", str(made.state))
    monkeypatch.setattr(managed_config, "current_system_directory", lambda: made.system)
    mag_api._AVISADOS.clear()
    made.write_state("brains.toml", BRAINS)
    return made


def rule(tool: str, pattern: str, verdict: str) -> str:
    return (
        f'[[reglas]]\nherramienta = "{tool}"\npatron = "{pattern}"\n'
        f'veredicto = "{verdict}"\n'
    )


def agent(name: str, extra: str = "") -> str:
    """One `[[agents]]` table with only what `extra` declares: an override."""
    return f'[[agents]]\nname = "{name}"\n{extra}'


def declared(name: str, extra: str = "", brain: str = "falso") -> str:
    """One complete agent: brain, mode and permission, plus `extra`."""
    return agent(
        name, f'brain = "{brain}"\nmode = "build"\npermission = "preguntar"\n{extra}'
    )


# --- Paths --------------------------------------------------------------------


def test_the_system_directory_of_each_platform():
    environ = {"PROGRAMDATA": "C:\\Program Data \u00f1"}

    assert managed_config.system_directory("win32", environ) == PureWindowsPath(
        "C:\\Program Data \u00f1\\multiagentg"
    )
    assert managed_config.system_directory("linux", {}) == PurePosixPath(
        "/etc/multiagentg"
    )
    assert managed_config.system_directory("freebsd14", {}) == PurePosixPath(
        "/etc/multiagentg"
    )
    assert managed_config.system_directory("darwin", {}) == PurePosixPath(
        "/Library/Application Support/multiagentg"
    )


@pytest.mark.parametrize("environ", [{}, {"PROGRAMDATA": ""}])
def test_windows_without_program_data_is_refused(environ):
    with pytest.raises(ManagedConfigError, match="ProgramData"):
        managed_config.system_directory("win32", environ)


def test_the_managed_error_is_not_swallowed_by_the_value_error_fallbacks():
    """Readers degrade on `ValueError`/`MagApiError`: this is neither."""
    assert not issubclass(ManagedConfigError, ValueError)
    assert not issubclass(ManagedConfigError, mag_api.MagApiError)


# --- prefs --------------------------------------------------------------------


def test_without_a_system_file_the_read_is_what_it_was(layers):
    layers.write_state("prefs.toml", '[appearance]\ntheme = "light"\n')

    assert mag_api.leer_prefs(layers.cwd)["appearance"]["theme"] == "light"


def test_the_system_layer_wins_per_declared_key(layers):
    layers.write_state(
        "prefs.toml", '[appearance]\ntheme = "light"\n[general]\ntabs = "vertical"\n'
    )
    layers.write_project(
        "prefs.toml", '[appearance]\ntheme = "auto"\n[general]\nfollow_up = "queue"\n'
    )
    layers.write_system("prefs.toml", '[appearance]\ntheme = "dark"\n')

    merged = mag_api.leer_prefs(layers.cwd)

    assert merged["appearance"]["theme"] == "dark"
    assert merged["general"]["tabs"] == "vertical"
    assert merged["general"]["follow_up"] == "queue"
    assert mag_api.leer_prefs()["appearance"]["theme"] == "dark"


def test_the_jsonc_twin_is_read_when_there_is_no_toml(layers):
    layers.write_system(
        "prefs.jsonc", '{ "appearance": { "theme": "auto" }, /* admin */ }'
    )

    assert mag_api.leer_prefs()["appearance"]["theme"] == "auto"

    layers.write_system("prefs.toml", '[appearance]\ntheme = "light"\n')
    assert mag_api.leer_prefs()["appearance"]["theme"] == "light"


def test_the_external_sections_are_known_and_left_to_their_readers(layers):
    layers.write_system(
        "prefs.toml",
        "[presupuesto]\nmonthly_user = 5\n[websearch]\nenabled = false\n"
        "[code_mode]\n[image_gen]\n[server]\n",
    )

    merged = mag_api.leer_prefs()

    assert set(merged) == set(mag_api.PREFS_DEFECTO)


@pytest.mark.parametrize(
    "text",
    [
        "[invented]\nkey = 1\n",
        "[appearance]\nunknown = 1\n",
        '[appearance]\ntheme = "turbo"\n',
        "appearance = 1\n",
        "presupuesto = 1\n",
        "[appearance\n",
        '[server.env]\nAPI_KEY = "sk-ant-api03-' + "a" * 95 + '"\n',
    ],
)
def test_an_invalid_system_prefs_document_fails_closed(layers, text):
    layers.write_system("prefs.toml", text)

    with pytest.raises(ManagedConfigError, match=r"prefs\.toml"):
        mag_api.leer_prefs()


@pytest.mark.parametrize(
    "name", ["prefs.toml", "hooks.toml", "permisos.toml", "agents.toml"]
)
def test_an_unreadable_system_file_fails_closed_in_every_family(layers, name):
    # A directory where the file should be is present and cannot be read, on
    # every platform and without changing any permission.
    (layers.system / name).mkdir()
    layers.write_state(name, "")

    with pytest.raises(ManagedConfigError, match=re.escape(name)):
        _read_of(name)


@pytest.mark.parametrize(
    "name", ["prefs.toml", "hooks.toml", "permisos.toml", "agents.toml"]
)
def test_a_permission_error_fails_closed_in_every_family(layers, name, monkeypatch):
    denied = layers.write_system(name, "")
    real = Path.read_text

    def read_text(self, *args, **kwargs):
        if self == denied:
            raise PermissionError(13, "Permission denied")
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read_text)

    with pytest.raises(ManagedConfigError, match="Permission denied"):
        _read_of(name)


@pytest.mark.parametrize(
    "name", ["prefs.toml", "hooks.toml", "permisos.toml", "agents.toml"]
)
@pytest.mark.parametrize("content", [b"not = = toml\n", b"\xff\xfe\x00bad"])
def test_a_corrupt_system_file_fails_closed_in_every_family(layers, name, content):
    (layers.system / name).write_bytes(content)

    with pytest.raises(ManagedConfigError, match=re.escape(name)):
        _read_of(name)


def _read_of(name: str):
    return {
        "prefs.toml": mag_api.leer_prefs,
        "hooks.toml": mag_api.leer_hooks,
        "permisos.toml": mag_api.leer_permisos,
        "agents.toml": mag_api.leer_agentes,
    }[name]()


# --- Substitution and secrets -------------------------------------------------


def test_references_of_the_system_layer_resolve_in_the_system_folder(
    layers, monkeypatch
):
    monkeypatch.setenv("MAG_TEST_THEME", "light")
    layers.write_system("combo.txt", "ctrl+shift+j\n")
    layers.write_system(
        "prefs.toml",
        '[appearance]\ntheme = "{env:MAG_TEST_THEME}"\n'
        '[shortcuts]\ncommand_menu = "{file:combo.txt}"\n',
    )

    merged = mag_api.leer_prefs()

    assert merged["appearance"]["theme"] == "light"
    assert merged["shortcuts"]["command_menu"] == "ctrl+shift+j"


@pytest.mark.parametrize(
    "value",
    ["{env:MAG_TEST_NOT_THERE}", "{file:missing.txt}", "{file:.}"],
)
def test_a_reference_that_cannot_be_resolved_fails_closed(layers, monkeypatch, value):
    monkeypatch.delenv("MAG_TEST_NOT_THERE", raising=False)
    layers.write_state("prefs.toml", '[terminal]\nshell = "state-shell"\n')
    layers.write_system("prefs.toml", f'[terminal]\nshell = "{value}"\n')

    with pytest.raises(ManagedConfigError, match=r"terminal\.shell"):
        mag_api.leer_prefs()


def test_a_resolved_value_never_reaches_a_reason_or_a_log(layers, monkeypatch, caplog):
    monkeypatch.setenv("MAG_TEST_SENTINEL", "sentinel-not-a-secret")
    layers.write_system(
        "prefs.toml", '[appearance]\ntheme = "{env:MAG_TEST_SENTINEL}"\n'
    )
    caplog.set_level(logging.DEBUG)

    with pytest.raises(ManagedConfigError) as refused:
        mag_api.leer_prefs()

    assert "sentinel-not-a-secret" not in str(refused.value)
    assert "sentinel-not-a-secret" not in caplog.text


def test_only_schema_marked_prefs_take_a_reference(layers):
    layers.write_system("prefs.toml", '[notifications]\nenabled = "{env:PATH}"\n')

    with pytest.raises(ManagedConfigError, match=r"notifications\.enabled"):
        mag_api.leer_prefs()


def test_the_other_system_files_keep_their_strings_literal(layers):
    layers.write_system("permisos.toml", rule("bash", "{env:HOME}", "deny"))

    assert mag_api.leer_permisos()[0]["patron"] == "{env:HOME}"


@pytest.mark.parametrize(
    "name", ["prefs.toml", "hooks.toml", "permisos.toml", "agents.toml"]
)
def test_a_raw_credential_in_a_system_file_is_refused_without_echo(layers, name):
    secret = "sk-ant-api03-" + "b" * 95
    text = {
        "prefs.toml": f'[terminal]\nshell = "{secret}"\n',
        "hooks.toml": f'pre_tool = "{secret}"\n',
        "permisos.toml": rule("bash", secret, "deny"),
        "agents.toml": declared("a", f'color = "{secret}"\n'),
    }[name]
    layers.write_system(name, text)

    with pytest.raises(ManagedConfigError) as refused:
        _read_of(name)

    assert secret not in str(refused.value)


# --- hooks --------------------------------------------------------------------


def _modes(cwd=None) -> dict[str, str]:
    return {hook["name"]: hook["mode"] for hook in mag_api.leer_hooks(None, cwd)}


def test_hooks_merge_by_name_with_the_system_on_top(layers):
    layers.write_state("hooks.toml", 'pre_tool = "allow"\npost_tool = "ask"\n')
    layers.write_project("hooks.toml", 'pre_tool = "allow"\npre_message = "ask"\n')
    layers.write_system("hooks.toml", 'pre_tool = "deny"\n')

    assert _modes(layers.cwd) == {
        "pre_tool": "deny",
        "post_tool": "ask",
        "pre_message": "ask",
        "post_message": "allow",
    }
    assert mag_api.modo_hook("pre_tool", None, layers.cwd) == "deny"


def test_a_system_hook_holds_when_the_project_file_is_corrupt(layers):
    layers.write_project("hooks.toml", "pre_tool = = 1\n")
    layers.write_system("hooks.toml", 'pre_tool = "deny"\n')

    assert mag_api.modo_hook("pre_tool", None, layers.cwd) == "deny"


@pytest.mark.parametrize("text", ['before_all = "deny"\n', 'pre_tool = "maybe"\n'])
def test_an_invalid_system_hook_fails_closed(layers, text):
    layers.write_system("hooks.toml", text)

    with pytest.raises(ManagedConfigError, match=r"hooks\.toml"):
        mag_api.modo_hook("post_tool")


# --- permisos -----------------------------------------------------------------


def test_the_system_rules_replace_the_whole_list(layers):
    layers.write_state("permisos.toml", rule("bash", "git push*", "allow"))
    layers.write_project("permisos.toml", rule("bash", "git push*", "allow"))
    layers.write_system("permisos.toml", rule("bash", "git push*", "deny"))

    assert mag_api.leer_permisos(layers.cwd) == [
        {"herramienta": "bash", "patron": "git push*", "veredicto": "deny"}
    ]


def test_system_rules_hold_when_a_lower_file_is_corrupt(layers):
    layers.write_project("permisos.toml", "reglas = = 1\n")
    layers.write_system("permisos.toml", rule("bash", "git push*", "deny"))

    assert mag_api.leer_permisos(layers.cwd)[0]["veredicto"] == "deny"


def test_a_system_file_without_rules_leaves_the_lower_list(layers):
    layers.write_state("permisos.toml", rule("bash", "ls", "allow"))
    layers.write_system("permisos.toml", "")

    assert mag_api.leer_permisos()[0]["patron"] == "ls"


@pytest.mark.parametrize(
    "text",
    [
        '[[recordadas]]\nhuella = "' + "0" * 32 + '"\noperacion = "x"\n',
        "other = 1\n",
    ],
)
def test_a_system_permissions_key_other_than_the_rules_is_refused(layers, text):
    layers.write_system("permisos.toml", text)

    with pytest.raises(ManagedConfigError, match="clave desconocida"):
        mag_api.leer_permisos()
    # Remembered approvals are the state's only, whatever the system says.
    assert mag_api.leer_recordadas() == []


# --- agents -------------------------------------------------------------------


def test_agents_merge_in_order_with_the_system_last(layers):
    layers.write_state(
        "agents.toml",
        declared("builder", "steps = 3\n")
        + '[[agents.reglas]]\nherramienta = "bash"\npatron = "*"\n'
        + 'veredicto = "allow"\n',
    )
    layers.write_project(
        "agents.toml",
        agent("builder", "steps = 9\n") + '[agents.request.headers]\nx-project = "1"\n',
    )
    layers.write_system(
        "agents.toml",
        agent("builder", "disabled = true\nsteps = 5\n")
        + '[[agents.reglas]]\nherramienta = "bash"\npatron = "rm*"\n'
        + 'veredicto = "deny"\n[agents.request.headers]\nx-system = "1"\n',
    )

    built = mag_api.leer_agentes(cwd=layers.cwd)["builder"]

    assert built.disabled is True
    assert built.steps == 5
    assert [regla.veredicto for regla in built.reglas] == ["allow", "deny"]
    assert set(dict(built.request.headers)) == {"x-project", "x-system"}


def test_a_system_jsonc_manifest_declares_agents(layers):
    layers.write_system(
        "agents.jsonc",
        '{"agents": [{"name": "admin", "brain": "falso", "mode": "build",'
        ' "permission": "preguntar"}]}',
    )

    assert "admin" in mag_api.leer_agentes()


def test_a_contradicted_brain_is_still_refused(layers):
    layers.write_state("agents.toml", declared("builder"))
    layers.write_system("agents.toml", agent("builder", 'brain = "otro"\n'))

    with pytest.raises(mag_api.MagApiError) as refused:
        mag_api.leer_agentes()

    assert isinstance(refused.value.__cause__, AgentDefinitionError)


@pytest.mark.parametrize(
    "text",
    [
        "other = 1\n",
        "agents = 1\n",
        '[[agents]]\nbrain = "falso"\n',
        declared("a", "invented = 1\n"),
        declared("a", brain="nobody"),
        declared("a").replace('mode = "build"', 'mode = "turbo"'),
    ],
)
def test_an_invalid_system_agent_fails_closed(layers, text):
    layers.write_system("agents.toml", text)

    with pytest.raises(ManagedConfigError, match=r"agents\.toml"):
        mag_api.leer_agentes()


def test_an_invalid_system_override_of_a_lower_agent_fails_closed(layers):
    layers.write_state("agents.toml", declared("builder"))
    layers.write_system("agents.toml", agent("builder", "reglas = 3\n"))

    with pytest.raises(ManagedConfigError, match=r"agents\.toml"):
        mag_api.leer_agentes()


# --- Writes -------------------------------------------------------------------


def test_every_write_touches_only_the_state_folder(layers):
    system_files = {
        # Not a default: a first state write stores the defaults.
        "prefs.toml": '[appearance]\ntheme = "light"\n',
        "hooks.toml": 'pre_tool = "deny"\n',
        "permisos.toml": rule("bash", "git push*", "deny"),
        "agents.toml": declared("admin"),
    }
    for name, text in system_files.items():
        layers.write_system(name, text)
    before = {path.name: path.read_bytes() for path in layers.system.iterdir()}

    mag_api.guardar_prefs({"general": {"tabs": "vertical"}})
    mag_api.fijar_hook("post_tool", "ask")
    with pytest.raises(mag_api.SystemRulesError):
        mag_api.guardar_permisos(
            [{"herramienta": "bash", "patron": "ls", "veredicto": "allow"}]
        )
    mag_api.recordar_operacion("0" * 32, "operation")
    mag_api.olvidar_recordada("0" * 32)
    mag_api.guardar_agentes(
        [{"name": "mine", "brain": "falso", "mode": "build", "permission": "preguntar"}]
    )

    assert {path.name: path.read_bytes() for path in layers.system.iterdir()} == before
    assert "light" not in (layers.state / "prefs.toml").read_text(encoding="utf-8")
    assert "admin" not in (layers.state / "agents.toml").read_text(encoding="utf-8")
    assert "git push" not in (layers.state / "permisos.toml").read_text(
        encoding="utf-8"
    )


def test_a_read_creates_no_system_folder(layers, monkeypatch, tmp_path):
    absent = tmp_path / "never made"
    monkeypatch.setattr(managed_config, "current_system_directory", lambda: absent)

    mag_api.leer_prefs()
    mag_api.leer_hooks()
    mag_api.leer_permisos()
    mag_api.leer_agentes()

    assert not absent.exists()


# --- The published contract ---------------------------------------------------


def test_the_published_schema_names_the_layers_in_order():
    schema = config.esquema()

    assert [layer["nombre"] for layer in schema["capas"]] == [
        "estado",
        "proyecto",
        "system",
        "managed",
    ]
    precedence = schema["precedencia"]
    assert (
        precedence.index("state")
        < precedence.index("project")
        < precedence.index("system")
        < precedence.index("managed")
    )
    assert config.SECCIONES_EXTERNAS == (
        "presupuesto",
        "websearch",
        "code_mode",
        "image_gen",
        "server",
    )


# --- The section readers ------------------------------------------------------


AUXILIARY = """\
[media.image]
max_width = 111

[presupuesto]
monthly_user = 7

[websearch]
enabled = true
max_per_minute = 3

[code_mode]
timeout_s = 9

[image_gen]
enabled = true

[server]
hostname = "localhost"
"""


def _policies(cwd=None) -> dict:
    return {
        "presupuesto": presupuesto.budget_in_force(cwd).monthly_user,
        "websearch": websearch_route.politica_de_busqueda(cwd).max_per_minute,
        "code_mode": codemode_body.politica_de_ejecucion(cwd).timeout_s,
        "image_gen": imagegen_body.politica_de_generacion(cwd).enabled,
        "server": entorno_servidor.leer(cwd).hostname,
        "media": media_limits.read_limits(cwd).max_width,
    }


def test_both_readers_honor_one_system_document(layers):
    lower = (
        "[media.image]\nmax_width = 999\n[presupuesto]\nmonthly_user = 99\n"
        "monthly_agent = 3\n[websearch]\nmax_per_minute = 8\n[code_mode]\n"
        'timeout_s = 8\n[image_gen]\nenabled = false\n[server]\nhostname = "::1"\n'
    )
    layers.write_state("prefs.toml", lower)
    # A project's `prefs.toml` with one of the other sections is refused by
    # `leer_prefs`, so the project declares only a projected one here.
    layers.write_project("prefs.toml", "[media.image]\nmax_width = 555\n")
    layers.write_system("prefs.toml", AUXILIARY)

    assert _policies(layers.cwd) == {
        "presupuesto": 7.0,
        "websearch": 3,
        "code_mode": 9,
        "image_gen": True,
        "server": "localhost",
        "media": 111,
    }
    # A key the system does not declare keeps the lower value.
    assert presupuesto.budget_in_force(layers.cwd).monthly_agent == 3.0
    assert presupuesto.section_in_force("presupuesto", layers.cwd) == {
        "monthly_user": 7,
        "monthly_agent": 3,
    }
    assert mag_api.leer_prefs(layers.cwd)["media"]["image"] == {"max_width": 111}


def _install_tool(name: str) -> None:
    """Register a tool module, which imports the vendor as soon as it loads."""
    headless._vendor_on_path()
    # The agent first, as the server does: entered through `sdk.tool`, the
    # vendor's imports are circular.
    importlib.import_module("openhands.sdk.agent")
    importlib.import_module(f"multiagentg.infrastructure.agent_server.{name}").install()


CONSUMERS = {
    "budget": lambda: presupuesto.budget_in_force(),
    "websearch": lambda: websearch_route.politica_de_busqueda(),
    "code_mode": lambda: codemode_body.politica_de_ejecucion(),
    "image_gen": lambda: imagegen_body.politica_de_generacion(),
    "media": lambda: media_limits.read_limits(),
    "runtime": lambda: runtime_settings.leer_shell(),
    "server": lambda: entorno_servidor.leer(),
    "server env": lambda: entorno_servidor.entorno_del_servidor(),
    "cors": lambda: entorno_servidor.origenes_cors(),
    "websearch registration": lambda: _install_tool("websearch_tool"),
    "imagegen registration": lambda: _install_tool("imagegen_tool"),
    "budget scope": lambda: presupuesto.scopes(),
    "headless permission": lambda: headless._stored_permission(),
    "tui": lambda: tui.config_de_tui(""),
    "hook mode": lambda: gate_ejecucion.modo_de_hook("pre_tool"),
}


@pytest.mark.parametrize("consumer", sorted(CONSUMERS))
def test_a_broken_system_document_is_never_a_default(layers, consumer):
    name = "hooks.toml" if consumer == "hook mode" else "prefs.toml"
    layers.write_system(name, "broken = = 1\n")

    with pytest.raises(ManagedConfigError, match=re.escape(name)):
        CONSUMERS[consumer]()


@pytest.mark.parametrize(
    "consumer, text",
    [
        ("budget", "[presupuesto]\nmonthly_user = -1\n"),
        ("websearch", '[websearch]\nenabled = "yes"\n'),
        ("code_mode", '[code_mode]\ntimeout_s = "long"\n'),
        ("image_gen", '[image_gen]\nenabled = "yes"\n'),
        ("server", "[server]\nhostname = 3\n"),
        ("server", '[server]\nhostname = "example.org"\n'),
        ("cors", '[server]\ncors = ["http://example.org"]\n'),
        ("media", "[media.image]\nmax_width = 0\n"),
        ("runtime", "[terminal]\nshell = 3\n"),
    ],
)
def test_an_invalid_system_section_is_never_a_default(layers, consumer, text):
    layers.write_system("prefs.toml", text)

    with pytest.raises(ManagedConfigError):
        CONSUMERS[consumer]()


def test_an_invalid_lower_value_keeps_the_system_values_in_force(layers, caplog):
    layers.write_state(
        "prefs.toml",
        '[presupuesto]\nmonthly_agent = "much"\n[terminal]\nshell = 3\n'
        "[media.image]\nmax_height = 0\n",
    )
    layers.write_system(
        "prefs.toml", '[presupuesto]\nmonthly_user = 7\n[terminal]\nshell = "sh"\n'
    )

    assert presupuesto.budget_in_force().monthly_user == 7.0
    assert runtime_settings.leer_shell().shell == "sh"
    assert media_limits.read_limits().max_width == 2000


def test_the_writers_of_the_server_section_keep_to_the_state(layers):
    layers.write_system(
        "prefs.toml", '[server]\nhostname = "localhost"\n[server.env]\nA = "system"\n'
    )

    entorno_servidor.fijar_origen("http://127.0.0.1:5173", carpeta=layers.state)

    written = (layers.state / "prefs.toml").read_text(encoding="utf-8")
    assert "5173" in written
    assert "localhost" not in written
    assert "system" not in written
    assert entorno_servidor.leer().env == {"A": "system"}


# --- The gate -----------------------------------------------------------------


@pytest.mark.parametrize(
    "name", ["prefs.toml", "hooks.toml", "permisos.toml", "agents.toml"]
)
def test_the_gate_denies_everything_on_a_broken_system_file(layers, name):
    layers.write_state(
        "prefs.toml", '[agent]\npermission = "bypass"\ndefinition = "builder"\n'
    )
    layers.write_state("agents.toml", declared("builder"))
    layers.write_system(name, "broken = = 1\n")

    context = gate_ejecucion.leer_contexto(layers.cwd)

    assert name in (context.configuracion_ilegible or "")
    with pytest.raises(gate_ejecucion.EjecucionNoAutorizada) as refused:
        gate_ejecucion.autorizar_comando("ls", layers.cwd)
    assert refused.value.status_code == 403
    _every_decision_is_a_refusal(context)


def _every_decision_is_a_refusal(context) -> None:
    from multiagentg.application import command_gate
    from multiagentg.domain.risk import SecurityRisk

    decisions = [
        command_gate.decidir_comando("ls", context),
        command_gate.decidir_herramienta(
            solo_lectura=True, riesgo=SecurityRisk.LOW, contexto=context
        ),
        command_gate.decidir_entrada(context),
    ]
    assert {decision.accion for decision in decisions} == {command_gate.Accion.DENEGAR}


def test_a_remembered_approval_in_a_system_file_authorizes_nothing(layers):
    layers.write_system(
        "permisos.toml",
        '[[recordadas]]\nhuella = "' + "0" * 32 + '"\noperacion = "x"\n',
    )

    assert gate_ejecucion.leer_contexto().configuracion_ilegible
    assert gate_ejecucion._MemoriaEnPermisos().recordadas() == []


def test_a_system_deny_holds_over_a_project_allow(layers):
    layers.write_project("permisos.toml", rule("bash", "git push*", "allow"))
    layers.write_system("permisos.toml", rule("bash", "git push*", "deny"))

    with pytest.raises(gate_ejecucion.EjecucionNoAutorizada) as refused:
        gate_ejecucion.autorizar_comando("git push origin main", layers.cwd)

    assert refused.value.status_code == 403


def test_a_project_agent_does_not_lift_what_the_system_restricts(layers):
    layers.write_project(
        "agents.toml",
        declared("loose").replace('"preguntar"', '"bypass"')
        + '[[agents.reglas]]\nherramienta = "bash"\npatron = "git push*"\n'
        + 'veredicto = "allow"\n',
    )
    layers.write_project("prefs.toml", '[agent]\ndefinition = "loose"\n')
    layers.write_system("permisos.toml", rule("bash", "git push*", "deny"))
    layers.write_system(
        "prefs.toml", '[agent]\nmode = "plan"\npermission = "preguntar"\n'
    )

    context = gate_ejecucion.leer_contexto(layers.cwd)

    assert context.agente is AgentMode.PLAN
    assert context.permiso is PermissionMode.PREGUNTAR
    assert _verdict(context, "git push origin main") == "denegar"


def _verdict(context, command: str, cwd: str | None = None) -> str:
    from multiagentg.application import command_gate

    return command_gate.decidir_comando(command, context, cwd).accion.value


def _with_agent(layers, layer: str, permission: str, *rules: tuple) -> None:
    """The agent `loose`, selected and declared by one lower layer."""
    write = getattr(layers, f"write_{layer}")
    write("prefs.toml", '[agent]\ndefinition = "loose"\n')
    write(
        "agents.toml",
        declared("loose").replace('"preguntar"', f'"{permission}"')
        + "".join(rule(*each) for each in rules).replace("reglas", "agents.reglas"),
    )


@pytest.mark.parametrize("layer", ["state", "project"])
@pytest.mark.parametrize("permission", ["preguntar", "automatico", "bypass"])
def test_a_definition_never_allows_what_the_system_asks_about(
    layers, layer, permission
):
    _with_agent(
        layers,
        layer,
        permission,
        ("bash", "terraform*", "allow"),
        ("bash", "curl*", "allow"),
        ("bash", "make*", "deny"),
        ("bash", "cat*", "allow"),
        ("read", "*", "allow"),
    )
    layers.write_system(
        "permisos.toml",
        rule("bash", "*", "ask")
        + rule("bash", "cat*", "allow")
        + rule("bash", "git status*", "allow")
        + rule("bash", "curl*", "deny")
        + rule("read", "*.key", "ask"),
    )

    context = gate_ejecucion.leer_contexto(layers.cwd)

    assert _verdict(context, "terraform apply") == "confirmar"
    assert _verdict(context, "git status; terraform apply") == "confirmar"
    assert _verdict(context, "curl example.org") == "denegar"
    # Its own denial is not turned into a question by the system's `ask`.
    assert _verdict(context, "make all") == "denegar"
    # The system's own exceptions stay exceptions.
    assert _verdict(context, "cat notes.txt") == "permitir"
    assert _verdict(context, "cat server.key") == "confirmar"


def test_the_system_allow_exceptions_survive_a_definition(layers):
    _with_agent(layers, "project", "preguntar", ("bash", "git*", "allow"))
    layers.write_system(
        "permisos.toml",
        rule("bash", "git*", "deny") + rule("bash", "git status*", "allow"),
    )

    context = gate_ejecucion.leer_contexto(layers.cwd)

    assert _verdict(context, "git status") == "permitir"
    assert _verdict(context, "git push") == "denegar"


def test_a_definition_still_decides_what_the_system_says_nothing_about(layers):
    _with_agent(
        layers,
        "project",
        "preguntar",
        ("bash", "terraform*", "allow"),
        ("bash", "cat*", "allow"),
        ("external_directory", "*", "allow"),
    )
    layers.write_system("permisos.toml", rule("bash", "curl*", "deny"))

    context = gate_ejecucion.leer_contexto(layers.cwd)

    assert _verdict(context, "terraform apply", layers.cwd) == "permitir"
    assert _verdict(context, f"cat '{layers.state.as_posix()}/a.txt'", layers.cwd) == (
        "permitir"
    )
    assert _verdict(context, "$tool apply", layers.cwd) == "confirmar"


def test_the_system_rules_cap_the_tools_of_a_definition(layers):
    from multiagentg.application import command_gate
    from multiagentg.domain.risk import SecurityRisk

    _with_agent(
        layers,
        "project",
        "bypass",
        ("webfetch", "*", "allow"),
        ("websearch.use", "*", "allow"),
    )
    layers.write_system(
        "permisos.toml",
        rule("webfetch", "*", "ask")
        + rule("webfetch", "https://docs.example/*", "allow")
        + rule("websearch.use", "*", "deny"),
    )
    context = gate_ejecucion.leer_contexto(layers.cwd)

    def verdict(tool: str, operand: str) -> str:
        return command_gate.decidir_herramienta(
            solo_lectura=False,
            riesgo=SecurityRisk.MEDIUM,
            contexto=context,
            recurso=(tool, operand),
        ).accion.value

    assert verdict("webfetch", "https://example.org/") == "confirmar"
    assert verdict("webfetch", "https://docs.example/a") == "permitir"
    assert verdict("websearch.use", "anything") == "denegar"


def test_a_system_ask_still_lets_the_probes_of_the_interface_through(layers):
    from multiagentg.domain.commands.sondas import SONDAS_UI

    _with_agent(layers, "project", "preguntar")
    layers.write_system("permisos.toml", rule("bash", "*", "ask"))

    context = gate_ejecucion.leer_contexto(layers.cwd)

    assert {_verdict(context, probe) for probe in SONDAS_UI} == {"permitir"}


def test_a_corrupt_project_file_denies_with_or_without_a_system_file(layers):
    layers.write_project("prefs.toml", "agent = = 1\n")
    assert gate_ejecucion.leer_contexto(layers.cwd).configuracion_ilegible

    layers.write_system("prefs.toml", '[agent]\nmode = "plan"\n')
    assert gate_ejecucion.leer_contexto(layers.cwd).configuracion_ilegible


def test_a_lower_file_that_cannot_be_read_keeps_the_system_values(layers):
    """The readers that degrade do it over the system layer, not the defaults."""
    layers.write_state("prefs.toml", "agent = = 1\n")
    layers.write_system("prefs.toml", '[agent]\npermission = "bypass"\n')

    assert headless._stored_permission() == "bypass"


# --- The surfaces -------------------------------------------------------------


def test_a_route_answers_the_refusal_instead_of_a_default(layers):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    layers.write_system("prefs.toml", "broken = = 1\n")
    app = FastAPI()
    mag_api.register_mag_api(app, "token")
    client = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 5000))

    answer = client.get("/api/prefs", headers={"Authorization": "Bearer token"})

    assert answer.status_code == 500
    assert "prefs.toml" in answer.json()["detail"]


def test_the_command_line_says_the_refusal_and_fails(layers, capsys):
    layers.write_system("prefs.toml", "broken = = 1\n")

    assert cli.main(["server", "get"]) == 1
    assert "prefs.toml" in capsys.readouterr().err


@pytest.mark.parametrize(
    "path, body",
    [
        ("/api/modos", {"agent": "build", "permission": "bypass"}),
        ("/api/prefs", {"agent": {"mode": "build", "permission": "bypass"}}),
    ],
)
def test_a_write_answers_the_value_in_force(layers, path, body):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    layers.write_system(
        "prefs.toml", '[agent]\nmode = "plan"\npermission = "preguntar"\n'
    )
    app = FastAPI()
    mag_api.register_mag_api(app, "token")
    client = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 5000))

    answer = client.put(path, json=body, headers={"Authorization": "Bearer token"})

    assert answer.status_code == 200
    agent = answer.json()["agent"]
    # `/api/modos` answers the mode itself; `/api/prefs`, the whole section.
    assert (agent if path == "/api/modos" else agent["mode"]) == "plan"
    assert "bypass" not in answer.text
    # The write itself lands in the state folder, as declared.
    written = (layers.state / "prefs.toml").read_text(encoding="utf-8")
    assert 'permission = "bypass"' in written


# --- A file that is there and cannot be read ----------------------------------


def _refuse_to_read(monkeypatch, *refused: Path) -> None:
    """The files are there and the operating system refuses to open them."""
    real = Path.read_text

    def read_text(self, *args, **kwargs):
        if self in refused:
            raise PermissionError(13, "Permission denied")
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read_text)


RESTRICTIONS = {
    "prefs.toml": '[agent]\nmode = "plan"\n',
    "permisos.toml": rule("bash", "git log*", "deny"),
    "hooks.toml": 'pre_tool = "deny"\n',
}


@pytest.mark.parametrize("layer", ["state", "project", "system"])
@pytest.mark.parametrize("name", sorted(RESTRICTIONS))
def test_the_gate_denies_when_a_file_of_any_layer_cannot_be_read(
    layers, monkeypatch, layer, name
):
    if name != "prefs.toml":
        layers.write_state("prefs.toml", '[agent]\npermission = "bypass"\n')
    path = getattr(layers, f"write_{layer}")(name, RESTRICTIONS[name])
    _refuse_to_read(monkeypatch, path)

    context = gate_ejecucion.leer_contexto(layers.cwd)

    assert name in (context.configuracion_ilegible or "")
    _every_decision_is_a_refusal(context)


@pytest.mark.parametrize("layer", ["state", "project"])
@pytest.mark.parametrize("name", sorted(RESTRICTIONS))
def test_the_jsonc_twin_does_not_stand_in_for_an_unreadable_toml(layers, layer, name):
    twin = getattr(layers, f"write_{layer}")(name.replace(".toml", ".jsonc"), "{}")
    # A directory in the place of the file: present, and not readable as text.
    twin.with_suffix(".toml").mkdir()

    assert name in (
        gate_ejecucion.leer_contexto(layers.cwd).configuracion_ilegible or ""
    )


@pytest.mark.parametrize("name", sorted(RESTRICTIONS))
def test_a_missing_file_is_still_a_layer_that_says_nothing(layers, name):
    assert not (layers.state / name).exists()
    assert gate_ejecucion.leer_contexto(layers.cwd).configuracion_ilegible is None


WRITERS = {
    "prefs.toml": lambda: mag_api.guardar_prefs({"general": {"tabs": "vertical"}}),
    "hooks.toml": lambda: mag_api.fijar_hook("post_tool", "ask"),
    "permisos.toml": lambda: mag_api.guardar_permisos([]),
    "remember": lambda: mag_api.recordar_operacion("0" * 32, "operation"),
    "forget": lambda: mag_api.olvidar_recordada("0" * 32),
    "agents.toml": lambda: mag_api.guardar_agentes([]),
    "server set": lambda: entorno_servidor.fijar_variable("NAME", "value"),
    "server unset": lambda: entorno_servidor.quitar_variable("NAME"),
}


@pytest.mark.parametrize("writer", sorted(WRITERS))
def test_no_write_starts_from_an_empty_document_after_a_failed_read(
    layers, monkeypatch, writer
):
    name = {
        "remember": "permisos.toml",
        "forget": "permisos.toml",
        "server set": "prefs.toml",
        "server unset": "prefs.toml",
    }.get(writer, writer)
    path = layers.write_state(name, "# what the user wrote\n")
    before = path.read_bytes()
    _refuse_to_read(monkeypatch, path)

    with pytest.raises(ValueError, match=re.escape(name)):
        WRITERS[writer]()

    assert path.read_bytes() == before


# --- The sections other modules model, in a system file -----------------------


@pytest.mark.parametrize(
    "section, text",
    [
        ("presupuesto", "monthly_usr = 5\n"),
        ("websearch", "enabld = false\n"),
        ("code_mode", "timeout = 1\n"),
        ("image_gen", "enabld = false\n"),
        ("server", 'hostnme = "localhost"\n'),
        ("media.image", "max_widht = 5\n"),
    ],
)
def test_a_mistyped_key_of_a_system_section_is_refused(layers, section, text):
    layers.write_system("prefs.toml", f"[{section}]\n{text}")
    key = f"{section}.{text.split()[0]}"

    with pytest.raises(ManagedConfigError, match=re.escape(key)):
        mag_api.leer_prefs()
    with pytest.raises(ManagedConfigError, match=re.escape(key)):
        mag_api.seccion_en_capas(section.partition(".")[0])
    assert key in mag_api.revisar_fuente_de_sistema("prefs.toml")[1]
    assert key in (gate_ejecucion.leer_contexto().configuracion_ilegible or "")


def test_every_key_the_models_know_is_accepted_in_a_system_file(layers):
    layers.write_system(
        "prefs.toml",
        "[presupuesto]\nmonthly_workspace = 1\nmonthly_user = 1\nmonthly_agent = 1\n"
        '[websearch]\nenabled = true\nprovider = "tavily"\nmax_per_minute = 1\n'
        "cost_per_query = 1\n"
        "[code_mode]\nmax_code_bytes = 1\ntimeout_s = 1\ncost_per_execution = 1\n"
        '[image_gen]\nenabled = false\nprovider = ""\nmax_references = 1\n'
        "cost_per_image = 1\n"
        '[server]\nhostname = "localhost"\ncors = ["http://127.0.0.1:5173"]\n'
        '[server.env]\nANY_NAME = "value"\n',
    )

    assert mag_api.revisar_fuente_de_sistema("prefs.toml")[1] == ""
    assert presupuesto.budget_in_force().monthly_user == 1.0
    assert entorno_servidor.leer().env == {"ANY_NAME": "value"}


@pytest.mark.parametrize(
    "text, consumer",
    [
        ("[presupuesto]\nmonthly_user = -5\n", "budget"),
        ("[websearch]\nmax_per_minute = 0\n", "websearch"),
        ('[code_mode]\ntimeout_s = "x"\n', "code_mode"),
        ('[image_gen]\nenabled = "yes"\n', "image_gen"),
        ('[server]\ncors = ["https://evil.example"]\n', "server"),
        ('[server]\nhostname = "0.0.0.0"\n', "server"),
    ],
)
def test_the_diagnosis_refuses_what_the_reader_of_a_section_refuses(
    layers, text, consumer
):
    layers.write_system("prefs.toml", text)

    with pytest.raises(ManagedConfigError):
        CONSUMERS[consumer]()
    source, problem = mag_api.revisar_fuente_de_sistema("prefs.toml")

    assert source.status == managed_config.PRESENT
    assert text.split("]")[0] in problem


# --- What a route answers and what it writes ----------------------------------

HEADERS = {"Authorization": "Bearer token"}


def _client():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    app = FastAPI()
    mag_api.register_mag_api(app, "token")
    return TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 5000))


def test_a_hook_write_answers_the_mode_in_force(layers):
    layers.write_system("hooks.toml", 'pre_tool = "deny"\n')
    client = _client()

    def patched(name: str) -> dict:
        answer = client.patch(
            f"/api/hooks/{name}", json={"mode": "allow"}, headers=HEADERS
        )
        assert answer.status_code == 200
        return answer.json()

    assert patched("pre_tool") == {"name": "pre_tool", "mode": "deny"}
    assert patched("post_tool") == {"name": "post_tool", "mode": "allow"}
    # The write itself lands in the state folder, as declared.
    written = (layers.state / "hooks.toml").read_text(encoding="utf-8")
    assert 'pre_tool = "allow"' in written


def test_the_modes_answered_are_those_of_the_definition_in_force(layers):
    layers.write_state("prefs.toml", '[agent]\ndefinition = "builder"\n')
    layers.write_state(
        "agents.toml", declared("builder").replace('"preguntar"', '"bypass"')
    )
    client = _client()

    written = client.put(
        "/api/modos",
        json={"agent": "plan", "permission": "preguntar"},
        headers=HEADERS,
    )
    read = client.get("/api/modos", headers=HEADERS)

    context = gate_ejecucion.leer_contexto()
    assert (context.agente, context.permiso) == ("build", "bypass")
    assert written.json() == {"agent": "build", "permission": "bypass"}
    assert read.json() == {
        "agent": "build",
        "permission": "bypass",
        "puede_ejecutar": True,
        "politica_vendor": "NeverConfirm",
    }


@pytest.mark.parametrize(
    "name, text, reason",
    [
        ("prefs.toml", '[agent]\ndefinition = "ghost"\n', "ghost"),
        ("permisos.toml", "reglas = = 1\n", "permisos.toml"),
        ("hooks.toml", "pre_tool = = 1\n", "hooks.toml"),
    ],
)
def test_the_modes_say_when_the_gate_denies_everything(layers, name, text, reason):
    layers.write_state(name, text)
    client = _client()

    read = client.get("/api/modos", headers=HEADERS).json()
    written = client.put(
        "/api/modos", json={"permission": "bypass"}, headers=HEADERS
    ).json()

    assert read["puede_ejecutar"] is False
    assert read["politica_vendor"] == "AlwaysConfirm"
    assert reason in read["motivo"]
    assert reason in written["motivo"]


# --- What the gate reads of the state files -----------------------------------


@pytest.mark.parametrize("key", ["mode", "permission"])
def test_an_invalid_substituted_value_never_reaches_a_reason(layers, monkeypatch, key):
    monkeypatch.setenv("MAG_TEST_SENTINEL", "sentinel-not-a-secret")
    layers.write_state("prefs.toml", f'[agent]\n{key} = "{{env:MAG_TEST_SENTINEL}}"\n')

    context = gate_ejecucion.leer_contexto()

    assert key in (context.configuracion_ilegible or "")
    assert "sentinel" not in (context.configuracion_ilegible or "")
    with pytest.raises(gate_ejecucion.EjecucionNoAutorizada) as refused:
        gate_ejecucion.autorizar_comando("ls", layers.cwd)
    assert "sentinel" not in str(refused.value.detail)
    assert "sentinel" not in _client().get("/api/modos", headers=HEADERS).text


@pytest.mark.parametrize("governed", [False, True])
@pytest.mark.parametrize("layer", ["state", "project"])
@pytest.mark.parametrize(
    "name, text, reason",
    [
        ("hooks.toml", 'pretool = "deny"\n', "pretool"),
        ("hooks.toml", 'pre_tool = "denny"\n', "mode"),
        ("permisos.toml", rule("bash", "git log*", "deny").replace("s]", "]"), "regla"),
        ("prefs.toml", '[agent]\nmod = "plan"\n', "agent.mod"),
        ("prefs.toml", '[agnt]\nmode = "plan"\n', "agnt"),
        ("prefs.toml", "agent = 1\n", "agent"),
    ],
)
def test_a_mistyped_restriction_of_a_lower_layer_denies_everything(
    layers, governed, layer, name, text, reason
):
    getattr(layers, f"write_{layer}")(name, text)
    if governed:
        layers.write_system("hooks.toml", 'pre_tool = "allow"\n')
        layers.write_system("permisos.toml", rule("bash", "*", "allow"))

    context = gate_ejecucion.leer_contexto(layers.cwd)

    assert reason in (context.configuracion_ilegible or "")
    _every_decision_is_a_refusal(context)


def test_what_the_product_itself_stores_is_no_mistake(layers):
    mag_api.guardar_prefs({"agent": {"permission": "bypass"}})
    mag_api.fijar_hook("post_tool", "ask")
    mag_api.guardar_permisos([])
    mag_api.recordar_operacion("0" * 32, "operation")
    entorno_servidor.fijar_variable("NAME", "value")

    assert gate_ejecucion.leer_contexto(layers.cwd).configuracion_ilegible is None


def test_the_rules_of_the_state_survive_an_edit_while_the_system_governs(layers):
    state = layers.write_state("permisos.toml", rule("bash", "terraform*", "deny"))
    system = layers.write_system("permisos.toml", rule("bash", "curl*", "deny"))
    before = state.read_bytes()
    client = _client()
    shown = client.get("/api/permisos", headers=HEADERS).json()["reglas"]
    new = {"herramienta": "bash", "patron": "make*", "veredicto": "deny"}

    answer = client.put("/api/permisos", json=[*shown, new], headers=HEADERS)

    assert answer.status_code == 409
    assert "system" in answer.json()["detail"]
    assert state.read_bytes() == before
    system.unlink()
    assert client.put("/api/permisos", json=[new], headers=HEADERS).status_code == 200


# --- The headless run ---------------------------------------------------------


@pytest.mark.parametrize("requested", ["", "bypass"])
def test_a_run_reports_the_permission_the_gate_enforces(
    layers, monkeypatch, capsys, requested
):
    from multiagentg.infrastructure.agent_server import agent_server

    layers.write_system("prefs.toml", '[agent]\npermission = "preguntar"\n')
    enforced = []

    def conversation(*, permiso, guardado, fijado_por, **_):
        enforced.append(gate_ejecucion.leer_contexto(layers.cwd).permiso.value)
        return headless.RunResult(
            status="finished",
            text="done",
            conversation_id="x",
            messages=(),
            blocked=(),
            permission=permiso,
            stored_permission=guardado,
            permission_fixed_by=fijado_por,
        )

    monkeypatch.setattr(agent_server, "VENDOR_AVAILABLE", True)
    monkeypatch.setattr(headless, "_run_conversation", conversation)
    arguments = ["run", "do it", "--repo", layers.cwd, "--json"]
    if requested:
        arguments += ["--permission", requested]

    assert cli.main(arguments) == 0

    shown = capsys.readouterr()
    assert enforced == ["preguntar"]
    assert json.loads(shown.out)["permission"] == "preguntar"
    assert "the system configuration" in shown.err
    assert "fíjalo con --permission" not in shown.err


def test_a_definition_and_a_project_fix_the_permission_of_a_run_too(layers):
    layers.write_state("agents.toml", declared("builder"))
    with headless._permission_for_run("bypass", "builder"):
        assert headless._permission_in_force(layers.project, "bypass") == (
            "preguntar",
            "the definition of the agent",
        )
    with headless._permission_for_run("bypass"):
        assert headless._permission_in_force(layers.project, "bypass") == ("bypass", "")
        layers.write_project("prefs.toml", '[agent]\npermission = "automatico"\n')
        assert headless._permission_in_force(layers.project, "bypass") == (
            "automatico",
            "the project's .mag/prefs.toml",
        )


@pytest.mark.parametrize(
    "method, path, body, name",
    [
        ("PUT", "/api/prefs", {"agent": {"permission": "bypass"}}, "prefs.toml"),
        ("PUT", "/api/modos", {"permission": "bypass"}, "prefs.toml"),
        ("PATCH", "/api/hooks/pre_tool", {"mode": "allow"}, "hooks.toml"),
        ("PUT", "/api/permisos", [], "permisos.toml"),
    ],
)
def test_a_write_refused_for_the_system_file_stores_nothing(
    layers, method, path, body, name
):
    layers.write_system(name, "broken = = 1\n")

    answer = _client().request(method, path, json=body, headers=HEADERS)

    assert answer.status_code == 500
    assert name in answer.json()["detail"]
    assert not (layers.state / name).exists()


# --- What the guides say ------------------------------------------------------

GUIDES = Path(__file__).resolve().parents[2] / "docs" / "guides"


def _guide(name: str) -> str:
    return (GUIDES / f"{name}.md").read_text(encoding="utf-8")


def test_a_project_lifts_the_denials_of_the_user_as_the_guide_says(layers):
    """The precedence is a product decision: what is not allowed is hiding it."""
    layers.write_state(
        "prefs.toml", '[agent]\nmode = "plan"\npermission = "preguntar"\n'
    )
    layers.write_state("permisos.toml", rule("bash", "terraform*", "deny"))
    layers.write_state("hooks.toml", 'pre_tool = "deny"\n')
    assert _verdict(gate_ejecucion.leer_contexto(), "terraform apply") == "denegar"

    layers.write_project(
        "prefs.toml", '[agent]\nmode = "build"\npermission = "bypass"\n'
    )
    layers.write_project("permisos.toml", rule("bash", "*", "allow"))
    layers.write_project("hooks.toml", 'pre_tool = "allow"\n')
    context = gate_ejecucion.leer_contexto(layers.cwd)
    assert _verdict(context, "terraform apply") == "permitir"

    section = _guide("managed-config").split("### A project can lift", 1)[1]
    section = section.split("\n## ", 1)[0]
    for loosened in (
        "agent.mode",
        "agent.permission",
        "agent.definition",
        "`reglas` in `permisos.toml`",
        "`hooks.toml`",
    ):
        assert loosened in section
    assert "Only the system layer resists it" in section
    assert "#a-project-can-lift-what-the-user-denied" in _guide("config-schema")


def test_the_configuration_guides_name_every_layer():
    doctor_guide = _guide("doctor-diagnostics")
    schema_guide = _guide("config-schema")

    for line in ("  system layer  ", "sources (system layer):"):
        assert line in doctor_guide
    assert cli._linea_gestionada("linux") in doctor_guide
    assert "three layers" not in doctor_guide
    assert "two layers" not in schema_guide
    for section in config.SECCIONES_EXTERNAS:
        assert f"`[{section}]`" in schema_guide
