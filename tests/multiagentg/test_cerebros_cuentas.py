"""The provider account registry: several per provider, over the vault (B-09).

The providers and the keys are FAKE and marked as fake (`fake-openai`,
`sk-falso-...`): nothing here talks to a real provider, and the credential
commands are a script of this suite that writes its proof to a file.

What is asserted, point by point:

- several accounts per provider, with activate/rename/delete, and the
  provider staying consistent through all three;
- the four methods, each taking its credential from where it says: the
  environment, the protected store, or a command the execution gate decides
  about;
- no credential in the registry file, in an argument or in a log.
"""

import logging
import sys
from pathlib import Path

import pytest

from multiagentg.domain.secretos import hallazgos
from multiagentg.infrastructure.agent_server.puerta_de_cuentas import (
    autorizar_comando_de_cuenta as _PUERTA_REAL,
)
from multiagentg.infrastructure.automatizaciones import politica
from multiagentg.infrastructure.cerebros import cuentas
from multiagentg.infrastructure.cerebros.cuentas import (
    ComandoNoAutorizada,
    CuentaError,
)

# P-105: the tests that store a credential run against a backend that works on
# this machine, the same probe `test_clave_secretos.py` established.
from tests.multiagentg.test_clave_secretos import secret_backend

PROVEEDOR = "fake-openai"
PROVEEDOR_2 = "fake-anthropic"
CLAVE = "FAKE_OPENAI_API_KEY"
CLAVE_2 = "FAKE_OPENAI_API_KEY_TRABAJO"
TOKEN = "FAKE_OPENAI_OAUTH_TOKEN"
VALOR = "sk-falso-clave-de-prueba-0123456789"
VALOR_2 = "sk-falso-segunda-clave-9876543210"
TOKEN_FALSO = "sk-falso-token-oauth-abcdefghijkl"


@pytest.fixture(autouse=True)
def _un_almacen_que_funciona(monkeypatch):
    secret_backend(monkeypatch)
    yield


@pytest.fixture
def estado(tmp_path, monkeypatch):
    """A state directory the gate reads its configuration from (P-021)."""
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    return tmp_path


def _perfiles(estado: Path) -> dict:
    """One fake profile that declares the variable its account answers with."""
    (estado / "brains.toml").write_text(
        f'default_profile = "{PROVEEDOR}"\n'
        f'[[profiles]]\nname = "{PROVEEDOR}"\nkind = "openai_compatible"\n'
        'base_url = "https://fake.example/v1"\nmodel = "fake-model"\n'
        f'band = "B"\napi_key_env = "{CLAVE}"\n',
        encoding="utf-8",
    )
    from multiagentg.infrastructure.brain_profiles.profiles import (
        load_brain_profiles,
    )

    return load_brain_profiles(estado).profiles


def _guion(estado: Path, nombre: str, valor: str, marca: Path) -> str:
    """A command that writes its proof and prints a FAKE credential.

    The proof is a file whose CONTENT says the command ran: a refused
    credential command leaves no file at all, and that absence --never a
    fixed wait-- is what the tests assert.
    """
    guion = estado / f"{nombre}.py"
    imprime = f"print({valor!r})" if valor else "pass"
    guion.write_text(
        "from pathlib import Path\n"
        f"Path({str(marca)!r}).write_text('el comando corrio', encoding='utf-8')\n"
        f"{imprime}\n",
        encoding="utf-8",
    )
    return f'"{sys.executable}" "{guion}"'


# --- Several accounts per provider: add, activate, rename, delete --------------


def test_varias_cuentas_por_proveedor_se_agregan_y_la_primera_responde(estado):
    cuentas.agregar(
        estado, proveedor=PROVEEDOR, nombre="personal", metodo="entorno", env=CLAVE
    )
    cuentas.agregar(
        estado, proveedor=PROVEEDOR, nombre="trabajo", metodo="entorno", env=CLAVE_2
    )
    tienda = cuentas.cargar(estado)
    assert [c.nombre for c in tienda[PROVEEDOR].cuentas] == ["personal", "trabajo"]
    assert tienda[PROVEEDOR].activa == "personal"
    activa = cuentas.cuenta_activa(tienda[PROVEEDOR])
    assert activa is not None and activa.nombre == "personal"


def test_activar_cambia_la_cuenta_que_responde(estado):
    cuentas.agregar(
        estado, proveedor=PROVEEDOR, nombre="personal", metodo="entorno", env=CLAVE
    )
    cuentas.agregar(
        estado, proveedor=PROVEEDOR, nombre="trabajo", metodo="entorno", env=CLAVE_2
    )
    cuenta = cuentas.activar(estado, PROVEEDOR, "trabajo")
    assert cuenta.nombre == "trabajo"
    assert cuentas.cargar(estado)[PROVEEDOR].activa == "trabajo"
    with pytest.raises(CuentaError, match="no existe"):
        cuentas.activar(estado, PROVEEDOR, "fantasma")


def test_renombrar_mueve_la_identidad_y_no_la_credencial(estado):
    cuentas.agregar(
        estado,
        proveedor=PROVEEDOR,
        nombre="personal",
        metodo="clave",
        env=CLAVE,
        secreto=VALOR,
    )
    cuentas.agregar(
        estado, proveedor=PROVEEDOR, nombre="trabajo", metodo="entorno", env=CLAVE_2
    )
    cuenta = cuentas.renombrar(estado, PROVEEDOR, "personal", "principal")
    assert cuenta.nombre == "principal"
    assert cuenta.env == CLAVE
    bloque = cuentas.cargar(estado)[PROVEEDOR]
    assert bloque.activa == "principal"
    assert [c.nombre for c in bloque.cuentas] == ["principal", "trabajo"]
    # La credencial no se toca: sigue en el almacén, bajo la misma variable.
    assert cuentas.credencial_de(estado, cuenta) == VALOR
    with pytest.raises(CuentaError, match="ya existe"):
        cuentas.renombrar(estado, PROVEEDOR, "principal", "trabajo")


def test_borrar_la_activa_deja_la_primera_de_las_restantes(estado):
    cuentas.agregar(
        estado, proveedor=PROVEEDOR, nombre="personal", metodo="entorno", env=CLAVE
    )
    cuentas.agregar(
        estado, proveedor=PROVEEDOR, nombre="trabajo", metodo="entorno", env=CLAVE_2
    )
    assert cuentas.borrar(estado, PROVEEDOR, "personal") == "trabajo"
    assert cuentas.cargar(estado)[PROVEEDOR].activa == "trabajo"
    assert cuentas.borrar(estado, PROVEEDOR, "trabajo") == ""
    assert cuentas.cargar(estado) == {}


def test_borrar_lleva_la_credencial_guardada(estado):
    from multiagentg.infrastructure import clave_secretos

    cuentas.agregar(
        estado,
        proveedor=PROVEEDOR,
        nombre="personal",
        metodo="clave",
        env=CLAVE,
        secreto=VALOR,
    )
    assert clave_secretos.nombres_de_claves(estado) == [CLAVE]
    assert cuentas.borrar(estado, PROVEEDOR, "personal") == ""
    assert clave_secretos.nombres_de_claves(estado) == []
    assert PROVEEDOR not in (estado / cuentas.CUENTAS_FILENAME).read_text(
        encoding="utf-8"
    )


def test_el_nombre_repetido_dentro_del_proveedor_se_rechaza(estado):
    cuentas.agregar(
        estado, proveedor=PROVEEDOR, nombre="personal", metodo="entorno", env=CLAVE
    )
    with pytest.raises(CuentaError, match="ya existe"):
        cuentas.agregar(
            estado,
            proveedor=PROVEEDOR,
            nombre="personal",
            metodo="entorno",
            env=CLAVE_2,
        )


def test_la_misma_variable_en_dos_proveedores_se_rechaza(estado):
    """The protected store files credentials by variable name, so two accounts
    answering with the same variable would overwrite each other's secret."""
    cuentas.agregar(
        estado,
        proveedor=PROVEEDOR,
        nombre="personal",
        metodo="clave",
        env=CLAVE,
        secreto=VALOR,
    )
    with pytest.raises(CuentaError, match="ya guarda la credencial"):
        cuentas.agregar(
            estado,
            proveedor=PROVEEDOR_2,
            nombre="personal",
            metodo="clave",
            env=CLAVE,
            secreto=VALOR_2,
        )


def test_una_cuenta_guardada_sin_credencial_no_se_crea(estado):
    with pytest.raises(CuentaError, match="entrada estándar"):
        cuentas.agregar(
            estado, proveedor=PROVEEDOR, nombre="personal", metodo="clave", env=CLAVE
        )
    assert cuentas.cargar(estado) == {}


def test_el_metodo_entorno_no_guarda_ninguna_credencial(estado):
    with pytest.raises(CuentaError, match="no guarda ninguna credencial"):
        cuentas.agregar(
            estado,
            proveedor=PROVEEDOR,
            nombre="personal",
            metodo="entorno",
            env=CLAVE,
            secreto=VALOR,
        )


def test_un_comando_que_lleva_una_credencial_se_rechaza(estado):
    """A key pasted into the command would travel in argv and sit in the
    registry file in the clear: it belongs to the standard input, with the
    `clave` method (P-092, ADR 0061)."""
    with pytest.raises(CuentaError, match="lleva una credencial"):
        cuentas.agregar(
            estado,
            proveedor=PROVEEDOR,
            nombre="personal",
            metodo="comando",
            env=CLAVE,
            comando=f"echo {VALOR}",
        )


# --- The registry file never carries a credential ------------------------------


def test_el_fichero_de_cuentas_no_lleva_ninguna_credencial(estado):
    cuentas.agregar(
        estado,
        proveedor=PROVEEDOR,
        nombre="personal",
        metodo="clave",
        env=CLAVE,
        secreto=VALOR,
    )
    cuentas.agregar(
        estado,
        proveedor=PROVEEDOR,
        nombre="oauth",
        metodo="oauth",
        env=TOKEN,
        secreto=TOKEN_FALSO,
    )
    texto = (estado / cuentas.CUENTAS_FILENAME).read_text(encoding="utf-8")
    assert VALOR not in texto
    assert TOKEN_FALSO not in texto
    assert hallazgos(texto) == ()


def test_un_fichero_roto_se_rechaza_con_su_ruta(estado):
    (estado / cuentas.CUENTAS_FILENAME).write_text("esto no es [toml", encoding="utf-8")
    with pytest.raises(CuentaError, match="no es TOML válido"):
        cuentas.cargar(estado)


# --- The four methods, each from where it says -------------------------------


def test_el_metodo_entorno_lee_la_variable_del_entorno(estado, monkeypatch):
    cuenta = cuentas.agregar(
        estado, proveedor=PROVEEDOR, nombre="personal", metodo="entorno", env=CLAVE
    )
    assert cuentas.credencial_de(estado, cuenta) is None
    monkeypatch.setenv(CLAVE, "del-entorno")
    assert cuentas.credencial_de(estado, cuenta) == "del-entorno"


def test_el_metodo_clave_lee_su_valor_del_almacen_protegido(estado):
    from multiagentg.infrastructure import clave_secretos

    cuenta = cuentas.agregar(
        estado,
        proveedor=PROVEEDOR,
        nombre="personal",
        metodo="clave",
        env=CLAVE,
        secreto=VALOR,
    )
    guardado = estado / clave_secretos.CARPETA / "claves" / f"{CLAVE}.bin"
    assert VALOR.encode("ascii") not in guardado.read_bytes()
    assert cuentas.credencial_de(estado, cuenta) == VALOR


def test_el_metodo_oauth_guarda_su_token_igual_de_protegido(estado):
    cuenta = cuentas.agregar(
        estado,
        proveedor=PROVEEDOR,
        nombre="login",
        metodo="oauth",
        env=TOKEN,
        secreto=TOKEN_FALSO,
    )
    assert cuentas.credencial_de(estado, cuenta) == TOKEN_FALSO
    texto = (estado / cuentas.CUENTAS_FILENAME).read_text(encoding="utf-8")
    assert TOKEN_FALSO not in texto


def test_el_comando_permitido_por_la_puerta_devuelve_su_salida(estado):
    (estado / "prefs.toml").write_text(
        '[agent]\nmode = "build"\npermission = "bypass"\n', encoding="utf-8"
    )
    marca = estado / "prueba-de-corrio.txt"
    cuenta = cuentas.agregar(
        estado,
        proveedor=PROVEEDOR,
        nombre="personal",
        metodo="comando",
        env=CLAVE,
        comando=_guion(estado, "guion_permitido", VALOR, marca),
    )
    assert cuentas.credencial_de(estado, cuenta, autorizar=_PUERTA_REAL) == VALOR
    assert marca.read_text(encoding="utf-8") == "el comando corrio"


def test_la_puerta_que_pide_confirmacion_no_deja_correr_el_comando(estado):
    """Default state: `preguntar` asks, nobody answers in a test, and the
    command does not run --its proof file does not exist."""
    marca = estado / "prueba-de-no-corrio.txt"
    cuenta = cuentas.agregar(
        estado,
        proveedor=PROVEEDOR,
        nombre="personal",
        metodo="comando",
        env=CLAVE,
        comando=_guion(estado, "guion_pregunta", VALOR, marca),
    )
    with pytest.raises(ComandoNoAutorizada) as error:
        cuentas.credencial_de(estado, cuenta, autorizar=_PUERTA_REAL)
    assert "modo preguntar" in str(error.value)
    assert not marca.exists()


def test_una_regla_deny_no_deja_correr_el_comando(estado):
    (estado / "permisos.toml").write_text(
        '[[reglas]]\nherramienta = "bash"\npatron = "*"\nveredicto = "deny"\n',
        encoding="utf-8",
    )
    marca = estado / "prueba-de-denegado.txt"
    cuenta = cuentas.agregar(
        estado,
        proveedor=PROVEEDOR,
        nombre="personal",
        metodo="comando",
        env=CLAVE,
        comando=_guion(estado, "guion_denegado", VALOR, marca),
    )
    with pytest.raises(ComandoNoAutorizada) as error:
        cuentas.credencial_de(estado, cuenta, autorizar=_PUERTA_REAL)
    assert "una regla de permisos deniega" in str(error.value)
    assert not marca.exists()


def test_en_una_corrida_sin_nadie_delante_la_puerta_deniega_sin_preguntar(estado):
    """`mag run` registers its workspace as an unsupervised run space: the ask
    of the credential command is denied with the policy's own reason."""
    trabajo = estado / "trabajo"
    trabajo.mkdir()
    politica.registrar_raiz_de_corridas(trabajo)
    try:
        marca = estado / "prueba-de-corrida.txt"
        cuenta = cuentas.agregar(
            estado,
            proveedor=PROVEEDOR,
            nombre="personal",
            metodo="comando",
            env=CLAVE,
            comando=_guion(estado, "guion_corrida", VALOR, marca),
        )
        with pytest.raises(ComandoNoAutorizada) as error:
            cuentas.credencial_de(
                estado, cuenta, cwd=str(trabajo), autorizar=_PUERTA_REAL
            )
        assert politica.MOTIVO_SIN_SUPERVISION in str(error.value)
        assert not marca.exists()
    finally:
        politica.retirar_raiz_de_corridas(trabajo)


def test_sin_la_puerta_el_comando_no_corre(estado, caplog):
    """Without an `autorizar` nothing runs: the account manager never decides
    over a command by itself."""
    marca = estado / "prueba-de-sin-puerta.txt"
    cuenta = cuentas.agregar(
        estado,
        proveedor=PROVEEDOR,
        nombre="personal",
        metodo="comando",
        env=CLAVE,
        comando=_guion(estado, "guion_sin_puerta", VALOR, marca),
    )
    with caplog.at_level(
        logging.WARNING, logger="multiagentg.infrastructure.cerebros.cuentas"
    ):
        assert cuentas.credencial_de(estado, cuenta) is None
    assert not marca.exists()
    assert "no trae la puerta" in caplog.text


def test_el_comando_que_no_imprime_nada_no_da_credencial(estado):
    (estado / "prefs.toml").write_text(
        '[agent]\nmode = "build"\npermission = "bypass"\n', encoding="utf-8"
    )
    marca = estado / "prueba-de-mudo.txt"
    cuenta = cuentas.agregar(
        estado,
        proveedor=PROVEEDOR,
        nombre="personal",
        metodo="comando",
        env=CLAVE,
        comando=_guion(estado, "guion_mudo", "", marca),
    )
    assert cuentas.credencial_de(estado, cuenta, autorizar=_PUERTA_REAL) is None
    assert marca.read_text(encoding="utf-8") == "el comando corrio"


class _PuertaFalsa:
    """A FAKE gate port, marked as fake: it records what it is asked and
    answers allow/ask/deny on demand, in the shape the account manager
    expects. The REAL gate is the one the tests that write prefs.toml and
    permisos.toml above exercise through `puerta_de_cuentas`."""

    def __init__(self, veredicto: str):
        self.veredicto = veredicto
        self.vistas: list[dict] = []

    def __call__(self, comando, cwd):
        self.vistas.append({"comando": comando, "cwd": cwd})
        if self.veredicto == "allow":
            return None
        raise ComandoNoAutorizada(f"veredicto falso: {self.veredicto}")


def test_el_puerto_de_la_puerta_es_el_que_decide(estado):
    """The credential command does not run without the port's yes, and the
    port is asked with the command and the workspace it was given."""
    marca = estado / "prueba-de-puerta-falsa.txt"
    cuenta = cuentas.agregar(
        estado,
        proveedor=PROVEEDOR,
        nombre="personal",
        metodo="comando",
        env=CLAVE,
        comando=_guion(estado, "guion_puerta", VALOR, marca),
    )
    puerta = _PuertaFalsa("allow")
    assert cuentas.credencial_de(estado, cuenta, autorizar=puerta) == VALOR
    assert marca.read_text(encoding="utf-8") == "el comando corrio"
    assert puerta.vistas == [{"comando": cuenta.comando, "cwd": ""}]

    for veredicto in ("ask", "deny"):
        puerta = _PuertaFalsa(veredicto)
        with pytest.raises(ComandoNoAutorizada):
            cuentas.credencial_de(estado, cuenta, autorizar=puerta)
        assert puerta.vistas == [{"comando": cuenta.comando, "cwd": ""}]


# --- What the runtime exports, and when it does not ---------------------------


def test_la_cuenta_activa_responde_bajo_la_variable_del_perfil(estado):
    perfiles = _perfiles(estado)
    cuentas.agregar(
        estado,
        proveedor=PROVEEDOR,
        nombre="trabajo",
        metodo="clave",
        env=CLAVE_2,
        secreto=VALOR_2,
    )
    cuentas.agregar(
        estado, proveedor=PROVEEDOR, nombre="del-entorno", metodo="entorno", env=CLAVE
    )
    entorno: dict[str, str] = {}
    assert cuentas.aplicar_a_entorno(estado, entorno, perfiles) == [CLAVE]
    assert entorno == {CLAVE: VALOR_2}


def test_lo_que_el_entorno_ya_tiene_gana(estado):
    perfiles = _perfiles(estado)
    cuentas.agregar(
        estado,
        proveedor=PROVEEDOR,
        nombre="personal",
        metodo="clave",
        env=CLAVE_2,
        secreto=VALOR_2,
    )
    entorno = {CLAVE: "la-de-quien-lanza"}
    assert cuentas.aplicar_a_entorno(estado, entorno, perfiles) == []
    assert entorno == {CLAVE: "la-de-quien-lanza"}


def test_sin_cuentas_no_se_toca_el_entorno(estado):
    perfiles = _perfiles(estado)
    entorno: dict[str, str] = {}
    assert cuentas.aplicar_a_entorno(estado, entorno, perfiles) == []
    assert entorno == {}


def test_un_perfil_sin_variable_o_sin_cuenta_no_se_sirve(estado):
    (estado / "brains.toml").write_text(
        'default_profile = "local"\n[[profiles]]\nname = "local"\nkind = "local"\n'
        'base_url = "http://127.0.0.1:11434/v1"\nmodel = "m"\nband = "A"\n'
        'api_key_env = ""\n',
        encoding="utf-8",
    )
    from multiagentg.infrastructure.brain_profiles.profiles import (
        load_brain_profiles,
    )

    perfiles = load_brain_profiles(estado).profiles
    cuentas.agregar(
        estado, proveedor=PROVEEDOR, nombre="personal", metodo="entorno", env=CLAVE
    )
    entorno: dict[str, str] = {}
    assert cuentas.aplicar_a_entorno(estado, entorno, perfiles) == []
    assert entorno == {}


def test_un_comando_que_la_puerta_no_autoriza_deja_la_variable_vacia(estado, caplog):
    perfiles = _perfiles(estado)
    marca = estado / "prueba-de-arranque.txt"
    cuentas.agregar(
        estado,
        proveedor=PROVEEDOR,
        nombre="personal",
        metodo="comando",
        env=CLAVE,
        comando=_guion(estado, "guion_arranque", VALOR, marca),
    )
    with caplog.at_level(
        logging.WARNING, logger="multiagentg.infrastructure.cerebros.cuentas"
    ):
        entorno: dict[str, str] = {}
        assert (
            cuentas.aplicar_a_entorno(estado, entorno, perfiles, autorizar=_PUERTA_REAL)
            == []
        )
    assert entorno == {}
    assert not marca.exists()
    assert "no autorizó su comando" in caplog.text
    assert "modo preguntar" in caplog.text


def test_unas_cuentas_rotas_no_impiden_arrancar(estado, caplog):
    perfiles = _perfiles(estado)
    (estado / cuentas.CUENTAS_FILENAME).write_text("esto no es [toml", encoding="utf-8")
    with caplog.at_level(
        logging.WARNING, logger="multiagentg.infrastructure.cerebros.cuentas"
    ):
        entorno: dict[str, str] = {}
        assert cuentas.aplicar_a_entorno(estado, entorno, perfiles) == []
    assert entorno == {}
    assert "ilegible" in caplog.text
