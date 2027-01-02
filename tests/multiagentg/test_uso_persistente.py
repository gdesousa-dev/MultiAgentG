"""The usage history survives a restart when UsoV1 has a file to write to.

Parity row 99: the accounting lived only in memory, so restarting the
server reset every total to zero. With `ruta`, each answered call is also
appended to a small sqlite file beside the state, and a fresh instance
rebuilds its totals and its last calls from it. The monthly budget
buckets are NOT restored: a cap is a per-process brake, as it always was;
only the history persists.
"""

from datetime import UTC, datetime
from pathlib import Path

from multiagentg.application.brain_routing.transport import Usage
from multiagentg.domain.brain import Price
from multiagentg.domain.budget import Scope
from multiagentg.infrastructure.agent_server.uso_v1 import UsoV1

PRECIO = Price(input_per_million=2.0, output_per_million=4.0)
MOMENTO = datetime(2027, 1, 2, 10, 30, tzinfo=UTC)


def test_totals_and_calls_survive_a_new_instance(tmp_path: Path) -> None:
    ruta = tmp_path / "uso.db"
    uso = UsoV1(ruta=ruta)
    uso.contar(
        "local",
        "modelo",
        Usage(prompt_tokens=10, completion_tokens=5, total_tokens=15),
        PRECIO,
        ambitos=Scope(workspace="w", user="u", agent="a"),
        ahora=MOMENTO,
    )
    uso.contar_consulta("local", "modelo", dinero=0.25, ahora=MOMENTO)

    otro = UsoV1(ruta=ruta)
    assert otro.resumen() == uso.resumen()
    assert otro.totales() == uso.totales()
    assert otro.llamadas() == uso.llamadas()


def test_without_a_path_nothing_is_persisted(tmp_path: Path) -> None:
    uso = UsoV1()
    uso.contar("local", "modelo", Usage(prompt_tokens=1), None, ahora=MOMENTO)
    assert list(tmp_path.iterdir()) == []
    assert UsoV1(ruta=tmp_path / "uso.db").totales()["llamadas"] == 0


def test_a_corrupt_history_file_starts_empty(tmp_path: Path) -> None:
    ruta = tmp_path / "uso.db"
    ruta.write_bytes(b"esto no es sqlite")
    uso = UsoV1(ruta=ruta)
    assert uso.totales()["llamadas"] == 0
    # And it can record again afterwards.
    uso.contar("local", "modelo", Usage(prompt_tokens=1), None, ahora=MOMENTO)
    assert UsoV1(ruta=ruta).totales()["llamadas"] == 1


def test_the_budget_bucket_is_not_restored(tmp_path: Path) -> None:
    ruta = tmp_path / "uso.db"
    uso = UsoV1(ruta=ruta)
    uso.contar(
        "local",
        "modelo",
        Usage(prompt_tokens=10, completion_tokens=5),
        PRECIO,
        ambitos=Scope(user="u"),
        ahora=MOMENTO,
    )
    otro = UsoV1(ruta=ruta)
    assert otro._gasto == {}
    assert otro.totales()["llamadas"] == 1
