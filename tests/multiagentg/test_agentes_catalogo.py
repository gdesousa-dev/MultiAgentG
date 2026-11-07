"""Catálogo de agentes: una sola fuente de verdad que leen doctor e instalador."""

import dataclasses
import os
import re
import stat
from pathlib import Path

from multiagentg.domain import agents
from multiagentg.infrastructure import doctor
from multiagentg.infrastructure.installer import detect_agents

SRC = Path(__file__).resolve().parents[2] / "src"


def _ejecutable_falso(carpeta: Path, nombre: str) -> None:
    ruta = carpeta / (nombre + (".cmd" if os.name == "nt" else ""))
    ruta.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    ruta.chmod(ruta.stat().st_mode | stat.S_IXUSR)


def test_el_catalogo_no_repite_agentes():
    nombres = [a.nombre for a in agents.AGENTS]
    assert len(nombres) == len(set(nombres))
    assert tuple(nombres) == agents.KNOWN_AGENTS


def test_cada_agente_dice_como_se_instala_y_se_detecta():
    for agente in agents.AGENTS:
        assert agente.gestor in agents.GESTORES
        assert agente.paquete and agente.paquete == agente.paquete.strip()
        assert agente.ejecutable
        assert "/" not in agente.ejecutable and "\\" not in agente.ejecutable
        assert agente.verificar


def test_known_agents_solo_se_define_una_vez_en_el_codigo():
    definiciones = []
    for fuente in SRC.rglob("*.py"):
        for numero, linea in enumerate(fuente.read_text("utf-8").splitlines(), 1):
            if re.match(r"\s*KNOWN_AGENTS\s*(:[^=]+)?=", linea):
                definiciones.append(f"{fuente.relative_to(SRC).as_posix()}:{numero}")
    assert len(definiciones) == 1, definiciones
    assert definiciones[0].startswith("multiagentg/domain/agents.py:")


def test_doctor_lee_el_mismo_catalogo(tmp_path, monkeypatch):
    # `copilot` no estaba en la lista del doctor: si el doctor siguiera con la
    # suya, no lo vería.
    _ejecutable_falso(tmp_path, "copilot")
    _ejecutable_falso(tmp_path, "cline")
    monkeypatch.setenv("PATH", str(tmp_path))
    resultado = doctor.check_agents()
    assert resultado.status is doctor.Status.OK
    assert resultado.detail == "cline, copilot"


def test_doctor_y_instalador_ven_lo_mismo(tmp_path, monkeypatch):
    for agente in agents.AGENTS[::2]:
        _ejecutable_falso(tmp_path, agente.ejecutable)
    monkeypatch.setenv("PATH", str(tmp_path))
    vistos_por_instalador = {n for n, ruta in detect_agents().items() if ruta}
    vistos_por_doctor = set(doctor.check_agents().detail.split(", "))
    assert vistos_por_instalador == vistos_por_doctor
    assert vistos_por_instalador == {a.nombre for a in agents.AGENTS[::2]}


def test_detect_agents_devuelve_la_ruta_y_todos_los_agentes(tmp_path, monkeypatch):
    _ejecutable_falso(tmp_path, "opencode")
    monkeypatch.setenv("PATH", str(tmp_path))
    encontrados = detect_agents()
    assert list(encontrados) == list(agents.KNOWN_AGENTS)
    assert encontrados["opencode"] is not None
    assert Path(str(encontrados["opencode"])).parent == tmp_path
    assert encontrados["claude"] is None


def test_buscar_distingue_mayusculas_y_desconocidos():
    assert agents.buscar("claude") is not None
    assert agents.buscar("CLAUDE") is None
    assert agents.buscar("dsh") is None


def test_comandos_de_npm_son_listas_de_argumentos_exactas():
    claude = agents.buscar("claude")
    assert claude is not None
    assert agents.comando_instalar(claude, "/usr/bin/npm") == (
        "/usr/bin/npm",
        "install",
        "--global",
        f"@anthropic-ai/claude-code@{claude.version}",
    )
    assert agents.comando_desinstalar(claude, "npm") == (
        "npm",
        "uninstall",
        "--global",
        "@anthropic-ai/claude-code",
    )


def test_comandos_de_uv_fijan_el_python_que_admite_el_paquete():
    aider = agents.buscar("aider")
    assert aider is not None
    assert agents.comando_instalar(aider, "uv") == (
        "uv",
        "tool",
        "install",
        "--python",
        "3.12",
        f"aider-chat=={aider.version}",
    )
    assert agents.comando_desinstalar(aider, "uv") == (
        "uv",
        "tool",
        "uninstall",
        "aider-chat",
    )


def test_todo_agente_del_catalogo_tiene_receta():
    for agente in agents.AGENTS:
        assert agents.comando_instalar(agente, "g")[0] == "g"
        assert agents.comando_desinstalar(agente, "g")[0] == "g"
        assert agents.especificacion(agente) in agents.comando_instalar(agente, "g")


# Versión fijada por agente (P-063)

_VERSION_EXACTA = re.compile(r"\d+\.\d+\.\d+")


def test_todo_agente_lleva_una_version_exacta_decidida():
    """Ni `latest`, ni rangos, ni prerrelease: lo que se instala es lo decidido."""
    for agente in agents.AGENTS:
        assert _VERSION_EXACTA.fullmatch(agente.version), (
            agente.nombre,
            agente.version,
        )


def test_ningun_comando_de_instalar_deja_el_paquete_sin_version():
    for agente in agents.AGENTS:
        comando = agents.comando_instalar(agente, "g")
        assert agente.paquete not in comando, agente.nombre  # va con su versión
        assert comando[-1] == agents.especificacion(agente)
        assert agente.version in comando[-1]


def test_desinstalar_no_necesita_la_version():
    for agente in agents.AGENTS:
        assert agents.comando_desinstalar(agente, "g")[-1] == agente.paquete


def test_la_version_no_tiene_valor_por_defecto():
    """Un agente nuevo sin versión no se puede declarar: falla al importar."""
    campo = next(c for c in dataclasses.fields(agents.AgentSpec) if c.name == "version")
    assert campo.default is dataclasses.MISSING
    assert campo.default_factory is dataclasses.MISSING


# Hash fijado por agente (P-063)

#: npm publica el `dist.integrity` del tarball como SRI: `sha512-` + base64.
_SRI = re.compile(r"sha(?:256|384|512)-[A-Za-z0-9+/]+=*")
#: PyPI publica el sha256 del archivo en hexadecimal minúscula.
_SHA256 = re.compile(r"[0-9a-f]{64}")


def test_el_hash_no_tiene_valor_por_defecto():
    """Un agente nuevo sin hash no se puede declarar: el campo es obligatorio.

    Se comprueba por la firma, no con una llamada a proposito incompleta: la
    puerta de supresiones prohibe escribir una excepcion para el comprobador de
    tipos, y aqui no hace falta ninguna.
    """
    import inspect

    parametros = inspect.signature(agents.AgentSpec).parameters
    assert parametros["hash"].default is inspect.Parameter.empty
    assert parametros["hash"].kind in (
        inspect.Parameter.POSITIONAL_OR_KEYWORD,
        inspect.Parameter.KEYWORD_ONLY,
    )
    # Y el catalogo real lo cumple: ninguno se declara sin hash.
    assert all(ag.hash for ag in agents.AGENTS)


def test_todo_agente_lleva_el_hash_decidido_con_la_forma_de_su_registro():
    for agente in agents.AGENTS:
        patron = _SRI if agente.gestor == agents.NPM else _SHA256
        assert patron.fullmatch(agente.hash), (agente.nombre, agente.hash)


def test_cada_agente_tiene_su_propio_hash():
    """Cada hash es el de su propio artefacto, no el del agente de al lado."""
    hashes = [agente.hash for agente in agents.AGENTS]
    assert len(hashes) == len(set(hashes))


def test_npm_pregunta_al_registro_el_integrity_de_la_version_fijada():
    for agente in agents.AGENTS:
        if agente.gestor != agents.NPM:
            continue
        consulta = agents.comando_integridad(agente, "npm")
        assert consulta == (
            "npm",
            "view",
            agents.especificacion(agente),
            "dist.integrad",
        )
        # El hash fijado no viaja dentro del comando que instala.
        assert agente.hash not in " ".join(agents.comando_instalar(agente, "npm"))


def test_uv_no_puede_pedir_el_hash_al_gestor():
    """`uv tool install` no tiene `--hash` (su `--help`, uv 0.12.15): en su caso
    el digest se lee de PyPI antes de instalar."""
    for agente in agents.AGENTS:
        if agente.gestor != agents.UV:
            continue
        assert agents.comando_integridad(agente, "uv") is None
        assert agente.hash not in " ".join(agents.comando_instalar(agente, "uv"))
