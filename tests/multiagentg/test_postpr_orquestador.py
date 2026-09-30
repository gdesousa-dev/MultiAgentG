"""Orquestador: foto base, fases, reintento x3 por lote, informe."""

from multiagentg.application.postpr import orquestador
from multiagentg.domain.postpr import Severidad


class DiffFalso:
    def __init__(self, ficheros):
        self._ficheros = ficheros

    def diferencias(self, base, head):
        assert base and head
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
