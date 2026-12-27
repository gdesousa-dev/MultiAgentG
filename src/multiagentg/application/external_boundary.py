"""La frontera externa: lo que cae fuera del proyecto pregunta o se deniega.

El proyecto es el espacio de trabajo de la conversación. Dentro de él mandan las
reglas `read`/`edit` de `permisos.toml` como siempre; una ruta que SALE de él es
otra cosa: leerla alcanza lo que el proyecto no gobierna, así que su defecto
tiene que ser preguntar o denegar, NUNCA permitir. La regla `read *` en allow,
que es la que viene por defecto, dejaría pasar cualquier ruta absoluta en un
modo que no pregunta, y una ruta fuera del proyecto no es una preferencia del
usuario: es el riesgo de paridad §5 del informe.

Aquí decide eso, con lo que ya existe y sin una vía paralela:

- la expansión de `~`, `$HOME`, `$env:HOME`, `%USERPROFILE%`… es la de
  `application.gate_rutas` (`forma_canonica`): la MISMA con que la puerta
  compara las rutas protegidas y las reglas, para que una ruta se expanda igual
  que como la escribe el shell;
- las reglas son las mismas `Regla` de `domain.risk.reglas`, con una familia
  propia: `external_directory`. Gana la última que coincida, como en las demás,
  y SIN regla coincidente el veredicto es `ask`: preguntar, no permitir.

Una regla de la familia se escribe con la ruta tal como se ve fuera del
proyecto, y su patrón se expande igual que la ruta sobre la que se prueba, así
que cualquiera de estas tres es la misma regla:

    [[reglas]]
    herramienta = "external_directory"
    patron = "C:/Users/yo/docs/*"        # o ~/docs/*, o $HOME/docs/*
    veredicto = "allow"

Y las otras dos, sobre cualquier ruta que no case con ninguna:

    patron = "*"          veredicto = "ask"    # preguntar siempre (el defecto)
    patron = "/etc/*"     veredicto = "deny"   # denegar sin preguntar

Ninguna ruta fuera del proyecto se lee sin haber pasado por aquí. Quien decide
es la puerta (`application.command_gate`), que llama a `veredicto_externo` con
la forma canónica de la ruta y el proyecto; este módulo no lee nada, no toca el
disco y no sabe qué hay en cada ruta.
"""

from multiagentg.application.gate_rutas import (
    Variables,
    es_incierta,
    forma_canonica,
    formas_canonicas,
)
from multiagentg.domain.risk.reglas import (
    VEREDICTOS,
    Regla,
    names_tool,
    regla_ganadora,
)

__all__ = [
    "HERRAMIENTA_EXTERNA",
    "forma_fuera",
    "fuera_del_proyecto",
    "prefacio_cierto",
    "regla_externa",
    "veredicto_externo",
]

#: La familia de reglas que gobierna lo que cae fuera del proyecto. Es una
#: herramienta más de `permisos.toml`, como `read`, `edit` y `bash`: el validador
#: de `mag_api` no tiene lista cerrada de herramientas, así que una fila con
#: este nombre se guarda y se lee como cualquier otra.
HERRAMIENTA_EXTERNA = "external_directory"

#: Lo que se responde cuando ninguna regla de la familia coincide: preguntar.
#: No es `allow`: el defecto de esta familia es el lado que frena.
DEFECTO_EXTERNO = "ask"

#: Lo que hace que una ruta no se sepa entera hasta que el shell la expanda.
_INCIERTOS = "*?[`{$"


def fuera_del_proyecto(canonica: str, proyecto: str | None) -> bool:
    """True si la forma canónica de una ruta cae fuera del proyecto.

    El proyecto es el espacio de trabajo de la conversación. Sin proyecto no hay
    frontera que comparar: sin él la ruta no se puede demostrar fuera, y esta
    familia no inventa una negativa.
    """
    if not canonica or not proyecto:
        return False
    raiz = forma_canonica(proyecto, (), None).rstrip("/")
    if not raiz:
        return False
    ruta = canonica.rstrip("/")
    if ruta == raiz:
        return False
    return not ruta.casefold().startswith(raiz.casefold() + "/")


def prefacio_cierto(canonica: str) -> str:
    """El tramo de la ruta que se sabe sin expandir (sin comodines ni variables).

    `~/docs/*/x` expandida es `/home/yo/docs/*/x`, y su prefacio cierto es
    `/home/yo/docs`: lo que venga después puede ser cualquiera, pero cae bajo
    ese tramo. Es el mismo criterio con que la puerta mira los comodines que
    pueden alcanzar una ruta protegida (`gate_rutas._comodin_alcanza`): si el
    prefacio cae fuera del proyecto, lo que el comodín saque también.
    """
    if not es_incierta(canonica):
        return canonica
    for indice, caracter in enumerate(canonica):
        if caracter in _INCIERTOS:
            return canonica[:indice].rstrip("/")
    return canonica


def forma_fuera(
    texto: str, variables: Variables, cwd: str | None, proyecto: str | None
) -> tuple[str, bool]:
    """La forma canónica de `texto` y si cae fuera del proyecto.

    Una ruta que todavía no se sabe entera (comodín o variable sin resolver) se
    mide por su prefacio cierto: lo que el shell saque de ahí cae bajo ese
    tramo, así que fuera del proyecto se demuestra igual. Un operando que es
    SOLO un comodín (`cat *`) se mide por el directorio desde el que se
    expande, que es el único sitio donde lo que saque puede caer.

    Si el texto puede nombrar más de un fichero (`formas_canonicas`), basta que uno
    caiga fuera, y ese es el que vuelve.
    """
    medidas = [
        _medida(canonica, variables, cwd, proyecto)
        for canonica in formas_canonicas(texto, variables, cwd)
    ]
    return next((medida for medida in medidas if medida[1]), medidas[0])


def _medida(
    canonica: str, variables: Variables, cwd: str | None, proyecto: str | None
) -> tuple[str, bool]:
    if not canonica:
        return canonica, False
    if not es_incierta(canonica):
        return canonica, fuera_del_proyecto(canonica, proyecto)
    # El prefacio se absolutiza antes de compararlo: una ruta relativa con
    # comodín (`src/*/a.py`) tiene su prefacio dentro del proyecto, no fuera.
    prefacio = forma_canonica(prefacio_cierto(canonica), variables, cwd)
    if not prefacio:
        # Un operando que es SOLO un comodín (`cat *`): lo que saque de él cae
        # bajo el directorio desde el que se expande, y ese sí se sabe.
        prefacio = forma_canonica(cwd or "", variables, None)
    return canonica, bool(prefacio) and fuera_del_proyecto(prefacio, proyecto)


def _reglas_externas(
    reglas: tuple[Regla, ...], variables: Variables
) -> tuple[Regla, ...]:
    """Las reglas de la familia, con su patrón expandido como se expande la ruta.

    `forma_canonica` sobre el patrón hace que `~/docs/*`, `$HOME/docs/*` y la
    ruta absoluta escrita a mano sean el mismo patrón: el que escribe la regla
    la escribe como la ve, y la comparación es contra la ruta ya expandida.
    """
    expandidas = []
    for regla in reglas:
        if not names_tool(regla, HERRAMIENTA_EXTERNA):
            continue
        if regla.veredicto not in VEREDICTOS:
            continue
        patron = forma_canonica(regla.patron, variables, None) or regla.patron
        expandidas.append(Regla(HERRAMIENTA_EXTERNA, patron, regla.veredicto))
    return tuple(expandidas)


def regla_externa(
    reglas: tuple[Regla, ...], canonica: str, variables: Variables
) -> Regla | None:
    """La regla de la familia que gobierna esa ruta, o None si ninguna.

    Es la que da el motivo cuando la frontera deniega: el patrón que coincidió
    se ve en el mensaje, como con las reglas `read` y `edit`.
    """
    if not canonica:
        return None
    return regla_ganadora(
        _reglas_externas(reglas, variables), HERRAMIENTA_EXTERNA, canonica
    )


def veredicto_externo(
    reglas: tuple[Regla, ...],
    canonica: str,
    variables: Variables,
) -> str:
    """`allow`/`ask`/`deny` para una ruta fuera del proyecto.

    La misma deliberación que las demás familias: gana la ÚLTIMA regla
    coincidente y, si ninguna coincide, `ask`. Que el defecto sea `ask` y no
    `allow` es la regla dura de la frontera: ninguna ruta fuera del proyecto se
    permite porque sí.
    """
    ganadora = regla_externa(reglas, canonica, variables)
    return ganadora.veredicto if ganadora is not None else DEFECTO_EXTERNO
