"""`mag api`: operations discovered and invoked on the running server."""

import argparse
import io
import json
import threading
import time

import pytest

from multiagentg.presentation import cli
from tests.multiagentg.servidor_falso import puerto_libre


def _argumentos(*extra: str) -> argparse.Namespace:
    return cli.build_parser().parse_args(["api", *extra])


def _correr(*extra: str) -> tuple[int, str]:
    salida = io.StringIO()
    codigo = cli._run_api(_argumentos(*extra), salida)
    return codigo, salida.getvalue()


@pytest.fixture(scope="module")
def servidor_real(tmp_path_factory):
    """A real app with two safe operations whose contract is known literally."""
    import httpx
    import uvicorn
    from fastapi import HTTPException, Request
    from fastapi.responses import PlainTextResponse

    from multiagentg.infrastructure.agent_server.agent_server import create_app

    carpeta = tmp_path_factory.mktemp("api-cli")
    entorno = pytest.MonkeyPatch()
    entorno.setenv("MULTIAGENTG_HOME", str(carpeta))
    app = create_app(
        auth_token="t",
        conversations_path=carpeta / "conversations",
        workspace_path=carpeta,
    )

    @app.post("/api/prueba-api-cli/{nombre}", operation_id="probar_api_cli")
    async def probar_api_cli(nombre: str, q: str, request: Request):
        cuerpo = await request.json()
        texto = json.dumps(cuerpo, separators=(",", ":"))
        return PlainTextResponse(f"{nombre}|{q}|{request.headers.get('x-y')}|{texto}")

    @app.post("/api/prueba-error-api-cli", operation_id="probar_error_api_cli")
    async def probar_error_api_cli():
        raise HTTPException(status_code=409, detail="conflicto propio del servidor")

    puerto = puerto_libre()
    servidor = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=puerto, log_level="error")
    )
    hilo = threading.Thread(target=servidor.run, daemon=True)
    hilo.start()
    base = f"http://127.0.0.1:{puerto}"
    try:
        for _ in range(50):
            try:
                httpx.get(f"{base}/api/server_info", timeout=1)
                break
            except httpx.HTTPError:
                continue
        else:
            raise AssertionError("el servidor no llegó a escuchar")
        yield base
    finally:
        servidor.should_exit = True
        hilo.join(timeout=10)
        entorno.undo()


def test_lista_las_operaciones_del_esquema_del_servidor(servidor_real, monkeypatch):
    """No id and --list both read the live schema, including its new operations."""
    monkeypatch.setenv("MAG_AUTH_TOKEN", "t")
    codigo, salida = _correr("--url", servidor_real)
    monkeypatch.setenv("MAG_AUTH_TOKEN", "t")
    codigo_lista, salida_lista = _correr("--url", servidor_real, "--list")

    assert codigo == 0
    assert codigo_lista == 0
    assert salida == salida_lista
    assert "probar_api_cli" in salida
    assert "probar_error_api_cli" in salida
    assert "POST /api/prueba-api-cli/{nombre}" in salida


def test_invoca_una_operacion_con_parametros_json_y_cabecera(
    servidor_real, monkeypatch
):
    """Path/query values, a JSON body and a custom header reach the real route."""
    monkeypatch.setenv("MAG_AUTH_TOKEN", "t")
    codigo, salida = _correr(
        "probar_api_cli",
        "--url",
        servidor_real,
        "--param",
        "nombre=recurso",
        "--param",
        "q=valor",
        "--data",
        '{"json":true}',
        "--header",
        "X-Y: z",
    )

    assert codigo == 0
    assert salida == 'recurso|valor|z|{"json":true}'


def test_un_respuesta_no_2xx_muestra_el_detail_del_servidor(servidor_real, monkeypatch):
    """A server error is a concise command error with its own detail."""
    monkeypatch.setenv("MAG_AUTH_TOKEN", "t")
    codigo, salida = _correr("probar_error_api_cli", "--url", servidor_real)

    assert codigo == 1
    assert "409" in salida
    assert "conflicto propio del servidor" in salida
    assert "Traceback" not in salida


def test_una_operacion_desconocida_sugiere_las_mas_cercanas_acotadas(
    servidor_real, monkeypatch
):
    """An unknown id names at most five close ids, never the whole schema."""
    monkeypatch.setenv("MAG_AUTH_TOKEN", "t")
    codigo, salida = _correr("probar_apl_cli", "--url", servidor_real)

    assert codigo == 1
    assert "probar_apl_cli" in salida
    assert "probar_api_cli" in salida
    assert salida.count("\n  ") == 5
    assert len(salida.splitlines()) == 6
    assert "Traceback" not in salida


def test_sin_servidor_lo_dice_con_el_remedio_y_un_plazo(monkeypatch):
    """A closed loopback port fails promptly and names `mag server`."""
    base = f"http://127.0.0.1:{puerto_libre()}"
    monkeypatch.setenv("MAG_AUTH_TOKEN", "t")
    inicio = time.monotonic()
    codigo, salida = _correr("probar_api_cli", "--url", base)
    duracion = time.monotonic() - inicio

    assert codigo == 1
    assert "mag server" in salida
    assert "Traceback" not in salida
    # The deadline is the command's own (`PLAZO_API_S`), not a number the test
    # repeats: what is asked is that it does not hang, and the margin above the
    # deadline covers a loaded machine.
    assert duracion < cli.PLAZO_API_S + 3


def test_una_url_no_loopback_se_rechaza_con_su_motivo(monkeypatch):
    """ADR 0002 refuses a remote destination before trying to call it."""
    monkeypatch.setenv("MAG_AUTH_TOKEN", "clave-de-la-prueba")
    inicio = time.monotonic()
    codigo, salida = _correr("probar_api_cli", "--url", "http://192.0.2.10:8082")

    assert codigo == 1
    # The refusal happens before any dialing, so it answers in microseconds:
    # a real attempt would spend the command's own deadline whole. The bound is
    # that deadline, never a bare number (P-102).
    assert time.monotonic() - inicio < cli.PLAZO_API_S
    assert "loopback" in salida
    assert "clave-de-la-prueba" not in salida


# --- `mag mcp auth` / `logout`: the grammar (R1 of spec 016) ------------------


def _mcp(*extra: str) -> argparse.Namespace:
    return cli.build_parser().parse_args(["mcp", *extra])


def test_el_parser_de_auth_lleva_un_nombre_y_la_url_por_defecto():
    args = _mcp("auth", "documentos")

    assert args.mcp_cmd == "auth"
    assert args.nombre == "documentos"
    assert args.url == "http://127.0.0.1:8082"
    # Omitted is not the same as named: the default directory is only the
    # default when nobody named it (R7).
    assert args.state_dir is None


def test_el_parser_de_auth_acepta_una_url_explicita():
    args = _mcp("auth", "documentos", "--url", "http://localhost:9000")

    assert args.url == "http://localhost:9000"


def test_el_parser_de_logout_lleva_un_nombre_y_el_estado():
    args = _mcp("--state-dir", "C:/estado", "logout", "documentos")

    assert args.mcp_cmd == "logout"
    assert args.nombre == "documentos"
    assert args.state_dir == "C:/estado"


@pytest.mark.parametrize(
    "argv",
    [
        ("auth",),
        ("logout",),
        ("auth", "uno", "dos"),
        ("logout", "uno", "dos"),
    ],
)
def test_los_comandos_de_oauth_llevan_exactamente_un_nombre(argv):
    with pytest.raises(SystemExit):
        _mcp(*argv)


@pytest.mark.parametrize("comando", ["auth", "logout"])
def test_los_comandos_de_oauth_no_admiten_un_token(comando):
    """The session token comes from MAG_AUTH_TOKEN, never from argv (P-092)."""
    with pytest.raises(SystemExit):
        _mcp(comando, "documentos", "--token", "x")


def test_sin_subcomando_la_ayuda_de_mcp_nombra_los_cinco(monkeypatch, tmp_path):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    salida = io.StringIO()

    codigo = cli._run_mcp(_mcp(), salida)

    assert codigo == 1
    assert salida.getvalue() == "uso: mag mcp {list,add,remove,auth,logout}\n"


def test_auth_rechaza_una_url_que_no_es_de_loopback(monkeypatch, tmp_path):
    """The refusal is `asegurar_loopback`'s, before any route or store read."""
    monkeypatch.setenv("MAG_AUTH_TOKEN", "clave-de-la-prueba")
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    salida = io.StringIO()

    codigo = cli._run_mcp(
        _mcp(
            "--state-dir",
            str(tmp_path / "estado"),
            "auth",
            "documentos",
            "--url",
            "http://192.0.2.10:8082",
        ),
        salida,
    )

    assert codigo == 1
    assert "loopback" in salida.getvalue()
    assert "clave-de-la-prueba" not in salida.getvalue()


def test_auth_sin_clave_de_sesion_sale_1_antes_de_la_ruta(monkeypatch, tmp_path):
    """No `MAG_AUTH_TOKEN`: a fixed message, exit 1 and no store or route use."""
    monkeypatch.delenv("MAG_AUTH_TOKEN", raising=False)
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path / "home"))
    salida = io.StringIO()
    args = cli.build_parser().parse_args(
        ["mcp", "--state-dir", str(tmp_path / "estado"), "auth", "documentos"]
    )

    codigo = cli._run_mcp(args, salida)

    assert codigo == 1
    assert "sin clave de sesión" in salida.getvalue()
    assert not (tmp_path / "estado").exists()
