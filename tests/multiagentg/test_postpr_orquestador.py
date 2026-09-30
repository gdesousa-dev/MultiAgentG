"""Orquestador: foto base, fases, reintento x3 por lote, informe."""

from multiagentg.application.postpr import orquestador
from multiagentg.domain.postpr import Severidad


class DiffFalso:
    def __init__(self, ficheros):
        self._ficheros = ficheros
        self.pedidos = []

    def diferencias(self, base, head):
        self.pedidos.append((base, head))
        return self._ficheros


class ChecksFalso:
    """Falla 2 veces en foto-base y luego pasa: prueba el reintento."""

    def __init__(self):
        self.llamadas = []

    def ejecutar(self, nombre, comando):
        self.llamadas.append(nombre)
        if (
            nombre == "foto-base"
            and len([c for c in self.llamadas if c == "foto-base"]) < 3
        ):
            return (False, "rojo simulado")
        return (True, "verde")


class TasksFalso:
    def pendientes(self, extra):
        return ["P-012 billing"] if extra else []


def test_reintenta_tres_veces_y_luego_verde():
    informe = orquestador.ejecutar_ronda(
        DiffFalso(["src/a.py"]),
        ChecksFalso(),
        TasksFalso(),
        pr="42",
        rama="loop/post-42",
        intentos=3,
    )
    assert informe.por_fase["foto-base"] == "verde"
    assert informe.rama == "loop/post-42"


def test_agota_intentos_y_marca_no_resuelto():
    class SiempreRojo(ChecksFalso):
        def ejecutar(self, nombre, comando):
            return (False, "siempre rojo")

    informe = orquestador.ejecutar_ronda(
        DiffFalso(["src/a.py"]),
        SiempreRojo(),
        TasksFalso(),
        pr="43",
        rama="loop/post-43",
        intentos=2,
    )
    assert informe.por_fase["foto-base"] == "rojo"
    assert any(h.severidad == Severidad.BLOQUEANTE for h in informe.no_resueltos)
    assert "loop/post-43" in informe.siguiente_prompt


def test_comando_foto_a_medida_llega_al_check():
    vistos = []

    class Espia(ChecksFalso):
        def ejecutar(self, nombre, comando):
            vistos.append((nombre, comando))
            return (True, "verde")

    orquestador.ejecutar_ronda(
        DiffFalso(["src/a.py"]),
        Espia(),
        TasksFalso(),
        pr="9",
        rama="loop/post-9",
        comando_foto=["mag", "capas", "--check"],
    )
    assert vistos and vistos[0] == ("foto-base", ["mag", "capas", "--check"])


def test_pide_el_diff_entre_las_refs_que_se_le_dan():
    diff = DiffFalso(["pyproject.toml", "src/a.py"])
    orquestador.ejecutar_ronda(
        diff,
        ChecksFalso(),
        TasksFalso(),
        pr="7",
        rama="loop/post-7",
        base="release/2",
        head="feat/x",
    )
    assert diff.pedidos == [("release/2", "feat/x")]


def test_el_diff_decide_las_esquinas_y_queda_en_el_informe():
    con_manifiesto = orquestador.ejecutar_ronda(
        DiffFalso(["pyproject.toml"]),
        ChecksFalso(),
        TasksFalso(),
        pr="7",
        rama="loop/post-7",
        base="a",
        head="b",
    )
    sin_cambios = orquestador.ejecutar_ronda(
        DiffFalso([]),
        ChecksFalso(),
        TasksFalso(),
        pr="7",
        rama="loop/post-7",
        base="a",
        head="a",
    )
    assert con_manifiesto.ficheros == ("pyproject.toml",)
    assert "5-config-deps" in con_manifiesto.foto_base["esquinas"]
    assert sin_cambios.ficheros == ()
    assert "5-config-deps" not in sin_cambios.foto_base["esquinas"]


def test_nunca_pide_push_ni_main():
    vistos = []

    class Espia(ChecksFalso):
        def ejecutar(self, nombre, comando):
            vistos.append((nombre, comando))
            return (True, "verde")

    orquestador.ejecutar_ronda(
        DiffFalso(["src/a.py"]), Espia(), TasksFalso(), pr="1", rama="loop/post-1"
    )
    texto = " ".join(n for n, _c in vistos) + " ".join(" ".join(c) for _n, c in vistos)
    assert "push" not in texto and "main" not in texto
