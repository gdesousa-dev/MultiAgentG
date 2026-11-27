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

from fnmatch import fnmatchcase

from multiagentg.application.gate_rutas import Variables, es_incierta, forma_canonica
from multiagentg.domain.risk.reglas import VEREDICTOS, Regla, regla_ganadora

__all__ = [
    "HERRAMIENTA_EXTERNA",
    "forma_fuera",
    "fuera_del_proyecto",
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


def forma_fuera(
    texto: str, variables: Variables, cwd: str | None, proyecto: str | None
) -> tuple[str, bool]:
    """La forma canónica de `texto` y si cae fuera del proyecto.

    Una ruta que todavía no se sabe qué es (con `$x` o comodines sin resolver)
    no se puede demostrar fuera: se devuelve con `False` y quien decide la trata
    como incierta, que es lo que ya hace la puerta con ella.
    """
    canonica = forma_canonica(texto, variables, cwd)
    if not canonica or es_incierta(canonica):
        return canonica, False
    return canonica, fuera_del_proyecto(canonica, proyecto)


def _reglas_externas(reglas: tuple[Regla, ...], variables: Variables) -> tuple[Regla, ...]:
    """Las reglas de la familia, con su patrón expandido como se expande la ruta.

    `forma_canonica` sobre el patrón hace que `~/docs/*`, `$HOME/docs/*` y la
    ruta absoluta escrita a mano sean el mismo patrón: el que escribe la regla
    la escribe como la ve, y la comparación es contra la ruta ya expandida.
    """
    expandidas = []
    for regla in reglas:
        if regla.herramienta.lower() != HERRAMIENTA_EXTERNA:
            continue
        if regla.veredicto not in VEREDICTOS:
            continue
        patron = forma_canonica(regla.patron, variables, None) or regla.patron
        expandidas.append(Regla(HERRAMIENTA_EXTERNA, patron, regla.veredicto))
    return tuple(expandidas)


def veredicto_externo(
    reglas: tuple[Regla, ...],
    canonica: str,
    variables: Variables,
    cwd: str | None = None,
) -> str:
    """`allow`/`ask`/`deny` para una ruta fuera del proyecto.

    La misma deliberación que las demás familias: gana la ÚLTIMA regla
    coincidente y, si ninguna coincide, `ask`. Que el defecto sea `ask` y no
    `allow` es la regla dura de la frontera: ninguna ruta fuera del proyecto se
    permite porque sí.
    """
    if not canonica:
        return DEFECTO_EXTERNO
    externas = _reglas_externas(reglas, variables)
    if not externas:
        return DEFECTO_EXTERNO
    ganadora = regla_ganadora(externas, HERRAMIENTA_EXTERNA, canonica)
    return ganadora.veredicto if ganadora is not None else DEFECTO_EXTERNO


def casa_con_patron(canonica: str, patron: str, variables: Variables) -> bool:
    """True si la ruta canónica casa con el patrón de la familia, ya expandido.

    Es la comparación suelta, para quien necesita saber si una regla concreta
    alcanza una ruta sin recorrer todas (una pantalla, un motivo).
    """
    expandido = forma_canonica(patron, variables, None) or patron
    return fnmatchcase(canonica.casefold(), expandido.casefold())