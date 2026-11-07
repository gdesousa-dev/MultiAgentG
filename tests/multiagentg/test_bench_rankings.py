"""P-065: the result of `mag bench` feeds the model ladder, end to end.

The bench measures a model against a fake server with the product's own
transport, the measurement is filed in `model_rankings` with `source="bench"`,
and `mag ladder` shows that band instead of the one `brains.toml` declares. The
owner's rule is checked too: a manual band is never overwritten in silence — the
origin, the date and the bench version of the band in force are visible, and a
stale, absent or foreign measurement falls back to `brains.toml` with the reason
said out loud.
"""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from multiagentg.application.bench import get_suite
from multiagentg.application.ladder.vigencia import BENCH_VERSION
from multiagentg.infrastructure.store.rankings_sqlite import RankingsSqlite
from multiagentg.presentation import cli
from tests.multiagentg.servidor_falso import Respuesta, ServidorFalso, ok, segun_tarea

BASURA = "No lo sé."

#: The columns of `mag ladder`, in order, as (name, width). The width does not
#: include the space that separates it from the next column; the last one, the
#: reason, is not padded because it can be long.
_COLUMNAS = (
    ("model", 26),
    ("band", 12),
    ("score", 7),
    ("source", 8),
    ("measured", 17),
    ("bench", 6),
    ("why", None),
)


def _campo(linea: str, nombre: str) -> str:
    """One column of a row of the ladder, by name."""
    inicio = 0
    for campo, ancho in _COLUMNAS:
        if campo == nombre:
            if ancho is None:
                return linea[inicio:].strip()
            return linea[inicio : inicio + ancho].strip()
        inicio += (ancho or 0) + 1
    raise AssertionError(f"no hay columna {nombre}")


def _brains(estado: Path, url: str, *, nombre: str = "falso", banda: str = "B") -> None:
    """A `brains.toml` whose manual band `banda` is what rules without a measurement."""
    (estado / "brains.toml").write_text(
        f'default_profile = "{nombre}"\n'
        f'[[profiles]]\nname = "{nombre}"\nkind = "openai_compatible"\n'
        f'base_url = "{url}"\nmodel = "modelo-a"\nband = "{banda}"\n'
        f'api_key_env = ""\n'
        f'[[profiles.models]]\nid = "modelo-a"\nenabled = true\n'
        'status = "active"\norigen = "manual"\n',
        encoding="utf-8",
    )


def _selectivo(buena):
    """The tasks `buena(tarea)` accepts get their reference; the rest get garbage."""
    por_prompt = {t.prompt: t for t in get_suite()}

    def responder(prompt: str) -> Respuesta:
        tarea = por_prompt[prompt]
        return segun_tarea(tarea) if buena(tarea) else ok(BASURA)

    return responder


def _bench(estado: Path, salida: Path, *extra: str) -> int:
    return cli.main(
        ["bench", "--state-dir", str(estado), "--output", str(salida), *extra]
    )


def _ladder(estado: Path, capsys, *extra: str) -> list[str]:
    """The rows `mag ladder` prints (the header and the trailing notes are dropped).

    The header is looked for instead of assumed at a fixed line: the captured
    output carries whatever the previous command wrote.
    """
    codigo = cli.main(["ladder", "--state-dir", str(estado), *extra])
    assert codigo == 0
    lineas = capsys.readouterr().out.splitlines()
    inicio = next(i for i, linea in enumerate(lineas) if linea.startswith("Model"))
    return [
        linea
        for linea in lineas[inicio + 2 :]
        if linea.strip() and not linea.startswith(("(ningún", "Una medición", "Aviso:"))
    ]


def _fila(filas: list[str], ref: str) -> str:
    """The row of one model reference."""
    for linea in filas:
        if linea.startswith(ref):
            return linea
    raise AssertionError(f"{ref} no aparece en la escalera: {filas}")


# --------------------------------------------------------- the verification of P-065
def test_medir_aplicar_y_ver_la_banda_medida_en_la_escalera(tmp_path, capsys) -> None:
    """What P-065 asks for: measure against the fake server and find the measured
    band in the ladder, with its origin, its date and the bench version."""
    estado = tmp_path / "estado"
    estado.mkdir()
    salida = tmp_path / "bench.json"
    with ServidorFalso(responder=_selectivo(lambda t: True)) as srv:
        _brains(estado, srv.url, banda="B")
        codigo = _bench(estado, salida, "--timeout", "20")
    assert codigo == 0, capsys.readouterr().out
    assert "band=S" in capsys.readouterr().out

    linea = _fila(_ladder(estado, capsys), "falso/modelo-a")
    assert _campo(linea, "band") == "S", linea
    assert _campo(linea, "source") == "bench"
    assert _campo(linea, "bench") == BENCH_VERSION
    assert _campo(linea, "why") == ""


def test_la_fila_guardada_es_la_que_se_ensena(tmp_path, capsys) -> None:
    """The row the bench writes carries band, score on the 0-100 scale, the date
    and `source="bench"`, and the ladder shows that same row."""
    estado = tmp_path / "estado"
    estado.mkdir()
    acierta = _selectivo(lambda t: t.category.value != "reasoning")
    with ServidorFalso(responder=acierta) as srv:
        _brains(estado, srv.url)
        assert _bench(estado, tmp_path / "bench.json", "--timeout", "20") == 0
    [guardada] = RankingsSqlite(estado / "mag.db").todas()
    assert guardada.model_ref == "falso/modelo-a"
    assert guardada.band.value == "A" and guardada.source == "bench"
    assert guardada.score == pytest.approx(100 * 26 / 30)
    assert guardada.measured_at is not None

    linea = _fila(_ladder(estado, capsys), "falso/modelo-a")
    assert _campo(linea, "band") == "A"
    assert _campo(linea, "score") == f"{guardada.score:.1f}"
    fecha = datetime.fromtimestamp(guardada.measured_at / 1000, tz=UTC).strftime(
        "%Y-%m-%d %H:%M"
    )
    assert _campo(linea, "measured") == fecha


def test_sin_medicion_manda_la_banda_manual_y_se_dice_por_que(tmp_path, capsys) -> None:
    """With no row in `model_rankings` the band of `brains.toml` rules and the
    ladder says why it fell back to it."""
    estado = tmp_path / "estado"
    estado.mkdir()
    with ServidorFalso():
        _brains(estado, "http://127.0.0.1:1/v1", banda="A")
    linea = _fila(_ladder(estado, capsys), "falso/modelo-a")
    assert _campo(linea, "band") == "A"
    assert _campo(linea, "source") == "manual"
    assert _campo(linea, "bench") == "-"
    assert _campo(linea, "why") == "no bench measurement for this model"
    assert RankingsSqlite(estado / "mag.db").todas() == []


def test_un_fallo_de_medicion_no_borra_la_configuracion_manual(
    tmp_path, capsys
) -> None:
    """When no task got an answer there is nothing to file: the manual band rules
    and the reason says so."""
    from tests.multiagentg.servidor_falso import puerto_libre

    estado = tmp_path / "estado"
    estado.mkdir()
    _brains(estado, f"http://127.0.0.1:{puerto_libre()}/v1", banda="A")
    assert _bench(estado, tmp_path / "bench.json", "--timeout", "5") == 1
    assert "no medido" in capsys.readouterr().out
    assert RankingsSqlite(estado / "mag.db").todas() == []
    linea = _fila(_ladder(estado, capsys), "falso/modelo-a")
    assert _campo(linea, "band") == "A" and _campo(linea, "source") == "manual"


def test_una_base_ilegible_no_tumba_la_escalera(tmp_path, capsys) -> None:
    """The record of measurements is an aid, not a requirement: when it cannot be
    read the ladder warns and shows the band of `brains.toml`."""
    estado = tmp_path / "estado"
    estado.mkdir()
    with ServidorFalso():
        _brains(estado, "http://127.0.0.1:1/v1", banda="A")
    (estado / "mag.db").write_bytes(b"esto no es una base de datos sqlite")
    codigo = cli.main(["ladder", "--state-dir", str(estado)])
    assert codigo == 0
    salida = capsys.readouterr().out
    assert "no se pudo leer" in salida
    linea = _fila(
        [linea for linea in salida.splitlines() if linea.startswith("falso/modelo-a")],
        "falso/modelo-a",
    )
    assert _campo(linea, "band") == "A" and _campo(linea, "source") == "manual"
