"""Ordered plugin selection (spec 033): one grammar, one matcher, layered controls."""

import dataclasses
from collections.abc import Callable
from pathlib import Path

import pytest
import tomlkit

from multiagentg.domain.plugin_selection import (
    Control,
    SelectionDecision,
    is_plugin_id,
    matches,
    parse_control,
    select,
)
from multiagentg.infrastructure import managed_config
from multiagentg.infrastructure.plugins import lifecycle, registro
from multiagentg.infrastructure.plugins.manifiesto import (
    PluginDeclarado,
    PluginNoDeclarado,
    declarado,
)
from multiagentg.infrastructure.plugins.registro import cargar_declarados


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

    _found(capas, "a")
    result = capas(document(state) or "", document(project), document(system))
    assert _on(result) == {"a": on}


def test_the_jsonc_twins_are_read(capas):
    _found(capas, "a", "b")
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
    ["control = [", 'control = ["A"]', 'runtime = "javascript"', "control = {}"],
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
