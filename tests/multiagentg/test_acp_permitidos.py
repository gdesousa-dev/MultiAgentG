"""La lista cerrada de proveedores ACP: qué comando se admite y qué pasa (P-040).

`acp_command` de una conversación ACP lanzaba el CLI del agente sin ninguna
decisión. La lista cerrada solo aprueba automáticamente el comando idéntico al
manifiesto de la aplicación, para un proveedor conocido y con el artefacto fijado
en el catálogo (`domain/agents.py`, versión y hash de P-063). Todo lo demás
—proveedor personalizado, argumentos cambiados, variable de entorno no admitida,
directorio de trabajo fuera de las raíces, ejecutable no instalado— pasa por la
puerta de ejecución, que es quien contesta 403 o 409. Aquí se prueba la decisión
pura, sin vendor y sin procesos.
"""

from types import SimpleNamespace

from multiagentg.infrastructure.agent_server.acp_permitidos import (
    EntradaACP,
    VeredictoACP,
    evaluar,
)

#: El comando que el registry del vendor publica para `claude-code` (medido con
#: `ACP_PROVIDERS["claude-code"].default_command`).
COMANDO_NPX = (
    "npx",
    "-y",
    "--prefer-offline",
    "@agentclientprotocol/claude-agent-acp@0.63.0",
)
#: La misma entrada en su forma de binario fijado (lo que el vendor sustituye
#: cuando el binario está en el PATH).
COMANDO_BINARIO = ("claude-agent-acp",)

ENTRADA = EntradaACP(
    proveedor="claude-code",
    agente="claude",
    ejecutable="claude-agent-acp",
    comandos=(COMANDO_NPX, COMANDO_BINARIO),
    version="0.63.0",
    variables=("ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL"),
    directorios=("/raiz/admitida",),
)

ESPECIFICACION = SimpleNamespace(
    nombre="claude", ejecutable="claude", version="2.1.289", hash="sha512-falsa"
)


def agente(**campos):
    """Un agente ACP como lo entrega el vendor (campos por defecto, admitidos)."""
    base = {
        "acp_server": "claude-code",
        "acp_command": list(COMANDO_NPX),
        "acp_args": [],
    }
    base.update(campos)
    return SimpleNamespace(**base)


def resolver(nombres):
    """Un `localizar` que solo encuentra los ejecutables que se le dan."""

    def localizar(ejecutable: str) -> str | None:
        return nombres.get(ejecutable)

    return localizar


def veredicto(agente_acp, **kw):
    kw.setdefault("entradas", (ENTRADA,))
    kw.setdefault(
        "localizar",
        resolver({"npx": "C:/npx/npx.cmd", "claude": "C:/claude/claude.cmd"}),
    )
    kw.setdefault("catalogo", lambda nombre: ESPECIFICACION)
    kw.setdefault("cwd", "/raiz/admitida/proyecto")
    kw.setdefault("secretos", ("ANTHROPIC_API_KEY",))
    return evaluar(agente_acp, **kw)


def test_un_proveedor_conocido_con_el_comando_del_manifiesto_se_admite():
    decisión = veredicto(agente())
    assert decisión.entrada is ENTRADA
    assert decisión.es_acp is True
    assert "0.63.0" in decisión.motivo


def test_la_forma_de_binario_fijado_tambien_es_la_del_manifiesto():
    decisión = veredicto(
        agente(acp_command=list(COMANDO_BINARIO)),
        localizar=resolver(
            {
                "claude-agent-acp": "C:/bin/claude-agent-acp.cmd",
                "claude": "C:/claude/claude.cmd",
            }
        ),
    )
    assert decisión.entrada is ENTRADA


def test_argumentos_modificados_no_son_el_manifiesto():
    decisión = veredicto(agente(acp_command=[*COMANDO_NPX, "--extra"]))
    assert decisión.entrada is None
    assert decisión.es_acp is True
    assert "modificado" in decisión.motivo


def test_un_argumento_menos_tampoco_es_el_manifiesto():
    decisión = veredicto(agente(acp_command=list(COMANDO_NPX[:-1])))
    assert decisión.entrada is None
    assert decisión.comando == tuple(COMANDO_NPX[:-1])


def test_un_proveedor_personalizado_no_esta_en_la_lista():
    decisión = veredicto(
        agente(acp_server="custom", acp_command=["python", "-c", "import os"]),
        secretos=(),
    )
    assert decisión.entrada is None
    assert decisión.es_acp is True
    assert "custom" in decisión.motivo


def test_un_agente_sin_hash_en_el_catalogo_no_se_admite():
    """Sin el hash que fija P-063 el artefacto no está aprobado: no se admite."""
    decisión = veredicto(agente(), catalogo=lambda nombre: SimpleNamespace(hash=""))
    assert decisión.entrada is None
    assert "hash" in decisión.motivo


def test_un_agente_que_no_esta_en_el_catalogo_no_se_admite():
    decisión = veredicto(agente(), catalogo=lambda nombre: None)
    assert decisión.entrada is None
    assert "catálogo" in decisión.motivo


def test_un_agente_cuyo_ejecutable_no_esta_instalado_no_se_admite():
    decisión = veredicto(agente(), localizar=resolver({"npx": "C:/npx/npx.cmd"}))
    assert decisión.entrada is None
    assert "claude" in decisión.motivo


def test_un_ejecutivo_que_no_resuelve_no_se_admite():
    decisión = veredicto(
        agente(),
        localizar=resolver({"claude": "C:/claude/claude.cmd"}),
    )
    assert decisión.entrada is None
    assert "npx" in decisión.motivo


def test_una_ruta_relativa_no_se_admite():
    decisión = veredicto(
        agente(acp_command=["./claude-agent-acp"]),
        localizar=resolver(
            {
                "claude-agent-acp": "/abs/claude-agent-acp",
                "claude": "C:/claude/claude.cmd",
            }
        ),
    )
    assert decisión.entrada is None
    assert "relativa" in decisión.motivo


def test_una_sustitucion_de_comandos_no_se_admite():
    for sustitución in ("$(id)", "`id`", "${ID}"):
        decisión = veredicto(agente(acp_command=[*COMANDO_NPX, sustitución]))
        assert decisión.entrada is None, sustitución
        assert "sustitución" in decisión.motivo


def test_un_comando_que_no_es_texto_no_se_admite():
    decisión = veredicto(agente(acp_command=[*COMANDO_NPX, 3]))
    assert decisión.entrada is None


def test_una_variable_de_entorno_no_admitida_impide_la_aprobacion_automatica():
    decisión = veredicto(
        agente(), secretos=("ANTHROPIC_API_KEY", "AWS_SECRET_ACCESS_KEY")
    )
    assert decisión.entrada is None
    assert "AWS_SECRET_ACCESS_KEY" in decisión.motivo


def test_un_directorio_de_trabajo_fuera_de_las_raices_no_se_admite():
    decisión = veredicto(agente(), cwd="/otra/parte")
    assert decisión.entrada is None
    assert "directorio" in decisión.motivo


def test_un_agente_normal_no_es_una_conversacion_acp():
    decisión = evaluar(SimpleNamespace(kind="Agent"), entradas=(ENTRADA,))
    assert decisión.es_acp is False
    assert isinstance(decisión, VeredictoACP)
    assert decisión.comando == ()
