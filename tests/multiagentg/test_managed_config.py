"""The system layer of the configuration, over the state and project layers.

The system directory is the machine administrator's. These tests never write a
machine directory: `managed_config.current_system_directory` is replaced by a
folder of the test, and the path rules are tested as pure functions of a
platform and an environment, so every platform branch runs on every platform.
"""

import logging
import re
from pathlib import Path, PurePosixPath, PureWindowsPath

import pytest

from multiagentg.domain import config
from multiagentg.domain.agent_def import AgentDefinitionError
from multiagentg.infrastructure import managed_config
from multiagentg.infrastructure.agent_server import mag_api
from multiagentg.infrastructure.managed_config import ManagedConfigError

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
