"""Ordered plugin selection (spec 033): one grammar, one matcher, layered controls."""

import asyncio
import contextlib
import dataclasses
import datetime
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest
import tomlkit
from fastapi import FastAPI
from fastapi.testclient import TestClient

from multiagentg.domain.plugin_selection import (
    Control,
    SelectionDecision,
    is_plugin_id,
    matches,
    parse_control,
    select,
)
from multiagentg.infrastructure import managed_config
from multiagentg.infrastructure.agent_server import agent_server, diagnostics_route
from multiagentg.infrastructure.agent_server.agent_server import create_app
from multiagentg.infrastructure.plugins import (
    lifecycle,
    registro,
    superficie,
    terminal,
)
from multiagentg.infrastructure.plugins.cargador import (
    PluginCargado,
    PluginNoCargable,
)
from multiagentg.infrastructure.plugins.manifiesto import (
    PluginDeclarado,
    PluginNoDeclarado,
    declarado,
)
from multiagentg.infrastructure.plugins.registro import cargar_declarados
from multiagentg.infrastructure.plugins.selection import (
    RuntimePlan,
    redacted_options,
)
from multiagentg.presentation import cli

#: Documents the TOML library refuses with an error that is not a `ValueError`.
_BEYOND_THE_PARSER = (
    "[a]\nb = 1\n[a.b]\n",
    "[t]\na = 1\n[t.a.b]\n",
    "[a]\nc.d = 'x'\n[a.c]\n",
)


def _controls(*texts: str) -> list[Control]:
    return [parse_control(text, origin="state") for text in texts]


@pytest.mark.parametrize(
    "text", ["a", "0", "team.estado", "a..b", "a.", "a_b-c", "a" * 64]
)
def test_an_id_is_accepted(text):
    assert is_plugin_id(text)


@pytest.mark.parametrize(
    "text", ["", "a" * 65, ".a", "_a", "-a", "A", "ñ", "a b", "a\n", "a/b", "a*", "*"]
)
def test_what_is_not_an_id(text):
    assert not is_plugin_id(text)


@pytest.mark.parametrize(
    "text",
    ["a", "*", "team.*", "-a", "-*", "-team.*", "a..b", "a.", "a" * 63 + ".*"],
)
def test_a_control_keeps_its_text_pattern_and_sign(text):
    control = parse_control(text, origin="project")
    assert control.text == text and control.origin == "project"
    assert control.disabled == text.startswith("-")
    assert control.pattern == text.removeprefix("-")


@pytest.mark.parametrize(
    "text",
    [
        *["", " ", "-", "--a", "- a", " a", "a ", "a\t", "A", "ñ", "a/b", "{a}"],
        *["a b", "**", "*.", "*.*", ".*", "a*", "a.*b", "a" * 65, "a" * 64 + ".*"],
        *[1, None, ["a"]],
    ],
)
def test_a_malformed_control_is_refused_without_repeating_it(text):
    with pytest.raises(ValueError) as refusal:
        parse_control(text, origin="state")
    if isinstance(text, str) and len(text) > 3:
        assert text not in str(refusal.value)


@pytest.mark.parametrize(
    ("pattern", "names"),
    [
        ("team", {"team"}),
        ("team.*", {"team.x", "team."}),
        ("*", {"team", "team.x", "team.", "teamwork"}),
    ],
)
def test_matching_is_exact_prefix_or_all(pattern, names):
    every = ("team", "team.x", "team.", "teamwork")
    assert {name for name in every if matches(pattern, name)} == names


def test_the_last_matching_control_decides_and_the_default_stays_without_one():
    controls = _controls("-*", "team.x")
    assert select("team.x", controls, default_enabled=True).deciding is controls[1]
    assert select("other", controls, default_enabled=True) == SelectionDecision(
        False, controls[0]
    )
    for default in (True, False):
        assert select("a", _controls("-b"), default_enabled=default) == (
            SelectionDecision(default, None)
        )


def test_repeated_entries_and_a_generator_consumed_per_call():
    controls = _controls("a", "-a", "-a", "a", "-b")
    assert select("a", iter(controls), default_enabled=False).enabled
    assert not select("b", iter(controls), default_enabled=True).enabled
    assert controls == _controls("a", "-a", "-a", "a", "-b")


def test_control_and_decision_are_frozen_and_slotted():
    for kind, fields in (
        (Control, ["text", "pattern", "disabled", "origin"]),
        (SelectionDecision, ["enabled", "deciding"]),
    ):
        assert [f.name for f in dataclasses.fields(kind)] == fields
        assert "__slots__" in vars(kind)
    with pytest.raises(dataclasses.FrozenInstanceError):
        _controls("a")[0].__setattr__("origin", "system")


@dataclasses.dataclass(frozen=True)
class Reader:
    """Writes the documents given and reads; `root` holds the three folders."""

    read: Callable[..., registro.Resultado]
    root: Path
    env: dict[str, str]

    def __call__(self, *documents, **more) -> registro.Resultado:
        return self.read(*documents, **more)


@pytest.fixture
def capas(tmp_path, monkeypatch) -> "Reader":
    """The state, project and system folders of a read, empty."""
    for folder in ("state/plugins", "project/.mag", "system"):
        (tmp_path / folder).mkdir(parents=True)
    monkeypatch.setattr(
        managed_config, "current_system_directory", lambda: tmp_path / "system"
    )
    env = {"MULTIAGENTG_HOME": str(tmp_path / "state")}

    def read(state="", project=None, system=None, **more):
        for relative, text in (
            ("state/plugins.toml", state),
            ("project/.mag/plugins.toml", project),
            ("system/plugins.toml", system),
        ):
            if text is not None:
                (tmp_path / relative).write_text(text, encoding="utf-8")
        return cargar_declarados(entorno=env, cwd=tmp_path / "project", **more)

    return Reader(read, tmp_path, env)


def _found(read, *names: str) -> None:
    """Discovered direct files: they are listed without running anything."""
    for name in names:
        (read.root / "state/plugins" / f"{name}.js").write_text("", encoding="utf-8")


def _in_project(read, *names: str) -> None:
    """Direct files that the project itself brings."""
    folder = read.root / "project/.opencode/plugins"
    folder.mkdir(parents=True, exist_ok=True)
    for name in names:
        (folder / f"{name}.js").write_text("", encoding="utf-8")


def _on(result) -> dict[str, bool]:
    return {name: d.enabled for name, d in result.seleccion.items()}


@pytest.mark.parametrize(
    ("state", "project", "system", "on"),
    [
        ('["-a"]', '["a"]', None, False),
        ('["-a"]', '["*"]', None, False),
        ('["-*"]', '["-b", "a"]', None, False),
        ('["a"]', '["-a"]', None, False),
        (None, '["-*", "a"]', None, True),
        (None, '["-a"]', '["a"]', True),
        ('["-a"]', None, '["a"]', True),
        ('["a"]', None, '["-a"]', False),
    ],
)
def test_layers_concatenate_and_a_project_only_disables(
    capas, state, project, system, on
):
    def document(array):
        return None if array is None else f"control = {array}\n"

    _in_project(capas, "a")
    result = capas(document(state) or "", document(project), document(system))
    assert _on(result) == {"a": on}


@pytest.mark.parametrize("project", ['["-a", "-b"]', '["-*"]'])
def test_a_project_never_disables_a_plugin_of_the_user(capas, loaded, project):
    _declare(capas, _row("a"), "a")
    _found(capas, "b")
    _in_project(capas, "c")
    text = f"control = {project}\n"
    result = capas(None, text)
    assert _on(result) == {"a": True, "b": True, "c": project != '["-*"]'}
    assert {"a", "b"} <= set(loaded)
    assert result.seleccion["a"].deciding is None
    path = capas.root / "state/plugins.toml"
    for name in ("a", "b"):
        checked = lifecycle.comprobar(
            name, entorno=capas.env, ruta_manifiesto=path, cwd=capas.root / "project"
        )
        assert lifecycle.APAGADO not in checked.lineas[0].split("\t")


def test_a_project_entry_for_a_plugin_of_the_user_is_told(capas, loaded):
    _declare(capas, _row("a"), "a")
    _in_project(capas, "c")
    result = capas(None, 'control = ["-a", "-c", "-zz"]\n')
    assert result.avisos == (
        ("-a", "no es un plugin del proyecto: un proyecto solo apaga los suyos"),
        ("-zz", "ningún plugin del inventario se nombra así (inventario: a, c)"),
    )


def test_the_jsonc_twins_are_read(capas):
    _in_project(capas, "a")
    _found(capas, "b")
    (capas.root / "project/.mag/plugins.jsonc").write_text(
        '{"control": ["-a"]} // mine', encoding="utf-8"
    )
    (capas.root / "system/plugins.jsonc").write_text(
        '{"control": ["-b"]}', encoding="utf-8"
    )
    assert _on(capas()) == {"a": False, "b": False}


@pytest.mark.parametrize(
    "project",
    [
        "control = [",
        'control = "a"',
        "control = [1]",
        'control = [["a"]]',
        'control = ["A"]',
        'plugins = [{name = "x", source = "x"}]',
        'control = ["-a"]\noptions = {}',
        *_BEYOND_THE_PARSER,
    ],
)
def test_an_invalid_project_document_drops_only_its_layer(capas, project):
    _found(capas, "a", "b")
    result = capas('control = ["-b"]\n', project)
    assert _on(result) == {"a": True, "b": False}
    assert result.avisos == (
        (".mag/plugins.toml", "documento de proyecto no válido: se ignora su capa"),
    )
    assert result.rechazados == ()


@pytest.mark.parametrize(
    "system",
    [
        "control = [",
        'control = ["A"]',
        'runtime = "javascript"',
        "control = {}",
        *_BEYOND_THE_PARSER,
    ],
)
def test_an_invalid_system_document_is_refused_and_nothing_is_loaded(
    capas, monkeypatch, system
):
    _found(capas, "a")
    loaded = []
    monkeypatch.setattr(registro, "cargador_de", loaded.append)
    with pytest.raises(managed_config.ManagedConfigError):
        capas(system=system)
    assert loaded == []


@pytest.mark.parametrize(
    "control", ['"a"', "[1]", '[["a"]]', "[{}]", '[" a"]', '["a"]\nother = 1']
)
def test_a_malformed_state_control_fails_the_whole_manifest(capas, control):
    _found(capas, "a")
    result = capas(f"control = {control}\n")
    assert result.cargados == ()
    assert [name for name, _ in result.rechazados] == ["plugins.toml"]


@pytest.mark.parametrize("state", _BEYOND_THE_PARSER)
def test_a_state_document_the_parser_refuses_is_told_and_not_raised(capas, state):
    result = capas(state)
    assert [name for name, _ in result.rechazados] == ["plugins.toml"]
    path = capas.root / "state/plugins.toml"
    with pytest.raises(lifecycle.PluginLifecycleError):
        lifecycle.leer_manifiesto(path)
    with pytest.raises(PluginNoDeclarado):
        terminal.leer_manifiesto(path)


@pytest.mark.parametrize(
    "project",
    [
        "control = [" + '"z",' * 257 + "]\n",
        "control = []\n#" + "x" * 65_536 + "\n",
    ],
    ids=["entries", "bytes"],
)
def test_a_project_document_is_bounded(capas, project):
    _found(capas, "a")
    result = capas(project=project)
    assert _on(result) == {"a": True}
    assert [name for name, _ in result.avisos] == [".mag/plugins.toml"]


def test_the_state_document_reads_controls_before_the_declarations(capas):
    text = 'control = ["-a"]\n[[plugins]]\nname = "a"\nsource = "a"\n'
    (capas.root / "state/plugins.toml").write_text(text, encoding="utf-8")
    declarations, controls = registro.leer_estado(capas.root / "state/plugins.toml")
    assert [d.name for d in declarations] == ["a"] and controls == ("-a",)


@pytest.mark.parametrize("name", ["team.status", "a..b", "_x", "-x", " a_b "])
def test_every_name_of_before_and_every_id_is_declared(name):
    row = declarado({"name": name, "source": "s"})
    assert row.name == name.strip()


@pytest.mark.parametrize("name", [" a.b", "a.b ", ".a", "A", "a b"])
def test_what_is_no_name(name):
    with pytest.raises(PluginNoDeclarado):
        declarado({"name": name, "source": "s"})


def test_a_discovered_name_keeps_the_previous_grammar(capas):
    _found(capas, "a.d")
    result = capas()
    assert result.seleccion == {}
    assert [name for name, _ in result.rechazados] == ["a.d"]


def test_options_and_grant_are_read_as_plain_data(capas):
    text = (
        '[[plugins]]\nname = "a"\nsource = "a"\nruntime = "javascript"\n'
        'options = {s = "x", b = true, i = 3, f = 1.5, l = [1, {d = "y"}]}\n'
    )
    (capas.root / "state/plugins.toml").write_text(text, encoding="utf-8")
    (row,) = registro.leer_manifiesto(capas.root / "state/plugins.toml")
    assert row.options == {
        "s": "x",
        "b": True,
        "i": 3,
        "f": 1.5,
        "l": [1, {"d": "y"}],
    }
    assert type(row.options["b"]) is bool and row.runtime == "javascript"
    assert PluginDeclarado("a", "s", ()).options == {}
    assert PluginDeclarado("a", "s").options is not PluginDeclarado("a", "s").options


@pytest.mark.parametrize(
    "value",
    [
        "1979-05-27T07:32:00Z",
        "1979-05-27",
        "07:32:00",
        "nan",
        "inf",
        "-inf",
        "9223372036854775808",
    ],
)
def test_an_option_that_is_not_json_names_its_key_and_not_its_value(value):
    row = tomlkit.parse(f'name = "a"\nsource = "s"\noptions = {{k = [{value}]}}\n')
    with pytest.raises(PluginNoDeclarado, match=r"options\.k\.0") as refusal:
        declarado(dict(row))
    assert value not in str(refusal.value)


@pytest.mark.parametrize(
    "extra",
    [
        {"options": [1]},
        {"runtime": "JavaScript"},
        {"runtime": ""},
        {"runtime": True},
        {"runtime": ["javascript"]},
    ],
)
def test_options_must_be_a_table_and_the_grant_is_literal(extra):
    with pytest.raises(PluginNoDeclarado):
        declarado({"name": "a", "source": "s", **extra})


def test_removing_keeps_the_controls_and_adding_writes_name_and_source(capas):
    folder = capas.root / "state/plugins/a"
    folder.mkdir()
    manifest = capas.root / "state/plugins.toml"
    manifest.write_text('# mine\ncontrol = ["-a"]\n', encoding="utf-8")
    lifecycle.anadir("a", str(folder), manifest, capas.env)
    assert manifest.read_text(encoding="utf-8").endswith(
        '[[plugins]]\nname = "a"\nsource = "a"\n'
    )
    lifecycle.quitar("a", manifest, capas.env)
    assert '# mine\ncontrol = ["-a"]\n' in manifest.read_text(encoding="utf-8")


def _declare(read, rows: str, *names: str) -> None:
    for name in names:
        (read.root / "state/plugins" / name).mkdir(exist_ok=True)
    (read.root / "state/plugins.toml").write_text(rows, encoding="utf-8")


def _row(name: str, more: str = "") -> str:
    return f'[[plugins]]\nname = "{name}"\nsource = "{name}"\n{more}'


@pytest.fixture
def loaded(monkeypatch) -> list[str]:
    """A loader that records the names it loads; `broken` does not load."""
    names: list[str] = []

    def loader(candidato):
        def load(path):
            if path.name == "broken":
                raise PluginNoCargable("broken")
            names.append(candidato.declaracion.name)
            return PluginCargado(
                name=candidato.declaracion.name,
                version="1",
                path=str(path),
                hooks=(),
            )

        return load

    monkeypatch.setattr(registro, "cargador_de", loader)
    return names


def test_a_disabled_candidate_is_not_loaded_and_takes_no_slot(capas, loaded):
    rows = 'control = ["-a"]\n' + "".join(map(_row, ("a", "broken", "b", "c")))
    _declare(capas, rows, "a", "broken", "b", "c")
    capas.env["MAG_PLUGINS_PLUGINS_ACTIVOS"] = "1"
    result = capas(None)
    assert loaded == ["b"]
    assert [name for name, _ in result.rechazados] == ["broken", "c"]
    assert result.avisos == ()
    assert result.seleccion["c"].enabled and not result.seleccion["a"].enabled
    loaded.clear()
    _declare(capas, rows.replace('["-a"]', '["-a", "a"]'))
    assert [c.declaracion.name for c in capas(None).cargados] == ["a"]
    assert loaded == ["a"]


def test_controls_match_loadable_candidates_and_the_rest_warn(capas, loaded):
    rows = 'control = ["-zz", "bad.d", "-a"]\n' + _row("a")
    _declare(capas, rows, "a")
    _found(capas, "bad.d")
    result = capas(None, 'control = ["-zz", "a"]\n')
    reason = "ningún plugin del inventario se nombra así (inventario: a)"
    assert result.avisos[:3] == (("-zz", reason), ("bad.d", reason), ("-zz", reason))
    assert [text for text, _ in result.avisos[3:]] == ["a"]
    assert capas(None, "", nombre="a").avisos == (("-zz", reason), ("bad.d", reason))
    (capas.root / "state/plugins.toml").write_text('control = ["x"]\n')
    (capas.root / "state/plugins/a").rmdir()
    (capas.root / "state/plugins/bad.d.js").unlink()
    assert capas(None).avisos == (("x", "ningún plugin del inventario se nombra así"),)


def test_off_reads_no_document(capas, monkeypatch):
    def fail(*args, **kwargs):
        raise AssertionError("a document was read")

    monkeypatch.setattr(managed_config, "read_source", fail)
    monkeypatch.setattr(registro, "leer_estado", fail)
    monkeypatch.setattr(registro, "candidatos", fail)
    capas.env["MAG_PLUGINS"] = "0"
    assert capas.read() == registro.Resultado(encendido=False)


SENTINEL = "s3ntinel-value"


def test_every_output_says_the_selection_and_hides_credentials(
    capas, loaded, monkeypatch
):
    token = "ghp_" + "a1" * 10
    options = (
        f'options = {{api-key = "{SENTINEL}", n = [{{pw_password = "x"}}], '
        f't = "{token}", ok = "plain\\n\\u001b", on = true}}\n'
    )
    rows = _row("a", options) + _row("b", options)
    _declare(capas, 'control = ["-a"]\n' + rows, "a", "b")
    project = capas.root / "project"
    monkeypatch.setenv("MULTIAGENTG_HOME", capas.env["MULTIAGENTG_HOME"])
    status = superficie.estado_de_plugins(project)
    off, on = status["plugins"]
    assert (off["enabled"], off["version"], off["hooks"]) == (False, "", [])
    assert (off["deciding_control"], off["control_origin"]) == ("-a", "state")
    assert off["motivo"] == "apagado por '-a'" and off["origin"] == "manifest"
    assert (on["enabled"], on["deciding_control"], on["control_origin"]) == (
        True,
        None,
        None,
    )
    assert on["motivo"] == "activado por defecto" and on["runtime_grant"] is None
    assert on["options"] == {
        "api-key": "<string>",
        "n": [{"pw_password": "<string>"}],
        "t": "<string>",
        "ok": "<string>",
        "on": True,
    }
    listed = lifecycle.listar(capas.env, cwd=project)
    assert "\tdisabled\torigin=manifest\tenabled=false\t" in listed.lineas[0]
    assert "\tdeciding_control=-a\tcontrol_origin=state\t" in listed.lineas[0]
    assert "enabled=true\tmotivo=activado por defecto\toptions={" in listed.lineas[1]
    checked = lifecycle.comprobar(entorno=capas.env, cwd=project)
    updated = lifecycle.actualizar("a", entorno=capas.env, cwd=project)
    assert checked.codigo == updated.codigo == 0
    assert checked.lineas[0].endswith("\tdisabled")
    assert updated.lineas[0].endswith("\tdisabled")
    everything = str((status, listed, checked, updated))
    for secret in (SENTINEL, token, "plain", "pw_password': 'x"):
        assert secret not in everything


def test_the_commands_warn_and_report_a_refused_system_document(capas, loaded):
    _declare(capas, 'control = ["zz"]\n' + _row("a"), "a")
    warning = "aviso: zz — ningún plugin del inventario se nombra así (inventario: a)"
    for command in (lifecycle.listar, lifecycle.comprobar, lifecycle.actualizar):
        assert command(entorno=capas.env).lineas[-1] == warning
    (capas.root / "system/plugins.toml").write_text("plugins = []\n")
    for command in (lifecycle.listar, lifecycle.comprobar, lifecycle.actualizar):
        refused = command(entorno=capas.env)
        assert refused.codigo == 1 and "plugins.toml" in refused.lineas[0]


def test_the_terminal_view_hides_credentials_and_says_the_selection(tmp_path, capsys):
    (tmp_path / "plugins/a").mkdir(parents=True)
    (tmp_path / "plugins_terminal.toml").write_text(
        f'plugins = [{{name = "a", options = {{token = "{SENTINEL}", on = true}}}}]\n'
    )
    assert cli.main(["plugins-terminal", "--state-dir", str(tmp_path), "list"]) == 0
    printed = capsys.readouterr().out
    assert SENTINEL not in printed and "runtime_grant" not in printed
    assert "\tenabled=true\torigin=global-discovery\t" in printed
    assert "\tcontrol_origin=terminal\toptions={" in printed


@pytest.mark.parametrize(
    "options",
    [
        {"url": f"redis://:{SENTINEL}@host"},
        {"url": f"https://{SENTINEL}@host"},
        {"header": f"Bearer {SENTINEL}"},
        {"headers": [{"name": "password", "value": SENTINEL}]},
        {"accessToken": SENTINEL, "pin": 4071, "ratio": 4071.5},
    ],
)
def test_no_value_of_an_option_is_shown_only_its_type(options):
    shown = str(redacted_options(options))
    assert SENTINEL not in shown and "4071" not in shown and "host" not in shown
    assert all(key in shown for key in options)


def test_keys_booleans_and_shapes_stay_and_a_key_breaks_no_line():
    assert redacted_options(
        {"a\nb": True, "t": {"l": [1, 1.5, "x", datetime.date(2000, 1, 1)]}}
    ) == {
        "a\\nb": True,
        "t": {"l": ["<integer>", "<float>", "<string>", "<date>"]},
    }


class Supervisor:
    """A fake of the port that records its calls; `failing` names raise."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []
        self.plans: list[RuntimePlan] = []
        self.failing: set[str] = set()

    async def _call(self, verb: str, name: str) -> None:
        self.calls.append((verb, name))
        if name in self.failing:
            raise RuntimeError(f"cannot {verb} with {SENTINEL}")

    async def start(self, plan: RuntimePlan) -> None:
        self.plans.append(plan)
        await self._call("start", plan.name)

    async def cleanup(self, name: str) -> None:
        await self._call("cleanup", name)

    async def restart(self, plan: RuntimePlan) -> None:
        self.plans.append(plan)
        await self._call("restart", plan.name)


GRANT = 'runtime = "javascript"\n'


def _served(read, supervisor) -> TestClient:
    app = FastAPI()
    superficie.registrar_rutas(app, "t", lambda *_: None, supervisor=supervisor)
    read.env["MAG_PLUGINS"] = "1"
    return TestClient(app)


def test_each_transition_gives_exactly_its_calls(capas, loaded, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", capas.env["MULTIAGENTG_HOME"])
    supervisor = Supervisor()

    def _write(text: str) -> None:
        _declare(capas, text, "a", "b", "other")

    with _served(capas, supervisor) as client:

        def _calls(text: str) -> list[tuple[str, str]]:
            _write(text)
            supervisor.calls.clear()
            assert client.get("/api/plugins").status_code == 200
            return list(supervisor.calls)

        both = _row("a", GRANT) + _row("b", GRANT)
        assert _calls(both) == [("start", "a"), ("start", "b")]
        first = supervisor.plans[0]
        assert first.source == (capas.root / "state/plugins/a").resolve()
        assert (first.options, first.runtime) == ({}, "javascript")
        assert _calls(both) == []
        off = 'control = ["-a"]\n'
        assert _calls(off + both) == [("cleanup", "a")]
        assert _calls(both) == [("start", "a")]
        moved = both.replace('source = "a"', 'source = "other"')
        assert _calls(moved) == [("restart", "a")]
        assert _calls(both) == [("restart", "a")]
        token = _row("a", GRANT + 'options = {token = "x"}\n') + _row("b", GRANT)
        assert _calls(token) == [("restart", "a")]
        assert supervisor.plans[-1].options == {"token": "x"}
        assert _calls(off + moved) == [("cleanup", "a")]
        assert _calls(_row("a") + _row("b", GRANT)) == []
        assert _calls(both) == [("start", "a")]
        assert _calls(_row("a") + _row("b", GRANT)) == [("cleanup", "a")]
        assert _calls(both) == [("start", "a")]
        assert _calls(_row("b", GRANT)) == [("cleanup", "a")]
        assert _calls(both) == [("start", "a")]
        _write(both)
        monkeypatch.setenv("MAG_PLUGINS", "0")
        supervisor.calls.clear()
        assert client.get("/api/plugins").json() == {"on": False}
        assert sorted(supervisor.calls) == [("cleanup", "a"), ("cleanup", "b")]
        monkeypatch.delenv("MAG_PLUGINS")
        assert _calls(both) == [("start", "a"), ("start", "b")]
        supervisor.calls.clear()
    assert supervisor.calls == [("cleanup", "a"), ("cleanup", "b")]


def test_a_failing_supervisor_is_told_once_and_stops_nobody(capas, loaded, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", capas.env["MULTIAGENTG_HOME"])
    supervisor = Supervisor()
    supervisor.failing = {"a"}
    _declare(capas, _row("a", GRANT) + _row("b", GRANT), "a", "b")
    with _served(capas, supervisor) as client:
        told = client.get("/api/plugins").json()["avisos"]
        assert [notice["name"] for notice in told] == ["a"]
        assert SENTINEL not in told[0]["motivo"] and len(told[0]["motivo"]) <= 200
        assert supervisor.calls == [("start", "a"), ("start", "b")]
        assert client.get("/api/plugins").json()["avisos"] == []
        assert len(supervisor.calls) == 2
        for value, notices in (("x", ["a"]), ("y", [])):
            changed = _row("a", GRANT + f'options = {{k = "{value}"}}\n')
            _declare(capas, changed + _row("b", GRANT), "a", "b")
            told = client.get("/api/plugins").json()["avisos"]
            assert [notice["name"] for notice in told] == notices
        supervisor.calls.clear()
    assert supervisor.calls == [("cleanup", "a"), ("cleanup", "b")]


def test_one_read_reconciles_at_a_time(capas, loaded, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", capas.env["MULTIAGENTG_HOME"])
    capas.env["MAG_PLUGINS"] = "1"
    steps: list[str] = []

    class Slow(Supervisor):
        async def start(self, plan: RuntimePlan) -> None:
            steps.append(f"begin {plan.name}")
            await asyncio.sleep(0.2)
            steps.append(f"end {plan.name}")

    _declare(capas, _row("a", GRANT) + _row("b", GRANT), "a", "b")
    app = FastAPI()
    superficie.registrar_rutas(app, "t", lambda *_: None, supervisor=Slow())

    async def run() -> None:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as c:
            await asyncio.gather(c.get("/api/plugins"), c.get("/api/plugins"))

    asyncio.run(run())
    assert steps == ["begin a", "end a", "begin b", "end b"]


def test_no_repr_carries_an_option(tmp_path):
    options = {"token": SENTINEL}
    declaration = PluginDeclarado("a", "a", options=options)
    plan = RuntimePlan("a", tmp_path, options, "javascript")
    assert SENTINEL not in repr(declaration) + repr(plan)


def test_only_an_absolute_cwd_names_a_project(capas, monkeypatch):
    capas("", "control = [")
    monkeypatch.chdir(capas.root)
    assert cargar_declarados(entorno=capas.env, cwd="project").avisos == ()


def test_the_state_document_is_not_read_again_as_the_project_one(tmp_path):
    state = tmp_path / ".mag" / "plugins.toml"
    (tmp_path / ".mag/plugins/a").mkdir(parents=True)
    state.write_text('[[plugins]]\nname = "a"\nsource = "a"\n', encoding="utf-8")
    env = {"MULTIAGENTG_HOME": str(tmp_path / ".mag")}
    assert cargar_declarados(entorno=env, cwd=tmp_path).avisos == ()


def test_a_refused_system_document_stops_what_was_running(capas, loaded, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", capas.env["MULTIAGENTG_HOME"])
    supervisor = Supervisor()
    _declare(capas, _row("a", GRANT), "a")
    with _served(capas, supervisor) as client:
        client.get("/api/plugins")
        (capas.root / "system/plugins.toml").write_text("plugins = []\n")
        with pytest.raises(managed_config.ManagedConfigError):
            client.get("/api/plugins")
        # Before the shutdown, which would clean up anyway.
        assert supervisor.calls == [("start", "a"), ("cleanup", "a")]


def test_without_a_supervisor_nothing_is_called_or_claimed(capas, loaded, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", capas.env["MULTIAGENTG_HOME"])
    _declare(capas, _row("a", GRANT), "a")
    with _served(capas, None) as client:
        answer = client.get("/api/plugins").json()
    assert answer["avisos"] == [] and "running" not in str(answer)


def test_the_product_server_cleans_up_when_it_shuts_down(monkeypatch, tmp_path):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    app = create_app(auth_token="t", conversations_path=tmp_path / "conversations")
    closed: list[bool] = []

    async def close() -> None:
        closed.append(True)

    assert callable(app.state.cerrar_plugins)
    app.state.cerrar_plugins = close
    with TestClient(app):
        assert closed == []
    assert closed == [True]


def test_the_lifespan_of_the_mounted_server_cleans_up_too(monkeypatch):
    """It replaces the default one, which is what would run the shutdown event."""
    app = FastAPI()
    closed: list[bool] = []

    async def close() -> None:
        closed.append(True)

    app.state.cerrar_plugins = close

    @contextlib.asynccontextmanager
    async def vendored(_app):
        yield

    @contextlib.asynccontextmanager
    async def quiet(_app):
        yield

    monkeypatch.setattr(diagnostics_route, "listening", quiet)

    async def run() -> None:
        async with agent_server._ciclo_con_bucle_del_servidor(vendored)(app):
            assert closed == []

    asyncio.run(run())
    assert closed == [True]
