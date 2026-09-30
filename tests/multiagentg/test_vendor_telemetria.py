"""El agente no aborta al leer el uso de tokens de un proveedor compatible.

`Telemetry._cache_buckets` es una función pura del vendor. Se extrae del
fichero con `ast` y se ejecuta con los tipos reales de litellm, para no
depender de que el SDK completo sea importable en el entorno de pruebas.
"""

import ast
from pathlib import Path

from litellm.types.llms.openai import ResponseAPIUsage
from litellm.types.utils import PromptTokensDetailsWrapper, Usage

TELEMETRY = (
    Path(__file__).resolve().parents[2]
    / "vendor"
    / "openhands"
    / "sdk"
    / "llm"
    / "utils"
    / "telemetry.py"
)


def _cache_buckets():
    arbol = ast.parse(TELEMETRY.read_text(encoding="utf-8"))
    clase = next(
        n for n in arbol.body if isinstance(n, ast.ClassDef) and n.name == "Telemetry"
    )
    funcion = next(
        n
        for n in clase.body
        if isinstance(n, ast.FunctionDef) and n.name == "_cache_buckets"
    )
    funcion.decorator_list = []
    espacio = {"Usage": Usage, "ResponseAPIUsage": ResponseAPIUsage}
    modulo = ast.Module(body=[funcion], type_ignores=[])
    exec(compile(modulo, str(TELEMETRY), "exec"), espacio)
    return espacio["_cache_buckets"]


def _uso(detalles):
    return Usage(
        prompt_tokens=5,
        completion_tokens=2,
        total_tokens=7,
        prompt_tokens_details=detalles,
    )


def test_uso_sin_cache_creation_tokens_no_revienta():
    """litellm marca el campo como establecido pero el objeto no lo tiene."""
    detalles = PromptTokensDetailsWrapper(cached_tokens=3)
    assert "cache_creation_tokens" in detalles.model_fields_set
    assert _cache_buckets()(_uso(detalles)) == (3, 0)


def test_uso_con_cache_creation_tokens_se_respeta():
    detalles = PromptTokensDetailsWrapper(cached_tokens=3, cache_creation_tokens=7)
    assert _cache_buckets()(_uso(detalles)) == (3, 7)
