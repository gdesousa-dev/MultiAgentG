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

    mcp._preparar_estado(propio, explicito=True)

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

    mcp._preparar_estado(propio, explicito=True)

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

    mcp._preparar_estado(propio, explicito=True)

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


# --- What a listing says about the stored OAuth state (R5) -------------------


def _vista_de(auth) -> mcp.Vista:
    return mcp._vista(
        "svc",
        SimpleNamespace(
            url="https://mcp.ejemplo.test/mcp",
            command=None,
            args=None,
            auth=auth,
            enabled=True,
            description="",
        ),
    )


def test_un_servidor_sin_oauth_no_pide_credenciales():
    assert _vista_de(SimpleNamespace(strategy="bearer")).oauth == "not-required"


def test_un_servidor_oauth_sin_estado_queda_pendiente():
    auth = SimpleNamespace(strategy="oauth2", authentication=None, state=None)
    assert _vista_de(auth).oauth == "pending"


def test_un_servidor_oauth_con_estado_guardado_dice_hecho():
    auth = SimpleNamespace(
        strategy="oauth2",
        authentication=None,
        state=SimpleNamespace(has_values=True),
    )
    assert _vista_de(auth).oauth == "succeeded"


def test_un_estado_oauth_vacio_no_cuenta_como_hecho():
    auth = SimpleNamespace(
        strategy="oauth2",
        authentication=None,
        state=SimpleNamespace(has_values=False),
    )
    assert _vista_de(auth).oauth == "pending"


def test_la_vista_publica_el_estado_oauth_en_su_diccionario():
    auth = SimpleNamespace(strategy="oauth2", authentication=None, state=None)
    assert _vista_de(auth).como_diccionario()["oauth"] == "pending"


# --- The named state directory is a decision, not a path comparison (R7) ----


def test_un_estado_explicito_igual_al_de_defecto_gana_sobre_el_heredado(
    monkeypatch, tmp_path
):
    """An explicitly named default directory is still explicit (R7).

    Comparing paths would call it «the default» and keep the other store's
    key; only the flag says whether the caller named it.
    """
    from multiagentg.infrastructure import clave_secretos

    defecto = tmp_path / "defecto"
    heredado = tmp_path / "heredado"
    monkeypatch.setenv("MULTIAGENTG_HOME", str(defecto))
    monkeypatch.setenv("OH_PERSISTENCE_DIR", str(heredado / "agente"))
    monkeypatch.setenv("OH_SECRET_KEY", "clave-del-heredado")
    leidos = []
    monkeypatch.setattr(
        clave_secretos,
        "clave_de_secretos",
        lambda estado: leidos.append(estado) or "clave-del-defecto",
    )

    mcp._preparar_estado(defecto, explicito=True)

    assert leidos == [defecto]
    assert mcp.os.environ["OH_SECRET_KEY"] == "clave-del-defecto"
    assert mcp.os.environ["OH_PERSISTENCE_DIR"] == str((defecto / "agente").resolve())


def test_sin_estado_nombrado_manda_el_heredado_aunque_sea_de_otro(
    monkeypatch, tmp_path
):
    from multiagentg.infrastructure import clave_secretos

    defecto = tmp_path / "defecto"
    heredado = tmp_path / "heredado"
    monkeypatch.setenv("MULTIAGENTG_HOME", str(defecto))
    monkeypatch.setenv("OH_PERSISTENCE_DIR", str(heredado / "agente"))
    monkeypatch.setenv("OH_SECRET_KEY", "clave-del-heredado")
    monkeypatch.setattr(
        clave_secretos,
        "clave_de_secretos",
        lambda estado: (_ for _ in ()).throw(
            AssertionError("con el estado heredado su clave es la del heredado")
        ),
    )

    mcp._preparar_estado(defecto)

    assert mcp.os.environ["OH_SECRET_KEY"] == "clave-del-heredado"
    assert mcp.os.environ["OH_PERSISTENCE_DIR"] == str(heredado / "agente")


def test_sin_estado_nombrado_y_sin_clave_la_lee_del_heredado(monkeypatch, tmp_path):
    from multiagentg.infrastructure import clave_secretos

    defecto = tmp_path / "defecto"
    heredado = tmp_path / "heredado"
    monkeypatch.setenv("MULTIAGENTG_HOME", str(defecto))
    monkeypatch.setenv("OH_PERSISTENCE_DIR", str(heredado / "agente"))
    monkeypatch.delenv("OH_SECRET_KEY", raising=False)
    leidos = []
    monkeypatch.setattr(
        clave_secretos,
        "clave_de_secretos",
        lambda estado: leidos.append(estado) or "clave-del-heredado",
    )

    mcp._preparar_estado(defecto)

    assert leidos == [heredado]
    assert mcp.os.environ["OH_SECRET_KEY"] == "clave-del-heredado"


# --- Persisting the acquired OAuth state, and clearing it (R3, R4) ----------


class _AlmacenFalso:
    """The vendored store's two calls, in memory, with switches for failures."""

    def __init__(self, ajustes, *, falla: bool = False, falla_os: bool = False) -> None:
        self.ajustes = ajustes
        self.falla = falla
        self.falla_os = falla_os
        self.escrituras = 0
        self.cipher = None

    def load(self):
        return self.ajustes

    def update(self, actualizar):
        if self.falla_os:
            raise OSError("el fichero de ajustes está bloqueado por otro proceso")
        if self.falla:
            raise RuntimeError("los ajustes no se pueden leer")
        self.ajustes = actualizar(self.ajustes)
        self.escrituras += 1
        return self.ajustes


def _servidor_oauth(*, con_estado: bool = False):
    from openhands.sdk.mcp.config import (
        MCPOAuthAuthCredential,
        MCPOAuthAuthentication,
        MCPOAuthState,
        MCPServer,
    )
    from pydantic import SecretStr

    estado = (
        MCPOAuthState.model_validate(
            {
                "tokens": {"access_token": "viejo", "refresh_token": "r-viejo"},
                "token_expires_at": 1.0,
            }
        )
        if con_estado
        else None
    )
    return MCPServer(
        url="https://mcp.ejemplo.test/mcp",
        transport="http",
        auth=MCPOAuthAuthCredential(
            strategy="oauth2",
            authentication=MCPOAuthAuthentication(
                type="oauth",
                client_id="app-de-prueba",
                client_secret=SecretStr("secreto-estatico"),
                scopes="leer escribir",
            ),
            state=estado,
        ),
    )


def _ajustes(servidor):
    from openhands.agent_server.persistence import PersistedSettings
    from openhands.sdk.mcp.config import MCPServer

    ajustes = PersistedSettings()
    ajustes.agent_settings = ajustes.agent_settings.model_copy(
        update={
            "mcp_config": {
                "svc": servidor,
                "hermano": MCPServer(
                    url="https://otro.ejemplo.test/mcp", transport="sse"
                ),
            }
        }
    )
    return ajustes


@pytest.fixture
def vendor(monkeypatch):
    """The vendored SDK on the path and warmed up in its own order."""
    from pathlib import Path

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "vendor"))
    from multiagentg.infrastructure.engram.config import warm_up_sdk

    warm_up_sdk()


@pytest.fixture
def sin_estado_real(monkeypatch):
    """The environment side of the store is proven apart: here it is a no-op."""
    monkeypatch.setattr(mcp, "_preparar_estado", lambda estado, explicito=False: None)


def _almacen_para(monkeypatch, servidor, *, falla: bool = False) -> _AlmacenFalso:
    almacen = _AlmacenFalso(_ajustes(servidor), falla=falla)
    monkeypatch.setattr(mcp, "_almacen", lambda config=None: almacen)
    return almacen


def test_guardar_oauth_reemplaza_el_estado_entero(
    vendor, sin_estado_real, monkeypatch, tmp_path
):
    almacen = _almacen_para(monkeypatch, _servidor_oauth(con_estado=True))

    mcp.guardar_oauth(
        "svc",
        {
            "tokens": {"access_token": "nuevo"},
            "client_info": {"client_secret": "dinamico"},
            "token_expires_at": 99.0,
        },
        tmp_path,
    )

    assert almacen.escrituras == 1
    auth = almacen.ajustes.agent_settings.mcp_config["svc"].auth
    assert auth.state.tokens.access_token.get_secret_value() == "nuevo"
    # Whole replacement: the old refresh token is not merged into the new one.
    assert auth.state.tokens.refresh_token is None
    assert auth.state.client_info.client_secret.get_secret_value() == "dinamico"
    assert auth.state.token_expires_at == 99.0
    # The static registration and the sibling server stay exactly as they were.
    assert auth.authentication.client_id == "app-de-prueba"
    assert auth.authentication.client_secret.get_secret_value() == "secreto-estatico"
    assert auth.authentication.scopes == "leer escribir"
    assert "hermano" in almacen.ajustes.agent_settings.mcp_config


def test_guardar_oauth_rechaza_un_estado_mal_formado(
    vendor, sin_estado_real, monkeypatch, tmp_path
):
    almacen = _almacen_para(monkeypatch, _servidor_oauth())

    with pytest.raises(mcp.McpInvalida):
        mcp.guardar_oauth("svc", {"tokens": "no-es-un-mapa"}, tmp_path)

    assert almacen.escrituras == 0
    assert almacen.ajustes.agent_settings.mcp_config["svc"].auth.state is None


def test_guardar_oauth_rechaza_un_estado_vacio(
    vendor, sin_estado_real, monkeypatch, tmp_path
):
    almacen = _almacen_para(monkeypatch, _servidor_oauth())

    with pytest.raises(mcp.McpInvalida):
        mcp.guardar_oauth("svc", {}, tmp_path)

    assert almacen.escrituras == 0


def test_guardar_oauth_no_escribe_en_un_servidor_desconocido(
    vendor, sin_estado_real, monkeypatch, tmp_path
):
    almacen = _almacen_para(monkeypatch, _servidor_oauth())

    with pytest.raises(mcp.McpInvalida):
        mcp.guardar_oauth("otro", {"tokens": {"access_token": "x"}}, tmp_path)

    assert almacen.escrituras == 0


def test_guardar_oauth_no_escribe_en_un_servidor_que_no_es_oauth(
    vendor, sin_estado_real, monkeypatch, tmp_path
):
    from openhands.sdk.mcp.config import MCPBearerAuthCredential, MCPServer
    from pydantic import SecretStr

    servidor = MCPServer(
        url="https://mcp.ejemplo.test/mcp",
        transport="http",
        auth=MCPBearerAuthCredential(strategy="bearer", value=SecretStr("x")),
    )
    almacen = _almacen_para(monkeypatch, servidor)

    with pytest.raises(mcp.McpInvalida):
        mcp.guardar_oauth("svc", {"tokens": {"access_token": "x"}}, tmp_path)

    assert almacen.escrituras == 0


def test_guardar_oauth_con_el_almacen_roto_no_cambia_nada(
    vendor, sin_estado_real, monkeypatch, tmp_path
):
    almacen = _almacen_para(monkeypatch, _servidor_oauth(), falla=True)

    with pytest.raises(mcp.McpInvalida):
        mcp.guardar_oauth("svc", {"tokens": {"access_token": "x"}}, tmp_path)

    assert almacen.escrituras == 0
    assert almacen.ajustes.agent_settings.mcp_config["svc"].auth.state is None


def test_cerrar_sesion_quita_el_estado_y_deja_lo_estatico(
    vendor, sin_estado_real, monkeypatch, tmp_path
):
    almacen = _almacen_para(monkeypatch, _servidor_oauth(con_estado=True))

    assert mcp.cerrar_sesion("svc", tmp_path) is True

    assert almacen.escrituras == 1
    auth = almacen.ajustes.agent_settings.mcp_config["svc"].auth
    assert auth.state is None
    assert auth.strategy == "oauth2"
    assert auth.authentication.client_id == "app-de-prueba"
    assert auth.authentication.client_secret.get_secret_value() == "secreto-estatico"
    assert auth.authentication.scopes == "leer escribir"
    assert "hermano" in almacen.ajustes.agent_settings.mcp_config


def test_cerrar_sesion_sin_estado_no_reescribe(
    vendor, sin_estado_real, monkeypatch, tmp_path
):
    almacen = _almacen_para(monkeypatch, _servidor_oauth())

    assert mcp.cerrar_sesion("svc", tmp_path) is False

    assert almacen.escrituras == 0


def test_cerrar_sesion_no_toca_un_servidor_desconocido(
    vendor, sin_estado_real, monkeypatch, tmp_path
):
    almacen = _almacen_para(monkeypatch, _servidor_oauth(con_estado=True))

    with pytest.raises(mcp.McpInvalida):
        mcp.cerrar_sesion("otro", tmp_path)

    assert almacen.escrituras == 0


def test_cerrar_sesion_no_toca_un_servidor_que_no_es_oauth(
    vendor, sin_estado_real, monkeypatch, tmp_path
):
    from openhands.sdk.mcp.config import MCPServer

    almacen = _almacen_para(monkeypatch, MCPServer(url="https://x.test/mcp"))

    with pytest.raises(mcp.McpInvalida):
        mcp.cerrar_sesion("svc", tmp_path)

    assert almacen.escrituras == 0


def test_cerrar_sesion_con_el_almacen_roto_no_cambia_nada(
    vendor, sin_estado_real, monkeypatch, tmp_path
):
    almacen = _almacen_para(monkeypatch, _servidor_oauth(con_estado=True), falla=True)

    with pytest.raises(mcp.McpInvalida):
        mcp.cerrar_sesion("svc", tmp_path)

    assert almacen.escrituras == 0
    assert almacen.ajustes.agent_settings.mcp_config["svc"].auth.state is not None


def test_un_estado_cifrado_con_otra_clave_no_se_guarda(
    vendor, sin_estado_real, monkeypatch, tmp_path
):
    """A state the selected store cannot read is refused, not half-saved (R7)."""
    almacen = _almacen_para(monkeypatch, _servidor_oauth())
    almacen.cipher = SimpleNamespace(decrypt=lambda valor: None)

    with pytest.raises(mcp.McpInvalida) as error:
        mcp.guardar_oauth(
            "svc",
            {"tokens": {"access_token": "gAAAAA-no-se-puede-leer"}},
            tmp_path,
        )

    assert "clave" in str(error.value)
    assert almacen.escrituras == 0


def test_servidor_oauth_exige_un_servidor_remoto(
    vendor, sin_estado_real, monkeypatch, tmp_path
):
    from openhands.sdk.mcp.config import (
        MCPOAuthAuthCredential,
        MCPOAuthAuthentication,
        MCPServer,
    )

    servidor = MCPServer(
        command="python",
        transport="stdio",
        auth=MCPOAuthAuthCredential(
            strategy="oauth2",
            authentication=MCPOAuthAuthentication(type="oauth", client_id="app"),
        ),
    )
    _almacen_para(monkeypatch, servidor)

    with pytest.raises(mcp.McpInvalida) as error:
        mcp.servidor_oauth("svc", tmp_path)

    assert "remoto" in str(error.value)


def test_servidor_oauth_exige_la_estrategia_oauth2(
    vendor, sin_estado_real, monkeypatch, tmp_path
):
    from openhands.sdk.mcp.config import MCPServer

    _almacen_para(monkeypatch, MCPServer(url="https://x.test/mcp"))

    with pytest.raises(mcp.McpInvalida) as error:
        mcp.servidor_oauth("svc", tmp_path)

    assert "OAuth2" in str(error.value)


def test_cambiar_estado_igual_no_reemplaza_nada(vendor, sin_estado_real, monkeypatch):
    """The no-op branch: an equal state leaves the settings object untouched."""
    almacen = _almacen_para(monkeypatch, _servidor_oauth(con_estado=True))
    antes = almacen.ajustes.agent_settings.mcp_config["svc"]

    mcp._cambiar_estado("svc", antes.auth.state)

    assert almacen.ajustes.agent_settings.mcp_config["svc"] is antes


def test_un_error_del_sistema_al_guardar_es_un_fallo_controlado(
    vendor, sin_estado_real, monkeypatch, tmp_path
):
    """An OSError of the store (a locked file, a full disk) is a clean refusal."""
    almacen = _AlmacenFalso(_ajustes(_servidor_oauth()), falla_os=True)
    monkeypatch.setattr(mcp, "_almacen", lambda config=None: almacen)

    with pytest.raises(mcp.McpInvalida) as error:
        mcp.guardar_oauth("svc", {"tokens": {"access_token": "x"}}, tmp_path)

    assert "escribir" in str(error.value)
    assert almacen.escrituras == 0


def test_un_error_del_sistema_al_configurar_es_un_fallo_controlado(
    vendor, sin_estado_real, monkeypatch, tmp_path
):
    """The same OSError through the older write path (`_aplicar`)."""
    almacen = _AlmacenFalso(_ajustes(_servidor_oauth()), falla_os=True)
    monkeypatch.setattr(mcp, "_almacen", lambda config=None: almacen)
    peticion = mcp.Peticion(
        nombre="nuevo", url="http://127.0.0.1:9/mcp", autorizacion="none"
    )

    with pytest.raises(mcp.McpInvalida) as error:
        mcp.anadir(peticion, tmp_path)

    assert "escribir" in str(error.value)
