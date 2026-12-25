"""System One structured decisions: request and response contracts (domain).

Capa: domain (0). Pure rules over the decoded JSON values of the TypeSafe
System One contract: which request shapes this product accepts, which three
text question families exist and how each answer must correspond to its
question. No HTTP, no environment, no clock, and no value coercion: the same
parsed value that comes in goes out, so unknown members survive and nothing is
serialized back.

The official contract is TypeSafe's OpenAPI for `POST /v1/systemone`
(`https://api.typesafe.ai/openapi.json`): `model`, `state` and `questions` in;
`model`, `answers` and `usage` out. What this module adds is the product's own
reading of it: only `noul`, `choice` and `score` are local-compatible, so the
`box` question family, top-level `assets` and the multipart flow are refused
before any upstream traffic.

Why nothing is coerced: `instructions` and the criteria values accept a string,
an object or an array, and the model may read each shape differently. Flattening
them into text would change the question. The answer is held to the same rule:
it is checked for structure and correspondence, never recomputed, and the
route returns the original decoded value.

Because the value goes on as it is, what cannot be written back as JSON is
refused on both sides: a non-finite number, a string that is not valid Unicode
text and a body nested past `PROFUNDIDAD_MAXIMA`.
"""

import math
from collections.abc import Mapping

#: The question families this route accepts. `box` is refused: it needs images.
TIPOS_DE_PREGUNTA = ("noul", "choice", "score")

#: Ceilings the official schema declares for the structured families.
MAXIMO_CHOICE = 255
MAXIMO_SCORE = 10

#: Containers nested in one body, the body itself included: far beyond what a
#: question needs and far below where the JSON reader or writer gives up.
PROFUNDIDAD_MAXIMA = 128

#: Members that only make sense with the image flow this route does not have.
MIEMBROS_CON_IMAGENES = ("assets", "box")

_FALTA = object()

#: What a text-valued member may be: the three shapes the model reads.
_VALORES_DE_TEXTO = (str, dict, list)


class ErrorDeEsquema(ValueError):
    """The value does not follow the contract; `motivos` says why, one per line.

    It is the only failure of this module: the route turns it into its 422 for
    a request and into its 502 for a success body that does not correspond.
    """

    def __init__(self, motivos: list[str]) -> None:
        self.motivos = motivos
        super().__init__("; ".join(motivos))


def validar_peticion(valor: object) -> dict:
    """The request as it arrived when it follows the contract, or ErrorDeEsquema.

    The returned dict is the SAME object: this checks, it does not build a
    normalized copy. `model` keeps its exact text (surrounding spaces included)
    and every unknown member is left where it was.
    """
    _comprobar_representable(valor, "body")
    if not isinstance(valor, dict):
        raise ErrorDeEsquema(["body: an object is required"])
    motivos: list[str] = [
        f"body.{miembro}: not supported by this route (text questions only)"
        for miembro in MIEMBROS_CON_IMAGENES
        if miembro in valor
    ]
    modelo = valor.get("model", _FALTA)
    if not isinstance(modelo, str) or not modelo.strip():
        motivos.append("body.model: a string with non-blank text is required")
    estado = valor.get("state", _FALTA)
    if estado is _FALTA:
        motivos.append("body.state: required")
    elif not isinstance(estado, (str, dict, list)):
        motivos.append("body.state: a string, object or array is required")
    preguntas = valor.get("questions", _FALTA)
    if not isinstance(preguntas, dict) or not preguntas:
        motivos.append(
            "body.questions: an object with at least one named question is required"
        )
    else:
        for nombre, pregunta in preguntas.items():
            motivos.extend(_motivos_de_pregunta(nombre, pregunta))
    if motivos:
        raise ErrorDeEsquema(motivos)
    return valor


def _comprobar_representable(valor: object, donde: str) -> None:
    """ErrorDeEsquema for a decoded value that cannot be written back as JSON.

    A JSON reader hands over `NaN`, infinities (`1e999` too), lone surrogates
    and any depth. The walk keeps its own stack instead of recursing, and the
    reason never repeats the value: it travels in an HTTP answer.
    """
    pendientes: list[tuple[object, int]] = [(valor, 1)]
    while pendientes:
        actual, nivel = pendientes.pop()
        if isinstance(actual, (dict, list)):
            if nivel > PROFUNDIDAD_MAXIMA:
                raise ErrorDeEsquema(
                    [f"{donde}: nested deeper than {PROFUNDIDAD_MAXIMA} levels"]
                )
            if isinstance(actual, dict):
                pendientes.extend((clave, nivel + 1) for clave in actual)
                actual = actual.values()
            pendientes.extend((hijo, nivel + 1) for hijo in actual)
        elif isinstance(actual, str):
            try:
                actual.encode("utf-8")
            except UnicodeEncodeError as exc:
                raise ErrorDeEsquema(
                    [f"{donde}: a string is not valid Unicode text"]
                ) from exc
        elif isinstance(actual, float) and not math.isfinite(actual):
            raise ErrorDeEsquema([f"{donde}: a number is not finite"])


def _motivos_de_pregunta(nombre: str, pregunta: object) -> list[str]:
    donde = f"body.questions.{nombre}"
    if not isinstance(pregunta, dict):
        return [f"{donde}: an object is required"]
    tipo = pregunta.get("type", _FALTA)
    if tipo not in TIPOS_DE_PREGUNTA:
        return [f"{donde}.type: one of noul, choice or score is required"]
    motivos: list[str] = []
    if "instructions" in pregunta and not _es_texto(
        pregunta["instructions"], nulo=True
    ):
        motivos.append(
            f"{donde}.instructions: a string, object, array or null is allowed"
        )
    if tipo == "noul":
        motivos.extend(_motivos_de_noul(donde, pregunta))
    elif tipo == "choice":
        motivos.extend(_motivos_de_choice(donde, pregunta))
    else:
        motivos.extend(_motivos_de_score(donde, pregunta))
    return motivos


def _motivos_de_noul(donde: str, pregunta: Mapping) -> list[str]:
    """Noul needs only `type`; criteria is optional, null or an object of two sides."""
    if "criteria" not in pregunta:
        return []
    criterios = pregunta["criteria"]
    if criterios is None:
        return []
    if not isinstance(criterios, dict):
        return [f"{donde}.criteria: an object or null is allowed"]
    return [
        f"{donde}.criteria.{lado}: a string, object, array or null is allowed"
        for lado in ("true", "false")
        if lado in criterios and not _es_texto(criterios[lado], nulo=True)
    ]


def _motivos_de_choice(donde: str, pregunta: Mapping) -> list[str]:
    criterios = pregunta.get("criteria", _FALTA)
    if criterios is _FALTA:
        return [f"{donde}.criteria: required"]
    if not isinstance(criterios, dict):
        return [f"{donde}.criteria: an object is required"]
    if not 1 <= len(criterios) <= MAXIMO_CHOICE:
        return [f"{donde}.criteria: between 1 and {MAXIMO_CHOICE} choices are required"]
    return [
        f"{donde}.criteria.{clave}: a string, object, array or null is allowed"
        for clave, valor in criterios.items()
        if not _es_texto(valor, nulo=True)
    ]


def _motivos_de_score(donde: str, pregunta: Mapping) -> list[str]:
    criterios = pregunta.get("criteria", _FALTA)
    if criterios is _FALTA:
        return [f"{donde}.criteria: required"]
    if not isinstance(criterios, list):
        return [f"{donde}.criteria: an array is required"]
    if not 1 <= len(criterios) <= MAXIMO_SCORE:
        return [f"{donde}.criteria: between 1 and {MAXIMO_SCORE} levels are required"]
    return [
        f"{donde}.criteria[{indice}]: a string, object or array is required"
        for indice, valor in enumerate(criterios)
        if not _es_texto(valor)
    ]


def _es_texto(valor: object, *, nulo: bool = False) -> bool:
    """One of the three text shapes, or null where the contract allows it."""
    if valor is None:
        return nulo
    return isinstance(valor, _VALORES_DE_TEXTO)


def _es_numero(valor: object) -> bool:
    """A JSON number: an integer or a float, and never a boolean."""
    return isinstance(valor, (int, float)) and not isinstance(valor, bool)


def _es_entero(valor: object) -> bool:
    """A JSON integer: a boolean is not one, even though Python says it is."""
    return isinstance(valor, int) and not isinstance(valor, bool)


def validar_respuesta(valor: object, preguntas: Mapping) -> dict:
    """The success body, if every answer corresponds to its question.

    It checks structure and correspondence only: the answer family matches the
    question, the named choice is one of the requested criteria, the probability
    and legend keys are the criteria's, and the metadata is well formed. It
    never recomputes a confidence, a probability sum or a weighted score, and
    never rejects a value for numeric range: the model said it, it is shown.

    The returned dict is the SAME object, so the caller returns what arrived.
    """
    _comprobar_representable(valor, "response")
    if not isinstance(valor, dict):
        raise ErrorDeEsquema(["response: an object is required"])
    motivos: list[str] = []
    if not isinstance(valor.get("model"), str):
        motivos.append("response.model: a string is required")
    motivos.extend(_motivos_de_uso(valor.get("usage", _FALTA)))
    respuestas = valor.get("answers", _FALTA)
    if not isinstance(respuestas, dict):
        motivos.append("response.answers: an object is required")
    else:
        motivos.extend(
            f"response.answers.{nombre}: missing"
            for nombre in sorted(set(preguntas) - set(respuestas))
        )
        motivos.extend(
            f"response.answers.{nombre}: not a requested question"
            for nombre in sorted(set(respuestas) - set(preguntas))
        )
        for nombre, respuesta in respuestas.items():
            if nombre in preguntas:
                motivos.extend(_motivos_de_answer(nombre, respuesta, preguntas[nombre]))
    if motivos:
        raise ErrorDeEsquema(motivos)
    return valor


def _motivos_de_uso(uso: object) -> list[str]:
    if uso is _FALTA:
        return ["response.usage: required"]
    if not isinstance(uso, dict):
        return ["response.usage: an object is required"]
    motivos = []
    for campo in ("input_tokens", "output_tokens"):
        valor = uso.get(campo, _FALTA)
        if valor is _FALTA:
            motivos.append(f"response.usage.{campo}: required")
        elif not _es_entero(valor):
            motivos.append(f"response.usage.{campo}: an integer is required")
    return motivos


def _motivos_de_answer(nombre: str, respuesta: object, pregunta: Mapping) -> list[str]:
    donde = f"response.answers.{nombre}"
    if not isinstance(respuesta, dict):
        return [f"{donde}: an object is required"]
    tipo = pregunta["type"]
    motivos: list[str] = []
    if respuesta.get("type") != tipo:
        motivos.append(f"{donde}.type: must be the question's type, {tipo}")
    if tipo == "noul":
        if not _es_numero(respuesta.get("noul", _FALTA)):
            motivos.append(f"{donde}.noul: a number is required")
    elif tipo == "choice":
        motivos.extend(
            _motivos_de_choice_answer(donde, respuesta, pregunta["criteria"])
        )
    else:
        motivos.extend(_motivos_de_score_answer(donde, respuesta, pregunta["criteria"]))
    return motivos


def _motivos_de_choice_answer(
    donde: str, respuesta: Mapping, criterios: Mapping
) -> list[str]:
    motivos = []
    eleccion = respuesta.get("choice", _FALTA)
    if not isinstance(eleccion, str) or eleccion not in criterios:
        motivos.append(f"{donde}.choice: one of the requested criteria is required")
    if not _es_numero(respuesta.get("confidence", _FALTA)):
        motivos.append(f"{donde}.confidence: a number is required")
    motivos.extend(
        _motivos_de_probabilidades(
            f"{donde}.probabilities",
            respuesta.get("probabilities", _FALTA),
            set(criterios),
        )
    )
    return motivos


def _motivos_de_score_answer(
    donde: str, respuesta: Mapping, criterios: list
) -> list[str]:
    esperadas = {str(indice) for indice in range(len(criterios))}
    motivos = []
    if not _es_numero(respuesta.get("score", _FALTA)):
        motivos.append(f"{donde}.score: a number is required")
    if not _es_numero(respuesta.get("confidence", _FALTA)):
        motivos.append(f"{donde}.confidence: a number is required")
    leyenda = respuesta.get("legend", _FALTA)
    if not isinstance(leyenda, dict):
        motivos.append(f"{donde}.legend: an object is required")
    else:
        if set(leyenda) != esperadas:
            motivos.append(
                f"{donde}.legend: keys must be the string indices of the criteria"
            )
        for indice, criterio in enumerate(criterios):
            clave = str(indice)
            if clave in leyenda and leyenda[clave] != criterio:
                motivos.append(
                    f"{donde}.legend.{clave}: must be the criterion at that position"
                )
    motivos.extend(
        _motivos_de_probabilidades(
            f"{donde}.probabilities",
            respuesta.get("probabilities", _FALTA),
            esperadas,
        )
    )
    return motivos


def _motivos_de_probabilidades(donde: str, valor: object, claves: set) -> list[str]:
    if not isinstance(valor, dict):
        return [f"{donde}: an object is required"]
    motivos = []
    if set(valor) != claves:
        motivos.append(f"{donde}: keys must match the question's criteria")
    motivos.extend(
        f"{donde}.{clave}: a number is required"
        for clave, numero in valor.items()
        if not _es_numero(numero)
    )
    return motivos
