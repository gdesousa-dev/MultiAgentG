"""`mag stats`: the `/v1` accounting, read and shown without recalculating it.

Everything a figure needs is here, and nothing is measured twice: the command
reads `GET /api/uso/v1`, which publishes `UsoV1` —the single accounting of the
`/v1` gate— and shows it. So the transport is faked here in one place: a reader
that answers the payload the server would answer, with two profiles, one of them
with a declared price and one without. What is checked is that the command adds
nothing and invents nothing:

- **Per model, the sum of the call registry.** `llamadas` is the only place where
  the model of each call is recorded, so the per-model rows are its sum, calls
  included, and the accumulators (`perfiles`, `totales`) are read as published.
- **Money only where a price was declared.** A call with `dinero: null` is a
  call whose profile declares no price: the report sums the ones that have it
  and says, per row and in a note, that the rest have no price. No figure is
  deduced from a model name.
- **The registry is bounded and the totals are not.** When the registry kept
  fewer calls than were counted, the report says so instead of silently showing
  a smaller number as if it were the total.
- **What the accounting does not record, the command does not invent.**
  `Llamada` carries profile, model, tokens and money —no project—, so
  `--proyecto` is refused with the reason, before any socket exists, rather than
  applied to nothing. Since B-36 it also carries the instant of the answer and
  the identities of its money, so `--dias` (7, 30 or 90) is a range over the
  call registry: the rows it leaves are the kept ones that fall inside it, and
  a call with no instant has no day instead of being moved to today.

With a fake transport no provider is contacted and no real token exists.
"""

import argparse
import io
import json

import pytest

from multiagentg.presentation import cli

#: What GET /api/uso/v1 publishes when two profiles answered over `/v1`: the
#: first one declares a price (`[profiles.price]`) and the second one does not.
#: The call registry keeps the three, each with its model, tokens and money.
CONTABILIDAD = {
    "tope": 100,
    "perfiles": {
        "local": {
            "llamadas": 2,
            "tokens": {
                "prompt_tokens": 1500,
                "completion_tokens": 750,
                "total_tokens": 2250,
                "cache_read_tokens": 900,
            },
            "dinero": 0.00325,
            "llamadas_con_precio": 2,
            "ultimo_modelo": "m-local",
        },
        "empobrecido": {
            "llamadas": 1,
            "tokens": {"prompt_tokens": 1000, "completion_tokens": 500},
            "dinero": None,
            "llamadas_con_precio": 0,
            "ultimo_modelo": "m-otro",
        },
    },
    "llamadas": [
        {
            "perfil": "local",
            "modelo": "m-local",
            "tokens": {
                "prompt_tokens": 1000,
                "completion_tokens": 500,
                "total_tokens": 1500,
            },
            "dinero": 0.002,
        },
        {
            "perfil": "local",
            "modelo": "m-local",
            "tokens": {
                "prompt_tokens": 500,
                "completion_tokens": 250,
                "total_tokens": 750,
                "cache_read_tokens": 900,
            },
            "dinero": 0.00125,
        },
        {
            "perfil": "empobrecido",
            "modelo": "m-otro",
            "tokens": {"prompt_tokens": 1000, "completion_tokens": 500},
            "dinero": None,
        },
    ],
    "totales": {
        "llamadas": 3,
        "tokens": {
            "prompt_tokens": 2500,
            "completion_tokens": 1250,
            "total_tokens": 2250,
            "cache_read_tokens": 900,
        },
        "dinero": 0.00325,
        "llamadas_con_precio": 2,
    },
}


#: The brains.toml of the real server: one profile that declares its price and
#: one that declares none, which is the case that separates counted money from
#: an invented one.
_TOMLL = (
    'default_profile = "local"\n'
    "[[profiles]]\n"
    'name = "local"\nkind = "local"\n'
    'base_url = "{url}"\nmodel = "m-local"\n'
    'band = "A"\napi_key_env = ""\n'
    "[profiles.price]\ninput_per_million = 0.5\noutput_per_million = 1.0\n"
    "[[profiles]]\n"
    'name = "empobrecido"\nkind = "local"\n'
    'base_url = "{url}"\nmodel = "m-otro"\n'
    'band = "A"\napi_key_env = ""\n'
)
_TURNO = {"messages": [{"role": "user", "content": "hola"}]}


def _lectura(contabilidad=None):
    """A fake transport: it answers what the server answers, and nothing else."""
    datos = CONTABILIDAD if contabilidad is None else contabilidad

    def leer() -> dict:
        return json.loads(json.dumps(datos))

    return leer


def _argumentos(*extra: str) -> argparse.Namespace:
    return cli.build_parser().parse_args(["stats", *extra])


def _correr(*extra: str, lectura=None) -> tuple[int, str]:
    """`mag stats` against a fake transport, with its output as text."""
    salida = io.StringIO()
    codigo = cli._run_stats(_argumentos(*extra), salida, lectura=lectura or _lectura())
    return codigo, salida.getvalue()


# --- Tokens and money, per model ------------------------------------------------


def test_tokens_y_dinero_por_modelo():
    """Each model shows the sum of its calls, and only the declared money."""
    codigo, salida = _correr()

    assert codigo == 0
    # 1000 + 500 in, 500 + 250 out: the two calls of `m-local` added up.
    assert "m-local" in salida
    assert "prompt=1500" in salida
    assert "completion=750" in salida
    assert "total=2250" in salida
    assert "cache_read=900" in salida
    # 0.002 + 0.00125: the money of the two calls that had it.
    assert "0.00325" in salida
    assert "2 con precio" in salida
    # The profile with no price counts tokens and says it: no zero, no guess.
    assert "m-otro" in salida
    assert "prompt=1000" in salida
    assert "sin precio" in salida


def test_los_acumulados_se_leen_tal_cual_y_los_totales_tambien():
    """`perfiles` and `totales` are published sums: they are shown as they are."""
    codigo, salida = _correr()

    assert codigo == 0
    # The profile accumulator is the server's own, not a sum of the registry.
    assert "empobrecido" in salida
    assert "último modelo: m-otro" in salida
    assert "totales: 3 llamadas" in salida
    assert "tope: 100 llamadas por perfil" in salida


def test_la_nota_dice_de_donde_sale_el_dinero():
    """The rule is stated once, in a note: money needs a declared price."""
    _codigo, salida = _correr()

    assert "[profiles.price]" in salida
    assert "sin precio se cuentan tokens y se dice" in salida


def test_el_registro_acotado_se_dice_en_vez_de_ensennar_menos():
    """The registry keeps a bounded number of calls; the totals count them all.

    A server that counted 400 calls and kept 300 in the registry must not show
    300 as the total: the per-model rows are of the kept ones and the note says
    which is which.
    """
    contabilidad = json.loads(json.dumps(CONTABILIDAD))
    contabilidad["totales"]["llamadas"] = 400
    contabilidad["perfiles"]["local"]["llamadas"] = 300
    _codigo, salida = _correr(lectura=_lectura(contabilidad))

    assert "las 3 guardadas son las que suman las filas por modelo" in salida
    assert "las 400 contadas" in salida


def test_sin_llamadas_no_se_inventa_ninguna_cifra():
    """An empty accounting is a valid answer: zero calls and no money."""
    vacia = {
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
    codigo, salida = _correr(lectura=_lectura(vacia))

    assert codigo == 0
    assert "por modelo: sin llamadas contadas todavía" in salida
    assert "sin tokens contados" in salida
    assert "la contabilidad vive en memoria" in salida
    assert "0.000" not in salida


def test_lo_que_el_proveedor_no_conto_no_aparece():
    """A field nobody counted is absent in the row: no zero in its place."""
    contabilidad = json.loads(json.dumps(CONTABILIDAD))
    contabilidad["perfiles"]["empobrecido"]["tokens"] = {
        "prompt_tokens": 10,
        "completion_tokens": 4,
    }
    for llamada in contabilidad["llamadas"]:
        if llamada["modelo"] == "m-otro":
            llamada["tokens"] = {"prompt_tokens": 10, "completion_tokens": 4}
    _codigo, salida = _correr(lectura=_lectura(contabilidad))

    fila = next(linea for linea in salida.splitlines() if "m-otro" in linea)
    assert "total=" not in fila
    assert "prompt=10" in fila
    assert "sin tokens contados" not in salida


# --- The profile filter --------------------------------------------------------


def test_el_filtro_de_perfil_limita_las_dos_listas():
    """`--perfil` keeps that profile's accumulator and only its calls."""
    codigo, salida = _correr("--perfil", "local")

    assert codigo == 0
    assert "m-local" in salida
    assert "empobrecido" not in salida
    assert "m-otro" not in salida
    assert "del perfil «local»" in salida
    # The total of the report is the profile's own: 3 is the accounting's, not
    # the number of the one profile being read.
    assert "totales del perfil «local»: 2 llamadas" in salida
    assert "las 3 guardadas" not in salida


def test_un_perfil_sin_llamadas_no_ensena_nada():
    """A profile with no counted calls is an empty report, not an error."""
    codigo, salida = _correr("--perfil", "fantasma")

    assert codigo == 0
    assert "sin llamadas contadas todavía" in salida
    assert "del perfil «fantasma»" in salida
    assert "totales del perfil «fantasma»: 0 llamadas" in salida
    assert "las 3 contadas" not in salida


# --- What the accounting does not record ----------------------------------------


def test_el_rango_de_dias_se_aplica_al_registro_y_no_a_los_acumulados():
    """`--dias` is a question about the calls the registry still keeps.

    The three calls of this accounting were counted before B-36 and carry no
    instant, so a range of 7 days leaves no row by day and says so: no call is
    moved to today to fill one. The accumulators keep being of everything
    counted, because that is what they are.
    """
    codigo, salida = _correr("--dias", "7")

    assert codigo == 0
    assert "por día: sin llamadas guardadas con fecha" in salida
    assert "3 llamadas guardadas no llevan fecha ni identidad" in salida
    # The published accumulators are not filtered by the range.
    assert "totales: 3 llamadas" in salida
    assert "último modelo: m-otro" in salida


def test_un_rango_que_no_es_7_30_ni_90_se_rechaza_antes_de_leer():
    """A range nobody asked for is refused before any socket exists."""
    with pytest.raises(SystemExit) as exc:
        cli.build_parser().parse_args(["stats", "--dias", "5"])

    assert exc.value.code == 2


def test_el_filtro_por_proyecto_se_rechaza_con_su_motivo():
    """`--proyecto` cannot be applied: the accounting has no project per call."""
    codigo, salida = _correr("--proyecto", "mi-proyecto")

    assert codigo == 2
    assert "no une cada llamada a un proyecto" in salida
    assert "GET /api/projects" in salida
    assert "por modelo" not in salida


# --- --json ---------------------------------------------------------------------


def test_json_lleva_el_mismo_resumen():
    """`--json` publishes the same figures, in one line a pipe can read."""
    codigo, salida = _correr("--json")

    assert codigo == 0
    informe = json.loads(salida)
    assert informe["fuente"] == "/api/uso/v1"
    assert informe["tope"] == 100
    assert informe["llamadas_guardadas"] == 3
    modelos = {fila["modelo"]: fila for fila in informe["por_modelo"]}
    assert modelos["m-local"]["llamadas"] == 2
    assert modelos["m-local"]["tokens"]["prompt_tokens"] == 1500
    assert modelos["m-local"]["tokens"]["cache_read_tokens"] == 900
    assert modelos["m-local"]["dinero"] == 0.00325
    assert modelos["m-local"]["llamadas_con_precio"] == 2
    # The model with no declared price: tokens, and money is null.
    assert modelos["m-otro"]["dinero"] is None
    assert modelos["m-otro"]["llamadas_con_precio"] == 0
    # `total_tokens` is what the provider counted, never 1000 + 500.
    assert modelos["m-otro"]["tokens"] == {
        "prompt_tokens": 1000,
        "completion_tokens": 500,
    }
    perfiles = {fila["perfil"]: fila for fila in informe["perfiles"]}
    assert perfiles["local"]["dinero"] == 0.00325
    assert perfiles["empobrecido"]["dinero"] is None
    assert informe["totales"]["llamadas"] == 3
    assert informe["totales"]["dinero"] == 0.00325
    assert informe["filtros"] == {"perfil": None, "dias": None}


def test_json_con_filtro_de_perfil():
    """The filter travels in the JSON, so a consumer can see it was applied."""
    codigo, salida = _correr("--perfil", "local", "--json")

    assert codigo == 0
    informe = json.loads(salida)
    assert informe["filtros"] == {"perfil": "local", "dias": None}
    assert [fila["perfil"] for fila in informe["perfiles"]] == ["local"]
    assert [fila["modelo"] for fila in informe["por_modelo"]] == ["m-local"]


def test_json_no_lleva_ninguna_clave():
    """The JSON line is a report: no session key anywhere in it."""
    codigo, salida = _correr("--json")

    assert codigo == 0
    assert "Bearer" not in salida
    assert "MAG_AUTH_TOKEN" not in salida
    assert "api_key" not in salida


# --- How it reads the server ----------------------------------------------------


def test_la_lectura_pide_la_clave_de_sesion(monkeypatch):
    """The same rules as `mag tui`: the session key comes from the environment."""
    monkeypatch.delenv("MAG_AUTH_TOKEN", raising=False)
    salida = io.StringIO()
    codigo = cli._run_stats(_argumentos(), salida)

    assert codigo == 1
    texto = salida.getvalue()
    assert "Error:" in texto
    # The message says where the key comes from, never its value.
    assert "MAG_AUTH_TOKEN" in texto


def test_una_url_que_no_es_de_loopback_se_rechaza(monkeypatch):
    """A LAN address is refused before any socket exists."""
    monkeypatch.setenv("MAG_AUTH_TOKEN", "clave-de-la-prueba")
    salida = io.StringIO()
    codigo = cli._run_stats(_argumentos("--url", "http://192.168.1.10:8082"), salida)

    assert codigo == 1
    texto = salida.getvalue()
    assert "loopback" in texto
    assert "clave-de-la-prueba" not in texto


def test_la_ruta_que_se_pide_es_la_de_la_contabilidad(monkeypatch):
    """The command asks the one route the server publishes: /api/uso/v1."""
    vistos: dict[str, object] = {}

    def falso(base_url: str, token: str) -> dict[str, object]:
        vistos["base"] = base_url
        vistos["token"] = token
        return {"tope": None, "perfiles": {}, "llamadas": [], "totales": {}}

    monkeypatch.setattr(cli, "_uso_de_v1", falso)
    monkeypatch.setenv("MAG_AUTH_TOKEN", "clave-de-la-prueba")
    salida = io.StringIO()
    codigo = cli._run_stats(_argumentos("--url", "http://127.0.0.1:9999"), salida)

    assert codigo == 0
    assert vistos["base"] == "http://127.0.0.1:9999"
    assert vistos["token"] == "clave-de-la-prueba"
    # The key never reaches the output of the command.
    assert "clave-de-la-prueba" not in salida.getvalue()


def test_un_error_de_red_llega_como_error_con_su_motivo():
    """A server that does not answer says where the accounting lives."""

    def leer() -> dict[str, object]:
        raise cli.ErrorStats("el servidor no respondió")

    codigo, salida = _correr(lectura=leer)

    assert codigo == 1
    assert "Error: el servidor no respondió" in salida


def test_el_comando_esta_en_la_linea_de_ordenes():
    """`mag stats` is a subcommand of the CLI, with its own flags."""
    with pytest.raises(SystemExit) as exc:
        cli.main(["stats", "--help"])
    assert exc.value.code == 0


# --- End to end, against a real server ------------------------------------------


def test_lee_la_contabilidad_de_un_servidor_de_verdad(tmp_path, monkeypatch):
    """End to end: a real server, the real route, the real read over a socket.

    Only who answers is fake: a brain that reports `usage`, one profile that
    declares a price and one that does not. What is proven is that the command
    reads what the server really publishes —the money of the profile with a
    declared price, and `null` for the one without— with the session key of the
    environment, and that no second accounting exists to disagree with it.
    """
    import threading

    import httpx
    import uvicorn

    from multiagentg.infrastructure.agent_server.agent_server import create_app
    from tests.multiagentg.servidor_falso import (
        Respuesta,
        ServidorFalso,
        puerto_libre,
    )

    # Without a written cap the accounting is not stopped, and this does not
    # measure caps.
    monkeypatch.delenv("MAG_V1_MAX_LLAMADAS", raising=False)
    with ServidorFalso(
        responder=lambda prompt: Respuesta(
            texto="hola",
            uso={
                "prompt_tokens": 1000,
                "completion_tokens": 500,
                "total_tokens": 1500,
            },
        )
    ) as cerebro:
        monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
        (tmp_path / "brains.toml").write_text(
            _TOMLL.format(url=cerebro.url), encoding="utf-8"
        )
        puerto = puerto_libre()
        servidor = uvicorn.Server(
            uvicorn.Config(
                create_app(auth_token="t"),
                host="127.0.0.1",
                port=puerto,
                log_level="error",
            )
        )
        hilo = threading.Thread(target=servidor.run, daemon=True)
        hilo.start()
        try:
            base = f"http://127.0.0.1:{puerto}"
            _esperar_servidor(base)
            cabeceras = {"Authorization": "Bearer t", "host": "127.0.0.1"}
            with httpx.Client(base_url=base, timeout=10) as cliente:
                assert (
                    cliente.post(
                        "/v1/chat/completions", headers=cabeceras, json=_TURNO
                    ).status_code
                    == 200
                )
                assert (
                    cliente.post(
                        "/v1/chat/completions",
                        headers=cabeceras,
                        json={"model": "empobrecido", **_TURNO},
                    ).status_code
                    == 200
                )
            monkeypatch.setenv("MAG_AUTH_TOKEN", "t")
            # The real read, with no fake transport: loopback, the session key
            # and GET /api/uso/v1 against the server just raised.
            contabilidad = cli._uso_de_v1(base, "t")
            perfiles = contabilidad["perfiles"]
            assert isinstance(perfiles, dict)
            assert contabilidad["tope"] is None
            assert perfiles["local"]["dinero"] == 0.001
            assert perfiles["empobrecido"]["dinero"] is None

            salida = io.StringIO()
            cli._run_stats(_argumentos("--url", base), salida)
            texto = salida.getvalue()
            assert "m-local" in texto
            assert "prompt=1000" in texto
            assert "completion=500" in texto
            # 1000 input at 0.5 per million + 500 output at 1 per million.
            assert "0.001" in texto
            # The profile that declares no price: tokens, and money is null.
            assert "m-otro" in texto
            assert "sin precio" in texto

            monkeypatch.setenv("MAG_AUTH_TOKEN", "t")
            salida_json = io.StringIO()
            cli._run_stats(_argumentos("--url", base, "--json"), salida_json)
            informe = json.loads(salida_json.getvalue())
            assert informe["por_modelo"][0]["dinero"] == 0.001
            assert informe["perfiles"][0]["dinero"] is None
        finally:
            servidor.should_exit = True
            hilo.join(timeout=10)


def _esperar_servidor(base: str) -> None:
    """Wait for the real server without hanging: the port is closed when opening."""
    import httpx

    for _ in range(50):
        try:
            httpx.get(f"{base}/api/server_info", timeout=1)
            return
        except httpx.HTTPError:
            continue
    raise AssertionError("el servidor no llegó a escuchar")
