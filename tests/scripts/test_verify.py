"""verify: cada comprobación dice OK, FALLO o NO VERIFICADO, y nunca finge."""

import importlib.util
import io
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
SCRIPT = RAIZ / "scripts" / "verify.py"


def _modulo():
    spec = importlib.util.spec_from_file_location("verify_bajo_prueba", SCRIPT)
    assert spec is not None and spec.loader is not None
    modulo = importlib.util.module_from_spec(spec)
    sys.modules["verify_bajo_prueba"] = modulo
    spec.loader.exec_module(modulo)
    return modulo


def test_solo_un_fallo_rompe_la_salida():
    verify = _modulo()
    assert verify.codigo_de_salida([("a", "OK", ""), ("b", "NO VERIFICADO", "x")]) == 0
    assert verify.codigo_de_salida([("a", "OK", ""), ("b", "FALLO", "x")]) == 1


def test_estricto_trata_lo_no_verificado_como_fallo():
    verify = _modulo()
    resultados = [("a", "OK", ""), ("b", "NO VERIFICADO", "sin token")]
    assert verify.codigo_de_salida(resultados, estricto=True) == 1


def test_un_estado_desconocido_es_un_error_de_programa():
    verify = _modulo()
    try:
        verify.codigo_de_salida([("a", "QUIZA", "")])
    except ValueError as exc:
        assert "QUIZA" in str(exc)
    else:
        raise AssertionError("un estado inventado no puede pasar por bueno")


def test_lista_las_comprobaciones_sin_ejecutarlas():
    salido = subprocess.run(
        [sys.executable, str(SCRIPT), "--listar"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert salido.returncode == 0, salido.stderr
    nombres = salido.stdout.split()
    for esperado in (
        "puertas_formato",
        "puertas_pytest",
        "servidor_arranca",
        "auth_sin_token_es_401",
        "mcp_llamada_real",
        "shell_ejecuta_un_comando",
        "docker_demonio",
        "github_credenciales",
        "monkey_test",
    ):
        assert esperado in nombres, esperado


def test_los_envoltorios_llaman_al_nucleo():
    ps1 = (RAIZ / "scripts" / "verify.ps1").read_text(encoding="utf-8")
    sh = (RAIZ / "scripts" / "verify.sh").read_text(encoding="utf-8")
    assert "verify.py" in ps1 and "verify.py" in sh
    assert "exit" in ps1.lower() and "exit" in sh


def test_el_marco_del_canal_lo_lee_el_lector_del_servidor():
    """P-075: the frame `verify.py` writes is the one the server reads.

    `verify.py` hands the session token to its server by the private channel, so
    its frame has to be the same protocol `infrastructure/canal_token.py` reads:
    one marked UTF-8 line through a pipe. The pipe here is a real anonymous pipe,
    and the reader is the server's own, which closes it after the one read.
    """
    import os

    from multiagentg.infrastructure import canal_token

    verify = _modulo()
    token = "token-de-la-prueba-del-canal"
    marco = verify.channel_frame(token)
    assert marco.startswith(b"mag-canal-v1 ")

    lectura, escritura = os.pipe()
    try:
        os.write(escritura, marco)
    finally:
        os.close(escritura)
    try:
        leido, aprobacion = canal_token.read(lectura)
    finally:
        canal_token.close(lectura)
    assert leido == token
    # No approval credential is offered: the server mints its own instead of
    # reusing the session token.
    assert aprobacion is None


def test_el_entorno_del_servidor_no_lleva_el_token():
    """P-075: the environment is not a transport any more.

    Any process of the same user reads another's environment from the process
    list, so the session token goes in by the channel's pipe and nowhere else.
    """
    verify = _modulo()
    servidor = verify.Servidor()
    assert servidor.entorno.get("MAG_AUTH_TOKEN") is None
    assert servidor.token
    servidor.parar()


def test_imprime_caracteres_que_la_consola_no_codifica(monkeypatch):
    """Windows con cp1252: un carácter no representable no puede tumbar el informe."""
    verify = _modulo()
    consola = io.TextIOWrapper(io.BytesIO(), encoding="cp1252", errors="strict")
    monkeypatch.setattr(sys, "stdout", consola)
    verify.imprimir("FALLO x � fin")
    consola.flush()
    consola.buffer.seek(0)
    assert consola.buffer.read().startswith(b"FALLO x ")


def test_el_pwsh_hijo_de_verify_no_manda_telemetria(monkeypatch, tmp_path):
    """P-074: `instalador_sintaxis` lanza `pwsh`, y PowerShell 7 manda telemetría
    (y deja `telemetry.uuid`) salvo que `POWERSHELL_TELEMETRY_OPTOUT` valga 1."""
    casa = tmp_path / "casa"
    casa.mkdir()
    for nombre in ("HOME", "USERPROFILE", "LOCALAPPDATA", "APPDATA"):
        monkeypatch.setenv(nombre, str(casa))
    for nombre in (
        "XDG_CACHE_HOME",
        "XDG_CONFIG_HOME",
        "XDG_DATA_HOME",
        "POWERSHELL_TELEMETRY_OPTOUT",
    ):
        monkeypatch.delenv(nombre, raising=False)
    verify = _modulo()
    estado, detalle = verify._instalador_sintaxis(None)
    assert estado == verify.OK, detalle
    assert sorted(p.name for p in casa.rglob("telemetry*")) == []


class _ServidorQueConfirma:
    """Responde como `mag server` en `preguntar`: 409 con confirmación y, aprobada, 200."""

    def __init__(self, tmp, primera=409):
        self.tmp = tmp
        self.primera = primera
        self.llamadas = []
        self.aprobadas = set()

    def pedir(self, metodo, ruta, cuerpo=None, auth="bearer", cabeceras=None):
        self.llamadas.append((metodo, ruta))
        if ruta == "/api/confirmaciones/c1":
            self.aprobadas.add("c1")
            return 200, "{}"
        if "c1" not in self.aprobadas and self.primera == 409:
            return 409, '{"detail": {"confirmacion": "c1"}}'
        return 200, '{"ok": true, "tool_result": {"text": "42"}}'


class _Ctx:
    def __init__(self, servidor):
        self.servidor = servidor

    def con_servidor(self):
        return self.servidor


def test_mcp_aprueba_la_confirmacion_de_la_puerta_y_repite(tmp_path):
    """Con `preguntar`, `/api/mcp/test` responde 409 antes de lanzar el servidor
    stdio (P-040): la comprobación aprueba y repite, como la del shell."""
    verify = _modulo()
    servidor = _ServidorQueConfirma(tmp_path)
    estado, detalle = verify._mcp_llamada_real(_Ctx(servidor))
    assert estado == verify.OK, detalle
    assert servidor.llamadas == [
        ("POST", "/api/mcp/test"),
        ("POST", "/api/confirmaciones/c1"),
        ("POST", "/api/mcp/test"),
    ]


def test_mcp_que_lanza_sin_confirmar_es_un_fallo(tmp_path):
    verify = _modulo()
    servidor = _ServidorQueConfirma(tmp_path, primera=200)
    estado, detalle = verify._mcp_llamada_real(_Ctx(servidor))
    assert estado == verify.FALLO
    assert "sin pedir confirmación" in detalle
