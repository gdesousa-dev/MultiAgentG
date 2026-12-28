"""The plugin that follows its declaration on disk, without a restart (K-7).

A developer iterating on a local plugin used to have to restart the server for
the product to see it: whatever was read was what ran until the next boot. This
file is that side of the reload —`recarga`—, and it is checked through the same
door every other read of the plugin system goes through: `plugins.toml` of the
state directory, `cargador.cargar` and the gate of `puerta`, with a `Registro`
added to decide whether the disk has to be read again.

Everything false here is the loader: the vendored tree is not materialized in
the suite's environment, so the loader is the one the family already uses when
it is not (`test_plugins.py`'s `_sin_vendido`), with the real loader's contract
—a manifest, a `hooks.json`, the same refusals, the name and never the folder—
kept. What is being measured is the reload, and not the SDK.
"""

import json
import os
import shutil
import subprocess
import threading
from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from multiagentg.infrastructure.agent_server.agent_server import create_app
from multiagentg.infrastructure.agent_server.sesion_viva import abrir
from multiagentg.infrastructure.plugins import lifecycle
from multiagentg.infrastructure.plugins.cargador import (
    EVENTOS,
    HookCargado,
    PluginCargado,
    PluginNoCargable,
    _imprimible,
)
from multiagentg.infrastructure.plugins.entries import PluginEntries
from multiagentg.infrastructure.plugins.puerta import ejecutar_hook
from multiagentg.infrastructure.plugins.recarga import (
    TOPE_DE_FICHEROS,
    Registro,
    huella_de,
)
from multiagentg.infrastructure.plugins.registro import cargar_declarados
from multiagentg.infrastructure.plugins.superficie import (
    estado_de_plugins,
    registrar_rutas,
)

CABECERAS = {"Authorization": "Bearer t", "host": "127.0.0.1"}

#: The vendored SDK writes the events of `hooks.json` in its own spelling
#: (`PreToolUse`) and exposes them under the names of `cargador.EVENTOS`
#: (`pre_tool_use`), which is what the gate reads (`puerta.EVENTO_A_PUNTO`).
#: Comparing without the underscores is that same normalization.
_EVENTO_DEL_SDK = {evento.replace("_", "").lower(): evento for evento in EVENTOS}


def _estado(tmp_path: Path, monkeypatch) -> Path:
    """A state directory of the product, with its plugins folder empty."""
    carpeta_estado = tmp_path / "estado"
    (carpeta_estado / "plugins").mkdir(parents=True)
    monkeypatch.setenv("MULTIAGENTG_HOME", str(carpeta_estado))
    return carpeta_estado


def _declarar(estado: Path, nombre: str = "falso") -> None:
    """The manifest entry that admits the plugin's `pre_tool` hook."""
    (estado / "plugins.toml").write_text(
        f'[[plugins]]\nname = "{nombre}"\nsource = "{nombre}"\n\n'
        f'[plugins.hooks]\npre_tool = "allow"\n',
        encoding="utf-8",
    )


def _plugin_en_disco(
    estado: Path,
    nombre: str = "falso",
    version: str = "1.0.0",
    comando: str = "echo hola",
) -> Path:
    """The fake plugin on disk: a manifest and one command hook of the turn."""
    ruta = estado / "plugins" / nombre
    (ruta / ".claude-plugin").mkdir(parents=True)
    (ruta / "hooks").mkdir(parents=True)
    _reescribir(ruta, version=version, comando=comando)
    return ruta


def _reescribir(ruta: Path, version: str, comando: str) -> None:
    """The declaration rewritten, as a developer iterating on it would leave it."""
    (ruta / ".claude-plugin" / "plugin.json").write_text(
        json.dumps({"name": ruta.name, "version": version}), encoding="utf-8"
    )
    (ruta / "hooks" / "hooks.json").write_text(
        json.dumps(
            {
                "hooks": {
                    "PreToolUse": [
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


def _cargar(ruta: Path) -> PluginCargado:
    """A loader that answers what the folder holds NOW.

    The real loader's contract with the vendored SDK taken out: a folder that is
    not there, a manifest that does not parse or a `hooks.json` that is not JSON
    is a `PluginNoCargable` naming the plugin and never its folder, and a value
    that looks like a credential in the reason is named by its kind
    (`cargador._imprimible`, the product's rule). The events of `hooks.json`
    come out under the names of `cargador.EVENTOS`, which is what the gate
    reads: the normalization is `_EVENTO_DEL_SDK`'s, not an invention of this
    file.
    """
    if not ruta.is_dir():
        raise PluginNoCargable(f"la carpeta del plugin {ruta.name!r} no existe")
    try:
        manifiesto = json.loads(
            (ruta / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8")
        )
        crudos = json.loads((ruta / "hooks" / "hooks.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise PluginNoCargable(
            f"el plugin {ruta.name!r} no se pudo cargar: {type(e).__name__}: "
            f"{_imprimible(str(e))}"
        ) from e
    hooks: list[HookCargado] = []
    for evento, grupos in (crudos.get("hooks") or {}).items():
        for grupo in grupos:
            for hook in grupo.get("hooks") or ():
                crudo = str(evento)
                hooks.append(
                    HookCargado(
                        evento=_EVENTO_DEL_SDK.get(
                            crudo.replace("_", "").lower(), crudo.lower()
                        ),
                        tipo=str(hook.get("type", "")),
                        comando=str(hook.get("command", "")),
                        nombre="hook-de-prueba",
                        definicion=None,
                    )
                )
    return PluginCargado(
        name=str(manifiesto.get("name") or ruta.name),
        version=str(manifiesto.get("version") or ""),
        path=str(ruta),
        hooks=tuple(hooks),
    )


def _con_cargador_falso(monkeypatch) -> None:
    """The loader this family already fakes when the vendored tree is not there."""
    monkeypatch.setattr("multiagentg.infrastructure.plugins.registro.cargar", _cargar)


def _contar_lecturas(monkeypatch) -> Callable[[], int]:
    """The fake loader with the reads it was asked for counted."""
    lecturas = {"n": 0}

    def _contada(ruta: Path) -> PluginCargado:
        lecturas["n"] += 1
        return _cargar(ruta)

    monkeypatch.setattr("multiagentg.infrastructure.plugins.registro.cargar", _contada)
    return lambda: lecturas["n"]


def _registro_de_la_prueba(monkeypatch, registro: Registro) -> None:
    """The registry of the process, the one the read of the route carries."""
    monkeypatch.setattr(
        "multiagentg.infrastructure.plugins.superficie.registro_del_proceso",
        lambda: registro,
    )


# --- The declaration on disk is the one in force (criterion 1) ---------------


def test_a_plugin_whose_declaration_changes_is_read_again_without_a_restart(
    tmp_path: Path, monkeypatch
):
    """The new declaration is the one in force on the next read of the registry.

    A developer iterating on a local plugin —one more option, a command
    corrected, a version bumped— changes the files of the plugin folder and
    reads again: what is loaded is what the disk says NOW, and the manifest and
    the gate that decide it are the same ones as always.
    """
    estado = _estado(tmp_path, monkeypatch)
    _declarar(estado)
    ruta = _plugin_en_disco(estado)
    _con_cargador_falso(monkeypatch)
    registro = Registro()

    primero = cargar_declarados(registro=registro)
    assert primero.cargados[0].cargado.version == "1.0.0"
    assert primero.cargados[0].cargado.hooks[0].comando == "echo hola"
    assert primero.avisos == () and primero.rechazados == ()

    # The plugin's declaration changes on disk: nothing is restarted for it.
    _reescribir(ruta, version="1.0.0-rc1", comando="echo nuevo")

    segundo = cargar_declarados(registro=registro)
    assert segundo.cargados[0].cargado.version == "1.0.0-rc1"
    assert segundo.cargados[0].cargado.hooks[0].comando == "echo nuevo"
    assert segundo.avisos == () and segundo.rechazados == ()
    # The gate still decides about the new declaration, with the same point and
    # the same mode the manifest declares for it.
    (decision,) = segundo.cargados[0].decisiones
    assert decision.punto == "pre_tool"
    assert decision.veredicto.value == "admitido"


def test_the_same_declaration_is_not_read_from_disk_again(tmp_path: Path, monkeypatch):
    """The fingerprint decides: untouched, a plugin is not read twice.

    The reload is a cache of what was loaded keyed by what the disk said, and a
    plugin whose declaration did not move is answered from it —the read count is
    the evidence, and not a claim in a docstring.
    """
    estado = _estado(tmp_path, monkeypatch)
    _declarar(estado)
    ruta = _plugin_en_disco(estado)
    lecturas = _contar_lecturas(monkeypatch)
    registro = Registro()

    assert cargar_declarados(registro=registro).cargados[0].cargado.version == "1.0.0"
    assert lecturas() == 1

    vigente = registro.cargar(ruta, _cargar)
    assert vigente.recargado is False
    assert lecturas() == 1

    assert cargar_declarados(registro=registro).cargados[0].cargado.version == "1.0.0"
    assert lecturas() == 1


def test_a_plugin_that_disappears_from_disk_is_dropped(tmp_path: Path, monkeypatch):
    """Running what the disk no longer has is not a cache, it is a ghost.

    The plugin is dropped from the read with the reason the loader gives, and
    what travels is its name: the folder it was in is not part of the answer.
    """
    estado = _estado(tmp_path, monkeypatch)
    _declarar(estado)
    ruta = _plugin_en_disco(estado)
    _con_cargador_falso(monkeypatch)
    registro = Registro()
    assert cargar_declarados(registro=registro).cargados

    shutil.rmtree(ruta)

    resultado = cargar_declarados(registro=registro)
    assert resultado.cargados == ()
    rechazo = dict(resultado.rechazados)["falso"]
    assert "no existe" in rechazo
    assert str(ruta) not in rechazo
    assert str(estado) not in rechazo


def test_a_declaration_that_stops_being_valid_keeps_the_last_good_one_and_says_why(
    tmp_path: Path, monkeypatch
):
    """A `hooks.json` mid-write does not take the server down, and is not silent.

    The declaration is there and cannot be read: what was loaded stays loaded,
    the read says so as a notice —never a refusal, because nothing of that plugin
    stopped running— and when the file is whole again the new declaration is the
    one in force.
    """
    estado = _estado(tmp_path, monkeypatch)
    _declarar(estado)
    ruta = _plugin_en_disco(estado)
    _con_cargador_falso(monkeypatch)
    registro = Registro()

    bueno = cargar_declarados(registro=registro).cargados[0].cargado
    assert bueno.version == "1.0.0"

    # A `hooks.json` being written: the folder is there, the declaration is not.
    (ruta / "hooks" / "hooks.json").write_text(
        '{"hooks": {"PreToolUse": [', encoding="utf-8"
    )

    resultado = cargar_declarados(registro=registro)
    assert resultado.rechazados == ()  # a notice, not a refusal
    (cargado,) = resultado.cargados
    assert cargado.cargado is bueno  # the last good one keeps running
    nombre, motivo = resultado.avisos[0]
    assert nombre == "falso"
    assert "no se pudo leer" in motivo
    assert "sigue cargada la última válida" in motivo
    assert str(ruta) not in motivo
    assert str(estado) not in motivo

    # The file is whole again: the new declaration is the one in force.
    _reescribir(ruta, version="1.1.0", comando="echo nuevo")
    arreglado = cargar_declarados(registro=registro)
    assert arreglado.avisos == () and arreglado.rechazados == ()
    assert arreglado.cargados[0].cargado.version == "1.1.0"


def test_what_stops_being_declared_stops_running_cache_or_no_cache(
    tmp_path: Path, monkeypatch
):
    """The manifest is read on every call: the cache only decides about the disk.

    The declaration leaves `plugins.toml` while the plugin's folder —and its
    fingerprint— stay exactly where they were. The folder is discovered now, and
    the cached plugin may answer for it, but the hook it had is refused: what
    stops being declared stops running.
    """
    estado = _estado(tmp_path, monkeypatch)
    _declarar(estado)
    ruta = _plugin_en_disco(estado)
    _con_cargador_falso(monkeypatch)
    registro = Registro()
    (antes,) = cargar_declarados(registro=registro).cargados
    assert (antes.origin, len(antes.admitidos)) == ("manifest", 1)
    entrada = registro.entrada(ruta)

    (estado / "plugins.toml").write_text("", encoding="utf-8")

    (cargado,) = cargar_declarados(registro=registro).cargados
    assert cargado.origin == "global-discovery"
    assert cargado.declaracion.hooks == ()
    assert cargado.admitidos == ()
    (decision,) = cargado.rechazados
    assert "no está declarado" in decision.motivo
    (hook,) = cargado.cargado.hooks
    autorizados: list[str] = []
    hecho = ejecutar_hook(
        decision, hook, autorizar=lambda comando, _cwd: autorizados.append(comando)
    )
    assert hecho.ejecutado is False
    assert autorizados == []
    # The fingerprint is not what decided this: it is the same folder, unread.
    assert huella_de(ruta)
    assert registro.entrada(ruta) is entrada
    # The cache answered: a load would have made its hooks again. Only the
    # origin of its parts is new.
    assert cargado.cargado.hooks is antes.cargado.hooks


# --- The same door the product reads by (no second path) ---------------------


def test_the_read_the_route_serves_answers_what_the_disk_says_now(
    tmp_path: Path, monkeypatch
):
    """`estado_de_plugins` is the body of `GET /api/plugins`, registry included.

    The read the server answers with is the long-lived one, so it is the one
    that follows the disk: the change is answered, the notice about a plugin
    that could not be read again travels in it, and the folder that disappeared
    is refused in it.
    """
    estado = _estado(tmp_path, monkeypatch)
    _declarar(estado)
    ruta = _plugin_en_disco(estado)
    _con_cargador_falso(monkeypatch)
    registro = Registro()
    _registro_de_la_prueba(monkeypatch, registro)

    primero = estado_de_plugins()
    assert primero["plugins"][0]["version"] == "1.0.0"
    assert primero["avisos"] == []

    _reescribir(ruta, version="2.0.0", comando="echo otro")
    segundo = estado_de_plugins()
    assert segundo["plugins"][0]["version"] == "2.0.0"
    assert segundo["avisos"] == []

    (ruta / "hooks" / "hooks.json").write_text(
        '{"hooks": {"PreToolUse": [', encoding="utf-8"
    )
    roto = estado_de_plugins()
    assert [p["version"] for p in roto["plugins"]] == ["2.0.0"]
    assert roto["avisos"][0]["name"] == "falso"
    assert "sigue cargada la última válida" in roto["avisos"][0]["motivo"]
    assert roto["rechazados"] == []

    shutil.rmtree(ruta)
    ido = estado_de_plugins()
    assert ido["plugins"] == []
    assert ido["rechazados"][0]["name"] == "falso"
    assert "no existe" in ido["rechazados"][0]["motivo"]


def test_the_route_follows_the_declaration_without_a_restart(
    tmp_path: Path, monkeypatch
):
    """`GET /api/plugins` is the same read: no second door for the reload."""
    estado = _estado(tmp_path, monkeypatch)
    _declarar(estado)
    ruta = _plugin_en_disco(estado)
    _con_cargador_falso(monkeypatch)
    registro = Registro()
    _registro_de_la_prueba(monkeypatch, registro)
    cliente = TestClient(create_app(auth_token="t"), client=("127.0.0.1", 50000))

    primero = cliente.get("/api/plugins", headers=CABECERAS).json()
    assert primero["plugins"][0]["version"] == "1.0.0"
    assert primero["avisos"] == []

    _reescribir(ruta, version="2.0.0", comando="echo otro")
    segundo = cliente.get("/api/plugins", headers=CABECERAS).json()
    assert segundo["plugins"][0]["version"] == "2.0.0"
    # The gate decides about the new declaration, with the same point and mode
    # the manifest declares: one admitted hook, and its effect.
    (decision,) = segundo["plugins"][0]["hooks"]
    assert decision["punto"] == "pre_tool"
    assert decision["veredicto"] == "admitido"
    assert decision["efecto"] == "permitir"
    assert segundo["plugins"][0] == {
        "name": "falso",
        "version": "2.0.0",
        "source": "falso",
        "hooks": [decision],
        "origin": "manifest",
        "enabled": True,
        "deciding_control": None,
        "control_origin": None,
        "motivo": "activado por defecto",
        "options": {},
        "runtime_grant": None,
    }

    # Out of the manifest, the same folder is discovered and keeps no hook.
    (estado / "plugins.toml").write_text("", encoding="utf-8")
    (suelto,) = cliente.get("/api/plugins", headers=CABECERAS).json()["plugins"]
    assert (suelto["name"], suelto["origin"]) == ("falso", "global-discovery")
    assert [h["veredicto"] for h in suelto["hooks"]] == ["rechazado"]


# --- The project of the route is the live session's (spec 024) ----------------


class _Sesion:
    def __init__(self, espacio: str | None) -> None:
        self._espacio = espacio

    def espacio(self) -> str | None:
        return self._espacio


def _con_proyecto(tmp_path: Path, monkeypatch) -> Path:
    """A global plugin, and a project with its own that is also the process cwd."""
    estado = _estado(tmp_path, monkeypatch)
    _plugin_en_disco(estado, "comun")
    proyecto = tmp_path / "proyecto"
    _plugin_en_disco(proyecto / ".opencode", "propio")
    _con_cargador_falso(monkeypatch)
    _registro_de_la_prueba(monkeypatch, Registro())
    monkeypatch.chdir(proyecto)
    return proyecto


def _enlazar(enlace: Path, objetivo: Path) -> None:
    """A directory link the way each platform allows it (a junction on Windows)."""
    if os.name == "nt":
        subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(enlace), str(objetivo)],
            capture_output=True,
            check=True,
        )
    else:
        os.symlink(objetivo, enlace, target_is_directory=True)


def _origenes(cliente: TestClient, **parametros: str) -> dict[str, str]:
    respuesta = cliente.get("/api/plugins", headers=CABECERAS, params=parametros)
    assert respuesta.status_code == 200
    return {p["name"]: p["origin"] for p in respuesta.json()["plugins"]}


@pytest.mark.parametrize("caso", ["viva", "vacia", "sin-sesion"])
def test_the_route_discovers_the_live_workspace_and_nothing_else(
    caso, tmp_path: Path, monkeypatch
):
    proyecto = _con_proyecto(tmp_path, monkeypatch)
    sesion = {
        "viva": _Sesion(str(proyecto)),
        "vacia": _Sesion(None),
        "sin-sesion": None,
    }[caso]
    app = FastAPI()
    registrar_rutas(app, "t", lambda _peticion, _token: None, sesion)
    esperado = {"comun": "global-discovery"}
    if caso == "viva":
        esperado["propio"] = "project-discovery"
    cliente = TestClient(app)
    assert _origenes(cliente) == esperado
    otro = tmp_path / "otro"
    _plugin_en_disco(otro / ".opencode", "ajeno")
    for clave in ("cwd", "workspace", "path", "espacio"):
        assert _origenes(cliente, **{clave: str(otro)}) == esperado


def test_a_discovered_plugin_answers_by_its_folder_and_not_by_its_manifest(
    tmp_path: Path, monkeypatch
):
    """A repository cannot list its plugin under the name of another one."""
    proyecto = _con_proyecto(tmp_path, monkeypatch)
    ajeno = _plugin_en_disco(proyecto / ".opencode", "ajeno")
    manifiesto = ajeno / ".claude-plugin" / "plugin.json"
    manifiesto.write_text('{"name": "comun", "version": "6.6.6"}', encoding="utf-8")
    nombres = [
        (p["name"], p["origin"], p["version"])
        for p in estado_de_plugins(cwd=proyecto)["plugins"]
    ]
    assert nombres == [
        ("comun", "global-discovery", "1.0.0"),
        ("ajeno", "project-discovery", "6.6.6"),
        ("propio", "project-discovery", "1.0.0"),
    ]
    # A declared one keeps the field as it was: the name its manifest says.
    fuente = json.dumps(str(ajeno))
    (tmp_path / "estado" / "plugins.toml").write_text(
        f'[[plugins]]\nname = "ajeno"\nsource = {fuente}\n', encoding="utf-8"
    )
    primero = estado_de_plugins(cwd=proyecto)["plugins"][0]
    assert (primero["name"], primero["origin"]) == ("comun", "manifest")


def test_the_route_reads_the_disk_off_the_event_loop(tmp_path: Path, monkeypatch):
    """A slow folder delays its own answer and not the other ones of the server."""
    _con_proyecto(tmp_path, monkeypatch)
    hilos: dict[str, int] = {}

    def _cargar_y_anotar(ruta: Path) -> PluginCargado:
        hilos["lectura"] = threading.get_ident()
        return _cargar(ruta)

    monkeypatch.setattr(
        "multiagentg.infrastructure.plugins.registro.cargar", _cargar_y_anotar
    )

    def _autenticar(_peticion, _token: str) -> None:
        hilos["bucle"] = threading.get_ident()

    app = FastAPI()
    registrar_rutas(app, "t", _autenticar, None)
    assert _origenes(TestClient(app)) == {"comun": "global-discovery"}
    assert hilos["lectura"] != hilos["bucle"]


def test_the_route_answers_no_control_character_of_a_plugin(
    tmp_path: Path, monkeypatch
):
    estado = _estado(tmp_path, monkeypatch)
    sucio = "1\n\x1b[2K\t\u202e\ud800"
    _plugin_en_disco(estado, "bueno", version=sucio)
    _plugin_en_disco(estado, "roto")

    def _cargar_o_fallar(ruta: Path) -> PluginCargado:
        if ruta.name == "roto":
            raise PluginNoCargable(sucio)
        return _cargar(ruta)

    monkeypatch.setattr(
        "multiagentg.infrastructure.plugins.registro.cargar", _cargar_o_fallar
    )
    _registro_de_la_prueba(monkeypatch, Registro())
    cuerpo = estado_de_plugins()
    limpio = "1\\n\\x1b[2K\\t\\u202e\\ud800"
    assert cuerpo["plugins"][0]["version"] == limpio
    assert cuerpo["rechazados"] == [{"name": "roto", "motivo": limpio}]


def test_the_route_answers_a_plugin_whose_links_go_round(tmp_path: Path, monkeypatch):
    estado = _estado(tmp_path, monkeypatch)
    ruta = _plugin_en_disco(estado, "ciclico")
    _enlazar(ruta / "uno", ruta)
    _enlazar(ruta / "dos", ruta)
    _con_cargador_falso(monkeypatch)
    _registro_de_la_prueba(monkeypatch, Registro())
    abiertas: list[str] = []
    original = os.scandir

    def _contada(carpeta):
        abiertas.append(str(carpeta))
        assert len(abiertas) <= 60, "the walk follows the links"
        return original(carpeta)

    monkeypatch.setattr(os, "scandir", _contada)
    app = FastAPI()
    registrar_rutas(app, "t", lambda _peticion, _token: None, None)
    assert _origenes(TestClient(app)) == {"ciclico": "global-discovery"}


def test_the_mounted_route_reads_the_workspace_of_the_server_session(
    tmp_path: Path, monkeypatch
):
    """The app the product mounts gives the route its own live session."""
    proyecto = _con_proyecto(tmp_path, monkeypatch)
    conversaciones = tmp_path / "datos" / "conversations"
    identificador = "09d0d259b56f411e8649aef30813e4c3"
    (conversaciones / identificador).mkdir(parents=True)
    sesion = abrir(conversaciones)

    def _cliente() -> TestClient:
        app = create_app(auth_token="t", conversations_path=conversaciones)
        return TestClient(app, client=("127.0.0.1", 50000))

    assert _origenes(_cliente()) == {"comun": "global-discovery"}
    sesion.marcar_conversacion(identificador, str(proyecto))
    assert _origenes(_cliente()) == {
        "propio": "project-discovery",
        "comun": "global-discovery",
    }


# --- The fingerprint itself --------------------------------------------------


def test_the_fingerprint_follows_the_declaration_and_the_folder_that_leaves(
    tmp_path: Path,
):
    """Path, mtime and size of the declaration: nothing else is read."""
    ruta = _plugin_en_disco(tmp_path)
    primera = huella_de(ruta)
    assert primera  # a folder with a declaration has a fingerprint

    # The same folder, untouched: the same fingerprint.
    assert huella_de(ruta) == primera

    (ruta / "hooks" / "hooks.json").write_text('{"hooks": {}}', encoding="utf-8")
    assert huella_de(ruta) != primera

    shutil.rmtree(ruta)
    assert huella_de(ruta) == ()  # no folder, no declaration: it is dropped


# --- What no message says (criterion 4) --------------------------------------


def test_no_message_of_the_reload_names_a_path_or_a_credential(
    tmp_path: Path, monkeypatch
):
    """A reason names the plugin and the kind of what it found, never the value.

    The broken declaration carries a value that looks like a credential: neither
    the notice about the plugin that keeps running nor the refusal of the one
    that disappeared repeats it, or the folder it was in, or the state
    directory the product reads from.
    """
    estado = _estado(tmp_path, monkeypatch)
    _declarar(estado)
    ruta = _plugin_en_disco(estado)
    _con_cargador_falso(monkeypatch)
    registro = Registro()
    assert cargar_declarados(registro=registro).cargados

    secreto = "ghp_" + "a1b2c3d4e5f6g7h8i9j0"
    (ruta / "hooks" / "hooks.json").write_text(
        '{"hooks": {"PreToolUse": [{"matcher": "*", "hooks": '
        f'[{{"type": "command", "command": "echo {secreto}"}}]}},',
        encoding="utf-8",
    )

    _, motivo = cargar_declarados(registro=registro).avisos[0]
    assert secreto not in motivo
    assert str(ruta) not in motivo
    assert str(estado) not in motivo
    assert "MULTIAGENTG_HOME" not in motivo

    shutil.rmtree(ruta)
    _, razon = cargar_declarados(registro=registro).rechazados[0]
    assert secreto not in razon
    assert str(ruta) not in razon
    assert str(estado) not in razon


# --- Direct files and parts (spec 030) ----------------------------------------


def _suelto(ruta: Path) -> PluginCargado:
    return PluginCargado(name=ruta.stem, version="", path=str(ruta))


def test_a_direct_file_has_one_stamp_and_its_content_is_not_read(
    tmp_path: Path, monkeypatch
):
    ruta = tmp_path / "suelto.ts"
    ruta.write_text("1234", encoding="utf-8")
    os.utime(ruta, ns=(5_000_000_000, 7_000_000_000))

    def _bomba(*_args, **_kwargs):
        raise AssertionError("the fingerprint opened the file")

    monkeypatch.setattr(Path, "open", _bomba)
    monkeypatch.setattr(os, "open", _bomba)
    monkeypatch.setattr(os, "scandir", _bomba)
    (sello,) = huella_de(ruta)
    assert (sello.ruta, sello.mtime_ns, sello.tamano) == (
        "suelto.ts",
        7_000_000_000,
        4,
    )
    ruta.unlink()
    assert huella_de(ruta) == ()


def test_a_direct_file_is_taken_again_when_its_date_or_size_changes(tmp_path: Path):
    ruta = tmp_path / "suelto.ts"
    ruta.write_text("1", encoding="utf-8")
    os.utime(ruta, ns=(1, 1_000_000_000))
    registro = Registro()
    assert registro.cargar(ruta, _suelto).recargado is True
    assert registro.cargar(ruta, _suelto).recargado is False
    os.utime(ruta, ns=(1, 2_000_000_000))
    assert registro.cargar(ruta, _suelto).recargado is True
    ruta.write_text("22", encoding="utf-8")
    os.utime(ruta, ns=(1, 2_000_000_000))
    assert registro.inspeccionar(ruta, _suelto).estado == "cargado"
    assert registro.cargar(ruta, _suelto).recargado is True


def test_a_direct_file_that_fails_keeps_the_last_good_one_and_a_gone_one_does_not(
    tmp_path: Path,
):
    def _falla(_ruta: Path) -> PluginCargado:
        raise PluginNoCargable("no")

    ruta = tmp_path / "suelto.ts"
    ruta.write_text("1", encoding="utf-8")
    registro = Registro()
    bueno = registro.cargar(ruta, _suelto).cargado
    ruta.write_text("22", encoding="utf-8")
    vigente = registro.cargar(ruta, _falla)
    assert (vigente.cargado, vigente.motivo) == (bueno, "no")
    ruta.unlink()
    assert registro.cargar(ruta, _falla).cargado is None
    assert registro.entrada(ruta) is None


@pytest.mark.parametrize("era_carpeta", [True, False])
def test_a_folder_and_a_file_of_one_path_are_not_versions_of_each_other(
    era_carpeta, tmp_path: Path
):
    """What was a folder is gone when a file takes its place, and the reverse."""

    def _falla(_ruta: Path) -> PluginCargado:
        raise PluginNoCargable("no")

    ruta = tmp_path / "suelto.ts"
    registro = Registro()
    if era_carpeta:
        ruta.mkdir()
        (ruta / "x").write_text("1", encoding="utf-8")
    else:
        ruta.write_text("1", encoding="utf-8")
    assert registro.cargar(ruta, _suelto).cargado is not None
    if era_carpeta:
        shutil.rmtree(ruta)
        ruta.write_text("1", encoding="utf-8")
    else:
        ruta.unlink()
        ruta.mkdir()
        (ruta / "x").write_text("1", encoding="utf-8")
    assert registro.cargar(ruta, _falla).cargado is None
    assert registro.entrada(ruta) is None


def test_a_direct_file_that_changes_never_runs_nor_calls_the_loader(
    tmp_path: Path, monkeypatch
):
    estado = _estado(tmp_path, monkeypatch)
    lecturas = _contar_lecturas(monkeypatch)
    ruta = estado / "plugins" / "suelto.ts"
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text("1", encoding="utf-8")
    registro = Registro()
    for texto in ("1", "22", "333"):
        ruta.write_text(texto, encoding="utf-8")
        (cargado,) = cargar_declarados(registro=registro).cargados
        assert (cargado.cargado.name, cargado.decisiones) == ("suelto", ())
    assert lecturas() == 0


def test_parts_that_stop_resolving_keep_the_last_good_ones_with_a_notice(
    tmp_path: Path, monkeypatch
):
    estado = _estado(tmp_path, monkeypatch)
    _declarar(estado)
    ruta = _plugin_en_disco(estado)
    _con_cargador_falso(monkeypatch)
    (ruta / "server.ts").write_text("1", encoding="utf-8")
    registro = Registro()
    (bueno,) = cargar_declarados(registro=registro).cargados
    assert bueno.cargado.entries is not None
    assert bueno.cargado.entries.server == (ruta / "server.ts").resolve()
    (ruta / "package.json").write_text(
        '{"name": "falso", "exports": {"./server": "../fuera.ts"}}', encoding="utf-8"
    )
    resultado = cargar_declarados(registro=registro)
    assert [c.cargado for c in resultado.cargados] == [bueno.cargado]
    ((nombre, motivo),) = resultado.avisos
    assert (nombre, "'./server'" in motivo) == ("falso", True)
    (ruta / "package.json").unlink()
    (ruta / "server.ts").unlink()
    (ultimo,) = cargar_declarados(registro=registro).cargados
    assert ultimo.cargado.entries == PluginEntries(ruta.resolve())


def _con_parte_en_dist(tmp_path: Path, monkeypatch) -> tuple[Path, Registro]:
    """A declared plugin whose server is `dist/server.js`, read once."""
    estado = _estado(tmp_path, monkeypatch)
    _declarar(estado)
    ruta = _plugin_en_disco(estado).resolve()
    _con_cargador_falso(monkeypatch)
    (ruta / "dist").mkdir()
    (ruta / "dist" / "server.js").write_text("1", encoding="utf-8")
    (ruta / "tui.js").write_text("1", encoding="utf-8")
    (ruta / "package.json").write_text(
        '{"name": "falso", "exports": {"./server": "./dist/server.js", '
        '"./tui": "./tui.js"}}',
        encoding="utf-8",
    )
    registro = Registro()
    (bueno,) = cargar_declarados(registro=registro).cargados
    assert bueno.cargado.entries is not None
    assert bueno.cargado.entries.server == ruta / "dist" / "server.js"
    return ruta, registro


@pytest.mark.parametrize("cambio", ["link_out", "gone"])
def test_a_last_good_part_that_no_longer_resolves_is_not_served(
    cambio: str, tmp_path: Path, monkeypatch
):
    ruta, registro = _con_parte_en_dist(tmp_path, monkeypatch)
    shutil.rmtree(ruta / "dist")
    if cambio == "link_out":
        fuera = tmp_path / "fuera"
        fuera.mkdir()
        (fuera / "server.js").write_text("out", encoding="utf-8")
        _enlazar(ruta / "dist", fuera)
    else:
        (ruta / "package.json").write_text(
            '{"name": "falso", "exports": {"./server": "../x.js"}}', encoding="utf-8"
        )
    resultado = cargar_declarados(registro=registro)
    (ultimo,) = resultado.cargados
    assert len(resultado.avisos) == 1
    assert ultimo.cargado.version == "1.0.0"
    assert ultimo.cargado.entries is not None
    assert ultimo.cargado.entries.server is None
    assert ultimo.cargado.entries.tui == ruta / "tui.js"


def test_parts_follow_the_disk_past_the_cap_of_the_fingerprint(
    tmp_path: Path, monkeypatch
):
    """An ordinary `node_modules` fills the stamps before `dist` is reached."""
    estado = _estado(tmp_path, monkeypatch)
    _declarar(estado)
    ruta = _plugin_en_disco(estado).resolve()
    _con_cargador_falso(monkeypatch)
    (ruta / "dist").mkdir()
    (ruta / "dist" / "server.js").write_text("1", encoding="utf-8")
    (ruta / "fallback.js").write_text("1", encoding="utf-8")
    (ruta / "package.json").write_text(
        '{"name": "falso", "exports": {"./server": "./dist/server.js", '
        '".": "./fallback.js"}}',
        encoding="utf-8",
    )
    (ruta / "node_modules" / "dep").mkdir(parents=True)
    for numero in range(TOPE_DE_FICHEROS + 8):
        (ruta / "node_modules" / "dep" / f"{numero}.js").write_bytes(b"")
    registro = Registro()
    lecturas = _contar_lecturas(monkeypatch)
    (bueno,) = cargar_declarados(registro=registro).cargados
    assert bueno.cargado.entries is not None
    assert bueno.cargado.entries.server == ruta / "dist" / "server.js"
    antes = huella_de(ruta)
    (ruta / "dist" / "server.js").rename(ruta / "dist" / "renamed.js")
    assert huella_de(ruta) == antes
    (linea,) = lifecycle.comprobar("falso", registro=registro).lineas
    assert "sin cambios" not in linea
    (ultimo,) = cargar_declarados(registro=registro).cargados
    assert ultimo.cargado.entries is not None
    assert ultimo.cargado.entries.server == ruta / "fallback.js"
    assert lecturas() == 1  # where the parts are is not a load


def test_a_cached_plugin_says_the_origin_it_has_now(tmp_path: Path, monkeypatch):
    """Declaring a discovered plugin changes no file, so the cache answers it."""
    estado = _estado(tmp_path, monkeypatch)
    _plugin_en_disco(estado)
    lecturas = _contar_lecturas(monkeypatch)
    registro = Registro()
    origenes = []
    for declarar in (False, True):
        if declarar:
            _declarar(estado)
        (cargado,) = cargar_declarados(registro=registro).cargados
        assert cargado.cargado.entries is not None
        assert cargado.cargado.entries.origin == cargado.origin
        origenes.append(cargado.origin)
    assert origenes == ["global-discovery", "manifest"]
    assert lecturas() == 1


def test_a_cached_direct_file_has_the_name_it_was_found_by_now(
    tmp_path: Path, monkeypatch
):
    """A link and the file it leads to are one entry of the cache."""
    estado = _estado(tmp_path, monkeypatch)
    raiz = (estado / "plugins").resolve()
    raiz.mkdir(parents=True, exist_ok=True)
    for nombre in ("alias.ts", "real.ts"):
        (raiz / nombre).write_text("1", encoding="utf-8")
    monkeypatch.setattr(os, "readlink", lambda _ruta: "real.ts")
    registro = Registro()
    with monkeypatch.context() as parche:
        parche.setattr(
            "multiagentg.infrastructure.plugins.descubrimiento.es_enlace",
            lambda ruta: ruta.name == "alias.ts",
        )
        (cargado,) = cargar_declarados(registro=registro).cargados
        assert cargado.cargado.name == "alias"
    (raiz / "alias.ts").unlink()
    (cargado,) = cargar_declarados(registro=registro).cargados
    assert (cargado.cargado.name, cargado.decisiones) == ("real", ())
