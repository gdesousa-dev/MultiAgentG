"""Las skills públicas del canvas, encapsuladas y adaptadas (P-050, P-085).

El canvas empaqueta el catálogo de `@openhands/extensions` (P-050) y algunas de
esas skills nombran la herramienta retirada del navegador (P-085). Aquí se
comprueba, contra el vendor real y contra el manifiesto commiteado:

- el manifiesto describe cada skill con su origen, su versión y su hash, lo que
  necesita y su estado de compatibilidad (se reproduce en Python la regla del
  generador, como hace `test_vendor_canvas_i18n.py` con los locales);
- una conversación creada con esas skills se acepta: el catálogo no se elimina;
- una skill que pide shell pasa por la puerta de MultiAgentG, que es la que
  decide si su comando corre.

El texto de las skills no está duplicado en este repositorio: la sonda lo lee
del paquete instalado cuando lo está (la verificación completa) y, donde no lo
está, arma la petición con los registros del manifiesto, que es lo que el
producto envía de todos modos. Lo que se verifica en los dos casos es el
comportamiento nuestro: la petición se acepta y la puerta manda.
"""

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]
CANVAS = RAIZ / "vendor" / "agent-canvas"
MANIFIESTO = CANVAS / "src" / "manifests" / "public-skills-manifest.json"
PAQUETE = CANVAS / "node_modules" / "@openhands" / "extensions"

SONDA = r"""
import json
import os
import sys
from pathlib import Path

from fastapi.testclient import TestClient

from multiagentg.infrastructure.agent_server import agent_server as a

datos = Path(sys.argv[1])
trabajo = datos / "trabajo"
trabajo.mkdir(parents=True)
TOKEN = "t" * 32
SESION = {"X-Session-API-Key": TOKEN}
BEARER = {"Authorization": "Bearer " + TOKEN}
salida = {}
# This integration probe also pays for CI process scheduling; the product default stays 10s.
PLAZO_COMANDO_SKILL_S = 60.0

app = a.create_app(
    auth_token=TOKEN,
    conversations_path=datos / "conversations",
    workspace_path=datos / "workspace",
)

skills = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))

with TestClient(
    app,
    base_url="http://127.0.0.1",
    client=("127.0.0.1", 50001),
    raise_server_exceptions=False,
) as c:
    def modo(permiso="preguntar"):
        r = c.put(
            "/api/modos", headers=BEARER,
            json={"agent": "build", "permission": permiso},
        )
        assert r.status_code == 200, r.text

    # 1. Una conversación con las skills públicas: se crea. El SDK valida cada
    #    entrada (nombre único, metadata de cadenas) y responde 201 o falla.
    cuerpo = {
        "agent": {
            "llm": {"model": "openai/falso", "api_key": "x", "usage_id": "agent"},
            "tools": [],
        },
        "workspace": {"working_dir": str(trabajo)},
        "agent_context": {"skills": skills, "load_public_skills": False},
    }
    r = c.post("/api/conversations", headers=SESION, json=cuerpo)
    salida["creacion_estado"] = r.status_code
    salida["creacion_detalle"] = (
        r.json().get("detail") if r.status_code != 201 else None
    )
    salida["skills_enviadas"] = len(skills)
    if r.status_code != 201:
        print("RESULTADO " + json.dumps(salida), flush=True)
        os._exit(0)
    cid = r.json()["id"]

    # 2. El SDK acepta y carga las mismas skills que el canvas manda: es la
    #    prueba de que el catálogo no se eliminó al adaptarlo y de que el
    #    registro del manifiesto viaja con cada una (metadata de AgentSkills).
    from openhands.sdk.context import AgentContext

    contexto = AgentContext(
        **{"skills": skills, "load_public_skills": False}
    )
    salida["skills_cargadas"] = len(contexto.skills)
    salida["nombres_cargados"] = sorted(s.name for s in contexto.skills)
    salida["metadata_presente"] = all(
        (s.metadata or {}).get("mag.origin") and (s.metadata or {}).get(
            "mag.content_sha256"
        )
        for s in contexto.skills
    )

    # 3. Un comando en línea de una skill (el texto !`cmd`) no corre sin que la
    #    puerta lo autorice, y con bypass sí. Es la misma función del vendor que
    #    usan la carga de skills y `invoke_skill`.
    from openhands.sdk.skills.execute import render_content_with_commands

    modo("preguntar")
    marca = trabajo / "uno.txt"
    texto = render_content_with_commands(
        f"antes !`echo hola > {marca.as_posix()}` despues", trabajo
    )
    salida["preguntar_texto"] = texto[:120]
    salida["preguntar_fichero"] = marca.exists()
    assert not marca.exists(), texto
    assert "requiere_confirmacion" in texto, texto

    modo("bypass")
    texto = render_content_with_commands(
        f"antes !`echo hola > {marca.as_posix()}` despues",
        trabajo,
        timeout=PLAZO_COMANDO_SKILL_S,
    )
    salida["bypass_texto"] = texto[:120]
    salida["bypass_fichero"] = marca.exists()
    assert marca.exists(), texto

    # 4. Ni con bypass: una regla deny lo frena.
    marca.unlink()
    otro = trabajo / "dos.txt"
    other = otro
    other.write_text("hola", encoding="utf-8")
    salida["deny_texto"] = render_content_with_commands(
        f"!`rm -f {otro.as_posix()}`", trabajo
    )[:120]
    salida["deny_fichero"] = otro.exists()

    print("RESULTADO " + json.dumps(salida), flush=True)
    os._exit(0)
"""


def _manifiesto() -> dict:
    assert MANIFIESTO.is_file(), f"falta el manifiesto: {MANIFIESTO}"
    return json.loads(MANIFIESTO.read_text(encoding="utf-8"))


def _leer(ruta: Path) -> str | None:
    if not ruta.is_file():
        return None
    return ruta.read_bytes().decode("utf-8").replace("\r\n", "\n")


def diferencias(manifiesto: dict) -> list[str]:
    """Cada cosa que el manifiesto debería declarar y no declara.

    La regla del generador (`scripts/build-public-skills-manifest.ts`),
    reproducida aquí en Python para no depender de node: una entrada por skill
    del catálogo, con origen, versión, hash, licencia, necesidades, estado y
    adaptaciones; y ninguna skill que nombre una capacidad que este producto no
    ofrece se declara compatible.
    """
    encontradas: list[str] = []
    origen = manifiesto.get("generated_from", {})
    encontradas += [
        f"generated_from.{campo}"
        for campo in (
            "origin",
            "version",
            "integrity",
            "license",
            "catalog_entries",
        )
        if not origen.get(campo)
    ]
    if str(origen.get("version", "")).count(".") != 2:
        encontradas.append("generated_from.version no es semver")
    if not str(origen.get("integrity", "")).startswith("sha512-"):
        encontradas.append("generated_from.integrity no es el hash del lock")

    skills = manifiesto.get("skills", [])
    nombres = [skill.get("name") for skill in skills]
    if len(nombres) != len(set(nombres)):
        encontradas.append("hay skills repetidas")
    if len(skills) != origen.get("catalog_entries"):
        encontradas.append(
            f"el manifiesto describe {len(skills)} skills y el catálogo traía "
            f"{origen.get('catalog_entries')}"
        )

    campos_de_adaptacion = (
        "tool",
        "capability",
        "currentTool",
        "adaptation",
        "occurrences",
        "reason",
    )
    for skill in skills:
        nombre = skill.get("name", "?")
        version = skill.get("version")
        if skill.get("origin") != f"{origen.get('origin')}@{version}":
            encontradas.append(f"{nombre}: origen sin versión del paquete")
        if version != origen.get("version"):
            encontradas.append(f"{nombre}: versión distinta de la del paquete")
        for campo in ("content_sha256", "source_sha256"):
            valor = str(skill.get(campo) or "")
            if len(valor) != 64 or any(c not in "0123456789abcdef" for c in valor):
                encontradas.append(f"{nombre}: {campo} no es un sha256")
        necesidades = skill.get("needs") or {}
        encontradas += [
            f"{nombre}: needs.{campo}"
            for campo in (
                "shell",
                "network",
                "files",
                "browser",
                "mcp",
                "variables",
            )
            if campo not in necesidades
        ]
        estado = skill.get("status")
        if estado not in ("compatible", "adapted", "incompatible"):
            encontradas.append(f"{nombre}: estado {estado!r}")
        for adaptacion in skill.get("adaptations") or []:
            encontradas += [
                f"{nombre}: adaptación sin {campo}"
                for campo in campos_de_adaptacion
                if campo not in adaptacion
            ]
            if adaptacion.get("occurrences", 0) < 1:
                encontradas.append(f"{nombre}: adaptación sin ocurrencias")
        # La regla de P-085: una capacidad sin equivalente no se mapea a otra
        # cosa. La skill queda incompatible y se conserva.
        if necesidades.get("browser") and estado == "compatible":
            encontradas.append(f"{nombre}: nombra el navegador y se declara compatible")
        for adaptacion in skill.get("adaptations") or []:
            if adaptacion.get("tool") == "browser_tool_set" and (
                adaptacion.get("currentTool") is not None
            ):
                encontradas.append(
                    f"{nombre}: el navegador retirado se mapeó a "
                    f"{adaptacion['currentTool']!r}"
                )
            if "retired" not in str(adaptacion.get("reason", "")):
                encontradas.append(f"{nombre}: adaptación sin motivo")
    return encontradas


def test_el_manifiesto_declara_cada_skill_publica():
    assert diferencias(_manifiesto()) == []


def test_ninguna_skill_eliminada_del_catalogo():
    """El catálogo sigue completo: P-085 adapta, no borra."""
    manifiesto = _manifiesto()
    assert manifiesto["generated_from"]["catalog_entries"] >= 60
    assert len(manifiesto["skills"]) == manifiesto["generated_from"]["catalog_entries"]


def test_las_skills_que_nombraban_el_navegador_quedan_marcadas():
    manifiesto = _manifiesto()
    marcadas = [
        skill
        for skill in manifiesto["skills"]
        if skill["status"] == "incompatible" and skill["adaptations"]
    ]

    assert marcadas, "ninguna skill quedó marcada: la adaptación no corrió"
    for skill in marcadas:
        assert skill["incompatibilities"], f"{skill['name']} sin motivo"
        assert "does not offer" in " ".join(skill["incompatibilities"])


def test_los_hash_de_origen_coinciden_con_el_paquete():
    """Each source hash must match the SKILL.md published by the required package."""
    assert PAQUETE.is_dir(), (
        "@openhands/extensions is required: run npm ci in vendor/agent-canvas"
    )
    manifiesto = _manifiesto()
    for skill in manifiesto["skills"]:
        ruta = PAQUETE / "skills" / skill["name"] / "SKILL.md"
        assert ruta.is_file(), f"el paquete ya no publica {skill['name']}"
        digest = hashlib.sha256(ruta.read_bytes()).hexdigest()
        assert skill["source_sha256"] == digest, (
            f"{skill['name']}: el paquete cambió y el manifiesto no se regeneró"
        )


def test_el_paquete_ausente_es_un_fallo_accionable(monkeypatch, tmp_path):
    monkeypatch.setattr(
        "tests.multiagentg.test_vendor_canvas_skills.PAQUETE",
        tmp_path / "paquete-ausente",
    )
    try:
        test_los_hash_de_origen_coinciden_con_el_paquete()
    except BaseException as error:
        fallo = error
    else:
        raise AssertionError("la comparación aceptó un paquete ausente")

    assert isinstance(fallo, AssertionError)
    assert "npm ci" in str(fallo)
    assert "vendor/agent-canvas" in str(fallo)


def _payload_de_skills(manifiesto: dict) -> tuple[list[dict], str]:
    """La petición que manda el canvas, y de dónde salió el texto de cada skill.

    El canvas manda nombre, contenido, disparador, origen, descripción, formato,
    licencia, compatibilidad y el registro del manifiesto en `metadata`. El
    contenido es el texto real de la skill cuando el paquete está instalado; si
    no lo está, el registro del manifiesto describe la skill igual que en la
    petición, y lo que se prueba abajo (que se acepta y que la puerta manda) no
    depende del texto.
    """
    skills = []
    for record in manifiesto["skills"]:
        ruta = PAQUETE / "skills" / record["name"] / "SKILL.md"
        if ruta.is_file():
            contenido = ruta.read_text(encoding="utf-8")
            origen = "paquete"
        else:
            contenido = " ".join(
                filter(
                    None,
                    [
                        record.get("compatibility"),
                        *record.get("incompatibilities", []),
                        f"origin: {record['origin']}",
                    ],
                )
            )
            origen = "manifiesto"
        necesita = record["needs"]
        skills.append(
            {
                "name": record["name"],
                "content": contenido,
                "trigger": {"type": "keyword", "keywords": []},
                "source": (
                    "vendor/agent-canvas/node_modules/@openhands/extensions"
                    f"/skills/{record['name']}/SKILL.md"
                ),
                "description": (
                    f"Public skill {record['name']} ({record['category']})."
                ),
                "is_agentskills_format": True,
                "license": record.get("license"),
                "compatibility": " — ".join(
                    filter(
                        None,
                        [
                            record.get("compatibility"),
                            *record.get("incompatibilities", []),
                        ],
                    )
                ),
                "allowed_tools": (
                    ["terminal", "file_editor"] if necesita["shell"] else []
                ),
                "metadata": {
                    "mag.origin": record["origin"],
                    "mag.version": record["version"],
                    "mag.content_sha256": record["content_sha256"],
                    "mag.compatibility_status": record["status"],
                    "mag.needs": json.dumps(necesita),
                    "mag.adaptations": json.dumps(record["adaptations"]),
                },
            }
        )
    return skills, origen


@pytest.fixture(scope="module")
def sonda(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("skills_canvas")
    home = tmp / "home"
    home.mkdir()
    entorno = dict(os.environ)
    entorno["PYTHONPATH"] = os.pathsep.join([str(RAIZ / "src"), str(RAIZ / "vendor")])
    entorno["MULTIAGENTG_HOME"] = str(home)
    entorno["HOME"] = str(home)
    entorno["USERPROFILE"] = str(home)
    entorno.pop("OH_PERSISTENCE_DIR", None)

    skills, origen = _payload_de_skills(_manifiesto())
    (tmp / "skills.json").write_text(json.dumps(skills), encoding="utf-8")
    proceso = subprocess.run(
        [sys.executable, "-c", SONDA, str(tmp / "datos"), str(tmp / "skills.json")],
        cwd=tmp,
        env=entorno,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=600,
    )
    lineas = [x for x in proceso.stdout.splitlines() if x.startswith("RESULTADO ")]
    assert lineas, proceso.stdout[-2000:] + proceso.stderr[-3000:]
    salida = json.loads(lineas[-1][len("RESULTADO ") :])
    salida["origen_del_texto"] = origen
    return salida


def test_una_conversacion_con_las_skills_publicas_se_crea(sonda):
    assert sonda["creacion_estado"] == 201, sonda.get("creacion_detalle")
    assert sonda["skills_cargadas"] == sonda["skills_enviadas"]
    assert sonda["metadata_presente"] is True


def test_el_catalogo_no_se_elimino_al_adaptarlo(sonda):
    """Las skills siguen ahí, con el registro de su manifiesto puesto."""
    manifiesto = _manifiesto()
    assert sonda["nombres_cargados"] == [
        skill["name"] for skill in sorted(manifiesto["skills"], key=lambda s: s["name"])
    ]


def test_un_comando_de_skill_no_corre_sin_que_la_puerta_lo_autorice(sonda):
    assert sonda["preguntar_fichero"] is False
    assert "requiere_confirmacion" in sonda["preguntar_texto"]


def test_con_bypass_el_comando_de_skill_corre(sonda):
    assert sonda["bypass_fichero"] is True


def test_un_comando_que_borra_no_corre_ni_con_bypass(sonda):
    assert sonda["deny_fichero"] is True
    assert "comando_denegado" in sonda["deny_texto"]
