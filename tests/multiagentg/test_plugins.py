"""The plugin system of the vendored SDK, loaded behind the gate (P-122).

Everything false in this file is the plugin: a directory with a
`.claude-plugin/plugin.json` and a `hooks/hooks.json`, named
`falso-de-la-prueba-p122` in the words its command writes. The manifest, the
gate and the hook semantics it runs under are the product's own —`HOOKS`,
`MODOS` and `sentido_de_hook` of `application.hooks`—, and this module does not
run the vendored SDK: loading one for real is
`tests/multiagentg/test_vendor_plugins.py`, in its own process. Where a loaded
plugin makes no difference (a declaration that is refused before loading), the
loader is stopped with the reason it already gives when the vendored tree is not
there. The discovery of undeclared folders is `test_plugins_discovery.py`.
"""

import json
from pathlib import Path

import pytest

from multiagentg.application.hooks import Efecto
from multiagentg.infrastructure.plugins.cargador import (
    HookCargado,
    PluginCargado,
    PluginNoCargable,
)
from multiagentg.infrastructure.plugins.config import (
    PluginsConfigInvalida,
    Topes,
    activado,
    carpeta,
    desde_entorno,
    estado,
)
from multiagentg.infrastructure.plugins.manifiesto import (
    PluginDeclarado,
    PluginNoDeclarado,
    declarado,
    es_fuente_local,
)
from multiagentg.infrastructure.plugins.puerta import (
    Veredicto,
    ejecutar_hook,
    verificar_plugin,
)
from multiagentg.infrastructure.plugins.registro import (
    cargar_declarados,
    leer_manifiesto,
)


def _plugin(nombre: str = "falso", eventos: tuple[str, ...] = ("pre_tool_use",)):
    """One loaded plugin, as the vendored SDK would have read it from disk."""
    return PluginCargado(
        name=nombre,
        version="9.9.9",
        path=".",
        hooks=tuple(
            HookCargado(
                evento=evento,
                tipo="command",
                comando="echo hola",
                nombre="hook-de-prueba",
                definicion=None,
            )
            for evento in eventos
        ),
    )


def _hook(
    evento: str, tipo: str = "command", comando: str = "echo hola"
) -> HookCargado:
    return HookCargado(
        evento=evento,
        tipo=tipo,
        comando=comando,
        nombre="hook-de-prueba",
        definicion=None,
    )


def _declarado(punto: str, modo: str, nombre: str = "falso") -> PluginDeclarado:
    return PluginDeclarado(name=nombre, source=nombre, hooks=((punto, modo),))


def _estado(tmp_path: Path, monkeypatch) -> Path:
    """A state directory of the product, with its plugins folder empty."""
    carpeta_estado = tmp_path / "estado"
    (carpeta_estado / "plugins").mkdir(parents=True)
    monkeypatch.setenv("MULTIAGENTG_HOME", str(carpeta_estado))
    return carpeta_estado


def _sin_vendido(monkeypatch) -> None:
    """The loader stopped with the reason it gives when its tree is not there."""

    def _cargar(ruta: Path) -> PluginCargado:
        raise PluginNoCargable(
            "el árbol vendido no está materializado: no hay quien lea el plugin"
        )

    monkeypatch.setattr("multiagentg.infrastructure.plugins.registro.cargar", _cargar)


def _plugin_en_disco(ruta: Path) -> Path:
    """The fake plugin of these tests: a manifest and one command hook."""
    (ruta / ".claude-plugin").mkdir(parents=True)
    (ruta / "hooks").mkdir(parents=True)
    (ruta / ".claude-plugin" / "plugin.json").write_text(
        json.dumps({"name": "falso", "version": "9.9.9"}), encoding="utf-8"
    )
    (ruta / "hooks" / "hooks.json").write_text(
        json.dumps(
            {
                "hooks": {
                    "PreToolUse": [
                        {
                            "matcher": "*",
                            "hooks": [
                                {"type": "command", "command": "echo hola"},
                            ],
                        }
                    ]
                }
            }
        ),
        encoding="utf-8",
    )
    return ruta


# The declaration (manifiesto)


def test_a_declaration_says_which_hooks_the_plugin_exposes_and_in_which_mode():
    declaracion = declarado(
        {"name": "falso", "source": "falso", "hooks": {"pre_tool": "allow"}}
    )
    assert declaracion.hooks == (("pre_tool", "allow"),)
    assert declaracion.modo("pre_tool") == "allow"
    assert declaracion.modo("post_tool") is None


def test_a_declaration_without_hooks_is_valid_and_exposes_nothing():
    assert declarado({"name": "falso", "source": "falso"}).hooks == ()


def test_an_unknown_field_of_the_declaration_is_refused_with_its_reason():
    with pytest.raises(PluginNoDeclarado, match="campo desconocido"):
        declarado({"name": "falso", "source": "falso", "version": "1"})


@pytest.mark.parametrize("nombre", ["", "   "])
def test_a_declaration_without_a_name_is_refused(nombre: str):
    with pytest.raises(PluginNoDeclarado, match=r"'name' como texto no vacío"):
        declarado({"name": nombre, "source": "falso"})


@pytest.mark.parametrize("nombre", ["Falso", "con espacio", "x" * 33, "ñ/../etc"])
def test_a_name_that_is_not_a_name_is_refused(nombre: str):
    with pytest.raises(PluginNoDeclarado, match=r"name .* no válido"):
        declarado({"name": nombre, "source": "falso"})


def test_a_declaration_without_a_source_is_refused():
    with pytest.raises(PluginNoDeclarado, match="'source' como texto no vacío"):
        declarado({"name": "falso", "source": "  "})


def test_an_unknown_point_of_the_turn_is_refused():
    with pytest.raises(PluginNoDeclarado, match="punto del turno desconocido"):
        declarado(
            {"name": "falso", "source": "falso", "hooks": {"session_start": "allow"}}
        )


def test_an_unknown_mode_is_refused():
    with pytest.raises(PluginNoDeclarado, match="modo no válido"):
        declarado(
            {"name": "falso", "source": "falso", "hooks": {"pre_tool": "siempre"}}
        )


def test_a_source_that_is_not_local_is_not_a_folder_of_this_machine():
    assert es_fuente_local("falso") is True
    assert es_fuente_local("../falso") is True  # a path: the loader refuses the escape
    for remota in (
        "github:owner/repo",
        "git@github.com:owner/repo.git",
        "git://example.com/repo",
        "https://example.com/repo",
        "http://example.com/repo",
        "file:///opt/repo",
    ):
        assert es_fuente_local(remota) is False


# The configuration (config)


def test_the_switch_off_means_the_whole_system_is_off():
    assert activado({}) is True
    for apagado in ("0", "false", "no", "off", "OFF"):
        assert activado({"MAG_PLUGINS": apagado}) is False


def test_every_cap_has_a_prudent_default():
    assert (Topes().plugins_activos, Topes().hooks_por_plugin) == (8, 4)


def test_a_cap_outside_its_range_is_an_error_not_a_correction():
    with pytest.raises(PluginsConfigInvalida, match="fuera de rango"):
        Topes(plugins_activos=0)
    # The ceiling is the number of points of the turn that exist.
    with pytest.raises(PluginsConfigInvalida, match="fuera de rango"):
        Topes(hooks_por_plugin=5)


def test_a_cap_that_is_not_a_number_says_so():
    with pytest.raises(PluginsConfigInvalida, match="no es un número entero"):
        desde_entorno({"MAG_PLUGINS_PLUGINS_ACTIVOS": "ocho"})


def test_the_caps_come_from_the_environment():
    assert desde_entorno({}).plugins_activos == 8
    assert desde_entorno({"MAG_PLUGINS_PLUGINS_ACTIVOS": "2"}).plugins_activos == 2


def test_the_folder_can_move_and_a_relative_one_stays_under_the_state_directory(
    tmp_path: Path,
):
    assert estado({"MULTIAGENTG_HOME": "/estado"}) == Path("/estado")
    assert carpeta({"MULTIAGENTG_HOME": "/estado"}) == Path("/estado/plugins")
    assert carpeta(
        {"MULTIAGENTG_HOME": "/estado", "MAG_PLUGINS_CARPETA": "mis/plugins"}
    ) == Path("/estado/mis/plugins")
    # An absolute path is honored as given (a checkout that keeps the plugins
    # somewhere else); `tmp_path` is absolute on every platform.
    assert carpeta({"MAG_PLUGINS_CARPETA": str(tmp_path)}) == tmp_path


# The gate (puerta)


def test_a_declared_hook_is_admitted_with_the_effect_that_already_exists():
    decisiones = verificar_plugin(
        _declarado("pre_tool", "allow"), _plugin(eventos=("pre_tool_use",))
    )
    assert [d.veredicto for d in decisiones] == [Veredicto.ADMITIDO]
    sentido = decisiones[0].sentido
    assert sentido is not None
    assert sentido.efecto is Efecto.PERMITIR
    assert decisiones[0].punto == "pre_tool"


def test_a_point_the_manifest_does_not_declare_is_refused_with_its_reason():
    decisiones = verificar_plugin(
        _declarado("pre_tool", "allow"),
        _plugin(eventos=("pre_tool_use", "post_tool_use")),
    )
    admitidos = [d for d in decisiones if d.veredicto is Veredicto.ADMITIDO]
    rechazados = [d for d in decisiones if d.veredicto is Veredicto.RECHAZADO]
    assert [d.punto for d in admitidos] == ["pre_tool"]
    assert rechazados[0].punto == "post_tool"
    assert "no está declarado en plugins.toml" in rechazados[0].motivo


def test_an_event_that_is_no_point_of_the_turn_is_refused():
    decisiones = verificar_plugin(
        _declarado("pre_tool", "allow"),
        _plugin(eventos=("session_start", "session_end")),
    )
    assert all(d.veredicto is Veredicto.RECHAZADO for d in decisiones)
    assert "session_start" in decisiones[0].motivo
    assert decisiones[0].punto == ""


def test_a_plugin_whose_name_does_not_match_the_declaration_is_refused_as_a_whole():
    decisiones = verificar_plugin(
        _declarado("falso", "allow"),
        _plugin(nombre="otro", eventos=("pre_tool_use",)),
    )
    assert len(decisiones) == 1
    assert decisiones[0].veredicto is Veredicto.RECHAZADO
    assert "se llama" in decisiones[0].motivo


def test_the_cap_refuses_the_hooks_that_do_not_fit():
    topes = desde_entorno({"MAG_PLUGINS_HOOKS_POR_PLUGIN": "1"})
    decisiones = verificar_plugin(
        PluginDeclarado(
            name="falso",
            source="falso",
            hooks=(("pre_tool", "allow"), ("post_tool", "allow")),
        ),
        _plugin(eventos=("pre_tool_use", "post_tool_use")),
        topes,
    )
    admitidos = [d for d in decisiones if d.veredicto is Veredicto.ADMITIDO]
    rechazados = [d for d in decisiones if d.veredicto is Veredicto.RECHAZADO]
    assert len(admitidos) == 1
    assert "tope" in rechazados[0].motivo


# What runs, and what never does (puerta.ejecutar_hook)


def test_a_refused_hook_never_runs_and_says_why():
    (decision,) = verificar_plugin(
        _declarado("pre_tool", "allow"), _plugin(eventos=("post_tool_use",))
    )
    resultado = ejecutar_hook(decision, _hook("post_tool_use"))
    assert resultado.ejecutado is False
    assert "no está declarado" in resultado.motivo


def test_a_hook_that_needs_a_model_to_be_evaluated_does_not_run():
    hook = _hook("pre_tool_use", tipo="prompt", comando="")
    (decision,) = verificar_plugin(
        _declarado("pre_tool", "allow"),
        PluginCargado(name="falso", version="", path=".", hooks=(hook,)),
    )
    resultado = ejecutar_hook(decision, hook)
    assert resultado.ejecutado is False
    assert "manifiesto no declara un modelo" in resultado.motivo


def test_a_hook_whose_effect_is_stopping_does_not_run():
    (decision,) = verificar_plugin(
        _declarado("post_message", "deny"), _plugin(eventos=("stop",))
    )
    assert decision.veredicto is Veredicto.ADMITIDO
    resultado = ejecutar_hook(decision, _hook("stop"))
    assert resultado.ejecutado is False
    assert resultado.motivo  # the reason of the semantics that already exist


def test_a_hook_without_a_command_says_so_before_touching_the_gate():
    hook = _hook("pre_tool_use", comando="")
    (decision,) = verificar_plugin(
        _declarado("pre_tool", "allow"),
        PluginCargado(name="falso", version="", path=".", hooks=(hook,)),
    )
    resultado = ejecutar_hook(decision, hook)
    assert resultado.ejecutado is False
    assert "no tiene comando" in resultado.motivo


def test_with_no_execution_gate_declared_the_command_does_not_run():
    # The gate is given by whoever runs the hook (the mount passes the product's
    # own); with none declared, a command hook does not run: nothing here
    # invents a second execution gate.
    (decision,) = verificar_plugin(
        _declarado("pre_tool", "allow"), _plugin(eventos=("pre_tool_use",))
    )
    resultado = ejecutar_hook(decision, _hook("pre_tool_use"))
    assert resultado.ejecutado is False
    assert "puerta de ejecución" in resultado.motivo


# The manifest on disk, and the folders nobody declared (registro)


def test_the_manifest_of_the_state_directory_is_read(tmp_path: Path):
    (tmp_path / "plugins.toml").write_text(
        '[[plugins]]\nname = "falso"\nsource = "falso"\n\n[plugins.hooks]\n'
        'pre_tool = "allow"\n',
        encoding="utf-8",
    )
    declaraciones = leer_manifiesto(tmp_path / "plugins.toml")
    assert [d.name for d in declaraciones] == ["falso"]
    assert declaraciones[0].modo("pre_tool") == "allow"


def test_with_no_manifest_nobody_declared_anything(tmp_path: Path):
    assert leer_manifiesto(tmp_path / "plugins.toml") == ()


def test_a_corrupt_manifest_is_a_refusal_with_its_reason(tmp_path: Path):
    (tmp_path / "plugins.toml").write_text("[[plugins]\nname = ", encoding="utf-8")
    with pytest.raises(PluginNoDeclarado, match="corrupto"):
        leer_manifiesto(tmp_path / "plugins.toml")


def test_an_unknown_key_of_the_manifest_is_refused(tmp_path: Path):
    (tmp_path / "plugins.toml").write_text('titulo = "plugins"\n', encoding="utf-8")
    with pytest.raises(PluginNoDeclarado, match="clave desconocida"):
        leer_manifiesto(tmp_path / "plugins.toml")


def test_a_repeated_name_in_the_manifest_is_refused(tmp_path: Path):
    (tmp_path / "plugins.toml").write_text(
        '[[plugins]]\nname = "falso"\nsource = "falso"\n\n'
        '[[plugins]]\nname = "falso"\nsource = "otro"\n',
        encoding="utf-8",
    )
    with pytest.raises(PluginNoDeclarado, match="repetiría"):
        leer_manifiesto(tmp_path / "plugins.toml")


def test_with_the_switch_off_nothing_is_read(tmp_path: Path, monkeypatch):
    _estado(tmp_path, monkeypatch)
    monkeypatch.setenv("MAG_PLUGINS", "0")
    resultado = cargar_declarados()
    assert resultado.encendido is False
    assert resultado.cargados == ()
    assert resultado.rechazados == ()


def test_a_folder_that_nobody_declares_is_discovered_with_no_hook(
    tmp_path: Path, monkeypatch
):
    carpeta_estado = _estado(tmp_path, monkeypatch)
    (carpeta_estado / "plugins" / "falso").mkdir()
    (carpeta_estado / "plugins" / "sueltito").mkdir()
    (carpeta_estado / "plugins.toml").write_text(
        '[[plugins]]\nname = "falso"\nsource = "falso"\n\n'
        '[plugins.hooks]\npre_tool = "allow"\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(
        "multiagentg.infrastructure.plugins.registro.cargar",
        lambda ruta: _plugin(ruta.name),
    )
    declarado_, suelto = cargar_declarados().cargados
    assert (declarado_.origin, suelto.origin) == ("manifest", "global-discovery")
    assert len(declarado_.admitidos) == 1
    assert suelto.admitidos == ()
    assert "no está declarado en plugins.toml" in suelto.rechazados[0].motivo


def test_a_plugin_that_cannot_load_runs_nothing(tmp_path: Path, monkeypatch):
    carpeta_estado = _estado(tmp_path, monkeypatch)
    _plugin_en_disco(carpeta_estado / "plugins" / "falso")
    (carpeta_estado / "plugins.toml").write_text(
        '[[plugins]]\nname = "falso"\nsource = "falso"\n', encoding="utf-8"
    )
    _sin_vendido(monkeypatch)
    resultado = cargar_declarados()
    assert resultado.cargados == ()
    assert "falso" in dict(resultado.rechazados)


def test_a_source_that_leaves_the_plugins_folder_is_refused(
    tmp_path: Path, monkeypatch
):
    carpeta_estado = _estado(tmp_path, monkeypatch)
    (carpeta_estado / "plugins.toml").write_text(
        '[[plugins]]\nname = "falso"\nsource = "../../fuera"\n', encoding="utf-8"
    )
    _sin_vendido(monkeypatch)
    resultado = cargar_declarados()
    assert resultado.cargados == ()
    assert "sale de la carpeta de plugins" in dict(resultado.rechazados)["falso"]


def test_a_remote_source_is_refused_before_anything_is_fetched(
    tmp_path: Path, monkeypatch
):
    carpeta_estado = _estado(tmp_path, monkeypatch)
    (carpeta_estado / "plugins.toml").write_text(
        '[[plugins]]\nname = "falso"\nsource = "github:owner/repo"\n',
        encoding="utf-8",
    )
    _sin_vendido(monkeypatch)
    resultado = cargar_declarados()
    assert resultado.cargados == ()
    assert "no es local" in dict(resultado.rechazados)["falso"]


def test_a_corrupt_manifest_stops_everything_with_its_reason(
    tmp_path: Path, monkeypatch
):
    carpeta_estado = _estado(tmp_path, monkeypatch)
    _plugin_en_disco(carpeta_estado / "plugins" / "falso")
    (carpeta_estado / "plugins.toml").write_text(
        "[[plugins]\nname = ", encoding="utf-8"
    )
    _sin_vendido(monkeypatch)
    resultado = cargar_declarados()
    assert resultado.cargados == ()
    assert "corrupto" in dict(resultado.rechazados)["plugins.toml"]


def test_a_loaded_plugin_built_as_before_has_no_parts():
    """`entries` came after the four fields there were, positional ones included."""
    plugin = PluginCargado("falso", "1.0.0", ".", ())
    assert plugin == PluginCargado(name="falso", version="1.0.0", path=".", hooks=())
    assert plugin.entries is None
