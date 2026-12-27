"""El LLM del agente sale del cerebro elegido en mag (P-053).

La traducción perfil → LLM se prueba sin el vendor. La escritura en los ajustes
del vendor y las rutas `/api/brains/*` se prueban en un proceso aparte con
`vendor/` en la ruta (la suite no lo pone; patrón de `test_vendor_estado.py`),
con HOME y el directorio de persistencia vacíos.

Desde la decisión del owner, el perfil que se siembra apunta a `/v1` de mag: la
sonda arranca la app con su puerto propio, como hace `mag server`, y lo que se
comprueba es el LLM enrutado (el directo, sin puerto, se prueba en
`test_enrutador_agente_por_v1.py`).

La otra sonda, `SONDA_P110`, arranca igual y luego pone a mano el LLM que trae
la config vendida —el ejemplo que el vendor publica— con una clave válida, que
es el estado con el que el agente no contestaba a ningún cerebro (P-110).
"""

import json
import os
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from multiagentg.domain.brain import BrainModel, BrainProfile, ModelVariant
from multiagentg.infrastructure.agent_server.llm_agente import (
    _ya_configurado,
    llm_del_perfil,
    llm_enrutado,
)

RAIZ = Path(__file__).resolve().parents[2]


def _correr_sonda(codigo, tmp_path_factory, etiqueta):
    """Ejecuta una sonda en un proceso aparte, con `vendor/` en la ruta.

    HOME y el directorio de persistencia vacíos: lo que se siembra en los
    ajustes del vendor tiene que salir de lo que la sonda escribe, no de lo que
    haya dejado otra prueba.
    """
    tmp = tmp_path_factory.mktemp(etiqueta)
    cwd, home, datos, estado = (tmp / n for n in ("cwd", "home", "datos", "estado"))
    for carpeta in (cwd, home, datos, estado):
        carpeta.mkdir()
    entorno = dict(os.environ)
    entorno["PYTHONPATH"] = os.pathsep.join([str(RAIZ / "src"), str(RAIZ / "vendor")])
    entorno["HOME"] = str(home)
    entorno["USERPROFILE"] = str(home)
    for clave in ("OH_PERSISTENCE_DIR", "MAG_AUTH_TOKEN"):
        entorno.pop(clave, None)
    resultado = subprocess.run(
        [sys.executable, "-c", codigo, str(datos), str(estado)],
        cwd=cwd,
        env=entorno,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
    )
    lineas = [x for x in resultado.stdout.splitlines() if x.startswith("SONDA ")]
    assert lineas, resultado.stdout[-2000:] + resultado.stderr[-3000:]
    return json.loads(lineas[-1].removeprefix("SONDA "))


def _perfil(**cambios) -> BrainProfile:
    base = BrainProfile(
        name="ollama",
        kind="local",
        base_url="http://127.0.0.1:11434/v1",
        model="qwen3:8b",
        band="B",
        api_key_env="",
        models=(BrainModel("qwen3:8b", True, "active", "vivo"),),
        timeout_s=300.0,
        max_tokens=4096,
    )
    return replace(base, **cambios)


def test_un_cerebro_local_sin_clave_usa_la_convencion_inerte():
    llm = llm_del_perfil(_perfil())
    assert llm["model"] == "openai/qwen3:8b"
    assert llm["base_url"] == "http://127.0.0.1:11434/v1"
    assert llm["api_key"] == "ollama"


def test_la_clave_sale_del_entorno_del_perfil(monkeypatch):
    monkeypatch.setenv("MAG_BRAIN_NVIDIA_API_KEY", "nvapi-de-prueba")
    llm = llm_del_perfil(_perfil(api_key_env="MAG_BRAIN_NVIDIA_API_KEY"))
    assert llm["api_key"] == "nvapi-de-prueba"


def test_sin_la_variable_la_clave_no_se_inventa(monkeypatch):
    monkeypatch.delenv("MAG_BRAIN_NVIDIA_API_KEY", raising=False)
    llm = llm_del_perfil(_perfil(api_key_env="MAG_BRAIN_NVIDIA_API_KEY"))
    assert llm["api_key"] == "ollama"


def test_un_modelo_con_proveedor_no_recibe_otro_prefijo():
    llm = llm_del_perfil(_perfil(model="openrouter/qwen/qwen3-coder"))
    assert llm["model"] == "openrouter/qwen/qwen3-coder"


def test_el_modelo_elegido_gana_al_del_perfil():
    assert llm_del_perfil(_perfil(), "llama3.2:3b")["model"] == "openai/llama3.2:3b"


def test_los_topes_del_perfil_limitan_al_agente():
    llm = llm_del_perfil(_perfil(max_tokens=1234, timeout_s=45.0))
    assert llm["max_output_tokens"] == 1234
    assert llm["timeout"] == 45


def test_un_perfil_sin_direccion_no_lleva_base_url():
    assert "base_url" not in llm_del_perfil(_perfil(base_url=""))


# --- Cuándo el LLM del vendor cuenta como «no configurado» (P-110) -----------
#
# La decisión se prueba con unos ajustes de mentira: lo que importa es con qué
# señales se siembra, no cómo se guardan. La señal del placeholder es la del
# vendor, así que se pone donde `llm_agente` la lee y se comprueba cada forma.


def _ajustes(modelo: str, *, clave: str | None = None, activo=None):
    from types import SimpleNamespace

    return SimpleNamespace(
        agent_settings=SimpleNamespace(llm=SimpleNamespace(model=modelo)),
        llm_api_key_is_set=bool(clave and clave.strip()),
        active_profile=activo,
    )


def _ejemplo_del_vendor(monkeypatch, ejemplo):
    from types import ModuleType

    modulo = ModuleType("openhands.agent_server.conversation_router")
    # Por `__dict__` y no por asignación directa: un ModuleType no declara el
    # atributo, y los analizadores (ty) y el linter (ruff) no se ponen de acuerdo
    # en cómo escribirla.
    modulo.__dict__["START_CONVERSATION_EXAMPLES"] = [
        {"agent": {"llm": {"model": ejemplo}}}
    ]
    monkeypatch.setitem(
        sys.modules, "openhands.agent_server.conversation_router", modulo
    )


def test_el_ejemplo_del_vendor_con_clave_no_es_una_configuracion(monkeypatch):
    """El placeholder con clave válida: lo que dejaba P-110 sin arreglar."""
    _ejemplo_del_vendor(monkeypatch, "your-model-provider/your-model-name")
    ajustes = _ajustes(
        "your-model-provider/your-model-name", clave="sk-verdadera", activo="or"
    )
    assert _ya_configurado(ajustes) is False


def test_un_modelo_elegido_con_clave_es_una_configuracion(monkeypatch):
    _ejemplo_del_vendor(monkeypatch, "your-model-provider/your-model-name")
    ajustes = _ajustes("openai/gpt-5.6", clave="sk-verdadera", activo="a-mano")
    assert _ya_configurado(ajustes) is True


def test_un_modelo_sin_proveedor_y_con_clave_se_respeta(monkeypatch):
    """Un nombre sin proveedor apuntado por `base_url` a un servidor propio.

    litellm tampoco le encuentra proveedor, y no por eso es el placeholder: es
    una decisión, y sembrar encima la pisaría.
    """
    _ejemplo_del_vendor(monkeypatch, "your-model-provider/your-model-name")
    ajustes = _ajustes("Qwen/Qwen3-8B", clave="", activo="local")
    assert _ya_configurado(ajustes) is True


def test_sin_clave_ni_perfil_activo_no_es_una_configuracion(monkeypatch):
    _ejemplo_del_vendor(monkeypatch, "your-model-provider/your-model-name")
    assert _ya_configurado(_ajustes("openai/gpt-5.6")) is False


def test_sin_poder_leer_el_ejemplo_manda_la_clave(monkeypatch):
    """El vendor no está, o su ejemplo cambió de forma: lo de siempre.

    Sin señal de placeholder no se inventa una: la siembra se decide por la
    clave y el perfil activo, como antes de P-110.
    """
    _ejemplo_del_vendor(monkeypatch, None)
    ajustes = _ajustes("your-model-provider/your-model-name", clave="sk-verdadera")
    assert _ya_configurado(ajustes) is True


def test_la_ventana_declarada_llega_al_llm_del_agente():
    """P-119: sin ella el condensador del vendor no dispara por tokens."""
    llm = llm_del_perfil(_perfil(contexto_tokens=131072))
    assert llm["max_input_tokens"] == 131072


def test_sin_ventana_declarada_no_se_inventa_una():
    assert llm_del_perfil(_perfil())["max_input_tokens"] is None


def test_la_ventana_llega_tambien_al_perfil_enrutado():
    llm = llm_enrutado(_perfil(contexto_tokens=65536), 4321, "t" * 32)
    assert llm["max_input_tokens"] == 65536
    assert llm["base_url"] == "http://127.0.0.1:4321/v1"


def test_el_perfil_enrutado_sin_ventana_no_lleva_el_campo():
    llm = llm_enrutado(_perfil(), 4321, "t" * 32)
    assert llm["max_input_tokens"] is None


SONDA = r"""
import json
import os
import socket
import sys
from pathlib import Path

from fastapi.testclient import TestClient

datos = Path(sys.argv[1])
estado = Path(sys.argv[2])
os.environ["MULTIAGENTG_HOME"] = str(estado)
os.environ["OH_PERSISTENCE_DIR"] = str(datos / "persistencia")

from multiagentg.infrastructure.agent_server import agent_server as a
from multiagentg.infrastructure.agent_server import llm_agente
from openhands.agent_server.persistence import get_llm_profile_store, get_settings_store

(estado / "brains.toml").write_text(
    'default_profile = "ollama"\n'
    '[[profiles]]\n'
    'name = "ollama"\nkind = "local"\nband = "B"\n'
    'base_url = "http://127.0.0.1:11434/v1"\nmodel = "qwen3:8b"\n'
    'api_key_env = ""\nmax_tokens = 2048\ntimeout_s = 120\n'
    '[[profiles]]\n'
    'name = "otro"\nkind = "openai_compatible"\nband = "A"\n'
    'base_url = "http://127.0.0.1:9/v1"\nmodel = "m-grande"\n'
    'api_key_env = "MAG_BRAIN_OTRO_API_KEY"\n',
    encoding="utf-8",
)
os.environ["MAG_BRAIN_OTRO_API_KEY"] = "clave-de-otro"

salida = {}


def llm_actual():
    ajustes = get_settings_store().load()
    llm = ajustes.agent_settings.llm
    clave = llm.api_key.get_secret_value() if llm.api_key else None
    return {
        "model": llm.model,
        "base_url": llm.base_url,
        "api_key": clave,
        "max_output_tokens": llm.max_output_tokens,
        "timeout": llm.timeout,
        # Los reintentos son del router, no del cliente (P-053).
        "num_retries": llm.num_retries,
        "activo": ajustes.active_profile,
        "perfiles": sorted(n.removesuffix(".json") for n in get_llm_profile_store().list()),
    }


with socket.socket() as s:
    s.bind(("127.0.0.1", 0))
    PUERTO = s.getsockname()[1]

app = a.create_app(
    auth_token="t" * 32,
    conversations_path=datos / "conversations",
    workspace_path=datos / "workspace",
    puerto_propio=PUERTO,
)
salida["tras_arrancar"] = llm_actual()

with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as c:
    cab = {"Authorization": "Bearer " + "t" * 32}
    r = c.post(
        "/api/brains/use", json={"perfil": "otro", "modelo": "m-grande"}, headers=cab
    )
    salida["use"] = [r.status_code, r.json()]
    salida["tras_use"] = llm_actual()

# Un LLM puesto a mano no se pisa al arrancar de nuevo.
a_mano = get_settings_store().update(
    lambda s: (
        s.update({"agent_settings_diff": {"llm": {"model": "openai/a-mano", "api_key": "mia"}}}),
        s,
    )[1]
)
salida["resultado_sembrar"] = llm_agente.sembrar_si_vacio(app.state.config)
salida["tras_resembrar"] = llm_actual()
salida["puerto"] = PUERTO
print("SONDA " + json.dumps(salida))
"""


@pytest.fixture(scope="module")
def sonda(tmp_path_factory):
    return _correr_sonda(SONDA, tmp_path_factory, "llm-agente")


SONDA_P110 = r"""
import json
import os
import socket
import sys
from pathlib import Path

from fastapi.testclient import TestClient

datos = Path(sys.argv[1])
estado = Path(sys.argv[2])
os.environ["MULTIAGENTG_HOME"] = str(estado)
os.environ["OH_PERSISTENCE_DIR"] = str(datos / "persistencia")

from multiagentg.infrastructure.agent_server import agent_server as a
from multiagentg.infrastructure.agent_server import llm_agente
from openhands.agent_server.conversation_router import START_CONVERSATION_EXAMPLES
from openhands.agent_server.persistence import get_llm_profile_store, get_settings_store

# El LLM con el que arranca la config vendida (P-110): el ejemplo de petición
# que el propio vendor publica. Se lee de él, no se escribe aquí, para que la
# prueba falle si el ejemplo cambia.
EJEMPLO = START_CONVERSATION_EXAMPLES[0]["agent"]["llm"]["model"]

(estado / "brains.toml").write_text(
    'default_profile = "or"\n'
    '[[profiles]]\n'
    'name = "or"\nkind = "openai_compatible"\nband = "A"\n'
    'base_url = "https://openrouter.ai/api/v1"\nmodel = "m-grande"\n'
    'api_key_env = "MAG_BRAIN_OR_API_KEY"\nmax_tokens = 4096\ntimeout_s = 300\n',
    encoding="utf-8",
)
os.environ["MAG_BRAIN_OR_API_KEY"] = "clave-del-cerebro"

salida = {"ejemplo": EJEMPLO}


def llm_actual():
    ajustes = get_settings_store().load()
    llm = ajustes.agent_settings.llm
    clave = llm.api_key.get_secret_value() if llm.api_key else None
    return {
        "model": llm.model,
        "base_url": llm.base_url,
        "api_key": clave,
        "max_output_tokens": llm.max_output_tokens,
        "timeout": llm.timeout,
        "num_retries": llm.num_retries,
        "activo": ajustes.active_profile,
        "perfiles": sorted(n.removesuffix(".json") for n in get_llm_profile_store().list()),
    }


def poner_llm(modelo, clave):
    get_settings_store().update(
        lambda s: (
            s.update(
                {"agent_settings_diff": {"llm": {"model": modelo, "api_key": clave}}}
            ),
            s,
        )[1]
    )


with socket.socket() as s:
    s.bind(("127.0.0.1", 0))
    PUERTO = s.getsockname()[1]

app = a.create_app(
    auth_token="t" * 32,
    conversations_path=datos / "conversations",
    workspace_path=datos / "workspace",
    puerto_propio=PUERTO,
)
salida["tras_arrancar"] = llm_actual()

# El estado de P-110: el ejemplo del vendor por LLM, con una clave que sí vale.
# La siembra se relanza como la hace el arranque, con su puerto propio.
poner_llm(EJEMPLO, "clave-valida")
salida["con_placeholder"] = llm_actual()
salida["resultado_placeholder"] = llm_agente.sembrar_si_vacio(
    app.state.config, destino=(PUERTO, "t" * 32)
)
salida["tras_placeholder"] = llm_actual()

# Un LLM puesto a mano dentro del vendor se respeta.
poner_llm("openai/a-mano", "mia")
salida["resultado_a_mano"] = llm_agente.sembrar_si_vacio(app.state.config)
salida["tras_a_mano"] = llm_actual()

# Sin brains.toml la siembra no revienta.
(estado / "brains.toml").unlink()
salida["resultado_sin_cerebros"] = llm_agente.sembrar_si_vacio(app.state.config)
salida["tras_sin_cerebros"] = llm_actual()
salida["puerto"] = PUERTO
print("SONDA " + json.dumps(salida))
"""


@pytest.fixture(scope="module")
def sonda_p110(tmp_path_factory):
    return _correr_sonda(SONDA_P110, tmp_path_factory, "llm-agente-p110")


def test_el_ejemplo_del_vendor_se_siembra(sonda_p110):
    """Con el placeholder del vendor y una clave válida, el cerebro llega.

    Es el estado con el que el agente no contestaba (P-110): la comprobación de
    «ya configurado» veía la clave y el perfil activo, y el cerebro de
    `brains.toml` no alcanzaba nunca el LLM del agente.
    """
    assert sonda_p110["con_placeholder"]["model"] == sonda_p110["ejemplo"]
    assert sonda_p110["resultado_placeholder"] == "sembrado"
    assert sonda_p110["tras_placeholder"] == {
        "model": "openai/or",
        "base_url": f"http://127.0.0.1:{sonda_p110['puerto']}/v1",
        "api_key": "t" * 32,
        "max_output_tokens": 4096,
        "timeout": 300,
        "num_retries": 0,
        "activo": "or",
        "perfiles": ["or"],
    }


def test_un_llm_puesto_a_mano_no_se_pisa(sonda_p110):
    assert sonda_p110["resultado_a_mano"] == "ya configurado"
    assert sonda_p110["tras_a_mano"]["model"] == "openai/a-mano"
    assert sonda_p110["tras_a_mano"]["api_key"] == "mia"


def test_sin_brains_toml_la_siembra_no_revienta(sonda_p110):
    assert sonda_p110["resultado_sin_cerebros"] == "sin cerebros"
    assert sonda_p110["tras_sin_cerebros"]["model"] == "openai/a-mano"


def test_al_arrancar_el_cerebro_predeterminado_es_el_llm_del_agente(sonda):
    """Enrutado: el LLM del agente nombra a su cerebro y apunta a `/v1` de mag.

    El perfil del vendor deja de hablar con el cerebro: quien encamina, vuelca
    de banda, cuenta y topa es `/v1` (decisión del owner, P-053).
    """
    assert sonda["tras_arrancar"] == {
        "model": "openai/ollama",
        "base_url": f"http://127.0.0.1:{sonda['puerto']}/v1",
        "api_key": "t" * 32,
        "max_output_tokens": 2048,
        "timeout": 120,
        "num_retries": 0,
        "activo": "ollama",
        "perfiles": ["ollama"],
    }


def test_elegir_otro_cerebro_cambia_el_llm_del_agente(sonda):
    estado, cuerpo = sonda["use"]
    assert estado == 200
    assert cuerpo["agente_llm"] == "sincronizado"
    assert sonda["tras_use"] == {
        "model": "openai/otro",
        "base_url": f"http://127.0.0.1:{sonda['puerto']}/v1",
        "api_key": "t" * 32,
        "max_output_tokens": 4096,
        "timeout": 300,
        "num_retries": 0,
        "activo": "otro",
        "perfiles": ["ollama", "otro"],
    }


def test_un_llm_puesto_a_mano_no_se_pisa_al_arrancar(sonda):
    assert sonda["resultado_sembrar"] == "ya configurado"
    assert sonda["tras_resembrar"]["model"] == "openai/a-mano"
    assert sonda["tras_resembrar"]["api_key"] == "mia"


def test_agente_directo_local_desactiva_reasoning_por_defecto():
    llm = llm_del_perfil(_perfil())
    assert llm["reasoning_effort"] == "none"


def test_agente_directo_no_local_no_inventa_reasoning():
    llm = llm_del_perfil(_perfil(kind="openai_compatible"))
    assert "reasoning_effort" not in llm


def test_reasoning_explicito_del_perfil_de_un_modelo_gana():
    perfil = _perfil(models=(), reasoning_effort="profile-choice")
    llm = llm_del_perfil(perfil)
    assert llm["reasoning_effort"] == "profile-choice"


def test_reasoning_del_modelo_gana_en_una_variante():
    modelo = BrainModel(
        "qwen3:8b",
        True,
        "active",
        "vivo",
        variants=(ModelVariant("fast", "-fast"),),
        reasoning_effort="model-choice",
    )
    perfil = _perfil(
        model="qwen3:8b#fast",
        models=(modelo,),
        reasoning_effort="profile-ignored",
    )
    llm = llm_del_perfil(perfil)
    assert llm["model"] == "openai/qwen3:8b-fast"
    assert llm["reasoning_effort"] == "model-choice"


def test_reasoning_del_perfil_no_se_hereda_a_un_bloque_models():
    perfil = _perfil(kind="openai_compatible", reasoning_effort="profile-only")
    llm = llm_del_perfil(perfil)
    assert "reasoning_effort" not in llm


def test_bloque_models_local_usa_none_no_el_reasoning_del_perfil():
    perfil = _perfil(reasoning_effort="profile-ignored")
    llm = llm_del_perfil(perfil)
    assert llm["reasoning_effort"] == "none"


SONDA_TRANSICION_REASONING = r"""
import json
import os
import sys
from pathlib import Path

datos = Path(sys.argv[1])
estado = Path(sys.argv[2])
os.environ["MULTIAGENTG_HOME"] = str(estado)
os.environ["OH_PERSISTENCE_DIR"] = str(datos / "persistencia")

from multiagentg.infrastructure.agent_server import agent_server as a
from multiagentg.infrastructure.agent_server import llm_agente
from multiagentg.infrastructure.brain_profiles.profiles import load_brain_profiles
from openhands.agent_server.persistence import get_settings_store
from openhands.sdk.llm import LLM

(estado / "brains.toml").write_text(
    'default_profile = "local"\n'
    '[[profiles]]\nname = "local"\nkind = "local"\nband = "A"\n'
    'base_url = "http://127.0.0.1:11434/v1"\nmodel = "qwen3:8b"\n'
    'api_key_env = ""\n'
    '[[profiles]]\nname = "remoto"\nkind = "openai_compatible"\nband = "A"\n'
    'base_url = "https://x.example/v1"\nmodel = "m"\n'
    'api_key_env = ""\n',
    encoding="utf-8",
)
app = a.create_app(
    auth_token="t" * 32,
    conversations_path=datos / "conversations",
    workspace_path=datos / "workspace",
)
perfiles = load_brain_profiles(estado).profiles
salida = {
    "vendor_default": LLM(model="openai/m").reasoning_effort,
    "remote_mapping_has_reasoning": "reasoning_effort"
    in llm_agente.llm_del_perfil(perfiles["remoto"]),
}
salida["local_sync"] = llm_agente.sincronizar(
    app.state.config, "local", state_dir=estado, destino=None
)
salida["local_reasoning"] = (
    get_settings_store().load().agent_settings.llm.reasoning_effort
)
salida["remote_sync"] = llm_agente.sincronizar(
    app.state.config, "remoto", state_dir=estado, destino=None
)
salida["remote_reasoning"] = (
    get_settings_store().load().agent_settings.llm.reasoning_effort
)
print("SONDA " + json.dumps(salida))
"""


def test_cambiar_a_no_local_restaura_el_default_del_vendor(tmp_path_factory):
    salida = _correr_sonda(
        SONDA_TRANSICION_REASONING, tmp_path_factory, "llm-transicion-reasoning"
    )
    assert salida["vendor_default"] == "high"
    assert salida["remote_mapping_has_reasoning"] is False
    assert salida["local_sync"] == "sincronizado"
    assert salida["local_reasoning"] == "none"
    assert salida["remote_sync"] == "sincronizado"
    assert salida["remote_reasoning"] == "high"
