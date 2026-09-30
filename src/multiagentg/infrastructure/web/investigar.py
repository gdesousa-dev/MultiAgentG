"""Investigar en internet: endpoint fino sobre la API de Tavily.

Sin MCP ni deps nuevas: HTTPS estándar con la clave solo desde el entorno
(TAVILY_API_KEY). Sin clave → 400 honesto, no humo.
"""

import json
import urllib.request


class InvestigacionError(ValueError):
    """Fallo al investigar (red, clave o respuesta)."""


def investigar(
    consulta: str, api_key: str = "", max_resultados: int = 5
) -> list[dict[str, str]]:
    """[{titulo, url, resumen}] o [] (vacío también es respuesta válida)."""
    if not api_key:
        raise InvestigacionError("falta TAVILY_API_KEY en el entorno")
    cuerpo = json.dumps(
        {
            "query": consulta,
            "max_results": max(1, min(max_resultados, 10)),
            "include_answer": False,
        }
    ).encode()
    pedido = urllib.request.Request(
        "https://api.tavily.com/search",
        data=cuerpo,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(pedido, timeout=30) as respuesta:
            datos = json.loads(respuesta.read().decode("utf-8"))
    except Exception as exc:
        raise InvestigacionError(f"Tavily no respondió: {exc}") from exc
    salida = []
    resultados = datos.get("results") if isinstance(datos, dict) else None
    for item in resultados or []:
        if not isinstance(item, dict):
            continue
        salida.append(
            {
                "titulo": str(item.get("title", "")),
                "url": str(item.get("url", "")),
                "resumen": str(item.get("content", ""))[:500],
            }
        )
    return salida
