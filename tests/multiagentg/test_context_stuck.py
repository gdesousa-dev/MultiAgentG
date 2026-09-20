"""module C8: detectar bucles (mismo comando, mismo error) y cortarlos.

El agente local se atasca de formas conocidas: repite la misma acción y recibe
la misma observación, repite la misma acción y recibe el mismo error, se habla
a sí mismo sin que el usuario intervenga, o alterna dos acciones sin avanzar.
`StuckDetector` (cortado del SDK de AgentServer) mira una ventana acotada de
eventos y contesta `is_stuck()`; antes de eso, con la racha de errores justo en
el umbral, ofrece **una** advertencia (`get_action_error_nudge`) para que el
modelo corrija sin cortar el turno.

Lo que el componente daba por supuesto —sus eventos pydantic y un
`ConversationState` entero— aquí es un vocabulario mínimo nuestro (`events.py`)
con el puerto `EventLog` junto a quien lo consume. Se prueba el comportamiento
sobre ese vocabulario, y al final, como en cada module, el corte: sin vendor, con
procedencia, repetible, decidido línea a línea y visto por el registro.
"""

import ast
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from multiagentg.application.loops import (
    MAX_EVENTS_TO_SCAN_FOR_STUCK_DETECTION,
    ActionEvent,
    AgentErrorEvent,
    CondensationSummaryEvent,
    Event,
    EventLog,
    MessageEvent,
    ObservationEvent,
    StuckDetectionThresholds,
    StuckDetector,
)
from multiagentg.tooling import modules

REPO = Path(__file__).resolve().parents[2]
LOOPS_PACKAGE = REPO / "src" / "multiagentg" / "application" / "loops"
STUCK_MODULE = LOOPS_PACKAGE / "stuck.py"
EVENTS_MODULE = LOOPS_PACKAGE / "events.py"
THRESHOLDS_MODULE = LOOPS_PACKAGE / "thresholds.py"

#: Lo que el corte puede pedir sin estrenar nada: la estándar y lo que ya es
#: dependencia del proyecto (`domain/models.py` ya usa `pydantic`).
PERMITIDO_NO_ESTDLIB = {"pydantic"}


# ------------------------------------------------------------------ utillaje
class Registro:
    """Un `EventLog` de memoria que además cuenta qué ventana le piden."""

    def __init__(self, events: list[Event] | None = None) -> None:
        self.events: list[Event] = list(events or [])
        self.limits: list[int] = []

    def active_branch(self, limit: int) -> list[Event]:
        self.limits.append(limit)
        return self.events[-limit:]

    def add(self, *events: Event) -> None:
        self.events.extend(events)


def leer(path: str) -> ActionEvent:
    return ActionEvent(tool_name="read", action={"path": path})


def visto(path: str, texto: str = "contenido") -> ObservationEvent:
    return ObservationEvent(tool_name="read", observation=f"{path}: {texto}")


def fallo(texto: str = "No such file or directory") -> AgentErrorEvent:
    return AgentErrorEvent(tool_name="read", error=texto)


def dice(quien: str, texto: str) -> MessageEvent:
    return MessageEvent(source=quien, llm_message=texto)


def detector(
    registro: Registro, thresholds: StuckDetectionThresholds | None = None
) -> StuckDetector:
    return StuckDetector(registro, thresholds)


# ------------------------------------------------- acción + observación iguales
def test_detecta_tres_repeticiones_de_la_misma_accion_y_observacion():
    """Criterio de aceptación literal: 3 veces lo mismo, con el mismo resultado."""
    registro = Registro()
    umbral = StuckDetectionThresholds(action_observation=3)
    for _ in range(2):
        registro.add(leer("a.txt"), visto("a.txt"))
    assert detector(registro, umbral).is_stuck() is False
    registro.add(leer("a.txt"), visto("a.txt"))
    assert detector(registro, umbral).is_stuck() is True


def test_el_umbral_por_defecto_del_componente_es_cuatro():
    """Sin configurar, hacen falta cuatro pares iguales (el valor del componente)."""
    registro = Registro()
    for _ in range(3):
        registro.add(leer("a.txt"), visto("a.txt"))
    assert detector(registro).is_stuck() is False
    registro.add(leer("a.txt"), visto("a.txt"))
    assert detector(registro).is_stuck() is True


def test_no_dispara_con_trabajo_normal():
    """Varias lecturas seguidas de ficheros distintos no son un bucle."""
    registro = Registro()
    for i in range(8):
        registro.add(leer(f"f{i}.py"), visto(f"f{i}.py"))
    assert detector(registro).is_stuck() is False


def test_misma_accion_con_observaciones_distintas_no_es_bucle():
    """Releer el mismo fichero mientras cambia (por ejemplo, un log) es trabajo."""
    registro = Registro()
    for i in range(6):
        registro.add(leer("app.log"), visto("app.log", f"línea {i}"))
    assert detector(registro).is_stuck() is False


def test_los_ids_no_cuentan_para_decidir_que_dos_eventos_son_iguales():
    """Cada evento nace con su id; la igualdad mira el contenido, no el id."""
    a, b = leer("a.txt"), leer("a.txt")
    assert a.id != b.id
    assert a != b  # la igualdad de dataclass incluye el id: por eso hay `_event_eq`
    registro = Registro()
    for _ in range(4):
        registro.add(leer("a.txt"), visto("a.txt"))
    assert detector(registro).is_stuck() is True


# ------------------------------------------------------- acción + error iguales
def test_mismo_comando_mismo_error_avisa_una_vez_y_luego_corta():
    """Con la racha justo en el umbral (3) avisa; una repetición más y está atascado."""
    registro = Registro()
    for _ in range(3):
        registro.add(leer("no-existe.txt"), fallo())
    d = detector(registro)
    aviso = d.get_action_error_nudge()
    assert aviso is not None
    assert "`read`" in aviso and "3 times" in aviso and "No such file" in aviso
    assert d.is_stuck() is False, "con el aviso recién dado todavía no se corta"
    # El mismo detector no repite el aviso si nada nuevo ha pasado.
    assert d.get_action_error_nudge() is None
    # Una repetición más: se acabó.
    registro.add(leer("no-existe.txt"), fallo())
    assert d.get_action_error_nudge() is None
    assert d.is_stuck() is True


def test_la_racha_de_errores_mira_la_accion_no_el_texto_del_error():
    """Misma llamada, cuatro errores con texto distinto: sigue siendo una racha.

    Es lo que hace el componente (`_action_error_streak` compara la acción y solo
    pide que la observación sea un error), y tiene sentido: un `read` que falla
    con mensajes distintos cuatro veces seguidas tampoco va a ninguna parte.
    Queda escrito para que nadie lo «arregle» sin saberlo.
    """
    registro = Registro()
    for i in range(3):
        registro.add(leer("x"), fallo(f"error {i}"))
    d = detector(registro)
    aviso = d.get_action_error_nudge()
    assert aviso is not None and "error 2" in aviso, "el aviso cita el último error"
    assert d.is_stuck() is False
    registro.add(leer("x"), fallo("error 3"))
    assert d.is_stuck() is True


def test_acciones_distintas_que_fallan_no_son_una_racha():
    registro = Registro()
    for i in range(4):
        registro.add(leer(f"x{i}"), fallo())
    d = detector(registro)
    assert d.get_action_error_nudge() is None
    assert d.is_stuck() is False


def test_corregir_los_argumentos_rompe_la_racha():
    """Tras el aviso, cambiar la llamada es exactamente lo que se pedía."""
    registro = Registro()
    for _ in range(3):
        registro.add(leer("no-existe.txt"), fallo())
    d = detector(registro)
    assert d.get_action_error_nudge() is not None
    registro.add(leer("si-existe.txt"), visto("si-existe.txt"))
    assert d.is_stuck() is False


# ------------------------------------------------------------------ monólogo
def test_tres_mensajes_del_agente_seguidos_son_un_monologo():
    registro = Registro([dice("agent", "voy a mirar"), dice("agent", "voy a mirar")])
    assert detector(registro).is_stuck() is False
    registro.add(dice("agent", "voy a mirar"))
    assert detector(registro).is_stuck() is True


def test_un_resumen_de_condensacion_no_rompe_el_monologo():
    registro = Registro(
        [
            dice("agent", "uno"),
            CondensationSummaryEvent(summary="resumen"),
            dice("agent", "dos"),
            dice("agent", "tres"),
        ]
    )
    assert detector(registro).is_stuck() is True


def test_el_usuario_al_hablar_reinicia_la_ventana():
    """Todo lo anterior al último mensaje del usuario no cuenta."""
    registro = Registro()
    for _ in range(4):
        registro.add(leer("a.txt"), visto("a.txt"))
    assert detector(registro).is_stuck() is True
    registro.add(dice("user", "prueba otra cosa"))
    assert detector(registro).is_stuck() is False
    registro.add(dice("agent", "vale"), dice("agent", "vale"), dice("agent", "vale"))
    assert detector(registro).is_stuck() is True


# --------------------------------------------------------------- alternancia
def test_alternar_dos_acciones_sin_avanzar_es_bucle():
    """A, B, A, B, A, B con las mismas respuestas: seis pares (umbral del componente)."""
    registro = Registro()
    for _ in range(3):
        registro.add(leer("a"), visto("a"), leer("b"), visto("b"))
    assert detector(registro).is_stuck() is True


def test_alternar_con_respuestas_que_cambian_no_es_bucle():
    registro = Registro()
    for i in range(3):
        registro.add(leer("a"), visto("a", str(i)), leer("b"), visto("b", str(i)))
    assert detector(registro).is_stuck() is False


# ------------------------------------------------------ presupuesto acotado
def test_mira_una_ventana_acotada_no_la_conversacion_entera():
    """Cortar antes de quemar presupuesto empieza por no releer todo el historial."""
    registro = Registro()
    for i in range(200):
        registro.add(leer(f"f{i}"), visto(f"f{i}"))
    d = detector(registro)
    assert d.is_stuck() is False
    assert registro.limits == [MAX_EVENTS_TO_SCAN_FOR_STUCK_DETECTION]
    assert MAX_EVENTS_TO_SCAN_FOR_STUCK_DETECTION == 20


def test_un_registro_vacio_o_corto_no_es_bucle():
    assert detector(Registro()).is_stuck() is False
    assert detector(Registro([leer("a"), visto("a")])).is_stuck() is False
    assert detector(Registro()).get_action_error_nudge() is None


# --------------------------------------------------------------- los umbrales
def test_los_umbrales_son_los_del_componente_y_no_admiten_cero():
    t = StuckDetectionThresholds()
    assert (
        t.action_observation,
        t.action_error,
        t.monologue,
        t.alternating_pattern,
    ) == (
        4,
        3,
        3,
        6,
    )
    with pytest.raises(ValueError):
        StuckDetectionThresholds(action_error=0)
    d = detector(Registro(), StuckDetectionThresholds(monologue=1))
    assert d.monologue_threshold == 1 and d.action_error_threshold == 3


# ------------------------------------------------------------------ los eventos
def test_los_eventos_no_se_pueden_tocar_y_el_puerto_es_estructural():
    """Congelados: el detector solo lee. Y `EventLog` se cumple sin heredar."""
    # Se comprueba la causa (la marca `frozen` del dataclass) y no el síntoma
    # (asignar y esperar el error): escribir la asignación ilegal es lo que el
    # comprobador de tipos señala, y aquí no se suprimen avisos.
    for tipo in (ActionEvent, ObservationEvent, AgentErrorEvent, MessageEvent):
        assert tipo.__dataclass_params__.frozen, tipo.__name__
    assert isinstance(Registro(), EventLog)
    assert ActionEvent(tool_name="x").source == "agent"
    assert ObservationEvent(tool_name="x", observation="o").source == "environment"
    assert AgentErrorEvent(tool_name="x", error="e").source == "agent"
    assert CondensationSummaryEvent().source == "environment"


def test_preguntar_no_cambia_el_registro():
    registro = Registro()
    for _ in range(5):
        registro.add(leer("a"), visto("a"))
    antes = list(registro.events)
    d = detector(registro)
    for _ in range(3):
        d.is_stuck()
        d.get_action_error_nudge()
    assert registro.events == antes


# ------------------------------------------------------------------ las manos
def test_el_corte_no_estrena_dependencias():
    """Solo la estándar y `pydantic` (los umbrales), que ya es del proyecto."""
    for module in (STUCK_MODULE, EVENTS_MODULE, THRESHOLDS_MODULE):
        tree = ast.parse(module.read_text(encoding="utf-8"))
        roots: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                roots.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                if node.level:
                    continue
                roots.add((node.module or "").split(".")[0])
        roots.discard("multiagentg")
        fuera = sorted(
            r for r in roots if r not in sys.stdlib_module_names | PERMITIDO_NO_ESTDLIB
        )
        assert not fuera, f"{module.name} pide lo que el module no estrena: {fuera}"


def test_el_detector_no_arrastra_pydantic_al_comparar():
    """Los eventos son dataclasses: `events.py` no importa pydantic (lo nombra, no lo usa)."""
    assert "pydantic" not in _import_roots(EVENTS_MODULE)
    assert "dataclasses" in _import_roots(EVENTS_MODULE)


# ------------------------------------------------------------------- el corte
def _import_roots(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            found.append(node.module)
    return found


def test_no_imports_of_the_vendored_tree_left():
    offenders = [
        f"{path.name}:{root}"
        for path in sorted(LOOPS_PACKAGE.glob("*.py"))
        for root in _import_roots(path)
        if root.split(".")[0] in {"openhands", "aider", "vendor", "legacy"}
    ]
    assert not offenders, "el corte sigue enlazado al vendor: " + "; ".join(offenders)


def test_importing_the_package_does_not_touch_the_vendor():
    probe = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys, multiagentg.application.loops as l; "
            "mods = {m.split('.')[0] for m in sys.modules}; "
            "print(sorted(mods & {'openhands', 'rich', 'litellm', 'aider'}), "
            "len(l.__all__), sep='|')",
        ],
        capture_output=True,
        text=True,
        check=True,
        cwd=str(REPO),
        env={
            **os.environ,
            "PYTHONPATH": os.pathsep.join([str(REPO / "src"), *sys.path]),
        },
    )
    arrastra, _, reexporta = probe.stdout.strip().partition("|")
    assert arrastra == "[]", f"el paquete arrastra: {probe.stdout.strip()}"
    assert reexporta == "11", f"la puerta reexporta {reexporta.strip()}, no 11"


def test_the_files_carry_their_provenance():
    for module in (STUCK_MODULE, THRESHOLDS_MODULE):
        head = module.read_text(encoding="utf-8").split("\n\n")[0]
        assert "componentes/openhands-sdk/" in head, (
            f"{module.name} no dice de dónde viene"
        )
        assert "MIT" in head and "NOTICES.md" in head
        assert "module    : C8" in head, f"{module.name} no dice qué module lo cortó"
    # Los nuestros firman sin componente y remiten a la atribución.
    for module in (EVENTS_MODULE, LOOPS_PACKAGE / "__init__.py"):
        head = module.read_text(encoding="utf-8").split("\n\n")[0]
        assert "nuestr" in head and "NOTICES.md" in head, module.name


def test_los_nombres_de_la_puerta_cuadran():
    import multiagentg.application.loops as paquete

    faltan = [nombre for nombre in paquete.__all__ if not hasattr(paquete, nombre)]
    assert not faltan, f"en __all__ pero no están: {faltan}"
    assert paquete.StuckDetector is StuckDetector
    assert paquete.EventLog is EventLog


def test_the_cut_can_be_repeated():
    ruff = os.environ.get("RUFF") or shutil.which("ruff")
    if not ruff:
        pytest.skip("sin ruff no se puede comprobar el corte (lo instala `uv sync`)")

    result = subprocess.run(
        [sys.executable, str(REPO / "scripts" / "tool"), "C8", "--check"],
        capture_output=True,
        text=True,
        check=False,
        cwd=str(REPO),
        env={
            **os.environ,
            "RUFF": ruff,
            "PYTHONPATH": os.pathsep.join([str(REPO / "src"), *sys.path]),
        },
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_every_line_came_from_a_reviewed_decision():
    plan_path = REPO / "analisis" / "C8.json"
    if not plan_path.is_file():
        pytest.skip("falta analisis/C8.json: ejecuta scripts/tool C8")

    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    unidades = [u for m in plan["modulos"] for u in m["unidades"]]

    assert len(unidades) == 6
    for unit in unidades:
        assert unit["veredicto"] in {"tal-cual", "adaptar", "descartar"}, unit["id"]
        assert unit["motivo"], f"{unit['id']} entró sin motivo escrito"
        assert unit["de_donde_sale"], f"{unit['id']} entró sin decir de dónde sale"
        assert unit["lineas"] > 0

    estado = json.loads((REPO / "analisis" / "C8.estado.json").read_text("utf-8"))
    assert len(estado["hechas"]) == len(unidades)


def test_the_ledger_sees_the_chip_as_done():
    module = next(c for c in modules.modules if c.id == "C8")
    assert module.layer == "application"
    assert dict(modules.statuses(REPO))[module] is modules.ChipState.HECHO
    assert modules.leftover_vendored_imports(module, REPO) == []
