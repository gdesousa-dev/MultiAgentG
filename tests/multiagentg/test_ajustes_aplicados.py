"""The runtime settings applied where the vendored agent resolves its tools (B-42).

A knob is only real if it reaches the point where the vendored agent builds its
tools: the `shell` the terminal is created with, the session unloaded after a
long silence and the caps that decide whether a tool's observation is cut. All
three hang on `resolve_tool`, the single point where the agent turns each tool
of its list into a tool with an executor, and all three are read per call with
the working directory of the conversation.

These are the unit-level proofs, with false tools and a false clock: no vendored
file is imported and no shell is started. The whole mount against the vendored
tree is `test_vendor_ajustes_runtime.py`.
"""

from pathlib import Path
from types import SimpleNamespace

from multiagentg.infrastructure.agent_server import herramientas, runtime_settings


def _estado(monkeypatch, tmp_path: Path, texto: str) -> Path:
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    tmp_path.joinpath("prefs.toml").write_text(texto, encoding="utf-8")
    return tmp_path


def _proyecto(tmp_path: Path, capa: str, nombre: str = "proyecto") -> Path:
    carpeta = tmp_path / nombre
    (carpeta / ".mag").mkdir(parents=True, exist_ok=True)
    (carpeta / ".mag" / "prefs.toml").write_text(capa, encoding="utf-8")
    return carpeta


# --- the shell the terminal is created with (P-104 + B-42) ------------------


class _Spec:
    def __init__(self, name: str, params=None) -> None:
        self.name = name
        self.params = {} if params is None else params


def test_el_shell_de_la_configuracion_llega_a_la_terminal(monkeypatch, tmp_path):
    _estado(monkeypatch, tmp_path, '[terminal]\nshell = "/bin/zsh"\n')
    spec = _Spec("terminal")

    herramientas._fijar_shell_de_la_terminal(spec)

    assert spec.params["shell_path"] == "/bin/zsh"


def test_la_capa_del_proyecto_no_elige_el_shell(monkeypatch, tmp_path):
    """The shell is a program that runs with the first command allowed: one a
    repository names would run with nobody asked (ADR-0086)."""
    _estado(monkeypatch, tmp_path, '[terminal]\nshell = "/bin/bash"\n')
    proyecto = _proyecto(tmp_path, '[terminal]\nshell = "pwsh"\n')
    spec = _Spec("terminal")

    herramientas._fijar_shell_de_la_terminal(spec, str(proyecto))

    assert spec.params["shell_path"] == "/bin/bash"


def test_un_shell_ya_escrito_no_se_pisa(monkeypatch, tmp_path):
    _estado(monkeypatch, tmp_path, '[terminal]\nshell = "/bin/zsh"\n')
    spec = _Spec("terminal", params={"shell_path": "fish"})

    herramientas._fijar_shell_de_la_terminal(spec)

    assert spec.params["shell_path"] == "fish"


def test_una_herramienta_que_no_es_la_terminal_no_lleva_shell(monkeypatch, tmp_path):
    _estado(monkeypatch, tmp_path, '[terminal]\nshell = "/bin/zsh"\n')
    spec = _Spec("file_editor")

    herramientas._fijar_shell_de_la_terminal(spec)

    assert spec.params == {}


# --- the idle unload of a shell --------------------------------------------


class _EjecutorFalso:
    """Un ejecutor que cuenta sus llamadas y sus cierres."""

    def __init__(self) -> None:
        self.cerrados = 0
        self.llamadas = 0
        self.vivo = True

    def __call__(self, action, conversation=None):
        self.llamadas += 1
        return action

    def close(self) -> None:
        self.cerrados += 1


class _HerramientaFalsa:
    def __init__(self, name: str, executor) -> None:
        self.name = name
        self.executor = executor

    def set_executor(self, executor):
        return _HerramientaFalsa(self.name, executor)


class _Reloj:
    """Un reloj que da los valores que se le piden y luego se queda quieto.

    Se queda quieto y no avanza: un valor inventado podría hacer que un plazo
    se cumpliera sin que el test lo hubiera pedido.
    """

    def __init__(self, valores) -> None:
        self.valores = list(valores)
        self.ultimo = 0.0

    def __call__(self) -> float:
        if self.valores:
            self.ultimo = self.valores.pop(0)
        return self.ultimo


def test_con_el_knob_a_cero_la_terminal_no_se_envuelve(monkeypatch, tmp_path):
    _estado(monkeypatch, tmp_path, "")
    original = _EjecutorFalso()

    salida = herramientas._descargar_terminal_inactiva(
        [_HerramientaFalsa("terminal", original)], ""
    )

    assert salida[0].executor is original


def test_pasado_el_plazo_la_terminal_se_envuelve(monkeypatch, tmp_path):
    _estado(monkeypatch, tmp_path, "[idle]\nunload_after = 1\n")
    original = _EjecutorFalso()

    descargadas = herramientas._descargar_terminal_inactiva(
        [_HerramientaFalsa("terminal", original), _HerramientaFalsa("grep", original)],
        "",
    )

    assert isinstance(descargadas[0].executor, runtime_settings.DescargaInactiva)
    # La que no es la terminal se queda como estaba.
    assert descargadas[1].executor is original


def test_pasado_el_plazo_la_shell_se_descarga(monkeypatch, tmp_path):
    _estado(monkeypatch, tmp_path, "[idle]\nunload_after = 1\n")
    original = _EjecutorFalso()
    # El envoltorio nace con el reloj en 0, la primera orden llega en 100 —de
    # sobra pasado el plazo de un segundo— y la segunda en 101, un segundo
    # después de la que marcó el último uso: ya no toca descargar.
    ejecutor = runtime_settings.DescargaInactiva(
        original, "", reloj=_Reloj([0.0, 100.0, 101.0])
    )

    ejecutor("orden")
    ejecutor("orden")

    assert original.cerrados == 1
    assert original.llamadas == 2


def test_antes_del_plazo_nada_se_descarga(monkeypatch, tmp_path):
    _estado(monkeypatch, tmp_path, "[idle]\nunload_after = 600\n")
    original = _EjecutorFalso()
    ejecutor = runtime_settings.DescargaInactiva(
        original, "", reloj=_Reloj([0.0, 10.0, 11.0, 12.0])
    )

    ejecutor("orden")
    ejecutor("orden")

    assert original.cerrados == 0
    assert original.llamadas == 2


def test_cerrar_la_terminal_es_el_cierre_de_siempre_y_lo_demas_cae_al_original(
    monkeypatch, tmp_path
):
    _estado(monkeypatch, tmp_path, "[idle]\nunload_after = 1\n")
    original = _EjecutorFalso()
    ejecutor = runtime_settings.DescargaInactiva(original, "", reloj=_Reloj([0.0]))

    ejecutor.close()

    assert original.cerrados == 1
    # Lo que no es ni llamar ni cerrar se contesta con lo que tiene el original.
    assert ejecutor.llamadas == 0
    assert ejecutor.vivo is True


def test_una_terminal_que_no_se_deja_cerrar_no_rompe_la_orden(monkeypatch, tmp_path):
    _estado(monkeypatch, tmp_path, "[idle]\nunload_after = 1\n")

    class _Terca(_EjecutorFalso):
        def close(self) -> None:
            raise OSError("no se cerró")

    original = _Terca()
    ejecutor = runtime_settings.DescargaInactiva(
        original, "", reloj=_Reloj([0.0, 100.0, 101.0])
    )

    ejecutor("orden")
    ejecutor("orden")

    assert original.llamadas == 2


# --- the caps a tool's output must respect ----------------------------------


class _TextoFalso:
    def __init__(self, text: str) -> None:
        self.text = text

    def model_copy(self, update):
        return _TextoFalso(update["text"])


class _ObservacionFalsa:
    def __init__(self, content) -> None:
        self.content = list(content)

    def model_copy(self, update):
        return _ObservacionFalsa(update["content"])


class _EstadoFalso:
    def __init__(self, cwd: str = "") -> None:
        self.workspace = SimpleNamespace(working_dir=cwd)


def test_sin_topes_la_observacion_viaja_entera(monkeypatch, tmp_path):
    _estado(monkeypatch, tmp_path, "")
    observacion = _ObservacionFalsa([_TextoFalso("a\nb\nc")])

    assert (
        runtime_settings.acotar_observacion(
            observacion, runtime_settings.leer_topes_de_salida()
        )
        is observacion
    )


def test_con_topes_la_observacion_se_corta_y_avisa(monkeypatch, tmp_path):
    _estado(monkeypatch, tmp_path, "[tool_output]\nmax_lines = 2\n")

    cortada = runtime_settings.acotar_observacion(
        _ObservacionFalsa([_TextoFalso("a\nb\nc\nd")]),
        runtime_settings.leer_topes_de_salida(),
    )

    assert cortada.content[0].text.startswith("a\nb\n")
    assert "[output capped at 2 lines" in cortada.content[0].text
    assert "tool_output in prefs.toml" in cortada.content[0].text


def test_la_capa_del_proyecto_pone_sus_topos(monkeypatch, tmp_path):
    _estado(monkeypatch, tmp_path, "[tool_output]\nmax_lines = 10\n")
    proyecto = _proyecto(tmp_path, "[tool_output]\nmax_lines = 1\n")

    cortada = runtime_settings.acotar_observacion(
        _ObservacionFalsa([_TextoFalso("a\nb\nc")]),
        runtime_settings.leer_topes_de_salida(str(proyecto)),
    )

    assert cortada.content[0].text.startswith("a\n")


def test_el_tope_se_aplica_en_la_observacion_que_la_herramienta_deja(
    monkeypatch, tmp_path
):
    _estado(monkeypatch, tmp_path, "[tool_output]\nmax_lines = 1\n")

    class _Ejecutor:
        def __call__(self, action, conversation=None):
            return _ObservacionFalsa([_TextoFalso("a\nb\nc")])

    envuelto = runtime_settings._con_topes(
        lambda spec, estado: [_HerramientaFalsa("grep", _Ejecutor())]
    )
    [herramienta] = envuelto(None, _EstadoFalso(""))
    observacion = herramienta.executor(None, None)

    assert observacion.content[0].text.startswith("a\n")
    assert "output capped" in observacion.content[0].text


def test_una_observacion_sin_texto_no_se_toca(monkeypatch, tmp_path):
    _estado(monkeypatch, tmp_path, "[tool_output]\nmax_lines = 1\n")

    class _Imagen:
        def __init__(self) -> None:
            self.image_urls = ["data:image/png;base64,AAAA"]

    observacion = _ObservacionFalsa([_Imagen()])

    assert (
        runtime_settings.acotar_observacion(
            observacion, runtime_settings.leer_topes_de_salida()
        )
        is observacion
    )
