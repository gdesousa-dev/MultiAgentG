"""The System One contract: request shapes, answer correspondence and the bounded exchange.

The request and answer rules are the official TypeSafe OpenAPI contract
(`https://api.typesafe.ai/openapi.json`, `POST /v1/systemone`) read with the
product's own limits: only noul, choice and score travel; box, assets and
multipart are refused before any upstream traffic. The exchange is tested
against a fake transport: no provider socket is ever opened, and the fake
asserts the destination, credential, proxy policy, deadline and read size the
adapter is required to use.
"""

import json
from types import SimpleNamespace
from typing import Any

import pytest

from multiagentg.domain.systemone import (
    ErrorDeEsquema,
    validar_peticion,
    validar_respuesta,
)
from multiagentg.infrastructure import systemone

# --- Request shapes ---------------------------------------------------------


def _peticion(**extra):
    """A minimal valid request, with members changed by the test."""
    base = {
        "model": "jev-latest",
        "state": "hola",
        "questions": {"q": {"type": "noul"}},
    }
    base.update(extra)
    return base


#: Each one is a request the official contract accepts as this route reads it.
PETICIONES_VALIDAS = {
    "minima": _peticion(),
    "estado_objeto": _peticion(state={"mensaje": "hola"}),
    "estado_lista": _peticion(state=[1, "dos", {"tres": 3}]),
    "modelo_con_espacios_se_conserva": _peticion(model="  jev-latest  "),
    "instrucciones_texto": {
        "model": "m",
        "state": "s",
        "questions": {"q": {"type": "noul", "instructions": "¿es spam?"}},
    },
    "instrucciones_objeto": {
        "model": "m",
        "state": "s",
        "questions": {"q": {"type": "noul", "instructions": {"tarea": "mira"}}},
    },
    "instrucciones_lista": {
        "model": "m",
        "state": "s",
        "questions": {
            "q": {"type": "choice", "instructions": [1, 2], "criteria": {"a": "A"}}
        },
    },
    "instrucciones_nulo": {
        "model": "m",
        "state": "s",
        "questions": {
            "q": {"type": "score", "instructions": None, "criteria": ["uno"]}
        },
    },
    "noul_criterios_nulos": {
        "model": "m",
        "state": "s",
        "questions": {"q": {"type": "noul", "criteria": None}},
    },
    "noul_criterios_vacios": {
        "model": "m",
        "state": "s",
        "questions": {"q": {"type": "noul", "criteria": {}}},
    },
    "noul_criterios_un_lado": {
        "model": "m",
        "state": "s",
        "questions": {"q": {"type": "noul", "criteria": {"true": "spam"}}},
    },
    "noul_criterios_otro_lado_estructurado": {
        "model": "m",
        "state": "s",
        "questions": {"q": {"type": "noul", "criteria": {"false": {"motivo": ["no"]}}}},
    },
    "noul_criterios_nulos_en_los_dos": {
        "model": "m",
        "state": "s",
        "questions": {"q": {"type": "noul", "criteria": {"true": None, "false": None}}},
    },
    "choice_uno": {
        "model": "m",
        "state": "s",
        "questions": {"q": {"type": "choice", "criteria": {"calma": None}}},
    },
    "choice_255": {
        "model": "m",
        "state": "s",
        "questions": {
            "q": {
                "type": "choice",
                "criteria": {f"c{i}": f"nivel {i}" for i in range(255)},
            }
        },
    },
    "choice_valores_estructurados": {
        "model": "m",
        "state": "s",
        "questions": {
            "q": {
                "type": "choice",
                "criteria": {"a": "texto", "b": {"x": 1}, "c": [1, 2], "d": None},
            }
        },
    },
    "score_uno": {
        "model": "m",
        "state": "s",
        "questions": {"q": {"type": "score", "criteria": ["espera"]}},
    },
    "score_diez": {
        "model": "m",
        "state": "s",
        "questions": {"q": {"type": "score", "criteria": [f"n{i}" for i in range(10)]}},
    },
    "score_valores_estructurados": {
        "model": "m",
        "state": "s",
        "questions": {"q": {"type": "score", "criteria": ["texto", {"x": 1}, [1, 2]]}},
    },
    "mixta": {
        "model": "m",
        "state": {"mensaje": "s"},
        "questions": {
            "billing": {"type": "noul"},
            "tone": {"type": "choice", "criteria": {"calma": "C", "enfado": "E"}},
            "urgencia": {"type": "score", "criteria": ["puede esperar", "hoy"]},
        },
    },
    "miembros_desconocidos_sobreviven": {
        "model": "m",
        "state": "s",
        "temperatura": 0.2,
        "questions": {
            "q": {"type": "noul", "peso": [1], "criterios_extra": {"true": "x"}}
        },
    },
}


@pytest.mark.parametrize("valor", PETICIONES_VALIDAS.values(), ids=PETICIONES_VALIDAS)
def test_una_peticion_valida_se_devuelve_tal_cual(valor):
    """Valid is not "normalized": the same object goes out, unknown members included."""
    assert validar_peticion(valor) is valor


#: Each one is a request this route refuses, with a word of its reason.
PETICIONES_INVALIDAS = {
    "no_es_objeto_lista": ([], "object"),
    "no_es_objeto_texto": ("x", "object"),
    "no_es_objeto_nulo": (None, "object"),
    "assets_presente": ({**_peticion(), "assets": {}}, "assets"),
    "assets_nulo": ({**_peticion(), "assets": None}, "assets"),
    "box_en_la_raiz": ({**_peticion(), "box": {}}, "box"),
    "modelo_falta": (
        {"state": "s", "questions": {"q": {"type": "noul"}}},
        "model",
    ),
    "modelo_vacio": (_peticion(model=""), "model"),
    "modelo_solo_espacios": (_peticion(model="   "), "model"),
    "modelo_no_texto": (_peticion(model=5), "model"),
    "modelo_nulo": (_peticion(model=None), "model"),
    "estado_falta": ({"model": "m", "questions": {"q": {"type": "noul"}}}, "state"),
    "estado_nulo": (_peticion(state=None), "state"),
    "estado_numero": (_peticion(state=5), "state"),
    "estado_booleano": (_peticion(state=True), "state"),
    "preguntas_falta": ({"model": "m", "state": "s"}, "questions"),
    "preguntas_vacias": (_peticion(questions={}), "questions"),
    "preguntas_lista": (_peticion(questions=[]), "questions"),
    "preguntas_texto": (_peticion(questions="q"), "questions"),
    "pregunta_no_objeto": (_peticion(questions={"q": "noul"}), "questions.q"),
    "pregunta_sin_tipo": (_peticion(questions={"q": {}}), "questions.q.type"),
    "pregunta_tipo_desconocido": (
        _peticion(questions={"q": {"type": "sentiment"}}),
        "questions.q.type",
    ),
    "pregunta_box": (_peticion(questions={"q": {"type": "box"}}), "questions.q.type"),
    "pregunta_tipo_no_texto": (
        _peticion(questions={"q": {"type": 5}}),
        "questions.q.type",
    ),
    "instrucciones_numero": (
        _peticion(questions={"q": {"type": "noul", "instructions": 5}}),
        "instructions",
    ),
    "instrucciones_booleano": (
        _peticion(questions={"q": {"type": "noul", "instructions": True}}),
        "instructions",
    ),
    "noul_criterios_lista": (
        _peticion(questions={"q": {"type": "noul", "criteria": []}}),
        "criteria",
    ),
    "noul_criterios_texto": (
        _peticion(questions={"q": {"type": "noul", "criteria": "spam"}}),
        "criteria",
    ),
    "noul_criterio_true_numero": (
        _peticion(questions={"q": {"type": "noul", "criteria": {"true": 5}}}),
        "criteria.true",
    ),
    "choice_sin_criterios": (
        _peticion(questions={"q": {"type": "choice"}}),
        "criteria",
    ),
    "choice_criterios_lista": (
        _peticion(questions={"q": {"type": "choice", "criteria": ["a"]}}),
        "criteria",
    ),
    "choice_cero": (
        _peticion(questions={"q": {"type": "choice", "criteria": {}}}),
        "criteria",
    ),
    "choice_256": (
        _peticion(
            questions={
                "q": {
                    "type": "choice",
                    "criteria": {f"c{i}": "d" for i in range(256)},
                }
            }
        ),
        "criteria",
    ),
    "choice_valor_numero": (
        _peticion(questions={"q": {"type": "choice", "criteria": {"a": 5}}}),
        "criteria.a",
    ),
    "score_sin_criterios": (
        _peticion(questions={"q": {"type": "score"}}),
        "criteria",
    ),
    "score_criterios_objeto": (
        _peticion(questions={"q": {"type": "score", "criteria": {"a": "A"}}}),
        "criteria",
    ),
    "score_cero": (
        _peticion(questions={"q": {"type": "score", "criteria": []}}),
        "criteria",
    ),
    "score_once": (
        _peticion(
            questions={"q": {"type": "score", "criteria": [f"n{i}" for i in range(11)]}}
        ),
        "criteria",
    ),
    "score_nulo": (
        _peticion(questions={"q": {"type": "score", "criteria": [None]}}),
        "criteria[0]",
    ),
    "score_booleano": (
        _peticion(questions={"q": {"type": "score", "criteria": [True]}}),
        "criteria[0]",
    ),
}


@pytest.mark.parametrize(
    ("valor", "palabra"),
    PETICIONES_INVALIDAS.values(),
    ids=PETICIONES_INVALIDAS,
)
def test_una_peticion_invalida_se_rechaza_diciendo_por_que(valor, palabra):
    with pytest.raises(ErrorDeEsquema) as excinfo:
        validar_peticion(valor)
    assert any(palabra in motivo for motivo in excinfo.value.motivos), (
        excinfo.value.motivos
    )


# --- Answer correspondence ---------------------------------------------------


def _respuesta(**extra):
    """A minimal valid response, with members changed by the test."""
    base = {
        "model": "jev-latest",
        "answers": {"q": {"type": "noul", "noul": 0.98}},
        "usage": {"input_tokens": 120, "output_tokens": 12},
    }
    base.update(extra)
    return base


_PREGUNTA_NOUL = {"q": {"type": "noul"}}
_PREGUNTA_CHOICE = {"q": {"type": "choice", "criteria": {"calma": "C", "enfado": "E"}}}
_PREGUNTA_SCORE = {"q": {"type": "score", "criteria": ["uno", "dos", "tres"]}}

RESPUESTAS_VALIDAS = {
    "noul": (_respuesta(), _PREGUNTA_NOUL),
    "noul_cero_y_uno": (
        _respuesta(
            answers={
                "a": {"type": "noul", "noul": 0},
                "b": {"type": "noul", "noul": 1},
            }
        ),
        {"a": {"type": "noul"}, "b": {"type": "noul"}},
    ),
    "choice": (
        _respuesta(
            answers={
                "q": {
                    "type": "choice",
                    "choice": "calma",
                    "confidence": 0.7,
                    "probabilities": {"calma": 0.8, "enfado": 0.2},
                }
            }
        ),
        _PREGUNTA_CHOICE,
    ),
    "score": (
        _respuesta(
            answers={
                "q": {
                    "type": "score",
                    "score": 1.7,
                    "confidence": 0.55,
                    "legend": {"0": "uno", "1": "dos", "2": "tres"},
                    "probabilities": {"0": 0.1, "1": 0.1, "2": 0.8},
                }
            }
        ),
        _PREGUNTA_SCORE,
    ),
    "mixta": (
        _respuesta(
            answers={
                "billing": {"type": "noul", "noul": 0.4},
                "tone": {
                    "type": "choice",
                    "choice": "calma",
                    "confidence": 1,
                    "probabilities": {"calma": 1, "enfado": 0},
                },
                "urgencia": {
                    "type": "score",
                    "score": 2,
                    "confidence": 0,
                    "legend": {"0": "uno", "1": "dos", "2": "tres"},
                    "probabilities": {"0": 0, "1": 0, "2": 1},
                },
            }
        ),
        {
            "billing": {"type": "noul"},
            "tone": {"type": "choice", "criteria": {"calma": "C", "enfado": "E"}},
            "urgencia": {"type": "score", "criteria": ["uno", "dos", "tres"]},
        },
    ),
    "leyenda_estructurada": (
        _respuesta(
            answers={
                "q": {
                    "type": "score",
                    "score": 0.5,
                    "confidence": 0.5,
                    "legend": {"0": {"n": 1}, "1": [1, 2]},
                    "probabilities": {"0": 0.5, "1": 0.5},
                }
            }
        ),
        {"q": {"type": "score", "criteria": [{"n": 1}, [1, 2]]}},
    ),
    "sin_recalcular_nada": (
        _respuesta(
            answers={
                "q": {
                    "type": "choice",
                    "choice": "calma",
                    "confidence": 0.1,
                    "probabilities": {"calma": 0.2, "enfado": 0.2},
                }
            }
        ),
        _PREGUNTA_CHOICE,
    ),
    "miembros_desconocidos": (
        _respuesta(
            extra="se conserva",
            usage={"input_tokens": 1, "output_tokens": 2, "total_tokens": 3},
            answers={
                "q": {
                    "type": "noul",
                    "noul": 0.5,
                    "detalle": {"anidado": [1, 2]},
                }
            },
        ),
        _PREGUNTA_NOUL,
    ),
    "modelo_distinto_del_pedido": (
        _respuesta(model="otro-modelo"),
        _PREGUNTA_NOUL,
    ),
}


@pytest.mark.parametrize(
    ("valor", "preguntas"),
    RESPUESTAS_VALIDAS.values(),
    ids=RESPUESTAS_VALIDAS,
)
def test_una_respuesta_correspondiente_se_acepta(valor, preguntas):
    assert validar_respuesta(valor, preguntas) is valor


RESPUESTAS_INVALIDAS = {
    "no_objeto": ([], _PREGUNTA_NOUL, "response"),
    "modelo_falta": (
        {
            "answers": {"q": {"type": "noul", "noul": 1}},
            "usage": {"input_tokens": 1, "output_tokens": 1},
        },
        _PREGUNTA_NOUL,
        "model",
    ),
    "modelo_no_texto": (_respuesta(model=5), _PREGUNTA_NOUL, "model"),
    "uso_falta": (
        {"model": "m", "answers": {"q": {"type": "noul", "noul": 1}}},
        _PREGUNTA_NOUL,
        "usage",
    ),
    "uso_no_objeto": (_respuesta(usage="x"), _PREGUNTA_NOUL, "usage"),
    "uso_sin_entrada": (
        _respuesta(usage={"output_tokens": 1}),
        _PREGUNTA_NOUL,
        "input_tokens",
    ),
    "uso_sin_salida": (
        _respuesta(usage={"input_tokens": 1}),
        _PREGUNTA_NOUL,
        "output_tokens",
    ),
    "uso_booleano": (
        _respuesta(usage={"input_tokens": True, "output_tokens": 1}),
        _PREGUNTA_NOUL,
        "input_tokens",
    ),
    "uso_texto": (
        _respuesta(usage={"input_tokens": "1", "output_tokens": 1}),
        _PREGUNTA_NOUL,
        "input_tokens",
    ),
    "uso_flotante": (
        _respuesta(usage={"input_tokens": 1.5, "output_tokens": 1}),
        _PREGUNTA_NOUL,
        "input_tokens",
    ),
    "respuestas_falta": (
        {"model": "m", "usage": {"input_tokens": 1, "output_tokens": 1}},
        _PREGUNTA_NOUL,
        "answers",
    ),
    "respuestas_no_objeto": (_respuesta(answers=[]), _PREGUNTA_NOUL, "answers"),
    "respuesta_que_falta": (_respuesta(answers={}), _PREGUNTA_NOUL, "q: missing"),
    "respuesta_de_mas": (
        _respuesta(
            answers={
                "q": {"type": "noul", "noul": 1},
                "otra": {"type": "noul", "noul": 1},
            }
        ),
        _PREGUNTA_NOUL,
        "otra",
    ),
    "respuesta_no_objeto": (_respuesta(answers={"q": 1}), _PREGUNTA_NOUL, "answers.q"),
    "tipo_distinto": (
        _respuesta(
            answers={
                "q": {
                    "type": "choice",
                    "choice": "calma",
                    "confidence": 1,
                    "probabilities": {"calma": 1, "enfado": 0},
                }
            }
        ),
        _PREGUNTA_NOUL,
        "type",
    ),
    "noul_falta": (_respuesta(answers={"q": {"type": "noul"}}), _PREGUNTA_NOUL, "noul"),
    "noul_texto": (
        _respuesta(answers={"q": {"type": "noul", "noul": "0.5"}}),
        _PREGUNTA_NOUL,
        "noul",
    ),
    "noul_booleano": (
        _respuesta(answers={"q": {"type": "noul", "noul": True}}),
        _PREGUNTA_NOUL,
        "noul",
    ),
    "choice_falta_eleccion": (
        _respuesta(
            answers={
                "q": {
                    "type": "choice",
                    "confidence": 0.5,
                    "probabilities": {"calma": 0.5, "enfado": 0.5},
                }
            }
        ),
        _PREGUNTA_CHOICE,
        "choice",
    ),
    "choice_no_pedida": (
        _respuesta(
            answers={
                "q": {
                    "type": "choice",
                    "choice": "otra",
                    "confidence": 0.5,
                    "probabilities": {"calma": 0.5, "enfado": 0.5},
                }
            }
        ),
        _PREGUNTA_CHOICE,
        "choice",
    ),
    "choice_sin_confianza": (
        _respuesta(
            answers={
                "q": {
                    "type": "choice",
                    "choice": "calma",
                    "probabilities": {"calma": 0.5, "enfado": 0.5},
                }
            }
        ),
        _PREGUNTA_CHOICE,
        "confidence",
    ),
    "choice_probabilidades_falta": (
        _respuesta(
            answers={"q": {"type": "choice", "choice": "calma", "confidence": 0.5}}
        ),
        _PREGUNTA_CHOICE,
        "probabilities",
    ),
    "choice_probabilidad_de_mas": (
        _respuesta(
            answers={
                "q": {
                    "type": "choice",
                    "choice": "calma",
                    "confidence": 0.5,
                    "probabilities": {"calma": 0.5, "enfado": 0.5, "otra": 0},
                }
            }
        ),
        _PREGUNTA_CHOICE,
        "probabilities",
    ),
    "choice_probabilidad_de_menos": (
        _respuesta(
            answers={
                "q": {
                    "type": "choice",
                    "choice": "calma",
                    "confidence": 0.5,
                    "probabilities": {"calma": 1},
                }
            }
        ),
        _PREGUNTA_CHOICE,
        "probabilities",
    ),
    "choice_probabilidad_texto": (
        _respuesta(
            answers={
                "q": {
                    "type": "choice",
                    "choice": "calma",
                    "confidence": 0.5,
                    "probabilities": {"calma": "0.5", "enfado": 0.5},
                }
            }
        ),
        _PREGUNTA_CHOICE,
        "probabilities.calma",
    ),
    "score_falta": (
        _respuesta(
            answers={
                "q": {
                    "type": "score",
                    "confidence": 0.5,
                    "legend": {"0": "uno", "1": "dos", "2": "tres"},
                    "probabilities": {"0": 0.5, "1": 0.5, "2": 0},
                }
            }
        ),
        _PREGUNTA_SCORE,
        "score",
    ),
    "score_leyenda_falta": (
        _respuesta(
            answers={
                "q": {
                    "type": "score",
                    "score": 1,
                    "confidence": 0.5,
                    "probabilities": {"0": 0.5, "1": 0.5, "2": 0},
                }
            }
        ),
        _PREGUNTA_SCORE,
        "legend",
    ),
    "score_leyenda_clave_de_mas": (
        _respuesta(
            answers={
                "q": {
                    "type": "score",
                    "score": 1,
                    "confidence": 0.5,
                    "legend": {"0": "uno", "1": "dos", "2": "tres", "3": "cuatro"},
                    "probabilities": {"0": 0.5, "1": 0.5, "2": 0},
                }
            }
        ),
        _PREGUNTA_SCORE,
        "legend",
    ),
    "score_leyenda_valor_cambiado": (
        _respuesta(
            answers={
                "q": {
                    "type": "score",
                    "score": 1,
                    "confidence": 0.5,
                    "legend": {"0": "uno", "1": "OTRO", "2": "tres"},
                    "probabilities": {"0": 0.5, "1": 0.5, "2": 0},
                }
            }
        ),
        _PREGUNTA_SCORE,
        "legend.1",
    ),
    "score_probabilidades_clave_mala": (
        _respuesta(
            answers={
                "q": {
                    "type": "score",
                    "score": 1,
                    "confidence": 0.5,
                    "legend": {"0": "uno", "1": "dos", "2": "tres"},
                    "probabilities": {"0": 0.5, "1": 0.5, "3": 0},
                }
            }
        ),
        _PREGUNTA_SCORE,
        "probabilities",
    ),
}


@pytest.mark.parametrize(
    ("valor", "preguntas", "palabra"),
    RESPUESTAS_INVALIDAS.values(),
    ids=RESPUESTAS_INVALIDAS,
)
def test_una_respuesta_que_no_corresponde_se_rechaza(valor, preguntas, palabra):
    with pytest.raises(ErrorDeEsquema) as excinfo:
        validar_respuesta(valor, preguntas)
    assert any(palabra in motivo for motivo in excinfo.value.motivos), (
        excinfo.value.motivos
    )


# --- The bounded exchange ----------------------------------------------------

TOPE = systemone.MAX_BYTES
PLAZO = systemone.PLAZO_S


class RelojFalso:
    """A monotonic clock the test moves by hand: the wall budget without waiting."""

    def __init__(self, inicio=0.0):
        self.ahora = inicio

    def __call__(self):
        return self.ahora

    def avanzar(self, segundos):
        self.ahora += segundos


class RespuestaFalsa:
    """The response side of httpx that the adapter reads, and what it saw."""

    def __init__(self, estado=200, trozos=(), cabeceras=None, reloj=None, avance=0.0):
        self.status_code = estado
        self.headers = {} if cabeceras is None else cabeceras
        self._trozos = list(trozos)
        self._reloj = reloj
        self._avance = avance
        self.entregados = 0
        self.instantes = []
        self.tam_pedido = None

    def iter_bytes(self, tam=None):
        self.tam_pedido = tam
        for trozo in self._trozos:
            if self._reloj is not None:
                self._reloj.avanzar(self._avance)
                self.instantes.append(self._reloj.ahora)
            self.entregados += len(trozo)
            yield trozo


class _Contexto:
    def __init__(self, respuesta):
        self.respuesta = respuesta

    def __enter__(self):
        return self.respuesta

    def __exit__(self, *exc):
        return False


def _instalar_transporte(
    monkeypatch, respuesta, *, reloj=None, fallo=None, al_abrir=None
):
    """A fake httpx in the adapter's namespace; returns what it captured.

    The adapter keeps using its real code: only the HTTP client, its timeout
    factory and the clock are faked, so the captured constructor and request
    arguments are what the production code passed.
    """
    import httpx as httpx_real

    visto: dict[str, Any] = {"constructor": None, "peticion": None, "timeouts": []}

    class TimeoutFalso:
        def __init__(self, valor):
            visto["timeouts"].append(valor)
            self.valor = valor

    class ClienteFalso:
        def __init__(self, **kwargs):
            visto["constructor"] = kwargs
            if al_abrir is not None:
                al_abrir(kwargs)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def stream(self, metodo, url, *, headers=None, content=None, timeout=None):
            visto["peticion"] = {
                "metodo": metodo,
                "url": url,
                "headers": headers,
                "content": content,
                "timeout": timeout,
            }
            if fallo is not None:
                raise fallo
            return _Contexto(respuesta)

    monkeypatch.setattr(
        systemone,
        "httpx",
        SimpleNamespace(
            Client=ClienteFalso,
            Timeout=TimeoutFalso,
            HTTPError=httpx_real.HTTPError,
        ),
    )
    if reloj is not None:
        monkeypatch.setattr(systemone, "_RELOJ", reloj)
    return visto


def _peticion_de_trabajo():
    return {
        "model": "jev-latest",
        "state": {"mensaje": "hola"},
        "questions": {"q": {"type": "noul", "instructions": "¿spam?"}},
    }


def _cuerpo_json(valor):
    return json.dumps(valor).encode("utf-8")


def _respuesta_de_exito():
    return {
        "model": "jev-latest",
        "answers": {"q": {"type": "noul", "noul": 0.9}},
        "usage": {"input_tokens": 10, "output_tokens": 2},
        "extra": {"se": "conserva"},
    }


def test_la_peticion_va_al_destino_fijo_con_la_clave_del_entorno(monkeypatch):
    monkeypatch.setenv("TYPESAFE_API_KEY", "clave-secreta")
    respuesta = RespuestaFalsa(trozos=[_cuerpo_json(_respuesta_de_exito())])
    visto = _instalar_transporte(monkeypatch, respuesta, reloj=RelojFalso())
    peticion = _peticion_de_trabajo()

    devuelta = systemone.enviar(peticion)

    assert devuelta == _respuesta_de_exito()
    assert visto["constructor"]["trust_env"] is False
    assert visto["constructor"]["follow_redirects"] is False
    # The client and the request both receive the remaining budget.
    assert visto["timeouts"] == [PLAZO, PLAZO]
    enviada = visto["peticion"]
    assert enviada["metodo"] == "POST"
    assert enviada["url"] == "https://api.typesafe.ai/v1/systemone"
    assert enviada["headers"]["Authorization"] == "Bearer clave-secreta"
    assert enviada["headers"]["Content-Type"] == "application/json"
    # Decoded-value identity: the parsed request goes out, not a typed model.
    assert json.loads(enviada["content"]) == peticion
    assert enviada["timeout"].valor == PLAZO
    # Incremental read, in bounded pieces.
    assert respuesta.tam_pedido == systemone.LECTURA_BYTES


@pytest.mark.parametrize("clave", [None, "", "   "])
def test_sin_clave_no_se_abre_ningun_cliente(monkeypatch, clave):
    if clave is None:
        monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
    else:
        monkeypatch.setenv("TYPESAFE_API_KEY", clave)

    def nunca(_kwargs):
        raise AssertionError("the HTTP client must not be built without a key")

    monkeypatch.setattr(
        systemone,
        "httpx",
        SimpleNamespace(
            Client=type(
                "ClienteProhibido", (), {"__init__": lambda self, **k: nunca(k)}
            ),
            Timeout=lambda valor: valor,
            HTTPError=Exception,
        ),
    )
    with pytest.raises(systemone.SinClave):
        systemone.enviar(_peticion_de_trabajo())


def test_una_respuesta_con_miembros_desconocidos_se_devuelve_igual(monkeypatch):
    monkeypatch.setenv("TYPESAFE_API_KEY", "k")
    original = {
        "model": "m",
        "answers": {"q": {"type": "noul", "noul": 0.5, "detalle": [1, {"x": 2}]}},
        "usage": {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0},
        "raro": None,
    }
    respuesta = RespuestaFalsa(trozos=[_cuerpo_json(original)])
    _instalar_transporte(monkeypatch, respuesta)

    assert systemone.enviar(_peticion_de_trabajo()) == original


@pytest.mark.parametrize("estado", [400, 401, 402, 403, 422, 429, 500])
def test_un_estado_del_contrato_se_conserva_con_su_status(monkeypatch, estado):
    monkeypatch.setenv("TYPESAFE_API_KEY", "k")
    respuesta = RespuestaFalsa(
        estado=estado,
        trozos=[b"cuerpo-que-no-se-devuelve"],
        cabeceras={"Retry-After": "7"},
    )
    _instalar_transporte(monkeypatch, respuesta)

    with pytest.raises(systemone.ErrorUpstream) as excinfo:
        systemone.enviar(_peticion_de_trabajo())

    assert excinfo.value.estado == estado
    assert excinfo.value.retry_after == "7"
    # The error body is never read, let alone returned.
    assert respuesta.entregados == 0


def test_un_429_sin_retry_after_lo_dice_con_none(monkeypatch):
    monkeypatch.setenv("TYPESAFE_API_KEY", "k")
    _instalar_transporte(monkeypatch, RespuestaFalsa(estado=429))
    with pytest.raises(systemone.ErrorUpstream) as excinfo:
        systemone.enviar(_peticion_de_trabajo())
    assert excinfo.value.estado == 429
    assert excinfo.value.retry_after is None


@pytest.mark.parametrize("estado", [201, 204, 302, 307, 404, 409, 503])
def test_lo_que_no_es_200_ni_un_estado_del_contrato_es_fallo_de_transporte(
    monkeypatch, estado
):
    monkeypatch.setenv("TYPESAFE_API_KEY", "k")
    _instalar_transporte(monkeypatch, RespuestaFalsa(estado=estado))
    with pytest.raises(systemone.TransporteFallido):
        systemone.enviar(_peticion_de_trabajo())


def test_un_fallo_de_conexion_es_fallo_de_transporte(monkeypatch):
    import httpx as httpx_real

    monkeypatch.setenv("TYPESAFE_API_KEY", "k")
    _instalar_transporte(
        monkeypatch,
        RespuestaFalsa(),
        fallo=httpx_real.ConnectError("no se pudo conectar"),
    )
    with pytest.raises(systemone.TransporteFallido):
        systemone.enviar(_peticion_de_trabajo())


def _cuerpo_de_tamano(tamano):
    """A valid JSON object of exactly `tamano` bytes."""
    relleno = tamano - len(b'{"relleno": ""}')
    return b'{"relleno": "' + b"x" * relleno + b'"}'


def test_el_tope_exacto_se_acepta(monkeypatch):
    monkeypatch.setenv("TYPESAFE_API_KEY", "k")
    respuesta = RespuestaFalsa(trozos=[_cuerpo_de_tamano(TOPE)])
    _instalar_transporte(monkeypatch, respuesta)
    assert systemone.enviar(_peticion_de_trabajo()) == {
        "relleno": "x" * (TOPE - len(b'{"relleno": ""}'))
    }


def test_un_byte_de_mas_se_rechaza_sin_truncar(monkeypatch):
    monkeypatch.setenv("TYPESAFE_API_KEY", "k")
    respuesta = RespuestaFalsa(trozos=[_cuerpo_de_tamano(TOPE), b" "])
    _instalar_transporte(monkeypatch, respuesta)
    with pytest.raises(systemone.TransporteFallido):
        systemone.enviar(_peticion_de_trabajo())
    assert respuesta.entregados == TOPE + 1


@pytest.mark.parametrize("cuerpo", [b"\xff", b"{", b"", b'{"a": }'])
def test_un_cuerpo_que_no_es_utf8_ni_json_es_fallo_de_transporte(monkeypatch, cuerpo):
    monkeypatch.setenv("TYPESAFE_API_KEY", "k")
    _instalar_transporte(monkeypatch, RespuestaFalsa(trozos=[cuerpo]))
    with pytest.raises(systemone.TransporteFallido):
        systemone.enviar(_peticion_de_trabajo())


def test_el_plazo_es_uno_solo_y_acumulado_por_toda_la_respuesta(monkeypatch):
    """A server dripping a chunk every ten seconds must not reset the budget.

    A per-read timeout would read all five chunks; one wall budget stops at the
    third, and the instants show the budget is the same one running down.
    """
    monkeypatch.setenv("TYPESAFE_API_KEY", "k")
    reloj = RelojFalso()
    respuesta = RespuestaFalsa(trozos=[b"a"] * 5, reloj=reloj, avance=10.0)
    visto = _instalar_transporte(monkeypatch, respuesta, reloj=reloj)

    with pytest.raises(systemone.TransporteFallido):
        systemone.enviar(_peticion_de_trabajo())

    assert visto["timeouts"] == [PLAZO, PLAZO]
    assert respuesta.instantes == [10.0, 20.0, 30.0]
    assert respuesta.entregados == 3


def test_el_timeout_recibe_solo_lo_que_queda_del_plazo(monkeypatch):
    """Each timeout is the remainder, not the whole 30 s.

    The clock advances five seconds on every read, so each timeout is built
    when the budget has already shrunk: a hardcoded PLAZO_S would answer
    [30.0, 30.0]. The first read starts the budget at 35 (5 + 30), so the client
    timeout is 35 - 10 = 25 and the request one 35 - 15 = 20.
    """
    monkeypatch.setenv("TYPESAFE_API_KEY", "k")

    class RelojQueAvanza:
        def __init__(self, salto=5.0):
            self.ahora = 0.0
            self.salto = salto

        def __call__(self):
            self.ahora += self.salto
            return self.ahora

    visto = _instalar_transporte(
        monkeypatch, RespuestaFalsa(trozos=[b'"ok"']), reloj=RelojQueAvanza()
    )

    assert systemone.enviar(_peticion_de_trabajo()) == "ok"
    assert visto["timeouts"] == [25.0, 20.0]
