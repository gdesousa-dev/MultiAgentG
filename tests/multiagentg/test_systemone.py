"""The System One contract: request shapes, answer correspondence and the bounded exchange.

The request and answer rules are the official TypeSafe OpenAPI contract
(`https://api.typesafe.ai/openapi.json`, `POST /v1/systemone`) read with the
product's own limits: only noul, choice and score travel; box, assets and
multipart are refused before any upstream traffic. The exchange is tested
against a fake transport: no provider socket is ever opened, and the fake
asserts the destination, credential, proxy policy, deadline and read size the
adapter is required to use.
"""

import contextlib
import gzip
import json
import socket
import ssl
import threading
import time
import tracemalloc
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from cryptography.hazmat.primitives import serialization

from multiagentg.domain.systemone import (
    ErrorDeEsquema,
    validar_peticion,
    validar_respuesta,
)
from multiagentg.infrastructure import systemone
from tests.multiagentg.test_sonda_proxy import _certificar, _nombre, _par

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
    "score_sin_confianza": (
        _respuesta(
            answers={
                "q": {
                    "type": "score",
                    "score": 1,
                    "legend": {"0": "uno", "1": "dos", "2": "tres"},
                    "probabilities": {"0": 0.5, "1": 0.5, "2": 0},
                }
            }
        ),
        _PREGUNTA_SCORE,
        "confidence",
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


# --- Values that could not be written back -----------------------------------

#: Containers nested in one body, the body itself included.
HONDURA = 128


def _anidado(niveles):
    valor: object = "hoja"
    for _ in range(niveles):
        valor = [valor]
    return valor


def test_la_hondura_maxima_se_acepta_en_la_peticion_y_en_la_respuesta():
    peticion = _peticion(state=_anidado(HONDURA - 1))
    assert validar_peticion(peticion) is peticion
    respuesta = _respuesta(extra=_anidado(HONDURA - 1))
    assert validar_respuesta(respuesta, _PREGUNTA_NOUL) is respuesta


#: What `json.loads` hands over and no honest JSON writer can give back.
NO_REPRESENTABLES = {
    "hondo": (_anidado(HONDURA), "nested"),
    "nan": (float("nan"), "number"),
    "infinito": ([float("inf")], "number"),
    "menos_infinito": ({"a": float("-inf")}, "number"),
    "sustituto_suelto": ("\ud800", "Unicode"),
    "sustituto_en_una_clave": ({"\udfff": 1}, "Unicode"),
}


@pytest.mark.parametrize(
    ("valor", "palabra"), NO_REPRESENTABLES.values(), ids=NO_REPRESENTABLES
)
def test_lo_que_no_se_puede_volver_a_escribir_se_rechaza(valor, palabra):
    for validar in (
        lambda: validar_peticion(
            _peticion(state=[valor] if palabra != "nested" else valor)
        ),
        lambda: validar_respuesta(_respuesta(extra=valor), _PREGUNTA_NOUL),
    ):
        with pytest.raises(ErrorDeEsquema) as excinfo:
            validar()
        (motivo,) = excinfo.value.motivos
        assert palabra in motivo
        # The reason travels in an HTTP answer: it never repeats the value.
        motivo.encode("utf-8")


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

    def iter_raw(self, tam=None):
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

        def stream(
            self, metodo, url, *, headers=None, content=None, timeout=None, **_resto
        ):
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
    # Each piece as the network hands it over: asking for a size would make the
    # client hold a drip until the piece is full, past the budget.
    assert respuesta.tam_pedido is None


@pytest.mark.parametrize(
    "clave",
    [None, "", "   ", "clave-con-ñ", "clave\U0001f511", "dos\nlineas", "tab\there"],
)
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


# --- The cap bounds the bytes received ---------------------------------------


class _Cuerpo(httpx.SyncByteStream):
    """A streamed body: httpx neither preloads nor decodes it."""

    def __init__(self, datos):
        self.datos = datos

    def __iter__(self):
        yield self.datos


def _cliente_real_que_responde(monkeypatch, cuerpo, cabeceras=None, estado=200):
    """The real `httpx.Client` over a fake transport; returns the requests it saw."""
    pedidos = []

    def atender(pedido):
        pedidos.append(pedido)
        return httpx.Response(estado, headers=cabeceras, stream=_Cuerpo(cuerpo))

    monkeypatch.setenv("TYPESAFE_API_KEY", "k")
    transporte = httpx.MockTransport(atender)
    monkeypatch.setattr(
        systemone,
        "_abrir_cliente_httpx",
        lambda _plazo: httpx.Client(transport=transporte, trust_env=False),
    )
    return pedidos


def test_se_pide_el_cuerpo_sin_codificar(monkeypatch):
    pedidos = _cliente_real_que_responde(
        monkeypatch, _cuerpo_json(_respuesta_de_exito())
    )
    assert systemone.enviar(_peticion_de_trabajo()) == _respuesta_de_exito()
    assert pedidos[0].headers["accept-encoding"] == "identity"


def test_una_bomba_gzip_no_se_llega_a_expandir(monkeypatch):
    """Decoding before counting would hold the whole expansion in memory."""
    expandido = 32 * 1024 * 1024
    bomba = gzip.compress(b" " * expandido)
    assert len(bomba) < TOPE
    _cliente_real_que_responde(monkeypatch, bomba, {"Content-Encoding": "gzip"})

    tracemalloc.start()
    try:
        with pytest.raises(systemone.TransporteFallido):
            systemone.enviar(_peticion_de_trabajo())
        _actual, pico = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    assert pico < expandido // 2


_EXITO_PLANO = json.dumps(
    {
        "model": "m",
        "answers": {"q": {"type": "noul", "noul": 1}},
        "usage": {"input_tokens": 1, "output_tokens": 1},
    }
).encode("utf-8")

CODIFICADOS = {
    "gzip": ("gzip", gzip.compress(_EXITO_PLANO)),
    "lista": ("identity, gzip", gzip.compress(_EXITO_PLANO)),
    "desconocida": ("x-nueva", _EXITO_PLANO),
    "vacia": ("", _EXITO_PLANO),
}


@pytest.mark.parametrize(
    ("codificacion", "cuerpo"), CODIFICADOS.values(), ids=CODIFICADOS
)
def test_un_200_codificado_es_fallo_de_transporte(monkeypatch, codificacion, cuerpo):
    _cliente_real_que_responde(monkeypatch, cuerpo, {"Content-Encoding": codificacion})
    with pytest.raises(systemone.TransporteFallido):
        systemone.enviar(_peticion_de_trabajo())


@pytest.mark.parametrize("codificacion", ["identity", "IDENTITY"])
def test_identity_es_un_cuerpo_sin_codificar(monkeypatch, codificacion):
    _cliente_real_que_responde(
        monkeypatch, _EXITO_PLANO, {"Content-Encoding": codificacion}
    )
    assert systemone.enviar(_peticion_de_trabajo()) == json.loads(_EXITO_PLANO)


def test_un_estado_del_contrato_codificado_conserva_su_status(monkeypatch):
    """Its body is never read, so how it is encoded does not matter."""
    _cliente_real_que_responde(
        monkeypatch,
        gzip.compress(b"x"),
        {"Content-Encoding": "gzip", "Retry-After": "7"},
        estado=429,
    )
    with pytest.raises(systemone.ErrorUpstream) as excinfo:
        systemone.enviar(_peticion_de_trabajo())
    assert (excinfo.value.estado, excinfo.value.retry_after) == (429, "7")


# --- One wall over the whole exchange, with the real client ------------------

#: The budget of these tests, wide enough for a loaded machine to connect and
#: send inside it, and the longest any of their servers misbehaves.
PARED = 1.0
DURA_S = 8.0
#: Well above the wall and well below what an unbounded exchange would take.
HOLGURA = 4.0


def _pared_corta(monkeypatch):
    monkeypatch.setenv("TYPESAFE_API_KEY", "k")
    monkeypatch.setattr(systemone, "PLAZO_S", PARED)


def _falla_dentro_de_la_pared():
    inicio = time.monotonic()
    with pytest.raises(systemone.TransporteFallido):
        systemone.enviar(_peticion_de_trabajo())
    assert time.monotonic() - inicio < HOLGURA


def _no_quedan_hilos():
    """Whether every exchange thread ends on its own shortly after the wall."""
    limite = time.monotonic() + HOLGURA
    while time.monotonic() < limite:
        if not any(hilo.name == "systemone" for hilo in threading.enumerate()):
            return True
        time.sleep(0.02)
    return False


class _Goteo(httpx.SyncByteStream):
    """A body that arrives a byte at a time and takes DURA_S to end."""

    def __iter__(self):
        for _ in range(int(DURA_S / 0.05)):
            time.sleep(0.05)
            yield b" "


def test_un_cuerpo_que_gotea_no_pasa_de_la_pared(monkeypatch):
    """The real `httpx.Client` and `Response` over a slow byte stream."""
    _pared_corta(monkeypatch)
    transporte = httpx.MockTransport(
        lambda _pedido: httpx.Response(200, stream=_Goteo())
    )
    monkeypatch.setattr(
        systemone,
        "_abrir_cliente_httpx",
        lambda _plazo: httpx.Client(transport=transporte, trust_env=False),
    )

    _falla_dentro_de_la_pared()

    assert _no_quedan_hilos()


@pytest.fixture
def servidor(monkeypatch):
    """A one-connection loopback server behind the real client and transport."""
    parar = threading.Event()
    escucha = socket.create_server(("127.0.0.1", 0))
    escucha.settimeout(DURA_S)
    hilos = []

    def arrancar(conducta, esquema="http"):
        recibido = bytearray()

        def servir():
            with contextlib.suppress(OSError):
                conexion, _ = escucha.accept()
                with conexion:
                    conexion.settimeout(DURA_S)
                    conducta(conexion, parar, recibido)

        hilo = threading.Thread(target=servir, daemon=True)
        hilo.start()
        hilos.append(hilo)
        puerto = escucha.getsockname()[1]
        monkeypatch.setattr(
            systemone, "URL", f"{esquema}://127.0.0.1:{puerto}/v1/systemone"
        )
        return recibido, hilo

    yield arrancar
    parar.set()
    escucha.close()
    for hilo in hilos:
        hilo.join(DURA_S)


def _gotear(conexion, parar):
    for _ in range(int(DURA_S / 0.05)):
        if parar.wait(0.05):
            return
        conexion.sendall(b"a")


def _gotea_las_cabeceras(conexion, parar, recibido):
    recibido.extend(conexion.recv(65536))
    conexion.sendall(b"HTTP/1.1 200 OK\r\nX-Goteo: ")
    _gotear(conexion, parar)


def _gotea_el_cuerpo(conexion, parar, recibido):
    recibido.extend(conexion.recv(65536))
    conexion.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 100000\r\n\r\n")
    _gotear(conexion, parar)


def _calla_a_media_cabecera(conexion, parar, recibido):
    recibido.extend(conexion.recv(65536))
    conexion.sendall(b"HTTP/1.1 200 OK\r\n")
    parar.wait(DURA_S)


def _anota_lo_que_llega(conexion, _parar, recibido):
    while trozo := conexion.recv(65536):
        recibido.extend(trozo)


@pytest.mark.parametrize(
    "conducta",
    [_gotea_las_cabeceras, _gotea_el_cuerpo, _calla_a_media_cabecera],
    ids=["goteo_de_cabeceras", "goteo_de_cuerpo", "silencio"],
)
def test_la_pared_corta_la_conexion_de_un_servidor_que_no_termina(
    monkeypatch, servidor, conducta
):
    _pared_corta(monkeypatch)
    # Generous per-operation timeouts, so only the wall can end these.
    monkeypatch.setattr(systemone, "MINIMO_S", DURA_S)
    recibido, _atendiendo = servidor(conducta)

    _falla_dentro_de_la_pared()

    assert _no_quedan_hilos()
    # The request had left: what was cut is a read in progress.
    assert recibido.startswith(b"POST /v1/systemone")


@pytest.fixture
def tls(tmp_path, monkeypatch):
    """A certificate for 127.0.0.1 the real client trusts; returns the server side."""
    clave = _par()
    nombre = _nombre("127.0.0.1")
    certificado = _certificar(
        clave, nombre, "127.0.0.1", clave.public_key(), clave.public_key(), ca=True
    )
    pem = tmp_path / "loopback.pem"
    pem.write_bytes(
        certificado.public_bytes(serialization.Encoding.PEM)
        + clave.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    del_servidor = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    del_servidor.load_cert_chain(certfile=str(pem))
    del_cliente = ssl.create_default_context(cafile=str(pem))
    monkeypatch.setattr(
        systemone,
        "_abrir_cliente_httpx",
        lambda _plazo: httpx.Client(verify=del_cliente, trust_env=False),
    )
    return del_servidor


def test_la_pared_corta_tambien_la_conexion_tls(monkeypatch, servidor, tls):
    """The TLS layer takes the socket over, and the cut must reach that one."""
    _pared_corta(monkeypatch)
    monkeypatch.setattr(systemone, "MINIMO_S", DURA_S)
    atendidas = []

    def calla(conexion, parar, _recibido):
        with tls.wrap_socket(conexion, server_side=True) as cifrada:
            atendidas.append(cifrada.recv(65536))
            cifrada.sendall(b"HTTP/1.1 200 OK\r\n")
            parar.wait(DURA_S)

    servidor(calla, "https")

    _falla_dentro_de_la_pared()

    assert _no_quedan_hilos()
    assert atendidas[0].startswith(b"POST /v1/systemone")


def test_un_apreton_tls_que_acaba_tarde_no_envia_nada(monkeypatch, servidor, tls):
    """A handshake cannot be woken, but the key never leaves past the wall."""
    _pared_corta(monkeypatch)
    monkeypatch.setattr(systemone, "MINIMO_S", DURA_S)
    recibido_cifrado = bytearray()

    def tarda(conexion, parar, _recibido):
        parar.wait(PARED * 3)
        with tls.wrap_socket(conexion, server_side=True) as cifrada:
            _anota_lo_que_llega(cifrada, parar, recibido_cifrado)

    _recibido, atendiendo = servidor(tarda, "https")

    _falla_dentro_de_la_pared()

    assert _no_quedan_hilos()
    atendiendo.join(HOLGURA)
    assert not atendiendo.is_alive()
    assert recibido_cifrado == b""


def test_la_resolucion_del_nombre_esta_dentro_de_la_pared(monkeypatch, servidor):
    """A resolver has no timeout of its own, and a late one sends nothing."""
    _pared_corta(monkeypatch)
    recibido, atendiendo = servidor(_anota_lo_que_llega)
    soltar = threading.Event()
    resolver = socket.getaddrinfo

    def lento(*args, **kwargs):
        soltar.wait(DURA_S)
        return resolver(*args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", lento)

    _falla_dentro_de_la_pared()

    soltar.set()
    assert _no_quedan_hilos()
    atendiendo.join(HOLGURA)
    assert not atendiendo.is_alive()
    assert recibido == b""
