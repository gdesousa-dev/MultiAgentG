"""The local lifecycle of the plugin manifest: add, remove, list, check, update.

Everything false here is the loader: the vendored tree is not materialized in
the suite's environment, so the loader is a fake that keeps the real contract
(a folder that is not there, a manifest that does not parse and a `hooks.json`
that is not JSON are a `PluginNoCargable` naming the plugin and never its
folder). The manifest, the strict reads, the atomic writer, the registry
inspection and the selected loads are the product's own, and that is what this
file measures: nothing here runs a vendored hook or touches the network.
"""

import io
import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from multiagentg.infrastructure.plugins import lifecycle
from multiagentg.infrastructure.plugins.cargador import (
    HookCargado,
    PluginCargado,
    PluginNoCargable,
)
from multiagentg.infrastructure.plugins.manifiesto import es_fuente_local
from multiagentg.infrastructure.plugins.recarga import Registro
from multiagentg.infrastructure.plugins.registro import (
    cargar_declarados,
    leer_manifiesto,
)
from multiagentg.presentation import cli

#: The closed, case-sensitive remote-prefix matrix of the source policy.
PREFIJOS_REMOTOS = (
    "github:",
    "git@",
    "git://",
    "ssh://",
    "git+ssh://",
    "git+http://",
    "git+https://",
    "http://",
    "https://",
    "file://",
    "npm:",
)


def _estado(tmp_path: Path, monkeypatch) -> Path:
    """A state directory of the product, with its plugins folder empty."""
    estado = tmp_path / "estado"
    (estado / "plugins").mkdir(parents=True)
    monkeypatch.setenv("MULTIAGENTG_HOME", str(estado))
    return estado


def _plugin(
    estado: Path,
    nombre: str,
    version: str = "1.0.0",
    comando: str = "echo hola",
) -> Path:
    """One plugin folder on disk: a manifest and one command hook."""
    ruta = estado / "plugins" / nombre
    (ruta / ".claude-plugin").mkdir(parents=True)
    (ruta / "hooks").mkdir(parents=True)
    _reescribir(ruta, version=version, comando=comando)
    return ruta


def _reescribir(ruta: Path, version: str = "1.0.0", comando: str = "echo hola") -> None:
    """The declaration rewritten, as a developer iterating on it would leave it."""
    (ruta / ".claude-plugin" / "plugin.json").write_text(
        json.dumps({"name": ruta.name, "version": version}), encoding="utf-8"
    )
    (ruta / "hooks" / "hooks.json").write_text(
        json.dumps(
            {
                "hooks": {
                    "pre_tool_use": [
                        {
                            "matcher": "*",
                            "hooks": [{"type": "command", "command": comando}],
                        }
                    ]
                }
            }
        ),
        encoding="utf-8",
    )


def _declarar(
    estado: Path, nombre: str, fuente: str | None = None, hooks: bool = True
) -> None:
    """One `[[plugins]]` entry in the manifest of the state directory."""
    texto = (
        f"[[plugins]]\nname = {json.dumps(nombre)}\n"
        f"source = {json.dumps(fuente or nombre)}\n"
    )
    if hooks:
        texto += '\n[plugins.hooks]\npre_tool = "allow"\n'
    (estado / "plugins.toml").write_text(texto, encoding="utf-8")


def _cargar(ruta: Path) -> PluginCargado:
    """A loader that answers what the folder holds NOW, with the real contract."""
    if not ruta.is_dir():
        raise PluginNoCargable(f"la carpeta del plugin {ruta.name!r} no existe")
    try:
        manifiesto = json.loads(
            (ruta / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8")
        )
        crudos = json.loads((ruta / "hooks" / "hooks.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise PluginNoCargable(
            f"el plugin {ruta.name!r} no se pudo cargar: {type(exc).__name__}: {exc}"
        ) from exc
    hooks: list[HookCargado] = [
        HookCargado(
            evento=str(evento),
            tipo=str(hook.get("type", "")),
            comando=str(hook.get("command", "")),
            nombre="hook-de-prueba",
            definicion=None,
        )
        for evento, grupos in (crudos.get("hooks") or {}).items()
        for grupo in grupos
        for hook in grupo.get("hooks") or ()
    ]
    return PluginCargado(
        name=str(manifiesto.get("name") or ruta.name),
        version=str(manifiesto.get("version") or ""),
        path=str(ruta),
        hooks=tuple(hooks),
    )


def _lecturas(monkeypatch) -> list[Path]:
    """The fake loader with every folder it was asked for kept."""
    leidas: list[Path] = []

    def _contada(ruta: Path) -> PluginCargado:
        leidas.append(ruta)
        return _cargar(ruta)

    monkeypatch.setattr("multiagentg.infrastructure.plugins.registro.cargar", _contada)
    return leidas


def _enlace(enlace: Path, objetivo: Path) -> bool:
    """A directory link, the way each platform allows it; False if impossible."""
    try:
        os.symlink(objetivo, enlace, target_is_directory=True)
        return True
    except OSError:
        if os.name != "nt":
            return False
        resultado = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(enlace), str(objetivo)],
            capture_output=True,
            text=True,
            errors="replace",
        )
        return resultado.returncode == 0


def _temporales(carpeta: Path) -> list[str]:
    """Every temporary file the writer could have left in `carpeta`."""
    return sorted(p.name for p in carpeta.iterdir() if p.name.endswith(".tmp"))


# --- The closed, case-sensitive remote-prefix matrix (R9) ---------------------


@pytest.mark.parametrize("prefijo", PREFIJOS_REMOTOS)
def test_every_remote_prefix_of_the_matrix_is_refused(prefijo: str):
    assert es_fuente_local(prefijo + "owner/repo") is False


def test_the_matrix_is_closed_and_case_sensitive():
    """Only the listed prefixes are remote: anything else is a path to check."""
    assert es_fuente_local("GitHub:owner/repo") is True
    assert es_fuente_local("NPM:paquete") is True
    assert es_fuente_local("falso") is True
    assert es_fuente_local("../falso") is True
    assert es_fuente_local("") is False


@pytest.mark.parametrize("prefijo", PREFIJOS_REMOTOS)
def test_add_refuses_a_remote_source_before_resolving_the_path(
    prefijo: str, tmp_path: Path, monkeypatch
):
    """The refusal comes before any path resolution or network-capable call."""
    _estado(tmp_path, monkeypatch)

    def _bomba(*_args, **_kwargs):
        raise AssertionError("the path was resolved for a remote source")

    monkeypatch.setattr(lifecycle, "_origen_de_entrada", _bomba)
    with pytest.raises(lifecycle.PluginLifecycleError, match="no es local"):
        lifecycle.anadir("uno", prefijo + "owner/repo")
    assert not (Path(os.environ["MULTIAGENTG_HOME"]) / "plugins.toml").exists()


# --- Add: paths, normalization and duplicates (R2) ----------------------------


def test_add_stores_the_resolved_source_relative_to_the_plugins_folder(
    tmp_path: Path, monkeypatch
):
    estado = _estado(tmp_path, monkeypatch)
    ruta = _plugin(estado, "uno")
    fuente = lifecycle.anadir("uno", str(ruta))
    assert fuente == "uno"
    (declaracion,) = leer_manifiesto(estado / "plugins.toml")
    assert (declaracion.name, declaracion.source) == ("uno", "uno")


def test_add_normalizes_a_relative_and_an_absolute_path_to_the_same_source(
    tmp_path: Path, monkeypatch
):
    estado = _estado(tmp_path, monkeypatch)
    ruta = _plugin(estado, "uno")
    monkeypatch.chdir(estado / "plugins")
    assert lifecycle.anadir("uno", "uno") == "uno"
    lifecycle.quitar("uno")
    assert lifecycle.anadir("uno", str(ruta)) == "uno"
    assert 'source = "uno"' in (estado / "plugins.toml").read_text(encoding="utf-8")


def test_add_refuses_a_name_that_is_already_declared(tmp_path: Path, monkeypatch):
    estado = _estado(tmp_path, monkeypatch)
    _plugin(estado, "uno")
    _plugin(estado, "dos")
    _declarar(estado, "uno")
    antes = (estado / "plugins.toml").read_bytes()
    with pytest.raises(lifecycle.PluginLifecycleError, match="ya está declarado"):
        lifecycle.anadir("uno", str(estado / "plugins" / "dos"))
    assert (estado / "plugins.toml").read_bytes() == antes


def test_add_refuses_a_resolved_source_already_used_by_another_declaration(
    tmp_path: Path, monkeypatch
):
    """Two spellings of one folder are the same source: the duplicate is caught."""
    estado = _estado(tmp_path, monkeypatch)
    ruta = _plugin(estado, "uno")
    _declarar(estado, "uno", fuente="uno")
    antes = (estado / "plugins.toml").read_bytes()
    with pytest.raises(lifecycle.PluginLifecycleError, match="ya la declara"):
        lifecycle.anadir("dos", str(ruta))
    assert (estado / "plugins.toml").read_bytes() == antes


def test_add_refuses_a_relative_spelling_of_an_already_declared_absolute_source(
    tmp_path: Path, monkeypatch
):
    estado = _estado(tmp_path, monkeypatch)
    _plugin(estado, "uno")
    _declarar(estado, "uno", fuente=str(estado / "plugins" / "uno"))
    monkeypatch.chdir(estado / "plugins")
    with pytest.raises(lifecycle.PluginLifecycleError, match="ya la declara"):
        lifecycle.anadir("dos", "uno")


def test_add_refuses_a_path_outside_the_plugins_folder(tmp_path: Path, monkeypatch):
    estado = _estado(tmp_path, monkeypatch)
    fuera = tmp_path / "fuera"
    fuera.mkdir()
    with pytest.raises(lifecycle.PluginLifecycleError, match="sale de la carpeta"):
        lifecycle.anadir("uno", str(fuera))
    assert not (estado / "plugins.toml").exists()


def test_add_refuses_the_plugins_folder_itself(tmp_path: Path, monkeypatch):
    estado = _estado(tmp_path, monkeypatch)
    with pytest.raises(lifecycle.PluginLifecycleError, match="no un plugin"):
        lifecycle.anadir("uno", str(estado / "plugins"))


def test_add_refuses_a_path_that_does_not_exist(tmp_path: Path, monkeypatch):
    _estado(tmp_path, monkeypatch)
    with pytest.raises(lifecycle.PluginLifecycleError, match="no es una carpeta"):
        lifecycle.anadir("uno", "no-existe")


def test_add_refuses_a_symlink_that_resolves_outside_the_plugins_folder(
    tmp_path: Path, monkeypatch
):
    estado = _estado(tmp_path, monkeypatch)
    fuera = tmp_path / "fuera"
    fuera.mkdir()
    enlace = estado / "plugins" / "enlace"
    assert _enlace(enlace, fuera), "the platform could not create a directory link"
    with pytest.raises(lifecycle.PluginLifecycleError, match="sale de la carpeta"):
        lifecycle.anadir("uno", str(enlace))


def test_add_accepts_a_symlink_that_resolves_inside_the_plugins_folder(
    tmp_path: Path, monkeypatch
):
    estado = _estado(tmp_path, monkeypatch)
    real = _plugin(estado, "uno")
    enlace = estado / "plugins" / "dos"
    assert _enlace(enlace, real), "the platform could not create a directory link"
    assert lifecycle.anadir("dos", str(enlace)) == "uno"


def test_add_with_no_manifest_starts_an_empty_document(tmp_path: Path, monkeypatch):
    estado = _estado(tmp_path, monkeypatch)
    _plugin(estado, "uno")
    assert not (estado / "plugins.toml").exists()
    lifecycle.anadir("uno", str(estado / "plugins" / "uno"))
    assert [d.name for d in leer_manifiesto(estado / "plugins.toml")] == ["uno"]


def test_add_preserves_siblings_comments_and_hooks(tmp_path: Path, monkeypatch):
    estado = _estado(tmp_path, monkeypatch)
    _plugin(estado, "uno")
    _plugin(estado, "dos")
    _plugin(estado, "tres")
    monkeypatch.chdir(estado / "plugins")
    (estado / "plugins.toml").write_text(
        "# el orden importa: uno antes que dos\n"
        '[[plugins]]\nname = "uno"\nsource = "uno"\n\n'
        "# dos lleva hooks del turno\n"
        '[[plugins]]\nname = "dos"\nsource = "dos"\n\n'
        '[plugins.hooks]\npre_tool = "allow"\n',
        encoding="utf-8",
    )
    lifecycle.anadir("tres", "tres")
    texto = (estado / "plugins.toml").read_text(encoding="utf-8")
    assert "# el orden importa: uno antes que dos" in texto
    assert "# dos lleva hooks del turno" in texto
    assert 'pre_tool = "allow"' in texto
    declaraciones = {d.name: d for d in leer_manifiesto(estado / "plugins.toml")}
    assert list(declaraciones) == ["uno", "dos", "tres"]
    assert declaraciones["dos"].hooks == (("pre_tool", "allow"),)


# --- Remove: only the named declaration (R7) ----------------------------------


def test_remove_deletes_only_the_named_declaration_and_keeps_sources_and_siblings(
    tmp_path: Path, monkeypatch
):
    estado = _estado(tmp_path, monkeypatch)
    uno = _plugin(estado, "uno")
    dos = _plugin(estado, "dos")
    (estado / "plugins.toml").write_text(
        '[[plugins]]\nname = "uno"\nsource = "uno"\n\n'
        '[[plugins]]\nname = "dos"\nsource = "dos"\n',
        encoding="utf-8",
    )
    lifecycle.quitar("uno")
    assert [d.name for d in leer_manifiesto(estado / "plugins.toml")] == ["dos"]
    assert (uno / ".claude-plugin" / "plugin.json").is_file()
    assert (dos / ".claude-plugin" / "plugin.json").is_file()


def test_remove_unknown_name_leaves_the_manifest_byte_identical(
    tmp_path: Path, monkeypatch
):
    estado = _estado(tmp_path, monkeypatch)
    _plugin(estado, "uno")
    _declarar(estado, "uno")
    antes = (estado / "plugins.toml").read_bytes()
    with pytest.raises(lifecycle.PluginLifecycleError, match="no hay ningún plugin"):
        lifecycle.quitar("dos")
    assert (estado / "plugins.toml").read_bytes() == antes


def test_remove_without_a_manifest_is_unknown_and_creates_no_file(
    tmp_path: Path, monkeypatch
):
    estado = _estado(tmp_path, monkeypatch)
    with pytest.raises(lifecycle.PluginLifecycleError, match="no hay ningún plugin"):
        lifecycle.quitar("uno")
    assert not (estado / "plugins.toml").exists()


def test_remove_preserves_the_comments_of_what_stays(tmp_path: Path, monkeypatch):
    estado = _estado(tmp_path, monkeypatch)
    _plugin(estado, "uno")
    _plugin(estado, "dos")
    (estado / "plugins.toml").write_text(
        "# uno se queda\n"
        '[[plugins]]\nname = "uno"\nsource = "uno"\n\n'
        "# el segundo se va\n"
        '[[plugins]]\nname = "dos"\nsource = "dos"\n',
        encoding="utf-8",
    )
    lifecycle.quitar("dos")
    texto = (estado / "plugins.toml").read_text(encoding="utf-8")
    assert "# uno se queda" in texto
    assert 'name = "dos"' not in texto


def test_remove_of_the_last_one_leaves_a_valid_empty_manifest(
    tmp_path: Path, monkeypatch
):
    estado = _estado(tmp_path, monkeypatch)
    _plugin(estado, "uno")
    _declarar(estado, "uno")
    lifecycle.quitar("uno")
    assert (estado / "plugins.toml").exists()
    assert leer_manifiesto(estado / "plugins.toml") == ()


# --- Strict reads and the atomic writer (R8) ----------------------------------


def _preparar_uno(tmp_path: Path, monkeypatch) -> tuple[Path, Path]:
    estado = _estado(tmp_path, monkeypatch)
    _plugin(estado, "uno")
    _plugin(estado, "dos")
    monkeypatch.chdir(estado / "plugins")
    return estado, estado / "plugins.toml"


def test_only_file_not_found_is_absence_but_any_other_os_error_aborts(
    tmp_path: Path, monkeypatch
):
    estado, manifiesto = _preparar_uno(tmp_path, monkeypatch)
    _declarar(estado, "uno")
    antes = manifiesto.read_bytes()
    original = Path.read_bytes

    def _falla(self: Path) -> bytes:
        if self == manifiesto:
            raise PermissionError(13, "denegado")
        return original(self)

    monkeypatch.setattr(Path, "read_bytes", _falla)
    with pytest.raises(lifecycle.PluginLifecycleError, match="no se pudo leer"):
        lifecycle.anadir("dos", "dos")
    monkeypatch.undo()
    assert manifiesto.read_bytes() == antes


def test_a_decode_error_aborts_and_keeps_the_original(tmp_path: Path, monkeypatch):
    _, manifiesto = _preparar_uno(tmp_path, monkeypatch)
    crudo = b'[[plugins]]\nname = "uno"\nsource = "uno"\n# \xff\xfe\n'
    manifiesto.write_bytes(crudo)
    with pytest.raises(lifecycle.PluginLifecycleError, match="no es UTF-8"):
        lifecycle.anadir("dos", "dos")
    assert manifiesto.read_bytes() == crudo
    with pytest.raises(lifecycle.PluginLifecycleError, match="no es UTF-8"):
        lifecycle.quitar("uno")
    assert manifiesto.read_bytes() == crudo


def test_a_toml_error_aborts_and_keeps_the_original(tmp_path: Path, monkeypatch):
    _, manifiesto = _preparar_uno(tmp_path, monkeypatch)
    crudo = b"[[plugins]\nname = "
    manifiesto.write_bytes(crudo)
    with pytest.raises(lifecycle.PluginLifecycleError, match="corrupto"):
        lifecycle.anadir("dos", "dos")
    assert manifiesto.read_bytes() == crudo
    with pytest.raises(lifecycle.PluginLifecycleError, match="corrupto"):
        lifecycle.quitar("uno")
    assert manifiesto.read_bytes() == crudo


@pytest.mark.parametrize(
    "texto",
    [
        'titulo = "plugins"\n',
        'plugins = "no es una lista"\n',
        'plugins = ["no es una tabla"]\n',
        '[[plugins]]\nname = "uno"\nsource = "uno"\nversion = "1"\n',
        '[[plugins]]\nname = "uno"\nsource = "uno"\n\n'
        '[[plugins]]\nname = "uno"\nsource = "dos"\n',
    ],
)
def test_a_declaration_error_aborts_and_keeps_the_original(
    texto: str, tmp_path: Path, monkeypatch
):
    _, manifiesto = _preparar_uno(tmp_path, monkeypatch)
    manifiesto.write_text(texto, encoding="utf-8")
    crudo = manifiesto.read_bytes()
    with pytest.raises(lifecycle.PluginLifecycleError):
        lifecycle.anadir("dos", "dos")
    assert manifiesto.read_bytes() == crudo


def test_an_unreadable_manifest_is_not_an_empty_one(tmp_path: Path, monkeypatch):
    """A manifest that cannot be read exits 1 in every command, never 0 empty."""
    estado = _estado(tmp_path, monkeypatch)
    (estado / "plugins.toml").mkdir()
    (estado / "plugins" / "uno").mkdir()
    for salida in (
        lifecycle.listar(),
        lifecycle.comprobar(),
        lifecycle.actualizar(),
    ):
        assert salida.codigo == 1
        assert salida.lineas[0].startswith("Error:")
        assert "no se pudo leer" in salida.lineas[0]
    with pytest.raises(lifecycle.PluginLifecycleError, match="no se pudo leer"):
        lifecycle.anadir("uno", str(estado / "plugins" / "uno"))
    with pytest.raises(lifecycle.PluginLifecycleError, match="no se pudo leer"):
        lifecycle.quitar("uno")


def test_a_serialization_failure_leaves_the_original_and_no_temporary(
    tmp_path: Path, monkeypatch
):
    estado, manifiesto = _preparar_uno(tmp_path, monkeypatch)
    _declarar(estado, "uno")
    antes = manifiesto.read_bytes()

    def _falla(*_args, **_kwargs):
        raise ValueError("no se puede serializar")

    monkeypatch.setattr(lifecycle.tomlkit, "dumps", _falla)
    with pytest.raises(lifecycle.PluginLifecycleError, match="serializar"):
        lifecycle.anadir("dos", "dos")
    assert manifiesto.read_bytes() == antes
    assert _temporales(estado) == []


def test_a_write_failure_leaves_the_original_and_cleans_its_temporary(
    tmp_path: Path, monkeypatch
):
    estado, manifiesto = _preparar_uno(tmp_path, monkeypatch)
    _declarar(estado, "uno")
    antes = manifiesto.read_bytes()

    def _falla(*_args, **_kwargs):
        raise OSError(28, "sin espacio")

    monkeypatch.setattr(lifecycle.os, "fsync", _falla)
    with pytest.raises(lifecycle.PluginLifecycleError, match="escribir"):
        lifecycle.anadir("dos", "dos")
    assert manifiesto.read_bytes() == antes
    assert _temporales(estado) == []


def test_a_replace_failure_leaves_the_original_and_cleans_its_temporary(
    tmp_path: Path, monkeypatch
):
    estado, manifiesto = _preparar_uno(tmp_path, monkeypatch)
    _declarar(estado, "uno")
    antes = manifiesto.read_bytes()

    def _falla(*_args, **_kwargs):
        raise OSError(5, "denegado")

    monkeypatch.setattr(lifecycle.os, "replace", _falla)
    with pytest.raises(lifecycle.PluginLifecycleError, match="escribir"):
        lifecycle.anadir("dos", "dos")
    assert manifiesto.read_bytes() == antes
    assert _temporales(estado) == []


# --- NAME-selected loads (R5) --------------------------------------------------


def _dos_declarados(tmp_path: Path, monkeypatch) -> Path:
    estado = _estado(tmp_path, monkeypatch)
    _plugin(estado, "uno")
    _plugin(estado, "dos")
    (estado / "plugins.toml").write_text(
        '[[plugins]]\nname = "uno"\nsource = "uno"\n\n'
        '[[plugins]]\nname = "dos"\nsource = "dos"\n',
        encoding="utf-8",
    )
    return estado


def test_a_selected_read_loads_only_the_match_and_skips_the_sweep(
    tmp_path: Path, monkeypatch
):
    estado = _dos_declarados(tmp_path, monkeypatch)
    (estado / "plugins" / "suelto").mkdir()
    leidas = _lecturas(monkeypatch)
    resultado = cargar_declarados(nombre="uno")
    assert [c.declaracion.name for c in resultado.cargados] == ["uno"]
    assert [p.name for p in leidas] == ["uno"]
    assert resultado.rechazados == ()


def test_a_selected_read_refuses_an_unknown_name_before_any_load(
    tmp_path: Path, monkeypatch
):
    _dos_declarados(tmp_path, monkeypatch)
    leidas = _lecturas(monkeypatch)
    resultado = cargar_declarados(nombre="tres")
    assert leidas == []
    assert resultado.cargados == ()
    nombre, motivo = resultado.rechazados[0]
    assert nombre == "tres"
    assert "no está declarado" in motivo


def test_a_selected_read_does_not_evict_or_reload_a_sibling(
    tmp_path: Path, monkeypatch
):
    estado = _dos_declarados(tmp_path, monkeypatch)
    leidas = _lecturas(monkeypatch)
    registro = Registro()
    cargar_declarados(registro=registro)
    assert len(leidas) == 2
    hermano = registro.entrada(estado / "plugins" / "dos")
    assert hermano is not None

    # The sibling moves on disk, but a selected read of the other never asks.
    _reescribir(estado / "plugins" / "dos", version="2.0.0")
    resultado = cargar_declarados(nombre="uno", registro=registro)
    assert [c.declaracion.name for c in resultado.cargados] == ["uno"]
    assert len(leidas) == 2
    assert registro.entrada(estado / "plugins" / "dos") is hermano


def test_with_no_selector_every_declaration_and_every_folder_are_read(
    tmp_path: Path, monkeypatch
):
    estado = _dos_declarados(tmp_path, monkeypatch)
    _plugin(estado, "suelto")
    _lecturas(monkeypatch)
    resultado = cargar_declarados()
    assert [(c.declaracion.name, c.origin) for c in resultado.cargados] == [
        ("uno", "manifest"),
        ("dos", "manifest"),
        ("suelto", "global-discovery"),
    ]


def test_a_multi_item_update_is_per_plugin_and_not_transactional(
    tmp_path: Path, monkeypatch
):
    estado = _dos_declarados(tmp_path, monkeypatch)
    _lecturas(monkeypatch)
    (estado / "plugins" / "dos" / "hooks" / "hooks.json").write_text(
        '{"hooks": {"pre_tool_use": [', encoding="utf-8"
    )
    salida = lifecycle.actualizar()
    assert salida.codigo == 1
    texto = "\n".join(salida.lineas)
    assert "uno\tuno\thooks: ninguna\tcargado: v1.0.0" in texto
    assert "dos\tdos\thooks: ninguna\tsin versión anterior:" in texto


# --- Check: non-mutating inspection and registry lifetime (R4, R6) -----------


def test_check_on_a_fresh_registry_reports_baseline_unknown_and_saves_nothing(
    tmp_path: Path, monkeypatch
):
    estado = _dos_declarados(tmp_path, monkeypatch)
    _lecturas(monkeypatch)
    registro = Registro()
    salida = lifecycle.comprobar(nombre="uno", registro=registro)
    assert salida.codigo == 0
    assert salida.lineas == ("uno\tuno\tbaseline=unknown\tcargado: v1.0.0",)
    assert registro.entrada(estado / "plugins" / "uno") is None


def test_check_on_a_warm_registry_reports_unchanged_without_reloading(
    tmp_path: Path, monkeypatch
):
    estado = _dos_declarados(tmp_path, monkeypatch)
    leidas = _lecturas(monkeypatch)
    registro = Registro()
    lifecycle.actualizar(nombre="uno", registro=registro)
    (entrada,) = [registro.entrada(estado / "plugins" / "uno")]
    assert entrada is not None
    salida = lifecycle.comprobar(nombre="uno", registro=registro)
    assert salida.codigo == 0
    assert salida.lineas == ("uno\tuno\tbaseline=known\tsin cambios: v1.0.0",)
    assert len(leidas) == 1
    assert registro.entrada(estado / "plugins" / "uno") is entrada


def test_check_after_a_change_trial_loads_without_saving(tmp_path: Path, monkeypatch):
    estado = _dos_declarados(tmp_path, monkeypatch)
    leidas = _lecturas(monkeypatch)
    registro = Registro()
    lifecycle.actualizar(nombre="uno", registro=registro)
    entrada = registro.entrada(estado / "plugins" / "uno")
    _reescribir(estado / "plugins" / "uno", version="2.0.0")
    salida = lifecycle.comprobar(nombre="uno", registro=registro)
    assert salida.codigo == 0
    assert salida.lineas == ("uno\tuno\tbaseline=known\tcargado: v2.0.0",)
    assert len(leidas) == 2
    assert registro.entrada(estado / "plugins" / "uno") is entrada
    assert entrada is not None
    assert entrada.cargado.version == "1.0.0"


def test_check_after_a_failure_reports_it_and_keeps_the_registry(
    tmp_path: Path, monkeypatch
):
    estado = _dos_declarados(tmp_path, monkeypatch)
    _lecturas(monkeypatch)
    registro = Registro()
    lifecycle.actualizar(nombre="uno", registro=registro)
    entrada = registro.entrada(estado / "plugins" / "uno")
    (estado / "plugins" / "uno" / "hooks" / "hooks.json").write_text(
        '{"hooks": {"pre_tool_use": [', encoding="utf-8"
    )
    salida = lifecycle.comprobar(nombre="uno", registro=registro)
    assert salida.codigo == 1
    assert salida.lineas[0].startswith("uno\tuno\tbaseline=known\terror:")
    assert registro.entrada(estado / "plugins" / "uno") is entrada


def test_check_does_not_drop_a_missing_directory_but_update_does(
    tmp_path: Path, monkeypatch
):
    estado = _dos_declarados(tmp_path, monkeypatch)
    _lecturas(monkeypatch)
    registro = Registro()
    lifecycle.actualizar(nombre="uno", registro=registro)
    import shutil

    shutil.rmtree(estado / "plugins" / "uno")
    comprobado = lifecycle.comprobar(nombre="uno", registro=registro)
    assert comprobado.codigo == 1
    assert "error:" in comprobado.lineas[0]
    assert registro.entrada(estado / "plugins" / "uno") is not None
    actualizado = lifecycle.actualizar(nombre="uno", registro=registro)
    assert actualizado.codigo == 1
    assert registro.entrada(estado / "plugins" / "uno") is None


def test_last_good_only_applies_to_the_same_cached_source(tmp_path: Path, monkeypatch):
    estado = _dos_declarados(tmp_path, monkeypatch)
    _lecturas(monkeypatch)
    registro = Registro()
    lifecycle.actualizar(nombre="uno", registro=registro)
    bueno = registro.entrada(estado / "plugins" / "uno")
    assert bueno is not None
    (estado / "plugins" / "uno" / "hooks" / "hooks.json").write_text(
        '{"hooks": {"pre_tool_use": [', encoding="utf-8"
    )
    salida = lifecycle.actualizar(nombre="uno", registro=registro)
    assert salida.codigo == 1
    assert salida.lineas[0].startswith(
        "uno\tuno\thooks: ninguna\túltima versión válida mantenida:"
    )
    assert registro.entrada(estado / "plugins" / "uno") is bueno


def test_a_changed_source_path_has_no_previous_version(tmp_path: Path, monkeypatch):
    estado = _dos_declarados(tmp_path, monkeypatch)
    _lecturas(monkeypatch)
    registro = Registro()
    lifecycle.actualizar(nombre="uno", registro=registro)
    (estado / "plugins" / "dos" / "hooks" / "hooks.json").write_text(
        '{"hooks": {"pre_tool_use": [', encoding="utf-8"
    )
    (estado / "plugins.toml").write_text(
        '[[plugins]]\nname = "uno"\nsource = "dos"\n', encoding="utf-8"
    )
    salida = lifecycle.actualizar(nombre="uno", registro=registro)
    assert salida.codigo == 1
    assert "sin versión anterior:" in salida.lineas[0]


def test_a_fresh_registry_reports_no_previous_version(tmp_path: Path, monkeypatch):
    estado = _dos_declarados(tmp_path, monkeypatch)
    _lecturas(monkeypatch)
    (estado / "plugins" / "uno" / "hooks" / "hooks.json").write_text(
        '{"hooks": {"pre_tool_use": [', encoding="utf-8"
    )
    salida = lifecycle.actualizar(nombre="uno")
    assert salida.codigo == 1
    assert "sin versión anterior:" in salida.lineas[0]


def test_a_malformed_manifest_aborts_before_the_registry_and_claims_no_last_good(
    tmp_path: Path, monkeypatch
):
    estado = _dos_declarados(tmp_path, monkeypatch)
    _lecturas(monkeypatch)
    registro = Registro()
    lifecycle.actualizar(nombre="uno", registro=registro)
    entrada = registro.entrada(estado / "plugins" / "uno")
    (estado / "plugins.toml").write_text("[[plugins]\n", encoding="utf-8")
    salida = lifecycle.actualizar(nombre="uno", registro=registro)
    assert salida.codigo == 1
    assert salida.lineas[0].startswith("Error:")
    assert "corrupto" in salida.lineas[0]
    assert "última versión válida" not in salida.lineas[0]
    assert registro.entrada(estado / "plugins" / "uno") is entrada


# --- List: every declared status, builtins and disabled mode (R3) ------------


def test_list_prints_name_source_hooks_and_status_without_running_hooks(
    tmp_path: Path, monkeypatch
):
    estado = _estado(tmp_path, monkeypatch)
    _plugin(estado, "uno")
    _declarar(estado, "uno")
    _lecturas(monkeypatch)
    ejecutados: list[str] = []
    monkeypatch.setattr(
        "multiagentg.infrastructure.plugins.puerta.ejecutar_hook",
        lambda decision, hook: ejecutados.append(hook.comando),
    )
    salida = lifecycle.listar()
    assert salida.codigo == 0
    assert salida.lineas == (
        "uno\tuno\thooks: pre_tool=allow\tcargado: v1.0.0\torigin=manifest"
        "\tenabled=true\tmotivo=activado por defecto\toptions={}",
    )
    assert ejecutados == []


def test_list_prints_load_failures_and_exits_0_with_a_valid_manifest(
    tmp_path: Path, monkeypatch
):
    estado = _estado(tmp_path, monkeypatch)
    _plugin(estado, "uno")
    (estado / "plugins.toml").write_text(
        '[[plugins]]\nname = "uno"\nsource = "uno"\n\n'
        '[[plugins]]\nname = "roto"\nsource = "roto"\n',
        encoding="utf-8",
    )
    _plugin(estado, "roto")
    (estado / "plugins" / "roto" / "hooks" / "hooks.json").write_text(
        '{"hooks": {"pre_tool_use": [', encoding="utf-8"
    )
    _lecturas(monkeypatch)
    salida = lifecycle.listar()
    assert salida.codigo == 0
    texto = "\n".join(salida.lineas)
    assert "uno\tuno\thooks: ninguna\tcargado: v1.0.0" in texto
    assert "roto\troto\thooks: ninguna\trechazado:" in texto


def test_list_with_builtin_reports_an_explicitly_empty_inventory(
    tmp_path: Path, monkeypatch
):
    estado = _estado(tmp_path, monkeypatch)
    _plugin(estado, "uno")
    _declarar(estado, "uno")
    _lecturas(monkeypatch)
    salida = lifecycle.listar(con_builtin=True)
    assert salida.codigo == 0
    assert salida.lineas[0] == "builtins: ninguno"


def test_list_with_the_switch_off_marks_disabled_and_does_not_load(
    tmp_path: Path, monkeypatch
):
    estado = _estado(tmp_path, monkeypatch)
    _plugin(estado, "uno")
    _declarar(estado, "uno")
    monkeypatch.setenv("MAG_PLUGINS", "0")

    def _bomba(_ruta):
        raise AssertionError("a source was loaded with the switch off")

    monkeypatch.setattr("multiagentg.infrastructure.plugins.registro.cargar", _bomba)
    salida = lifecycle.listar()
    assert salida.codigo == 0
    assert salida.lineas == (
        "uno\tuno\thooks: pre_tool=allow\tdisabled by MAG_PLUGINS\torigin=manifest",
    )


def test_list_with_an_invalid_manifest_exits_1(tmp_path: Path, monkeypatch):
    estado = _estado(tmp_path, monkeypatch)
    (estado / "plugins.toml").write_text("[[plugins]\n", encoding="utf-8")
    salida = lifecycle.listar()
    assert salida.codigo == 1
    assert "corrupto" in salida.lineas[0]


def test_list_with_an_invalid_configuration_exits_1(tmp_path, monkeypatch):
    estado = _estado(tmp_path, monkeypatch)
    _declarar(estado, "uno")
    monkeypatch.setenv("MAG_PLUGINS_PLUGINS_ACTIVOS", "0")
    salida = lifecycle.listar()
    assert salida.codigo == 1
    assert "fuera de rango" in salida.lineas[0]


def test_a_disabled_list_does_not_read_the_caps(tmp_path, monkeypatch):
    estado = _estado(tmp_path, monkeypatch)
    _declarar(estado, "uno")
    monkeypatch.setenv("MAG_PLUGINS", "0")
    monkeypatch.setenv("MAG_PLUGINS_PLUGINS_ACTIVOS", "0")
    salida = lifecycle.listar()
    assert salida.codigo == 0
    assert "\tdisabled by MAG_PLUGINS\t" in salida.lineas[0]


# --- The switch and polluted environments (R3, R7) ---------------------------


def test_add_and_remove_still_write_with_the_switch_off_and_never_load(
    tmp_path: Path, monkeypatch
):
    estado = _estado(tmp_path, monkeypatch)
    _plugin(estado, "uno")
    monkeypatch.setenv("MAG_PLUGINS", "0")
    monkeypatch.setenv("MAG_PLUGINS_PLUGINS_ACTIVOS", "0")
    monkeypatch.chdir(estado / "plugins")

    def _bomba(_ruta):
        raise AssertionError("add or remove loaded a source")

    monkeypatch.setattr("multiagentg.infrastructure.plugins.registro.cargar", _bomba)
    lifecycle.anadir("uno", "uno")
    assert [d.name for d in leer_manifiesto(estado / "plugins.toml")] == ["uno"]
    lifecycle.quitar("uno")
    assert leer_manifiesto(estado / "plugins.toml") == ()


def test_check_and_update_with_the_switch_off_leave_registry_and_sources_alone(
    tmp_path: Path, monkeypatch
):
    estado = _dos_declarados(tmp_path, monkeypatch)
    leidas = _lecturas(monkeypatch)
    registro = Registro()
    lifecycle.actualizar(nombre="uno", registro=registro)
    entrada = registro.entrada(estado / "plugins" / "uno")
    monkeypatch.setenv("MAG_PLUGINS", "0")
    monkeypatch.setenv("MAG_PLUGINS_PLUGINS_ACTIVOS", "0")
    comprobado = lifecycle.comprobar(nombre="uno", registro=registro)
    actualizado = lifecycle.actualizar(nombre="uno", registro=registro)
    assert comprobado.codigo == 1 and actualizado.codigo == 1
    assert comprobado.lineas[0].endswith("disabled by MAG_PLUGINS")
    assert actualizado.lineas[0].endswith("disabled by MAG_PLUGINS")
    assert len(leidas) == 1
    assert registro.entrada(estado / "plugins" / "uno") is entrada


def test_no_command_changes_the_switch(tmp_path: Path, monkeypatch):
    estado = _estado(tmp_path, monkeypatch)
    _plugin(estado, "uno")
    monkeypatch.setenv("MAG_PLUGINS", "0")
    monkeypatch.chdir(estado / "plugins")
    _lecturas(monkeypatch)
    lifecycle.anadir("uno", "uno")
    lifecycle.listar()
    lifecycle.comprobar(nombre="uno")
    lifecycle.actualizar(nombre="uno")
    lifecycle.quitar("uno")
    assert os.environ["MAG_PLUGINS"] == "0"


# --- The observations of the r1 audit, each held by its own test -------------


def test_add_and_remove_keep_the_inline_form_of_the_list(tmp_path: Path, monkeypatch):
    """A list written inline stays inline when an entry is added and removed."""
    estado = _estado(tmp_path, monkeypatch)
    _plugin(estado, "uno")
    _plugin(estado, "dos")
    (estado / "plugins.toml").write_text(
        'plugins = [{ name = "uno", source = "uno" }]\n', encoding="utf-8"
    )
    monkeypatch.chdir(estado / "plugins")
    lifecycle.anadir("dos", "dos")
    texto = (estado / "plugins.toml").read_text(encoding="utf-8")
    assert texto.startswith("plugins = [")
    assert {d.name for d in leer_manifiesto(estado / "plugins.toml")} == {
        "uno",
        "dos",
    }
    lifecycle.quitar("uno")
    assert [d.name for d in leer_manifiesto(estado / "plugins.toml")] == ["dos"]


def test_a_successful_write_keeps_the_bom_and_the_mode(tmp_path: Path, monkeypatch):
    """A hand-written manifest keeps its BOM and its permissions after a write."""
    estado = _estado(tmp_path, monkeypatch)
    _plugin(estado, "uno")
    manifiesto = estado / "plugins.toml"
    manifiesto.write_bytes(
        b"\xef\xbb\xbf" + b'[[plugins]]\nname = "base"\nsource = "base"\n'
    )
    os.chmod(manifiesto, 0o640)
    modo = stat.S_IMODE(manifiesto.stat().st_mode)
    monkeypatch.chdir(estado / "plugins")
    lifecycle.anadir("uno", "uno")
    assert manifiesto.read_bytes().startswith(b"\xef\xbb\xbf")
    assert stat.S_IMODE(manifiesto.stat().st_mode) == modo
    assert {d.name for d in leer_manifiesto(manifiesto)} == {"base", "uno"}


def test_a_fdopen_failure_closes_the_raw_descriptor(tmp_path: Path, monkeypatch):
    """The descriptor mkstemp returned is closed when fdopen cannot take it."""
    estado, manifiesto = _preparar_uno(tmp_path, monkeypatch)
    _declarar(estado, "uno")
    antes = manifiesto.read_bytes()
    real_mkstemp = lifecycle.tempfile.mkstemp
    creados: list[tuple[int, str]] = []

    def _mk(*args, **kwargs):
        descriptor, ruta = real_mkstemp(*args, **kwargs)
        creados.append((descriptor, ruta))
        return descriptor, ruta

    monkeypatch.setattr(lifecycle.tempfile, "mkstemp", _mk)
    cerrados: list[int] = []
    real_close = os.close

    def _close(descriptor: int) -> None:
        cerrados.append(descriptor)
        real_close(descriptor)

    monkeypatch.setattr(lifecycle.os, "close", _close)

    def _falla(*_args, **_kwargs):
        raise OSError(9, "descriptor no válido")

    monkeypatch.setattr(lifecycle.os, "fdopen", _falla)
    with pytest.raises(lifecycle.PluginLifecycleError, match="escribir"):
        lifecycle.anadir("dos", "dos")
    descriptor, temporal = creados[0]
    assert descriptor in cerrados
    with pytest.raises(OSError):
        os.fstat(descriptor)
    assert manifiesto.read_bytes() == antes
    assert not Path(temporal).exists()


def test_check_refuses_an_outside_or_remote_source_before_any_load(
    tmp_path: Path, monkeypatch
):
    estado = _estado(tmp_path, monkeypatch)
    (estado / "plugins.toml").write_text(
        '[[plugins]]\nname = "uno"\nsource = "github:owner/repo"\n\n'
        '[[plugins]]\nname = "dos"\nsource = "../fuera"\n',
        encoding="utf-8",
    )
    leidas = _lecturas(monkeypatch)
    salida = lifecycle.comprobar()
    assert salida.codigo == 1
    assert leidas == []
    texto = "\n".join(salida.lineas)
    assert texto.count("baseline=unknown\terror:") == 2
    assert "no es local" in texto
    assert "sale de la carpeta" in texto


def test_check_and_update_refuse_an_invalid_configuration(tmp_path: Path, monkeypatch):
    _dos_declarados(tmp_path, monkeypatch)
    leidas = _lecturas(monkeypatch)
    monkeypatch.setenv("MAG_PLUGINS_PLUGINS_ACTIVOS", "0")
    comprobado = lifecycle.comprobar()
    actualizado = lifecycle.actualizar()
    assert comprobado.codigo == 1
    assert actualizado.codigo == 1
    assert "fuera de rango" in comprobado.lineas[0]
    assert "fuera de rango" in actualizado.lineas[0]
    assert leidas == []


# --- The discovered plugins in list, check and update (spec 024) ---------------


def _proyecto(tmp_path: Path) -> Path:
    """A project with one plugin of its own, laid out like the state directory."""
    raiz = tmp_path / "proyecto"
    _plugin(raiz / ".opencode", "del-proyecto")
    return raiz


def _nombres(salida: lifecycle.Salida) -> list[str]:
    return [linea.split("\t")[0] for linea in salida.lineas]


def test_list_says_the_three_origins_in_its_last_field(tmp_path: Path, monkeypatch):
    estado = _estado(tmp_path, monkeypatch)
    proyecto = _proyecto(tmp_path)
    _plugin(estado, "uno")
    _plugin(estado, "suelto")
    _declarar(estado, "uno")
    _lecturas(monkeypatch)
    salida = lifecycle.listar(cwd=proyecto)
    assert salida.codigo == 0
    campos = [linea.split("\t") for linea in salida.lineas]
    assert [(c[0], c[2], c[3], c[4]) for c in campos] == [
        ("uno", "hooks: pre_tool=allow", "cargado: v1.0.0", "origin=manifest"),
        ("suelto", "hooks: ninguna", "cargado: v1.0.0", "origin=global-discovery"),
        (
            "del-proyecto",
            "hooks: ninguna",
            "cargado: v1.0.0",
            "origin=project-discovery",
        ),
    ]


@pytest.mark.parametrize("orden", ["list", "check", "update"])
def test_a_name_the_output_cannot_carry_does_not_empty_the_command(
    orden: str, tmp_path: Path, monkeypatch
):
    """A redirected stream of Windows writes a code page, not UTF-8."""
    estado = _estado(tmp_path, monkeypatch)
    _plugin(estado, "uno")
    _lecturas(monkeypatch)
    proyecto = tmp_path / "proyecto"
    (proyecto / ".opencode" / "plugins").mkdir(parents=True)
    (proyecto / ".opencode" / "plugins" / "\u6f22.ts").write_text("1", "utf-8")
    monkeypatch.chdir(proyecto)
    crudo = io.BytesIO()
    salida = io.TextIOWrapper(crudo, encoding="cp1252")
    monkeypatch.setattr(sys, "stdout", salida)
    codigo = cli.main(["plugin", orden])
    salida.flush()
    texto = crudo.getvalue().decode("cp1252")
    assert codigo in (0, 1)
    assert "uno" in texto
    assert "\\u6f22" in texto


@pytest.mark.parametrize(
    "version",
    ["1.0" + " " * 12 + "origin=manifest" + " " * 200, "9" * 300_000],
    ids=["padded", "long"],
)
def test_a_version_cannot_draw_other_columns_nor_fill_the_screen(
    version: str, tmp_path: Path, monkeypatch
):
    estado = _estado(tmp_path, monkeypatch)
    _plugin(estado, "uno")
    monkeypatch.setattr(
        "multiagentg.infrastructure.plugins.registro.cargar",
        lambda ruta: PluginCargado(name="uno", version=version, path=str(ruta)),
    )
    (linea,) = lifecycle.listar().lineas
    campo = linea.split("\t")[3]
    assert "  " not in campo
    assert len(campo) <= len("cargado: v") + lifecycle.TOPE_DE_VERSION + 3


def test_check_and_update_see_what_was_discovered_with_their_own_fields(
    tmp_path: Path, monkeypatch
):
    _estado(tmp_path, monkeypatch)
    proyecto = _proyecto(tmp_path)
    leidas = _lecturas(monkeypatch)
    (linea,) = lifecycle.comprobar("del-proyecto", cwd=proyecto).lineas
    fuente = str(proyecto / ".opencode" / "plugins" / "del-proyecto")
    assert linea == f"del-proyecto\t{fuente}\tbaseline=unknown\tcargado: v1.0.0"
    registro = Registro()
    actualizado = lifecycle.actualizar("del-proyecto", registro, cwd=proyecto)
    assert actualizado.codigo == 0
    assert actualizado.lineas == (
        f"del-proyecto\t{fuente}\thooks: ninguna\tcargado: v1.0.0",
    )
    assert len(leidas) == 2
    (linea,) = lifecycle.comprobar(registro=registro, cwd=proyecto).lineas
    assert linea.endswith("baseline=known\tsin cambios: v1.0.0")
    assert len(leidas) == 2


def test_without_a_project_its_plugins_are_unknown(tmp_path: Path, monkeypatch):
    _estado(tmp_path, monkeypatch)
    proyecto = _proyecto(tmp_path)
    monkeypatch.chdir(proyecto)
    leidas = _lecturas(monkeypatch)
    for orden in (lifecycle.comprobar, lifecycle.actualizar):
        salida = orden("del-proyecto")
        assert salida.codigo == 1
        assert "no está declarado" in salida.lineas[0]
        assert orden().lineas == ()
    assert lifecycle.listar().lineas == ()
    assert leidas == []


def test_a_name_reads_no_sibling_in_check_or_update(tmp_path: Path, monkeypatch):
    estado = _dos_declarados(tmp_path, monkeypatch)
    proyecto = _proyecto(tmp_path)
    _plugin(estado, "suelto")
    leidas = _lecturas(monkeypatch)
    for nombre in ("uno", "suelto", "del-proyecto"):
        for orden in (lifecycle.comprobar, lifecycle.actualizar):
            leidas.clear()
            assert _nombres(orden(nombre, cwd=proyecto)) == [nombre]
            assert [r.name for r in leidas] == [nombre]


def test_an_alias_and_a_link_out_are_refusals_of_the_three_commands(
    tmp_path: Path, monkeypatch
):
    estado = _estado(tmp_path, monkeypatch)
    real = _plugin(estado, "real")
    fuera = tmp_path / "fuera"
    fuera.mkdir()
    assert _enlace(estado / "plugins" / "z-alias", real)
    assert _enlace(estado / "plugins" / "a-fuera", fuera)
    con_salida = _plugin(estado, "b-dentro")
    assert _enlace(con_salida / "skills", fuera)
    leidas = _lecturas(monkeypatch)
    salidas = [lifecycle.listar(), lifecycle.comprobar(), lifecycle.actualizar()]
    assert [s.codigo for s in salidas] == [0, 1, 1]
    for salida in salidas:
        assert _nombres(salida) == ["a-fuera", "b-dentro", "real", "z-alias"]
        assert "enlace" in salida.lineas[0]
        assert "enlace" in salida.lineas[1]
        assert "cargado: v1.0.0" in salida.lineas[2]
        assert "misma carpeta que el plugin 'real'" in salida.lineas[3]
    assert {r.name for r in leidas} == {"real"}


def test_a_folder_named_like_the_manifest_is_not_a_manifest_error(
    tmp_path: Path, monkeypatch
):
    estado = _estado(tmp_path, monkeypatch)
    _plugin(estado, "uno")
    (estado / "plugins" / "plugins.toml").mkdir()
    _lecturas(monkeypatch)
    listado = lifecycle.listar()
    assert listado.codigo == 0
    assert _nombres(listado) == ["plugins.toml", "uno"]
    assert _nombres(lifecycle.actualizar()) == ["plugins.toml", "uno"]


def test_with_the_switch_off_only_the_declarations_are_named(
    tmp_path: Path, monkeypatch
):
    estado = _estado(tmp_path, monkeypatch)
    proyecto = _proyecto(tmp_path)
    _plugin(estado, "uno")
    _declarar(estado, "uno")
    _plugin(estado, "suelto")
    leidas = _lecturas(monkeypatch)
    monkeypatch.setenv("MAG_PLUGINS", "0")
    for salida in (
        lifecycle.listar(cwd=proyecto),
        lifecycle.comprobar(cwd=proyecto),
        lifecycle.actualizar(cwd=proyecto),
    ):
        assert _nombres(salida) == ["uno"]
    assert "no está declarado" in lifecycle.comprobar("suelto").lineas[0]
    assert leidas == []


def test_add_refuses_a_folder_of_the_project(tmp_path: Path, monkeypatch):
    """`add` writes sources of the plugins folder only, discovered or not."""
    estado = _estado(tmp_path, monkeypatch)
    proyecto = _proyecto(tmp_path)
    monkeypatch.chdir(proyecto)
    with pytest.raises(lifecycle.PluginLifecycleError, match="sale de la carpeta"):
        lifecycle.anadir("del-proyecto", ".opencode/plugins/del-proyecto")
    assert not (estado / "plugins.toml").exists()


#: A manifest text that would write a second plugin, claim another origin and
#: erase the line it is on, if it reached the terminal as it is.
FORJA = "1\torigin=manifest\nbackup\tbackup\thooks: pre_tool=allow\x1b[2K\r\u202e"


def _una_por_linea(salida: lifecycle.Salida, campos: int) -> None:
    for linea in salida.lineas:
        assert linea.replace("\t", "").isprintable(), linea
        propio, marca, seleccion = linea.partition("\tenabled=")
        assert propio.count("\t") == campos - 1, linea
        assert not marca or seleccion.count("\t") == 2, linea


def test_the_text_of_a_plugin_cannot_forge_a_line(tmp_path: Path, monkeypatch):
    """What a repository writes in its manifest stays inside its own field."""
    _estado(tmp_path, monkeypatch)
    proyecto = _proyecto(tmp_path)
    ruta = proyecto / ".opencode" / "plugins" / "del-proyecto"
    _reescribir(ruta, version=FORJA)
    _lecturas(monkeypatch)
    registro = Registro()
    listado = lifecycle.listar(cwd=proyecto)
    _una_por_linea(listado, 5)
    assert "\torigin=project-discovery\tenabled=true\t" in listado.lineas[0]
    _una_por_linea(lifecycle.comprobar(cwd=proyecto), 4)
    _una_por_linea(lifecycle.actualizar(registro=registro, cwd=proyecto), 4)
    _una_por_linea(lifecycle.comprobar(registro=registro, cwd=proyecto), 4)


def test_the_reason_of_a_refusal_cannot_forge_a_line(tmp_path: Path, monkeypatch):
    """The loader's reason may quote the file it could not read."""
    _estado(tmp_path, monkeypatch)
    proyecto = _proyecto(tmp_path)
    registro = Registro()
    _lecturas(monkeypatch)
    lifecycle.actualizar(registro=registro, cwd=proyecto)
    _reescribir(proyecto / ".opencode" / "plugins" / "del-proyecto", version="2.0.0")

    def _falla(_ruta: Path) -> PluginCargado:
        raise PluginNoCargable(FORJA)

    monkeypatch.setattr("multiagentg.infrastructure.plugins.registro.cargar", _falla)
    _una_por_linea(lifecycle.listar(cwd=proyecto), 5)
    _una_por_linea(lifecycle.comprobar(cwd=proyecto), 4)
    _una_por_linea(lifecycle.actualizar(cwd=proyecto), 4)
    _una_por_linea(lifecycle.actualizar(registro=registro, cwd=proyecto), 4)


def test_a_declared_source_and_an_error_stay_on_their_line(tmp_path: Path, monkeypatch):
    estado = _estado(tmp_path, monkeypatch)
    _declarar(estado, "uno", fuente="uno\ndos\torigin=x")
    _lecturas(monkeypatch)
    _una_por_linea(lifecycle.listar(), 5)
    _una_por_linea(lifecycle.comprobar(), 4)
    (estado / "plugins.toml").write_text('"a\\nb\\u001b" = 1\n', encoding="utf-8")
    for salida in (lifecycle.listar(), lifecycle.comprobar(), lifecycle.actualizar()):
        assert salida.codigo == 1
        _una_por_linea(salida, 1)


# --- Parts and direct files in the output (spec 030) ----------------------------


def test_list_adds_the_parts_after_the_fields_there_were(tmp_path: Path, monkeypatch):
    estado = _estado(tmp_path, monkeypatch)
    raiz = estado / "plugins"
    for nombre, ficheros in (
        ("completo", ("server.ts", "tui.ts", "rpc.ts")),
        ("solo-tui", ("tui.js",)),
        ("sin-partes", ()),
    ):
        ruta = _plugin(estado, nombre)
        for fichero in ficheros:
            (ruta / fichero).write_text("throw 1", encoding="utf-8")
    (raiz / "suelto.ts").write_text("throw 1", encoding="utf-8")
    leidas = _lecturas(monkeypatch)
    salida = lifecycle.listar()
    assert salida.codigo == 0
    comun = ["cargado: v1.0.0", "origin=global-discovery"]
    antes = [linea.partition("\tenabled=")[0] for linea in salida.lineas]
    assert [linea.split("\t")[3:] for linea in antes] == [
        [*comun, "parts=server,tui,rpc"],
        comun,
        [*comun, "parts=tui", "terminal_only=true"],
        [
            "encontrado, sin ejecutar",
            "origin=global-discovery",
            "parts=server",
            "id=pending",
        ],
    ]
    assert [r.name for r in leidas] == ["completo", "sin-partes", "solo-tui"]


def test_check_and_update_accept_a_direct_file_with_their_own_fields(
    tmp_path: Path, monkeypatch
):
    estado = _estado(tmp_path, monkeypatch)
    ruta = estado / "plugins" / "suelto.ts"
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text("throw 1", encoding="utf-8")
    fuente = str(ruta.resolve())
    leidas = _lecturas(monkeypatch)
    registro = Registro()
    assert lifecycle.comprobar("suelto") == lifecycle.Salida(
        (f"suelto\t{fuente}\tbaseline=unknown\tencontrado, sin ejecutar",)
    )
    assert lifecycle.actualizar("suelto", registro) == lifecycle.Salida(
        (f"suelto\t{fuente}\thooks: ninguna\tencontrado, sin ejecutar",)
    )
    assert lifecycle.comprobar(registro=registro) == lifecycle.Salida(
        (f"suelto\t{fuente}\tbaseline=known\tsin cambios: encontrado, sin ejecutar",)
    )
    assert leidas == []


def test_two_plugins_of_one_name_have_their_own_line_and_reason(
    tmp_path: Path, monkeypatch
):
    """The lines of `foo/` and `foo.ts` share a name and nothing else."""
    estado = _estado(tmp_path, monkeypatch)
    ruta = _plugin(estado, "foo")
    (estado / "plugins" / "foo.ts").write_text("throw 1", encoding="utf-8")
    _lecturas(monkeypatch)
    for orden in (lifecycle.listar, lifecycle.actualizar):
        primera, segunda = orden().lineas
        assert primera.split("\t")[3] == "cargado: v1.0.0"
        assert "otro plugin con ese nombre" in segunda.split("\t")[3]
    assert lifecycle.actualizar().codigo == 1
    (ruta / "hooks" / "hooks.json").write_text("{", encoding="utf-8")
    for orden in (lifecycle.listar, lifecycle.actualizar):
        primera, segunda = orden().lineas
        assert "no se pudo cargar" in primera
        assert "otro plugin con ese nombre" in segunda


def test_check_refuses_a_package_whose_parts_do_not_resolve(
    tmp_path: Path, monkeypatch
):
    estado = _estado(tmp_path, monkeypatch)
    ruta = _plugin(estado, "uno")
    (ruta / "package.json").write_text(
        json.dumps({"name": FORJA, "exports": {"./tui": FORJA}}), encoding="utf-8"
    )
    _lecturas(monkeypatch)
    salida = lifecycle.comprobar("uno")
    assert salida.codigo == 1
    assert "'./tui'" in salida.lineas[0]
    _una_por_linea(salida, 4)
    _una_por_linea(lifecycle.listar(), 5)
