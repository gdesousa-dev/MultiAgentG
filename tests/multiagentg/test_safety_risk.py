"""module C6: riesgo ordenable y políticas de confirmación.

El agente local decide antes de tocar. La decisión tiene dos mitades y aquí
están las dos: una escala (`SecurityRisk`: LOW < MEDIUM < HIGH, con UNKNOWN
fuera del orden porque «no lo sé» no es un grado de riesgo) y unas políticas
(`AlwaysConfirm`, `NeverConfirm`, `ConfirmRisky`) que devuelven un `bool` sin
tocar nada. Es dominio puro: no abre ficheros, no habla con el modelo y no
pinta en la terminal — el color que traía el componente (`rich`) se quedó fuera.

Lo que se prueba es el comportamiento, no el componente: el orden, la reflexividad
del umbral, lo conservador con UNKNOWN y el hecho de que preguntar no cambie
nada. Al final, como en cada module, los tests del corte: sin vendor, con
procedencia, repetible, decidido línea a línea y visto por el registro.
"""

import ast
import inspect
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

from multiagentg.domain.risk import (
    AlwaysConfirm,
    ConfirmationPolicyBase,
    ConfirmRisky,
    NeverConfirm,
    SecurityRisk,
)
from multiagentg.tooling import modules

REPO = Path(__file__).resolve().parents[2]
RISK_PACKAGE = REPO / "src" / "multiagentg" / "domain" / "risk"
RISK_MODULE = RISK_PACKAGE / "risk.py"
POLICY_MODULE = RISK_PACKAGE / "policy.py"

#: Lo que el corte puede pedir sin estrenar nada: la estándar y lo que ya es
#: dependencia del proyecto (`domain/models.py` ya usa `pydantic`).
PERMITIDO_NO_ESTDLIB = {"pydantic"}


# ------------------------------------------------------------------- el orden
def test_la_escala_ordena_como_se_espera():
    """LOW < MEDIUM < HIGH, y `max()` funciona sin diccionario auxiliar."""
    assert SecurityRisk.LOW < SecurityRisk.MEDIUM < SecurityRisk.HIGH
    assert SecurityRisk.HIGH > SecurityRisk.MEDIUM > SecurityRisk.LOW
    assert max([SecurityRisk.LOW, SecurityRisk.HIGH, SecurityRisk.MEDIUM]) is (
        SecurityRisk.HIGH
    )
    assert sorted([SecurityRisk.HIGH, SecurityRisk.LOW]) == [
        SecurityRisk.LOW,
        SecurityRisk.HIGH,
    ]


def test_ordenar_no_es_ordenar_por_alfabeto():
    """Si el orden saliera del `str` mixin, HIGH < LOW: la comparación propia lo evita."""
    assert SecurityRisk.HIGH > SecurityRisk.LOW
    assert str(SecurityRisk.HIGH.value) < str(SecurityRisk.LOW.value)


def test_reflexivo_por_defecto_un_nivel_se_considera_al_riesgo_de_si_mismo():
    """Es lo que hace que un umbral HIGH también pregunte por HIGH."""
    for nivel in (SecurityRisk.LOW, SecurityRisk.MEDIUM, SecurityRisk.HIGH):
        assert nivel.is_riskier(nivel) is True
        assert nivel.is_riskier(nivel, reflexive=False) is False


def test_unknown_no_es_un_grado_de_riesgo():
    """Comparar UNKNOWN es un error del programa, no un «sí» o un «no»."""
    for otro in SecurityRisk:
        with pytest.raises(ValueError):
            assert SecurityRisk.UNKNOWN.is_riskier(otro)
        with pytest.raises(ValueError):
            assert otro.is_riskier(SecurityRisk.UNKNOWN)
        # Las cuatro comparaciones de orden, por los dos lados: el componente las
        # definió todas y las cuatro tienen que rechazar UNKNOWN.
        with pytest.raises(ValueError):
            assert otro < SecurityRisk.UNKNOWN
        with pytest.raises(ValueError):
            assert otro > SecurityRisk.UNKNOWN
        with pytest.raises(ValueError):
            assert otro <= SecurityRisk.UNKNOWN
        with pytest.raises(ValueError):
            assert otro >= SecurityRisk.UNKNOWN


def test_comparar_con_texto_no_decide_el_domino():
    """`NotImplemented` deja decidir a Python, y con `str` gana la cadena.

    No es un defecto del corte (es lo que hace el componente), pero queda escrito:
    los riesgos se comparan entre niveles, no con texto. La comparación
    alfabética que parece (`"A" < "HIGH"`) no dice nada del riesgo.
    """
    assert (SecurityRisk.HIGH > "A") is True
    assert (SecurityRisk.HIGH < "ZZZ") is True


def test_nombre_valor_y_descripcion():
    """La cadena es el nombre (serializable), y cada nivel dice qué significa."""
    assert str(SecurityRisk.MEDIUM) == "MEDIUM"
    assert SecurityRisk.MEDIUM.value == "MEDIUM"
    assert SecurityRisk("HIGH") is SecurityRisk.HIGH
    assert "Moderate" in SecurityRisk.MEDIUM.description
    assert "could not be determined" in SecurityRisk.UNKNOWN.description


# ------------------------------------------------------------------ las políticas
def test_siempre_y_nunca_no_miran_el_riesgo():
    """Las dos políticas triviales: responden igual para todos los niveles."""
    for nivel in SecurityRisk:
        assert AlwaysConfirm().should_confirm(nivel) is True
        assert NeverConfirm().should_confirm(nivel) is False


def test_el_umbral_es_reflejo():
    """Con umbral HIGH, HIGH pregunta; MEDIUM no. Con umbral MEDIUM, MEDIUM pregunta."""
    assert ConfirmRisky().should_confirm(SecurityRisk.HIGH) is True
    assert ConfirmRisky().should_confirm(SecurityRisk.MEDIUM) is False
    assert (
        ConfirmRisky(threshold=SecurityRisk.MEDIUM).should_confirm(SecurityRisk.MEDIUM)
        is True
    )
    assert (
        ConfirmRisky(threshold=SecurityRisk.MEDIUM).should_confirm(SecurityRisk.LOW)
        is False
    )
    assert (
        ConfirmRisky(threshold=SecurityRisk.LOW).should_confirm(SecurityRisk.LOW)
        is True
    )


def test_unknown_es_conservador_por_defecto():
    """Sin saber el riesgo se pregunta; y `should_confirm()` sin argumento es UNKNOWN."""
    assert ConfirmRisky().should_confirm(SecurityRisk.UNKNOWN) is True
    assert ConfirmRisky().should_confirm() is True
    assert ConfirmRisky(confirm_unknown=False).should_confirm() is False


def test_el_umbral_no_puede_ser_unknown():
    """Un umbral desconocido no decide nada: se rechaza al construir, no al preguntar."""
    with pytest.raises(ValidationError):
        ConfirmRisky(threshold=SecurityRisk.UNKNOWN)


def test_preguntar_no_toca_nada():
    """`should_confirm` es una consulta: el objeto sale igual de lo que entró."""
    politica = ConfirmRisky(threshold=SecurityRisk.MEDIUM, confirm_unknown=True)
    antes = politica.model_dump()
    for _ in range(3):
        for nivel in SecurityRisk:
            politica.should_confirm(nivel)
    assert politica.model_dump() == antes
    assert politica.should_confirm(SecurityRisk.HIGH) is True


def test_la_base_es_un_contrato_no_un_valor():
    """La base fija la firma y no es una política utilizable.

    Que `ConfirmationPolicyBase()` reviente lo garantiza `ABCMeta` en tiempo de
    ejecución, pero escribir esa llamada aquí es el error que el comprobador de
    tipos señala —con razón—, y este repo no admite suprimir el aviso (lo vigila
    un gate que busca la supresión en cualquier `.py`, comentarios incluidos: así
    que ni nombrarla se puede). Se comprueba la causa, que es más fuerte que el
    síntoma: la marca de abstracción, y que un hijo sin el método sigue abstracto.
    """
    assert inspect.isabstract(ConfirmationPolicyBase)

    class SinMetodo(ConfirmationPolicyBase):
        pass

    assert inspect.isabstract(SinMetodo)
    assert "should_confirm" in SinMetodo.__abstractmethods__

    for politica in (AlwaysConfirm(), NeverConfirm(), ConfirmRisky()):
        assert isinstance(politica, ConfirmationPolicyBase)
        assert callable(politica.should_confirm)


# ------------------------------------------------------------------ las manos
def test_rich_no_entra_en_el_dominio():
    """El componente coloreaba aquí; la capa de dominio no pinta, ni sabe de terminales."""
    for module in (RISK_MODULE, POLICY_MODULE):
        assert "rich" not in module.read_text(encoding="utf-8"), module.name


def test_el_corte_no_estrena_dependencias():
    """Solo la estándar y `pydantic`, que ya es del proyecto."""
    for module in (RISK_MODULE, POLICY_MODULE):
        tree = ast.parse(module.read_text(encoding="utf-8"))
        roots: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                roots.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                if node.level:
                    continue  # relativo: nuestro, ni sistema ni terceros
                roots.add((node.module or "").split(".")[0])
        # `multiagentg` no es una dependencia: policy.py importa a su propio
        # paquete por ruta absoluta (así se hace en el repo, sin anotaciones
        # perezosas de por medio).
        roots.discard("multiagentg")
        fuera = sorted(
            r for r in roots if r not in sys.stdlib_module_names | PERMITIDO_NO_ESTDLIB
        )
        assert not fuera, f"{module.name} pide lo que el module no estrena: {fuera}"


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
    """Si queda un `openhands` en el corte, esto no es una copia adaptada."""
    offenders = [
        f"{path.name}:{root}"
        for path in sorted(RISK_PACKAGE.glob("*.py"))
        for root in _import_roots(path)
        if root.split(".")[0] in {"openhands", "aider", "vendor", "legacy"}
    ]
    assert not offenders, "el corte sigue enlazado al vendor: " + "; ".join(offenders)


def test_importing_the_package_does_not_touch_the_vendor():
    """Copiar unas reglas no es copiar el proyecto: ni `openhands` ni `rich` se cargan."""
    probe = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys, multiagentg.domain.risk as r; "
            "mods = {m.split('.')[0] for m in sys.modules}; "
            "print(sorted(mods & {'openhands', 'rich', 'aider'}), "
            "len(r.__all__), sep='|')",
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
    assert reexporta == "5", f"la puerta reexporta {reexporta.strip()}, no 5"


def test_the_files_carry_their_provenance():
    """Copiar sin decir de dónde es copiar mal, aunque la licencia lo permita."""
    for module in (RISK_MODULE, POLICY_MODULE):
        head = module.read_text(encoding="utf-8").split("\n\n")[0]
        assert "componentes/openhands-sdk/" in head, (
            f"{module.name} no dice de dónde viene"
        )
        assert "MIT" in head and "NOTICES.md" in head
        assert "module    : C6" in head, f"{module.name} no dice qué module lo cortó"
    # La puerta es nuestra: firma sin componente y remite a los dos módulos cortados.
    door = (RISK_PACKAGE / "__init__.py").read_text(encoding="utf-8").split("\n\n")[0]
    assert "nuestra" in door and "NOTICES.md" in door


def test_los_nombres_de_la_puerta_cuadran():
    """El paquete no esconde nada: `__all__` y lo que hay dentro son lo mismo."""
    import multiagentg.domain.risk as paquete

    faltan = [nombre for nombre in paquete.__all__ if not hasattr(paquete, nombre)]
    assert not faltan, f"en __all__ pero no están: {faltan}"
    assert paquete.SecurityRisk is SecurityRisk
    assert paquete.AlwaysConfirm is AlwaysConfirm
    assert paquete.NeverConfirm is NeverConfirm
    assert paquete.ConfirmRisky is ConfirmRisky
    assert paquete.ConfirmationPolicyBase is ConfirmationPolicyBase


def test_the_cut_can_be_repeated():
    """El corte es un procedimiento: el disco tiene que coincidir con el plan."""
    ruff = os.environ.get("RUFF") or shutil.which("ruff")
    if not ruff:
        pytest.skip("sin ruff no se puede comprobar el corte (lo instala `uv sync`)")

    result = subprocess.run(
        [sys.executable, str(REPO / "scripts" / "tool"), "C6", "--check"],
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
    """Ninguna línea entra sin decisión escrita: 7 unidades, cada una con la suya."""
    plan_path = REPO / "analisis" / "C6.json"
    if not plan_path.is_file():
        pytest.skip("falta analisis/C6.json: ejecuta scripts/tool C6")

    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    unidades = [u for m in plan["modulos"] for u in m["unidades"]]

    assert len(unidades) == 7
    for unit in unidades:
        assert unit["veredicto"] in {"tal-cual", "adaptar", "descartar"}, unit["id"]
        assert unit["motivo"], f"{unit['id']} entró sin motivo escrito"
        assert unit["de_donde_sale"], f"{unit['id']} entró sin decir de dónde sale"
        assert unit["lineas"] > 0

    estado = json.loads((REPO / "analisis" / "C6.estado.json").read_text("utf-8"))
    assert len(estado["hechas"]) == len(unidades)


def test_the_ledger_sees_the_chip_as_done():
    """Cierre del bucle: el registro mira el disco, no lo que diga un documento."""
    module = next(c for c in modules.modules if c.id == "C6")
    assert dict(modules.statuses(REPO))[module] is modules.ChipState.HECHO
    assert modules.leftover_vendored_imports(module, REPO) == []
