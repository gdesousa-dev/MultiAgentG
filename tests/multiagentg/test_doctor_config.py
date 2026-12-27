"""`mag doctor` prints every configuration source and the merged result (B-20).

The acceptance criterion is literal: the command names the state directory, the
database, every configuration file that exists and every one that does not with
the reason, and it prints the rule set that is in force. These tests use a
temporary state directory (`MULTIAGENTG_HOME`) and, for the merge, a project
layer (P-120): with both, the project's rules and preferences win over the
state's, and what the doctor prints has to be what the gate resolves.
"""

import re
import socket
import sys
from pathlib import Path

import pytest

from multiagentg.infrastructure import doctor, managed_config
from multiagentg.infrastructure.agent_server import gate_ejecucion, mag_api
from multiagentg.presentation import cli


@pytest.fixture
def free_port() -> int:
    """Reserve an ephemeral port and release it for the test to reuse."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def _correr(capsys, free_port: int, proyecto: str = "") -> str:
    """`mag doctor` on a clean environment: the exit code, then the output."""
    codigo = cli.main(["doctor", "--port", str(free_port), "--proyecto", proyecto])
    salida = capsys.readouterr().out
    assert codigo == doctor.exit_code(doctor.run_all(port=free_port)), (
        "el bloque de configuración no cambia el código de salida del doctor"
    )
    return salida


def _estado_vacio(tmp_path: Path, monkeypatch) -> Path:
    estado = tmp_path / "estado"
    estado.mkdir()
    monkeypatch.setenv("MULTIAGENTG_HOME", str(estado))
    return estado


def test_doctor_nombra_las_rutas_y_cada_fuente_del_estado(
    capsys, monkeypatch, tmp_path, free_port
) -> None:
    """Con un estado vacío: las rutas y los cinco ficheros, dichos uno a uno."""
    estado = _estado_vacio(tmp_path, monkeypatch)
    salida = _correr(capsys, free_port)

    assert "Configuration in force (paths and merged result):" in salida
    assert f"state directory {estado} (MULTIAGENTG_HOME)" in salida
    assert f"database        {estado / 'mag.db'} (absent)" in salida
    for nombre in cli.FUENTES_DE_CONFIGURACION:
        assert re.search(rf"^\s+{re.escape(nombre)}\s+absent:", salida, re.M)
    # Sin nada declarado, lo que está en vigor es lo que dice el lector.
    assert "the default rules are in force" in salida
    assert "the defaults of `PREFS_DEFECTO` are in force" in salida


def test_doctor_dice_que_existe_y_que_lleva_cada_fuente(
    capsys, monkeypatch, tmp_path, free_port
) -> None:
    """Un estado con configuración: cada fichero existe y se dice qué lleva."""
    estado = _estado_vacio(tmp_path, monkeypatch)
    (estado / "prefs.toml").write_text(
        "[general]\nauto_accept = true\n", encoding="utf-8"
    )
    (estado / "hooks.toml").write_text('pre_tool = "ask"\n', encoding="utf-8")
    (estado / "permisos.toml").write_text(
        '[[reglas]]\nherramienta = "bash"\npatron = "git push*"\nveredicto = "deny"\n',
        encoding="utf-8",
    )

    salida = _correr(capsys, free_port)

    assert "prefs.toml    exists (sections: general)" in salida
    assert "hooks.toml    exists (1 hooks)" in salida
    assert "permisos.toml exists (1 rules)" in salida
    assert "agents.toml   absent: no agent is declared" in salida
    # La fusión se ve en el resultado, no solo en el fichero.
    assert "general.auto_accept=true" in salida
    assert "rules     1, from the state's permisos.toml" in salida
    assert "bash     git push*                    deny" in salida


def test_doctor_muestra_la_fusion_con_la_capa_del_proyecto(
    capsys, monkeypatch, tmp_path, free_port
) -> None:
    """P-120 con un directorio de estado temporal: la capa gana y se ve."""
    estado = _estado_vacio(tmp_path, monkeypatch)
    (estado / "prefs.toml").write_text('[agent]\nmode = "build"\n', encoding="utf-8")
    (estado / "permisos.toml").write_text(
        '[[reglas]]\nherramienta = "bash"\npatron = "git status*"\n'
        'veredicto = "allow"\n',
        encoding="utf-8",
    )
    proyecto = tmp_path / "proyecto"
    (proyecto / ".mag").mkdir(parents=True)
    (proyecto / ".mag" / "permisos.toml").write_text(
        '[[reglas]]\nherramienta = "bash"\npatron = "npm run *"\nveredicto = "deny"\n',
        encoding="utf-8",
    )
    (proyecto / ".mag" / "prefs.toml").write_text(
        '[agent]\nmode = "plan"\n', encoding="utf-8"
    )

    salida = _correr(capsys, free_port, str(proyecto))

    assert f"project layer   {proyecto / '.mag'} (exists)" in salida
    assert "permisos.toml exists (1 rules)" in salida
    assert "agent.mode=plan" in salida
    # Las del proyecto se añaden a las del estado, que se siguen viendo.
    assert "rules     1, from the state's permisos.toml" in salida
    assert "rules     1, from the project layer (.mag/permisos.toml)" in salida
    # Lo que imprime es lo que la puerta resuelve de verdad.
    resuelto = gate_ejecucion.leer_contexto(str(proyecto)).reglas
    assert [(r.herramienta, r.patron, r.veredicto) for r in resuelto] == [
        ("bash", "git status*", "allow"),
        ("bash", "npm run *", "deny"),
    ]
    assert "npm run *" in salida


def test_doctor_sin_proyecto_no_inventa_una_capa(
    capsys, monkeypatch, tmp_path, free_port
) -> None:
    """Un `--proyecto` sin `.mag` no es una capa: se dice, y el estado gobierna."""
    estado = estado = _estado_vacio(tmp_path, monkeypatch)
    assert not (estado / ".mag").exists()
    proyecto = tmp_path / "proyecto"
    proyecto.mkdir()

    salida = _correr(capsys, free_port, str(proyecto))

    assert f"{proyecto / '.mag'} is not a directory: absent" in salida
    assert "sources (project layer):" not in salida
    assert "rules     44, from the defaults" in salida


def test_doctor_no_imprime_el_valor_de_un_patron_con_secreto(
    capsys, monkeypatch, tmp_path, free_port
) -> None:
    """Un patrón que lleva una credencial se dice que la lleva, no cuál es."""
    estado = _estado_vacio(tmp_path, monkeypatch)
    secreto = "ghp_" + "a1b2c3d4e5f6g7h8i9j0"
    (estado / "permisos.toml").write_text(
        '[[reglas]]\nherramienta = "bash"\npatron = "token=' + secreto + '"\n'
        'veredicto = "deny"\n',
        encoding="utf-8",
    )

    salida = _correr(capsys, free_port)

    assert secreto not in salida
    assert "<hidden value:" in salida


def test_doctor_informa_de_una_fuente_corrupta_sin_romperse(
    capsys, monkeypatch, tmp_path, free_port
) -> None:
    """Un fichero ilegible se informa con su motivo; el doctor no se cae."""
    estado = _estado_vacio(tmp_path, monkeypatch)
    (estado / "prefs.toml").write_text("[[[no es toml\n", encoding="utf-8")

    salida = _correr(capsys, free_port)

    assert "prefs.toml    exists but cannot be read: prefs.toml corrupto" in salida
    assert "merged result   cannot be read" in salida


def test_doctor_dice_cuando_un_agente_declarado_no_existe(
    capsys, monkeypatch, tmp_path, free_port
) -> None:
    """P-125: un agente que no está declarado lo deniega todo, y se dice."""
    estado = _estado_vacio(tmp_path, monkeypatch)
    (estado / "prefs.toml").write_text(
        '[agent]\nmode = "build"\ndefinition = "fantasma"\n', encoding="utf-8"
    )

    salida = _correr(capsys, free_port)

    assert (
        "'fantasma' is not declared in agents.toml: the gate denies everything"
        in salida
    )
    assert "from the defaults (the agent named is not declared)" in salida


def test_las_reglas_que_imprime_son_las_del_producto(
    capsys, monkeypatch, tmp_path, free_port
) -> None:
    """Sin ninguna capa, lo impreso es `REGLAS_DEFECTO`, ni una línea más."""
    from multiagentg.domain.risk.reglas import REGLAS_DEFECTO

    _estado_vacio(tmp_path, monkeypatch)
    salida = _correr(capsys, free_port)

    impresas = [
        linea
        for linea in salida.splitlines()
        if linea.startswith("      ") and linea.strip().split(maxsplit=1)[0].isdigit()
    ]
    esperadas = [
        f"      {numero:>3}  {r.herramienta:<8} {r.patron:<28} {r.veredicto}"
        for numero, r in enumerate(REGLAS_DEFECTO, start=1)
    ]
    assert impresas == esperadas


def test_valor_imprimible_nombra_el_tipo_de_secreto() -> None:
    """La regla es la del producto (`domain.secretos`): tipos, nunca valores."""
    assert cli._valor_imprimible("git status*") == "git status*"
    marcado = cli._valor_imprimible("api_key=AAAAAAAAAAAAAAAA")
    assert "AAAAAAAAAAAAAAAA" not in marcado
    assert "credential" in marcado
    assert cli._como_toml(True) == "true"
    assert cli._como_toml("dark") == "dark"


def test_doctor_usa_los_lectores_del_producto(monkeypatch, tmp_path) -> None:
    """Ningún segundo lector: los caminos salen de quien los resuelve ya."""
    estado = _estado_vacio(tmp_path, monkeypatch)
    assert mag_api._base() == estado
    assert doctor.default_state_dir() == estado


def test_doctor_termina_enlazando_la_pagina_de_troubleshooting(
    capsys, monkeypatch, tmp_path, free_port
) -> None:
    """El doctor acaba diciendo dónde seguir: los pasos de servicio, salud y logs.

    La línea es el final del informe, así que se ve también cuando todo está bien:
    es la página a la que ir cuando una comprobación no da `[ ok ]`. Y la página que
    nombra existe de verdad en el repositorio, o el enlace sería una promesa.
    """
    _estado_vacio(tmp_path, monkeypatch)
    salida = _correr(capsys, free_port)

    assert salida.rstrip().endswith(cli._linea_de_la_guia()), (
        "el informe del doctor no termina en la página de troubleshooting"
    )
    assert cli.GUIA_DE_DIAGNOSTICO in salida
    assert "service, health and log" in salida
    repo = Path(__file__).resolve().parents[2]
    assert (repo / cli.GUIA_DE_DIAGNOSTICO).is_file(), (
        "el doctor enlaza una página que no está en el repositorio"
    )


# --- The system layer ---------------------------------------------------------


def _sistema(tmp_path: Path, monkeypatch, **ficheros: str) -> Path:
    """A system directory of the test's own, with the files given by stem."""
    carpeta = tmp_path / "system"
    carpeta.mkdir()
    for nombre, texto in ficheros.items():
        (carpeta / f"{nombre}.toml").write_text(texto, encoding="utf-8")
    monkeypatch.setattr(managed_config, "current_system_directory", lambda: carpeta)
    return carpeta


def _foto(carpeta: Path) -> dict[str, bytes]:
    return {ruta.name: ruta.read_bytes() for ruta in carpeta.iterdir()}


def test_doctor_lists_the_sources_in_precedence_order(
    capsys, monkeypatch, tmp_path, free_port
) -> None:
    _estado_vacio(tmp_path, monkeypatch)
    proyecto = tmp_path / "proyecto"
    (proyecto / mag_api.CARPETA_MAG).mkdir(parents=True)
    sistema = _sistema(
        tmp_path,
        monkeypatch,
        hooks='pre_tool = "deny"\n',
        permisos=(
            '[[reglas]]\nherramienta = "bash"\npatron = "git push*"\n'
            'veredicto = "deny"\n'
        ),
    )
    (proyecto / mag_api.CARPETA_MAG / "agents.toml").write_text(
        '[[agents]]\nname = "local"\n', encoding="utf-8"
    )
    antes = _foto(sistema)

    salida = _correr(capsys, free_port, str(proyecto))

    assert f"system layer    {sistema}" in salida
    estado = salida.index("sources (state directory)")
    de_proyecto = salida.index("sources (project layer)")
    de_sistema = salida.index("sources (system layer)")
    assert estado < de_proyecto < de_sistema
    # A project's manifest is told by its own tables, not by the state's.
    assert re.search(
        r"^\s+agents\.toml\s+exists \(1 agents\)$",
        salida[de_proyecto:de_sistema],
        re.M,
    )
    bloque = salida[de_sistema : salida.index("merged result", de_sistema)]
    assert re.search(r"^\s+prefs\.toml\s+missing$", bloque, re.M)
    assert re.search(r"^\s+agents\.toml\s+missing$", bloque, re.M)
    assert re.search(r"^\s+hooks\.toml\s+exists \(1 hooks\)$", bloque, re.M)
    assert re.search(r"^\s+permisos\.toml\s+exists \(1 rules\)$", bloque, re.M)
    assert "pre_tool=deny" in salida
    assert "rules     1, from the system's permisos.toml" in salida
    assert _foto(sistema) == antes


def test_doctor_reports_a_broken_system_source(
    capsys, monkeypatch, tmp_path, free_port
) -> None:
    _estado_vacio(tmp_path, monkeypatch)
    _sistema(tmp_path, monkeypatch, prefs="broken = = 1\n", hooks="")

    salida = _correr(capsys, free_port)

    assert re.search(r"^\s+prefs\.toml\s+exists but cannot be read: ", salida, re.M)
    assert "merged result   cannot be read:" in salida


def test_doctor_hides_every_substituted_value_by_where_it_came_from(
    capsys, monkeypatch, tmp_path, free_port
) -> None:
    estado = _estado_vacio(tmp_path, monkeypatch)
    monkeypatch.setenv("MAG_TEST_SENTINEL", "sentinel-not-a-secret")
    monkeypatch.setenv("MAG_TEST_PERMISSION", "bypass")
    (estado / "combo.txt").write_text("ctrl+shift+j", encoding="utf-8")
    (estado / "prefs.toml").write_text(
        '[shortcuts]\ncommand_menu = "{file:combo.txt}"\n'
        '[agent]\npermission = "{env:MAG_TEST_PERMISSION}"\n',
        encoding="utf-8",
    )
    _sistema(
        tmp_path, monkeypatch, prefs='[terminal]\nshell = "{env:MAG_TEST_SENTINEL}"\n'
    )

    salida = _correr(capsys, free_port)

    assert "sentinel-not-a-secret" not in salida
    assert "ctrl+shift+j" not in salida
    assert "terminal.shell=<hidden: substituted>" in salida
    assert "shortcuts.command_menu=<hidden: substituted>" in salida
    assert "agent.permission=<hidden: substituted>" in salida
    assert "permission=<hidden: substituted>\n" in salida
    assert "permission=bypass" not in salida


def test_a_literal_that_wins_over_a_reference_is_shown(
    capsys, monkeypatch, tmp_path, free_port
) -> None:
    estado = _estado_vacio(tmp_path, monkeypatch)
    monkeypatch.setenv("MAG_TEST_SENTINEL", "sentinel-not-a-secret")
    (estado / "prefs.toml").write_text(
        '[terminal]\nshell = "{env:MAG_TEST_SENTINEL}"\n', encoding="utf-8"
    )
    _sistema(tmp_path, monkeypatch, prefs='[terminal]\nshell = "sh"\n')

    salida = _correr(capsys, free_port)

    assert "terminal.shell=sh" in salida


def test_doctor_says_managed_preferences_apply_to_macos_only(
    capsys, monkeypatch, tmp_path, free_port
) -> None:
    _estado_vacio(tmp_path, monkeypatch)
    _sistema(tmp_path, monkeypatch)

    salida = _correr(capsys, free_port)

    for platform in ("win32", "linux"):
        assert cli._linea_gestionada(platform) == (
            "  managed: not applicable (macOS only)"
        )
    assert "not applicable" not in cli._linea_gestionada("darwin")
    assert salida.count("managed:") == 1
    assert cli._linea_gestionada(sys.platform) in salida
    assert "Managed Preferences" not in salida


def test_doctor_names_the_profile_that_adds_its_rules(
    capsys, monkeypatch, tmp_path, free_port
) -> None:
    """A shipped agent governs by default: it is said, and not counted as declared."""
    state = _estado_vacio(tmp_path, monkeypatch)
    (state / "brains.toml").write_text(
        'default_profile = "b"\n[[profiles]]\nname = "b"\nkind = "local"\n'
        'band = "B"\nbase_url = "http://127.0.0.1:9/v1"\nmodel = "m"\n'
        'api_key_env = ""\n',
        encoding="utf-8",
    )
    (state / "agents.toml").write_text(
        '[[agents]]\nname = "mine"\nbrain = "b"\npermission = "preguntar"\n',
        encoding="utf-8",
    )

    output = _correr(capsys, free_port)

    assert "1 agents: mine" in output
    assert "then those of the agent profile 'build'" in output


def test_doctor_lists_the_system_rules_next_to_those_of_the_definition(
    capsys, monkeypatch, tmp_path, free_port
) -> None:
    """With an agent's definition in force both lists are evaluated, so both show."""
    estado = _estado_vacio(tmp_path, monkeypatch)
    (estado / "brains.toml").write_text(
        'default_profile = "falso"\n[[profiles]]\nname = "falso"\nkind = "local"\n'
        'band = "B"\nbase_url = "http://127.0.0.1:9/v1"\nmodel = "m"\n'
        'api_key_env = ""\n',
        encoding="utf-8",
    )
    (estado / "prefs.toml").write_text(
        '[agent]\ndefinition = "builder"\n', encoding="utf-8"
    )
    (estado / "agents.toml").write_text(
        '[[agents]]\nname = "builder"\nbrain = "falso"\nmode = "build"\n'
        'permission = "preguntar"\n[[agents.reglas]]\nherramienta = "bash"\n'
        'patron = "make*"\nveredicto = "allow"\n',
        encoding="utf-8",
    )
    _sistema(
        tmp_path,
        monkeypatch,
        permisos='[[reglas]]\nherramienta = "bash"\npatron = "*"\nveredicto = "ask"\n',
    )

    salida = _correr(capsys, free_port)

    assert "rules     1, from the agent definition 'builder' of agents.toml" in salida
    assert "rules     1, from the system's permisos.toml" in salida
    assert re.search(r"bash\s+make\*\s+allow", salida)
    assert re.search(r"bash\s+\*\s+ask", salida)


def test_doctor_reports_a_system_section_its_reader_refuses(
    capsys, monkeypatch, tmp_path, free_port
) -> None:
    _estado_vacio(tmp_path, monkeypatch)
    _sistema(tmp_path, monkeypatch, prefs="[presupuesto]\nmonthly_user = -5\n")

    salida = _correr(capsys, free_port)

    assert re.search(
        r"^\s+prefs\.toml\s+exists but cannot be read: .*presupuesto", salida, re.M
    )


def test_doctor_never_prints_an_invalid_substituted_value(
    capsys, monkeypatch, tmp_path, free_port
) -> None:
    estado = _estado_vacio(tmp_path, monkeypatch)
    monkeypatch.setenv("MAG_TEST_SENTINEL", "sentinel-not-a-secret")
    (estado / "prefs.toml").write_text(
        '[agent]\nmode = "{env:MAG_TEST_SENTINEL}"\n', encoding="utf-8"
    )

    salida = _correr(capsys, free_port)

    assert "the gate denies everything: " in salida
    assert "agent.mode=<hidden: substituted>" in salida
    assert "sentinel-not-a-secret" not in salida
