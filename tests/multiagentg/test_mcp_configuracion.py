"""Remote MCP configuration, refused with its reason before anything is written
(P-126).

The validation is pure —no disk, no vendor— so what is checked here is
every refusal the surfaces give: a url without a scheme, an unknown
transport, a server with no name, a destination the product already
vetoes (`brain_health/destinos`, the seam the tests substitute for), an
auth strategy that does not match its own fields, and a credential that
tries to ride outside the secret. The write itself, over the vendor's
real settings store and the real gate, is proven in
`test_vendor_mcp_superficies.py`.
"""

from dataclasses import replace
from types import SimpleNamespace

import pytest

from multiagentg.domain.risk.mcp import NombreMcpInvalido
from multiagentg.infrastructure.brain_health import destinos
from multiagentg.infrastructure.mcp import configuracion as mcp


def _resolver_fijo(*direcciones):
    def _resolver(host, puerto):
        return list(direcciones)

    return _resolver


@pytest.fixture
def sin_dns(monkeypatch):
    """The destination resolver, substituted: no name is looked up here."""
    monkeypatch.setattr(destinos, "_resolver", _resolver_fijo("93.184.216.34"))


def _remoto(**cambios: object) -> mcp.Peticion:
    """A remote request, with the fields each case changes."""
    return replace(
        mcp.Peticion(
            nombre="falso",
            url="https://mcp.ejemplo.test/mcp",
            autorizacion="bearer",
            secreto="tok-secreto-de-prueba",
        ),
        **cambios,
    )


# The name is the identity of the tools (P-042)


def test_un_nombre_valido_pasa(sin_dns):
    mcp.validar(_remoto())


@pytest.mark.parametrize(
    "nombre",
    ["", "   ", "a:b", "a/b", "engram"],
)
def test_un_nombre_que_rompe_la_identidad_se_rechaza(nombre, sin_dns):
    with pytest.raises(mcp.McpInvalida) as error:
        mcp.validar(_remoto(nombre=nombre))
    assert "nombre" in str(error.value) or "servidor" in str(error.value)


def test_la_regla_de_nombres_es_la_del_dominio():
    # The refusal is the P-042 rule itself, not a copy of it.
    with pytest.raises(NombreMcpInvalido):
        mcp.nombre_mcp("a:b", "herramienta")


def test_el_nombre_de_la_memoria_esta_reservado(sin_dns):
    with pytest.raises(mcp.McpInvalida) as error:
        mcp.validar(_remoto(nombre="engram"))
    assert "P-121" in str(error.value)


# The url


def test_una_url_sin_esquema_se_rechaza(sin_dns):
    with pytest.raises(mcp.McpInvalida) as error:
        mcp.validar(_remoto(url="mcp.ejemplo.test/mcp"))
    assert "esquema" in str(error.value)


def test_un_esquema_que_no_habla_mcp_se_rechaza(sin_dns):
    with pytest.raises(mcp.McpInvalida) as error:
        mcp.validar(_remoto(url="ftp://mcp.ejemplo.test/mcp"))
    assert "ftp" in str(error.value)


def test_un_transporte_desconocido_se_rechaza(sin_dns):
    with pytest.raises(mcp.McpInvalida) as error:
        mcp.validar(_remoto(transporte="caracol"))
    assert "transporte" in str(error.value)


@pytest.mark.parametrize("transporte", ["", "http", "streamable-http", "sse"])
def test_los_transportes_remotos_pasan(transporte, sin_dns):
    mcp.validar(_remoto(transporte=transporte))


def test_remoto_y_stdio_a_la_vez_se_rechaza(sin_dns):
    with pytest.raises(mcp.McpInvalida) as error:
        mcp.validar(_remoto(comando="python", args=("-m", "x")))
    assert "no las dos cosas" in str(error.value)


def test_sin_url_ni_comando_no_hay_servidor(sin_dns):
    with pytest.raises(mcp.McpInvalida) as error:
        mcp.validar(mcp.Peticion(nombre="falso", autorizacion="none"))
    assert "url" in str(error.value)


# The destinations that already exist


def test_la_direccion_de_metadatos_se_rechaza(monkeypatch):
    monkeypatch.setattr(destinos, "_resolver", _resolver_fijo("169.254.169.254"))
    with pytest.raises(mcp.McpInvalida) as error:
        mcp.validar(_remoto())
    assert "169.254.169.254" in str(error.value)


def test_un_secreto_en_claro_a_un_host_publico_se_rechaza(monkeypatch):
    monkeypatch.setattr(destinos, "_resolver", _resolver_fijo("93.184.216.34"))
    with pytest.raises(mcp.McpInvalida) as error:
        mcp.validar(_remoto(url="http://mcp.ejemplo.test/mcp"))
    assert "claro" in str(error.value)


def test_un_secreto_por_https_a_un_host_publico_pasa(monkeypatch):
    monkeypatch.setattr(destinos, "_resolver", _resolver_fijo("93.184.216.34"))
    mcp.validar(_remoto())


def test_un_secreto_en_claro_a_esta_maquina_se_acepta(monkeypatch):
    # The normal case of the product (a server on the loopback), the same
    # allowance `brain_health/destinos` already makes for the brains.
    monkeypatch.setattr(destinos, "_resolver", _resolver_fijo("127.0.0.1"))
    mcp.validar(_remoto(url="http://127.0.0.1:9/mcp"))


# The auth strategies


def test_none_no_lleva_secreto(sin_dns):
    with pytest.raises(mcp.McpInvalida) as error:
        mcp.validar(
            _remoto(
                autorizacion="none",
                secreto="tok-secreto-de-prueba",
            )
        )
    assert "none" in str(error.value)


@pytest.mark.parametrize("estrategia", ["bearer", "api_key", "header"])
def test_las_estrategias_con_token_necesitan_el_token(estrategia, sin_dns):
    with pytest.raises(mcp.McpInvalida) as error:
        mcp.validar(
            _remoto(
                autorizacion=estrategia,
                secreto="",
                header="X-Token",
            )
        )
    assert "secreto" in str(error.value)


def test_basic_necesita_usuario_y_contrasena(sin_dns):
    with pytest.raises(mcp.McpInvalida) as error:
        mcp.validar(
            _remoto(
                autorizacion="basic",
                usuario="",
                secreto="x",
            )
        )
    assert "usuario" in str(error.value)
    with pytest.raises(mcp.McpInvalida):
        mcp.validar(
            _remoto(
                autorizacion="basic",
                usuario="u",
                secreto="",
            )
        )


def test_api_key_necesita_el_nombre_de_su_cabecera(sin_dns):
    with pytest.raises(mcp.McpInvalida) as error:
        mcp.validar(_remoto(autorizacion="api_key", header=""))
    assert "cabecera" in str(error.value)


def test_oauth2_necesita_su_client_id(sin_dns):
    with pytest.raises(mcp.McpInvalida) as error:
        mcp.validar(
            _remoto(
                autorizacion="oauth2",
                client_id="",
                secreto="",
            )
        )
    assert "client_id" in str(error.value)


def test_oauth2_de_cliente_publico_no_necesita_secreto(sin_dns):
    mcp.validar(
        _remoto(
            autorizacion="oauth2",
            client_id="app-de-prueba",
            secreto="",
            scopes="leer escribir",
        )
    )


def test_stdio_no_lleva_autorizacion_http(sin_dns):
    with pytest.raises(mcp.McpInvalida) as error:
        mcp.validar(
            mcp.Peticion(
                nombre="local",
                comando="python",
                args=("-m", "servidor"),
                autorizacion="bearer",
                secreto="x",
            )
        )
    assert "stdio" in str(error.value)


def test_stdio_con_comando_y_argumentos_pasa(sin_dns):
    mcp.validar(
        mcp.Peticion(
            nombre="local",
            comando="python",
            args=("-m", "servidor", "con espacio"),
        )
    )


# A credential does not ride outside the secret field


@pytest.mark.parametrize(
    "campo,valor",
    [
        ("url", "https://mcp.ejemplo.test/token=sk-abcdef1234567890"),
        ("descripcion", "servidor de pruebas con token=abcdef12345"),
        ("header", "X-Token: sk-abcdef1234567890"),
    ],
)
def test_un_secreto_fuera_del_campo_se_rechaza(campo, valor, sin_dns):
    with pytest.raises(mcp.McpInvalida) as error:
        mcp.validar(_remoto(**{campo: valor}))
    assert "secreto" in str(error.value)


# The body of the API


def test_el_cuerpo_se_lee_con_sus_tipos():
    peticion = mcp.peticion_del_cuerpo(
        {
            "nombre": "falso",
            "url": "https://mcp.ejemplo.test/mcp",
            "autorizacion": "bearer",
            "secreto": "x",
            "args": ["-m", "servidor"],
        }
    )
    assert peticion.nombre == "falso"
    assert peticion.args == ("-m", "servidor")


@pytest.mark.parametrize(
    "cuerpo",
    [
        {"nombre": 3},
        {"args": "no es una lista"},
        {"args": [3]},
        {"url": ["https://x"]},
    ],
)
def test_un_cuerpo_mal_escrito_se_rechaza(cuerpo):
    with pytest.raises(mcp.McpInvalida):
        mcp.peticion_del_cuerpo(cuerpo)


def test_la_vista_stdio_publica_el_comando_y_args_sin_recomponerlos():
    servidor = SimpleNamespace(
        url=None,
        command=r"C:\tools\srv.exe",
        args=["--say", "two words"],
        auth=None,
        enabled=True,
        description="",
    )

    vista = mcp._vista("local", servidor).como_diccionario()

    assert vista["comando"] == r"C:\tools\srv.exe"
    assert vista["args"] == ["--say", "two words"]


def test_un_estado_distinto_no_hereda_la_clave_del_estado_anterior(
    monkeypatch, tmp_path
):
    from multiagentg.infrastructure import clave_secretos

    anterior = tmp_path / "a"
    propio = tmp_path / "b"
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path / "defecto"))
    monkeypatch.setenv("OH_SECRET_KEY", "test-key-a")
    monkeypatch.setenv("OH_PERSISTENCE_DIR", str(anterior / "agente"))
    leidos = []
    monkeypatch.setattr(
        clave_secretos,
        "clave_de_secretos",
        lambda estado: leidos.append(estado) or "test-key-b",
    )

    mcp._preparar_estado(propio)

    assert leidos == [propio]
    assert mcp.os.environ["OH_SECRET_KEY"] == "test-key-b"
    assert mcp.os.environ["OH_PERSISTENCE_DIR"] == str((propio / "agente").resolve())


def test_la_clave_explicita_se_conserva_para_el_mismo_estado(monkeypatch, tmp_path):
    from multiagentg.infrastructure import clave_secretos

    propio = tmp_path / "a"
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path / "defecto"))
    monkeypatch.setenv("OH_SECRET_KEY", "test-key-explicita")
    monkeypatch.setenv("OH_PERSISTENCE_DIR", str(propio / "agente"))
    monkeypatch.setattr(
        clave_secretos,
        "clave_de_secretos",
        lambda estado: (_ for _ in ()).throw(
            AssertionError("the same state's explicit key must be preserved")
        ),
    )

    mcp._preparar_estado(propio)

    assert mcp.os.environ["OH_SECRET_KEY"] == "test-key-explicita"


def test_un_estado_distinto_sin_clave_heredada_lee_la_suya(monkeypatch, tmp_path):
    from multiagentg.infrastructure import clave_secretos

    anterior = tmp_path / "a"
    propio = tmp_path / "b"
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path / "defecto"))
    monkeypatch.delenv("OH_SECRET_KEY", raising=False)
    monkeypatch.setenv("OH_PERSISTENCE_DIR", str(anterior / "agente"))
    monkeypatch.setattr(
        clave_secretos, "clave_de_secretos", lambda estado: "test-key-b"
    )

    mcp._preparar_estado(propio)

    assert mcp.os.environ["OH_SECRET_KEY"] == "test-key-b"


def test_sin_estado_nombrado_se_conservan_la_clave_y_persistencia_heredadas(
    monkeypatch, tmp_path
):
    from multiagentg.infrastructure import clave_secretos

    defecto = tmp_path / "defecto"
    heredado = tmp_path / "heredado" / "agente"
    monkeypatch.setenv("MULTIAGENTG_HOME", str(defecto))
    monkeypatch.setenv("OH_SECRET_KEY", "test-key-heredada")
    monkeypatch.setenv("OH_PERSISTENCE_DIR", str(heredado))
    monkeypatch.setattr(
        clave_secretos,
        "clave_de_secretos",
        lambda estado: (_ for _ in ()).throw(
            AssertionError("the inherited environment must remain authoritative")
        ),
    )

    mcp._preparar_estado(defecto)

    assert mcp.os.environ["OH_SECRET_KEY"] == "test-key-heredada"
    assert mcp.os.environ["OH_PERSISTENCE_DIR"] == str(heredado)


def test_el_almacen_respeta_la_clave_explicita_del_entorno(monkeypatch, tmp_path):
    """An explicit key encrypts the store without reopening the OS key file."""
    from pathlib import Path

    from multiagentg.infrastructure import clave_secretos

    monkeypatch.setenv("OH_SECRET_KEY", "test-only-encryption-key")
    monkeypatch.setattr(
        clave_secretos,
        "clave_de_secretos",
        lambda estado: (_ for _ in ()).throw(
            AssertionError("the OS key store must not be opened")
        ),
    )
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "vendor"))
    from multiagentg.infrastructure.engram.config import warm_up_sdk

    warm_up_sdk()
    from openhands.agent_server import persistence

    capturada = {}

    class AlmacenFalso:
        pass

    def guardar(config):
        capturada["config"] = config
        return AlmacenFalso()

    monkeypatch.setattr(persistence, "get_settings_store", guardar)

    mcp._almacen()

    config = capturada["config"]
    assert config.secret_key.get_secret_value() == "test-only-encryption-key"
