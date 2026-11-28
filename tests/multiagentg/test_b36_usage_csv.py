"""Usage by day, model and person, and the CSV of 7, 30 and 90 days (B-36).

The deep audit's row said the product had OK usage reporting, and most of it
was true: counters by profile and by model, money where a price is declared, no
third party in the path. What it did not have was a date and a person per call:
`UsoV1` counted calls, tokens and money but kept neither when each call was
answered nor who its money belonged to, so `mag stats --dias` refused the range
and there was no CSV at all.

The instant and the identities were already inside the accounting —`contar`
receives `ahora` for the budget month (B-34) and `ambitos` for the very same
money's level—, so the accounting now keeps them in the call registry it
already had (`Llamada`) and the report reads the day, the person and the model
from that one registry. There is no second accumulator and no second reader.

What is checked here:

- **the accounting publishes the instant and the identities it receives**, and
  leaves them empty when nobody gave them (a warming, a search query): an
  identity is not invented for a call that declared none, and a call with no
  instant has no day instead of being moved to today;
- **the registry is the only reader of the day and the person**: `perfiles` and
  `totales` keep being the accumulators the server publishes, and every
  by-day / by-person / by-model row sums the registry, so nothing is counted
  twice;
- **the CSV is local**: it is generated with the standard library from the
  payload already read, its text goes through `domain.secretos.hallazgos`
  before a byte is written, and producing it opens no socket;
- **the range is honest**: 7, 30 and 90 days are the three the audit names, any
  other value is refused, and the rows of a call with no instant are left out
  and counted instead of being placed in a day.

The seeded accounting comes from a FAKE provider —a `ServidorFalso` that
reports usage over a real socket, exactly like any compatible provider— and the
CLI half is fed by a fake transport that answers what the route publishes. Only
who answers is fake; no provider is contacted and no real token exists.
"""

import io
import json
import socket
from datetime import UTC, datetime, timedelta
from typing import cast

import pytest
from fastapi.testclient import TestClient

from multiagentg.application.brain_routing.transport import Usage
from multiagentg.domain.budget import AGENT_NONE, USER, Scope
from multiagentg.infrastructure.agent_server.agent_server import create_app
from multiagentg.infrastructure.agent_server.uso_v1 import UsoV1
from multiagentg.presentation import cli
from tests.multiagentg.servidor_falso import Respuesta, ServidorFalso

HEADERS = {"Authorization": "Bearer t", "host": "127.0.0.1"}
_TURNO = {"messages": [{"role": "user", "content": "hola"}]}

#: The instant the "now" of the reports is pinned to, so a range is a question
#: with a known answer and the days do not drift with the clock of the machine.
AHORA = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)


def _hace(horas: int, dias: int) -> str:
    """The published instant of a call answered that long ago, in UTC."""
    return (AHORA - timedelta(days=dias, hours=horas)).isoformat()


def _contabilidad() -> dict[str, object]:
    """What GET /api/uso/v1 publishes with five answers over `/v1`.

    Three carry an instant and identities; one is old; one has neither an
    instant nor identities, which is what a call counted before B-36 looks
    like. The accumulators are the published ones and are NOT recalculated by
    the report.
    """
    return {
        "tope": 100,
        "perfiles": {
            "local": {
                "llamadas": 2,
                "tokens": {
                    "prompt_tokens": 1010,
                    "completion_tokens": 204,
                    "total_tokens": 1200,
                },
                "dinero": 0.002,
                "llamadas_con_precio": 1,
                "ultimo_modelo": "m-local",
            },
            "remoto": {
                "llamadas": 2,
                "tokens": {
                    "prompt_tokens": 57,
                    "completion_tokens": 13,
                    "total_tokens": 70,
                },
                "dinero": 0.501,
                "llamadas_con_precio": 2,
                "ultimo_modelo": "m-remoto",
            },
            "antiguo": {
                "llamadas": 1,
                "tokens": {},
                "dinero": None,
                "llamadas_con_precio": 0,
                "ultimo_modelo": "m-sin-fecha",
            },
        },
        "llamadas": [
            {
                "perfil": "local",
                "modelo": "m-local",
                "tokens": {
                    "prompt_tokens": 1000,
                    "completion_tokens": 200,
                    "total_tokens": 1200,
                },
                "dinero": 0.002,
                "momento": _hace(1, 1),
                "persona": USER,
                "agente": "opencode",
            },
            {
                "perfil": "local",
                "modelo": "m-local",
                "tokens": {"prompt_tokens": 10, "completion_tokens": 4},
                "dinero": None,
                "momento": _hace(2, 1),
                "persona": USER,
                "agente": "opencode",
            },
            {
                "perfil": "remoto",
                "modelo": "m-remoto",
                "tokens": {
                    "prompt_tokens": 50,
                    "completion_tokens": 5,
                    "total_tokens": 55,
                },
                "dinero": 0.001,
                "momento": _hace(3, 10),
                "persona": USER,
                "agente": "claude",
            },
            {
                "perfil": "remoto",
                "modelo": "m-remoto",
                "tokens": {
                    "prompt_tokens": 7,
                    "completion_tokens": 8,
                    "total_tokens": 15,
                },
                "dinero": 0.5,
                "momento": _hace(0, 40),
                "persona": USER,
                "agente": "claude",
            },
            {
                "perfil": "antiguo",
                "modelo": "m-sin-fecha",
                "tokens": {},
                "dinero": None,
                "momento": None,
                "persona": "",
                "agente": "",
            },
        ],
        "totales": {
            "llamadas": 5,
            "tokens": {
                "prompt_tokens": 1067,
                "completion_tokens": 217,
                "total_tokens": 1270,
            },
            "dinero": 0.503,
            "llamadas_con_precio": 3,
        },
    }


def _lectura(contabilidad: dict[str, object] | None = None):
    """A fake transport: it answers what the route answers, and nothing else."""
    datos = _contabilidad() if contabilidad is None else contabilidad

    def leer() -> dict:
        return json.loads(json.dumps(datos))

    return leer


def _argumentos(*extra: str):
    return cli.build_parser().parse_args(["stats", *extra])


def _correr(
    *extra: str, lectura=None, ahora: datetime | None = AHORA
) -> tuple[int, str]:
    """`mag stats` against a fake transport, with its output as text."""
    salida = io.StringIO()
    codigo = cli._run_stats(
        _argumentos(*extra), salida, lectura=lectura or _lectura(), ahora=ahora
    )
    return codigo, salida.getvalue()


def _csv(*extra: str, lectura=None, ahora: datetime | None = AHORA) -> str:
    """The CSV written to stdout (`--csv -`), with the report's exit code 0."""
    codigo, salida = _correr("--csv", "-", *extra, lectura=lectura, ahora=ahora)
    assert codigo == 0
    return salida


def _filas(texto: str) -> list[list[str]]:
    """The CSV rows as a browser or a spreadsheet reads them: header plus rows."""
    import csv as csv_real

    return list(csv_real.reader(io.StringIO(texto, newline="")))


# --- What the accounting records per call -------------------------------------


def test_la_llamada_guardada_lleva_su_instante_y_sus_identidades():
    """`contar` already received the instant and the scopes: now they are kept.

    `ahora` is what the budget month is decided with (B-34) and `ambitos` is
    where that same money is attributed, so a call answered at a known instant
    with known identities publishes them: the day of a row is read from here
    and not invented by anybody.
    """
    uso = UsoV1()
    momento = datetime(2026, 11, 28, 9, 30, tzinfo=UTC)
    ambitos = Scope(workspace="D:/repo", user=USER, agent="opencode")
    uso.contar(
        "local",
        "m-local",
        Usage(prompt_tokens=100, completion_tokens=20, total_tokens=120),
        None,
        ambitos=ambitos,
        ahora=momento,
    )

    guardada = uso.llamadas()[0]
    assert guardada["momento"] == momento.isoformat()
    assert guardada["persona"] == USER
    assert guardada["agente"] == "opencode"


def test_una_llamada_sin_identidad_no_recibe_una_inventada():
    """A warming or a query declares no identity: the row says so, empty.

    `contar_consulta` (a search query, B-41) is counted without scopes: it
    spends money of nobody, so its row carries no identity rather than one
    nobody wrote.
    """
    uso = UsoV1()
    uso.contar_consulta("websearch", "m-busqueda", 0.01, ahora=AHORA)

    guardada = uso.llamadas()[0]
    assert guardada["momento"] == AHORA.isoformat()
    assert guardada["persona"] == ""
    assert guardada["agente"] == ""


def test_la_ruta_publica_lo_que_la_contabilidad_guardo(tmp_path, monkeypatch):
    """End to end against a fake provider: the route leaves the fields in place.

    The one thing fake here is who answers: a server on a socket that speaks
    the chat-completions API and reports usage. What is checked is that a real
    `/v1` call publishes, beside its tokens and money, the instant it was
    answered at and the identities its money is attributed to.
    """
    with ServidorFalso(
        responder=lambda prompt: Respuesta(
            uso={
                "prompt_tokens": 1200,
                "completion_tokens": 300,
                "total_tokens": 1500,
            }
        )
    ) as servidor:
        monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
        monkeypatch.delenv("MAG_V1_MAX_LLAMADAS", raising=False)
        (tmp_path / "brains.toml").write_text(
            'default_profile = "local"\n'
            '[[profiles]]\nname = "local"\nkind = "local"\n'
            f'base_url = "{servidor.url}"\nmodel = "m-local"\n'
            'band = "A"\napi_key_env = ""\n',
            encoding="utf-8",
        )
        cliente = TestClient(create_app(auth_token="t"), client=("127.0.0.1", 50000))
        assert (
            cliente.post(
                "/v1/chat/completions", headers=HEADERS, json=_TURNO
            ).status_code
            == 200
        )

        respuesta = cliente.get("/api/uso/v1", headers=HEADERS)

    publicada = respuesta.json()
    assert respuesta.status_code == 200
    guardadas = publicada["llamadas"]
    assert len(guardadas) == 1
    # The instant of the answer: it is the one the accounting recorded, and it
    # reads back as the ISO form an instant with an offset is written with.
    momento = datetime.fromisoformat(guardadas[0]["momento"])
    assert momento.tzinfo is not None
    assert guardadas[0]["perfil"] == "local"
    assert guardadas[0]["modelo"] == "m-local"
    assert guardadas[0]["tokens"]["prompt_tokens"] == 1200
    # One user per machine (loopback, one bearer token), and the agent in force
    # is the declared one, `no-agent` when nothing is declared.
    assert guardadas[0]["persona"] == USER
    assert guardadas[0]["agente"] == AGENT_NONE


def test_el_csv_de_la_ruta_real_agrupa_por_dia_persona_y_modelo(tmp_path, monkeypatch):
    """The route's publication feeds the CSV, so no second reader exists.

    The figures of the CSV are the ones the route published, read by the same
    command `mag stats` reads them with: the day is the published instant's,
    the person the published identity and the model the one the call recorded.
    """
    with ServidorFalso(
        responder=lambda prompt: Respuesta(
            uso={
                "prompt_tokens": 1200,
                "completion_tokens": 300,
                "total_tokens": 1500,
            }
        )
    ) as servidor:
        monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
        monkeypatch.delenv("MAG_V1_MAX_LLAMADAS", raising=False)
        (tmp_path / "brains.toml").write_text(
            'default_profile = "local"\n'
            '[[profiles]]\nname = "local"\nkind = "local"\n'
            f'base_url = "{servidor.url}"\nmodel = "m-local"\n'
            'band = "A"\napi_key_env = ""\n'
            "[profiles.price]\ninput_per_million = 0.5\noutput_per_million = 1.0\n",
            encoding="utf-8",
        )
        cliente = TestClient(create_app(auth_token="t"), client=("127.0.0.1", 50000))
        assert (
            cliente.post(
                "/v1/chat/completions", headers=HEADERS, json=_TURNO
            ).status_code
            == 200
        )
        publicada = cliente.get("/api/uso/v1", headers=HEADERS).json()

    texto = _csv("--dias", "7", lectura=lambda: publicada)
    filas = _filas(texto)
    assert filas[0][0] == "dia"
    assert len(filas) == 2  # header + the one call, grouped by its four keys
    fila = filas[1]
    assert fila[0] == datetime.now(UTC).date().isoformat()
    assert fila[1] == USER
    assert fila[2] == AGENT_NONE
    assert fila[3] == "m-local"
    assert fila[4] == "1"
    assert fila[5] == "1200"  # prompt_tokens
    assert fila[6] == "300"  # completion_tokens
    # 0.5/M in, 1.0/M out: the money of the declared price, to six decimals.
    assert fila[-2] == "0.000900"


# --- The CSV and its range ----------------------------------------------------


def test_el_csv_de_7_dias_lleva_solo_las_llamadas_de_esos_dias():
    """A range filters the registry by the instant each call was answered at."""
    filas = _filas(_csv("--dias", "7"))

    # One row per group: the two calls of yesterday share day, person, agent
    # and model, so they are one row of two calls.
    assert len(filas) == 2
    assert filas[1][4] == "2"
    dias = {fila[0] for fila in filas[1:]}
    assert dias == {(AHORA - timedelta(days=1)).date().isoformat()}
    # The call of ten days ago is not in the file, and the one of forty neither.
    assert all("m-remoto" not in fila for fila in filas[1:])


def test_el_csv_de_30_dias_lleva_las_de_10_y_no_las_de_40():
    """The three ranges are the three windows the audit names."""
    filas = _filas(_csv("--dias", "30"))

    modelos = [fila[3] for fila in filas[1:]]
    assert "m-local" in modelos
    assert "m-remoto" in modelos
    # The forty-day-old call is outside thirty days and stays out.
    assert sorted({fila[0] for fila in filas[1:]}) == [
        (AHORA - timedelta(days=10)).date().isoformat(),
        (AHORA - timedelta(days=1)).date().isoformat(),
    ]


def test_el_csv_de_90_dias_lleva_tambien_las_antiguas():
    filas = _filas(_csv("--dias", "90"))

    dias = {fila[0] for fila in filas[1:]}
    assert (AHORA - timedelta(days=40)).date().isoformat() in dias
    # Three groups in ninety days: yesterday, ten days ago and forty days ago.
    assert len(filas) == 4


def test_el_csv_suma_por_dia_persona_agente_y_modelo():
    """One row per group, with the sum of its calls and no other arithmetic."""
    filas = _filas(_csv("--dias", "7"))
    fila = next(f for f in filas[1:] if f[3] == "m-local")

    # Two calls of the same group: the tokens add up, the money is of the one
    # that had a price, and the calls without it are counted as such.
    assert fila[4] == "2"
    assert fila[5] == "1010"
    assert fila[6] == "204"
    assert fila[7] == "1200"
    # `cache_read_tokens` was not counted by anybody: an empty cell, not a 0.
    assert fila[8] == ""
    assert fila[9] == ""
    assert fila[10] == ""
    # `dinero_usd` and `llamadas_con_precio` are the last two columns: one of
    # the two calls had a price, the other did not, and both are said.
    assert fila[11] == "0.002000"
    assert fila[12] == "1"


def test_el_csv_no_se_escribe_si_lleva_una_credencial(tmp_path):
    """The same rule as the log export: a credential is not written to disk.

    A model name comes from configuration, so a shaped-like-a-secret one can
    only arrive that way; the CSV is refused with the kinds seen and never the
    value, and the file is not created.
    """
    contabilidad = _contabilidad()
    guardadas = cast(list[dict[str, object]], contabilidad["llamadas"])
    guardadas[0]["modelo"] = "sk-ant-api03-" + "A" * 40
    destino = tmp_path / "uso.csv"

    codigo, salida = _correr("--csv", str(destino), lectura=_lectura(contabilidad))

    assert codigo == 1
    assert "credencial" in salida
    assert "sk-ant" not in salida
    assert not destino.exists()


def test_generar_el_csv_no_abre_ningun_socket(monkeypatch, tmp_path):
    """The report is local: the CSV is written with no socket in between.

    The figures came from the local server with the read `mag stats` does, and
    generating the file is standard-library work on this machine. A socket
    created here would be a figure somebody else receives.
    """

    def prohibido(*args, **kwargs):
        raise AssertionError("el CSV no debe abrir ningún socket")

    monkeypatch.setattr(socket, "socket", prohibido)
    destino = tmp_path / "uso.csv"

    codigo, salida = _correr("--csv", str(destino), "--dias", "30")

    assert codigo == 0
    assert "CSV escrito en" in salida
    assert destino.exists()
    assert destino.read_text(encoding="utf-8").startswith("dia,persona,agente")


def test_el_fichero_se_escribe_con_finales_de_linea_estables(tmp_path):
    destino = tmp_path / "uso.csv"

    codigo, _ = _correr("--csv", str(destino))

    assert codigo == 0
    bruto = destino.read_bytes()
    assert b"\r\n" in bruto
    assert b"\n" not in bruto.replace(b"\r\n", b"")


def test_un_rango_que_no_es_7_30_ni_90_se_rechaza():
    """A range nobody asked for is refused, before any socket exists."""
    with pytest.raises(SystemExit) as exc:
        cli.main(["stats", "--dias", "5"])

    assert exc.value.code == 2


def test_csv_y_json_no_se_combinan():
    codigo, salida = _correr("--csv", "-", "--json")

    assert codigo == 2
    assert "no se combinan" in salida


def test_las_llamadas_sin_instante_no_se_agrupan_y_se_dicen():
    """A call with no instant has no day: it is left out, and counted as such.

    Moving it to today would be a row that claims a day nobody answered on, so
    the CSV leaves it out and the report says how many were left out.
    """
    texto = _csv()
    filas = _filas(texto)
    assert all("m-sin-fecha" not in fila for fila in filas[1:])

    _codigo, salida = _correr()
    assert "1 llamadas guardadas no llevan fecha ni identidad" in salida
    assert "no se agrupan por día ni por persona" in salida

    _codigo, salida_json = _correr("--json")
    informe = json.loads(salida_json)
    assert informe["llamadas_sin_fecha"] == 1
    assert informe["llamadas_guardadas"] == 5


# --- The report reads the same registry ---------------------------------------


def test_el_informe_de_texto_lleva_por_dia_y_por_persona():
    _codigo, salida = _correr("--dias", "30")

    assert "por día:" in salida
    assert "por persona:" in salida
    # One user per machine, and the agent in force is what changes: the pair
    # reads as "person / agent" so the two rows of the seeded set are apart.
    assert "user / opencode" in salida
    assert "user / claude" in salida
    assert "por modelo:" in salida


def test_el_json_lleva_el_rango_y_las_tres_vistas():
    _codigo, salida = _correr("--json", "--dias", "90")
    informe = json.loads(salida)

    assert informe["filtros"] == {"perfil": None, "dias": 90}
    assert informe["rango"] == {
        "dias": 90,
        "desde": (AHORA - timedelta(days=90)).isoformat(),
    }
    assert [fila["dia"] for fila in informe["por_dia"]] == sorted(
        fila["dia"] for fila in informe["por_dia"]
    )
    personas = {(fila["persona"], fila["agente"]) for fila in informe["por_persona"]}
    assert personas == {(USER, "opencode"), (USER, "claude")}
    # The accumulators are the published ones: nothing recalculated from rows.
    assert informe["totales"]["llamadas"] == 5
    assert informe["perfiles"][0]["perfil"] == "antiguo"


def test_la_persona_de_una_llamada_sin_identidad_no_se_inventa():
    """`(sin identidad)` is the row's own marker, in text and in JSON."""
    contabilidad = _contabilidad()
    for llamada in cast(list[dict[str, object]], contabilidad["llamadas"]):
        llamada["momento"] = _hace(1, 1)
        llamada["persona"] = ""
        llamada["agente"] = ""
    filas = _filas(_csv(lectura=_lectura(contabilidad)))

    assert filas[1][1] == "(sin identidad)"
    assert filas[1][2] == "(sin agente)"


def test_el_csv_de_una_contabilidad_vacia_solo_lleva_la_cabecera(tmp_path):
    vacia: dict[str, object] = {
        "tope": None,
        "perfiles": {},
        "llamadas": [],
        "totales": {
            "llamadas": 0,
            "tokens": {},
            "dinero": None,
            "llamadas_con_precio": 0,
        },
    }
    destino = tmp_path / "uso.csv"

    codigo, salida = _correr("--csv", str(destino), lectura=_lectura(vacia))

    assert codigo == 0
    assert "CSV escrito en" in salida
    assert destino.read_bytes() == (
        b"dia,persona,agente,modelo,llamadas,prompt_tokens,completion_tokens,"
        b"total_tokens,cache_read_tokens,cache_write_tokens,reasoning_tokens,"
        b"dinero_usd,llamadas_con_precio\r\n"
    )
