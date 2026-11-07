"""`mag bench` de verdad (P-031): llama al modelo por HTTP y puntúa lo que contesta.

Cada test levanta un servidor falso con la API de OpenAI en 127.0.0.1 y apunta un
`brains.toml` a él. El CLI, el transporte LiteLLM y el HTTP son los del producto;
lo único falso es quien contesta. Antes del arreglo `mag bench` daba 1,0 a todo y
ni miraba el servidor: estos tests fallan si vuelve a devolver datos fijos.
"""

import json
from pathlib import Path

import pytest

from multiagentg.application.bench import get_suite
from multiagentg.presentation import cli
from tests.multiagentg.plazos import PLAZO_HOLGADO_S
from tests.multiagentg.servidor_falso import (
    Respuesta,
    ServidorFalso,
    ok,
    puerto_libre,
    segun_tarea,
)

BASURA = "No lo sé."


def _brains(
    estado: Path,
    url: str,
    *,
    nombre: str = "falso",
    modelo: str = "modelo-a",
    clave_env: str = "",
) -> None:
    (estado / "brains.toml").write_text(
        f'default_profile = "{nombre}"\n'
        f'[[profiles]]\nname = "{nombre}"\nkind = "openai_compatible"\n'
        f'base_url = "{url}"\nmodel = "{modelo}"\nband = "B"\n'
        f'api_key_env = "{clave_env}"\n'
        f'[[profiles.models]]\nid = "{modelo}"\nenabled = true\n'
        'status = "active"\norigen = "manual"\n'
        '[[profiles.models]]\nid = "modelo-b"\nenabled = true\n'
        'status = "active"\norigen = "manual"\n',
        encoding="utf-8",
    )


def _selectivo(buena):
    """Las tareas que `buena(tarea)` acepta reciben su referencia; el resto, basura."""
    por_prompt = {t.prompt: t for t in get_suite()}

    def responder(prompt: str) -> Respuesta:
        tarea = por_prompt[prompt]
        return segun_tarea(tarea) if buena(tarea) else ok(BASURA)

    return responder


def _bench(estado: Path, salida: Path, *extra: str) -> int:
    return cli.main(
        ["bench", "--state-dir", str(estado), "--output", str(salida), *extra]
    )


def _plazo_holgado(monkeypatch) -> None:
    """El ejecutor de verdad con un suelo en el plazo (P-102, `plazos.py`).

    Las comprobaciones de la suite llevan su plazo de producto (10 s,
    `checks.py`), y arrancar el intérprete aislado puede gastarlo entero en un
    equipo cargado: el programa correcto se da por colgado. Medido en CI (run
    42362066288): `edit-1`, cuya respuesta es la referencia, falló con «el código
    no terminó en 10 s» y el conteo dio 28 tareas aprobadas en vez de 29. Lo que
    se mide aquí es QUÉ devuelve el código, no que el plazo lo corte: los tests
    que miden el corte usan `EjecutorPythonLocal` tal cual
    (`test_bench_ejecucion.py`, con `CORTA`).
    """
    from multiagentg.infrastructure.ejecutor_python import EjecutorPythonLocal

    acotado = EjecutorPythonLocal.ejecutar

    def holgado(self, programa: str, plazo_s: float):
        return acotado(self, programa, max(plazo_s, PLAZO_HOLGADO_S))

    monkeypatch.setattr(EjecutorPythonLocal, "ejecutar", holgado)


def test_modelo_que_contesta_basura_no_saca_banda_s(
    tmp_path, monkeypatch, capsys
) -> None:
    """Solo opciones de siempre (--models, --output) y el estado por defecto."""
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    with ServidorFalso(responder=lambda prompt: ok(BASURA)) as srv:
        _brains(tmp_path, srv.url)
        salida = tmp_path / "bench.json"
        codigo = cli.main(["bench", "--models", "falso", "--output", str(salida)])
    out = capsys.readouterr().out
    assert codigo == 0
    assert "score=0.00" in out and "band=C" in out
    assert "band=S" not in out
    fila = json.loads(salida.read_text(encoding="utf-8"))[0]
    assert fila["band"] == "C" and fila["score"] == 0.0 and fila["source"] == "bench"
    assert fila["errors"] == 0 and fila["passed"] == 0
    assert len(srv.chats()) == 30
    assert {p.cuerpo["model"] for p in srv.chats()} == {"modelo-a"}


def test_la_puntuacion_y_la_banda_salen_de_lo_que_acierta(tmp_path, capsys) -> None:
    acierta = _selectivo(lambda t: t.category.value != "reasoning")
    with ServidorFalso(responder=acierta) as srv:
        _brains(tmp_path, srv.url)
        salida = tmp_path / "bench.json"
        codigo = _bench(tmp_path, salida, "--timeout", "20")
    out = capsys.readouterr().out
    assert codigo == 0
    assert "score=86.67" in out and "band=A" in out
    assert "tool_calling=100.00" in out and "reasoning=0.00" in out
    fila = json.loads(salida.read_text(encoding="utf-8"))[0]
    assert fila["score"] == pytest.approx(100 * 26 / 30)
    assert fila["passed"] == 26 and fila["total"] == 30 and fila["errors"] == 0
    assert fila["by_category"]["reasoning"] == 0.0
    assert len(fila["tasks"]) == 30


def test_un_modelo_que_acierta_todo_es_banda_s(tmp_path, capsys) -> None:
    with ServidorFalso(responder=_selectivo(lambda t: True)) as srv:
        _brains(tmp_path, srv.url)
        codigo = _bench(tmp_path, tmp_path / "bench.json", "--timeout", "20")
    out = capsys.readouterr().out
    assert codigo == 0
    assert "score=100.00" in out and "band=S" in out


def test_models_acepta_perfil_barra_modelo(tmp_path, capsys) -> None:
    with ServidorFalso(responder=lambda prompt: ok(BASURA)) as srv:
        _brains(tmp_path, srv.url)
        codigo = _bench(
            tmp_path,
            tmp_path / "bench.json",
            "--models",
            "falso/modelo-b",
            "--timeout",
            "20",
        )
    assert codigo == 0
    assert "falso/modelo-b: score=0.00" in capsys.readouterr().out
    assert {p.cuerpo["model"] for p in srv.chats()} == {"modelo-b"}


def test_bench_sin_brains_toml_dice_que_hacer(tmp_path, capsys) -> None:
    codigo = _bench(tmp_path, tmp_path / "bench.json")
    out = capsys.readouterr().out
    assert codigo == 1
    assert "brains.toml" in out and "mag brain connect" in out
    assert not (tmp_path / "bench.json").exists()


def test_bench_perfil_desconocido_es_error_de_uso(tmp_path, capsys) -> None:
    with ServidorFalso() as srv:
        _brains(tmp_path, srv.url)
        codigo = _bench(tmp_path, tmp_path / "bench.json", "--models", "mock-model")
    out = capsys.readouterr().out
    assert codigo == 2
    assert "mock-model" in out and "falso" in out
    assert srv.chats() == []


def test_modelo_fuera_del_perfil_es_error_de_uso(tmp_path, capsys) -> None:
    with ServidorFalso() as srv:
        _brains(tmp_path, srv.url)
        codigo = _bench(tmp_path, tmp_path / "bench.json", "--models", "falso/otro")
    assert codigo == 2
    assert "otro" in capsys.readouterr().out
    assert srv.chats() == []


def test_servidor_apagado_no_es_una_medicion(tmp_path, capsys) -> None:
    _brains(tmp_path, f"http://127.0.0.1:{puerto_libre()}/v1")
    salida = tmp_path / "bench.json"
    codigo = _bench(tmp_path, salida, "--timeout", "5")
    out = capsys.readouterr().out
    assert codigo == 1
    assert "no medido" in out and "band=" not in out
    fila = json.loads(salida.read_text(encoding="utf-8"))[0]
    assert fila["band"] == "unmeasured" and fila["score"] is None
    assert fila["source"] == "unmeasured" and fila["errors"] == 30


def test_sin_la_clave_no_se_gastan_peticiones(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.delenv("MAG_PRUEBA_BENCH_CLAVE", raising=False)
    with ServidorFalso() as srv:
        _brains(tmp_path, srv.url, clave_env="MAG_PRUEBA_BENCH_CLAVE")
        codigo = _bench(tmp_path, tmp_path / "bench.json")
    out = capsys.readouterr().out
    assert codigo == 1
    assert "MAG_PRUEBA_BENCH_CLAVE" in out and "no medido" in out
    assert srv.peticiones == []


def test_la_clave_viaja_y_una_mala_no_puntua(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setenv("MAG_PRUEBA_BENCH_CLAVE", "clave-mala")
    with ServidorFalso(clave="clave-buena") as srv:
        _brains(tmp_path, srv.url, clave_env="MAG_PRUEBA_BENCH_CLAVE")
        codigo = _bench(tmp_path, tmp_path / "bench.json", "--timeout", "20")
    out = capsys.readouterr().out
    assert codigo == 1
    assert "no medido" in out
    assert "clave-mala" not in out
    assert {p.autorizacion for p in srv.chats()} == {"Bearer clave-mala"}


def _add_que_devuelve_cero(prompt: str) -> Respuesta:
    """Aciertan todas salvo `instr-1`, que trae una `add` con la forma pedida
    (sin `+`) pero que devuelve 0: pasa la comprobación de forma y no la de
    comportamiento."""
    tarea = {t.prompt: t for t in get_suite()}[prompt]
    if tarea.id == "instr-1":
        return ok("def add(a, b):\n    return 0")
    return segun_tarea(tarea)


def test_sin_ejecutar_codigo_no_se_lanza_nada_del_modelo(
    tmp_path, monkeypatch, capsys
) -> None:
    """Ejecutar código del modelo tiene impacto en seguridad (CLAUDE.md §6): sin
    `--ejecutar-codigo` no corre nada suyo y `instr-1` mide solo la forma."""
    from multiagentg.infrastructure.ejecutor_python import EjecutorPythonLocal

    def prohibido(self, programa, plazo_s):
        raise AssertionError("se ejecutó código del modelo sin --ejecutar-codigo")

    monkeypatch.setattr(EjecutorPythonLocal, "ejecutar", prohibido)
    with ServidorFalso(responder=_add_que_devuelve_cero) as srv:
        _brains(tmp_path, srv.url)
        salida = tmp_path / "bench.json"
        codigo = _bench(tmp_path, salida, "--timeout", "20")
    assert codigo == 0, capsys.readouterr().out
    fila = json.loads(salida.read_text(encoding="utf-8"))[0]
    assert fila["passed"] == 30


def test_con_ejecutar_codigo_se_comprueba_lo_que_hace(
    tmp_path, monkeypatch, capsys
) -> None:
    _plazo_holgado(monkeypatch)
    with ServidorFalso(responder=_add_que_devuelve_cero) as srv:
        _brains(tmp_path, srv.url)
        salida = tmp_path / "bench.json"
        codigo = _bench(tmp_path, salida, "--timeout", "20", "--ejecutar-codigo")
    assert codigo == 0, capsys.readouterr().out
    fila = json.loads(salida.read_text(encoding="utf-8"))[0]
    assert fila["passed"] == 29
    fallida = [t for t in fila["tasks"] if not t["passed"]]
    assert [t["id"] for t in fallida] == ["instr-1"]


def _edit3_que_devuelve(expresion: str):
    """Aciertan todas salvo `edit-3`, cuya `foo()` devuelve `expresion` en vez de 3."""
    por_prompt = {t.prompt: t for t in get_suite()}

    def responder(prompt: str) -> Respuesta:
        tarea = por_prompt[prompt]
        if tarea.id == "edit-3":
            return ok(
                tarea.reference.replace("    return 3\n", f"    return {expresion}\n")
            )
        return segun_tarea(tarea)

    return responder


def _fallidas(salida: Path) -> list[str]:
    fila = json.loads(salida.read_text(encoding="utf-8"))[0]
    return [t["id"] for t in fila["tasks"] if not t["passed"]]


@pytest.mark.parametrize("ejecutar", [False, True], ids=["sin-ejecutar", "ejecutando"])
def test_una_edicion_con_aritmetica_pasa_y_con_otro_valor_falla(
    ejecutar, tmp_path, monkeypatch, capsys
) -> None:
    """P-082: `return 1 + 2` es una `foo()` que devuelve 3 y `return 4` no, con y
    sin `--ejecutar-codigo`; sin la opción, además, no se lanza ningún proceso."""
    from multiagentg.infrastructure.ejecutor_python import EjecutorPythonLocal

    if not ejecutar:

        def prohibido(self, programa, plazo_s):
            raise AssertionError("se ejecutó código del modelo sin --ejecutar-codigo")

        monkeypatch.setattr(EjecutorPythonLocal, "ejecutar", prohibido)
    else:
        # El plazo de producto (10 s) no debe decidir aquí: se mide lo que
        # devuelve `foo()`, no que el plazo corte (P-102).
        _plazo_holgado(monkeypatch)
    extra = ("--ejecutar-codigo",) if ejecutar else ()
    for expresion, fallidas in (("1 + 2", []), ("4", ["edit-3"])):
        with ServidorFalso(responder=_edit3_que_devuelve(expresion)) as srv:
            _brains(tmp_path, srv.url)
            salida = tmp_path / "bench.json"
            codigo = _bench(tmp_path, salida, "--timeout", "20", *extra)
        assert codigo == 0, capsys.readouterr().out
        assert _fallidas(salida) == fallidas, expresion
