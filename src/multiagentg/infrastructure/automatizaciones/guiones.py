"""Los guiones que una corrida puede ejecutar: solo los del producto.

El servicio vendido guarda cada automatización como un paquete (`tar.gz`) con un
guion de entrada, y en la nube lo sube a un entorno aislado y lo ejecuta tal cual,
instalando antes sus dependencias de PyPI. Aquí no hay entorno aislado que lo
contenga, así que no se ejecuta lo que traiga el paquete: se comprueba que cada
fichero ejecutable es **idéntico** (sha256) al guion que el producto lleva
vendido (`presets/`), y solo entonces se extrae. Todo lo demás del paquete son
datos (el texto de la tarea, repositorios, plugins) y se escribe sin ejecutarse.

Un paquete con otro guion, con un fichero que no se conoce, con rutas con
carpetas o con un tamaño fuera de tope se rechaza entero: una automatización
personalizada no se ejecuta en local (docs/specs/005-automations/tasks-r1.md).
"""

import hashlib
import io
import tarfile
from collections.abc import Mapping
from pathlib import Path

#: Ficheros del paquete que son datos: se escriben tal cual.
DATOS = frozenset(
    {"prompt.txt", "repos_config.json", "plugins_config.json", "experiment_config.json"}
)
#: Ficheros ejecutables: solo valen si coinciden con el guion vendido.
GUIONES = ("main.py", "finish_tool_hook.py")
#: El guion de instalación del servicio (instala el SDK de PyPI): aquí no se ejecuta ni se escribe.
IGNORADOS = frozenset({"setup.sh"})
CONOCIDOS = DATOS | IGNORADOS | frozenset(GUIONES)

TOPE_DE_FICHERO = 2 * 1024 * 1024
TOPE_TOTAL = 4 * 1024 * 1024


class GuionNoAdmitido(ValueError):
    """El paquete de la automatización no es uno de los que el producto ejecuta."""


def _carpeta_de_presets() -> Path:
    import openhands.automation.presets as presets

    return Path(presets.__file__).resolve().parent


def raiz_del_vendor() -> Path:
    """`vendor/`: la carpeta que hay que poner en `PYTHONPATH` del proceso de la corrida."""
    import openhands.automation as automation

    return Path(automation.__file__).resolve().parents[2]


def _huella(ruta: Path) -> str:
    # Igual que lo escribe el servicio al crear el paquete: se lee como texto
    # (saltos de línea normalizados) y se codifica en UTF-8, así la huella no
    # depende de cómo haya dejado el sistema los saltos de línea del árbol.
    return hashlib.sha256(ruta.read_text(encoding="utf-8").encode("utf-8")).hexdigest()


def huellas_admitidas() -> dict[str, frozenset[str]]:
    """Las huellas sha256 de cada guion ejecutable que el producto lleva."""
    presets = _carpeta_de_presets()
    return {
        "main.py": frozenset(
            {
                _huella(presets / "prompt" / "sdk_main.py"),
                _huella(presets / "plugin" / "sdk_main.py"),
            }
        ),
        "finish_tool_hook.py": frozenset({_huella(presets / "finish_tool_hook.py")}),
    }


def _leer_paquete(paquete: bytes) -> dict[str, bytes]:
    """Los ficheros del paquete por nombre, con todas las comprobaciones de forma.

    Lanza `GuionNoAdmitido` ante un nombre desconocido, algo que no es un fichero
    suelto, un fichero o un total fuera de tope, o un paquete ilegible.
    """
    ficheros: dict[str, bytes] = {}
    total = 0
    try:
        with tarfile.open(fileobj=io.BytesIO(paquete), mode="r:gz") as contenedor:
            for miembro in contenedor.getmembers():
                nombre = miembro.name
                if miembro.isdir():
                    continue
                if not miembro.isfile() or nombre not in CONOCIDOS:
                    raise GuionNoAdmitido(
                        f"el paquete trae {nombre!r}, que el producto no ejecuta en "
                        "local: solo se admiten las automatizaciones de tipo preset"
                    )
                if miembro.size > TOPE_DE_FICHERO:
                    raise GuionNoAdmitido(
                        f"{nombre!r} pesa {miembro.size} bytes "
                        f"(el tope es {TOPE_DE_FICHERO})"
                    )
                fichero = contenedor.extractfile(miembro)
                contenido = fichero.read(TOPE_DE_FICHERO + 1) if fichero else b""
                total += len(contenido)
                if len(contenido) > TOPE_DE_FICHERO or total > TOPE_TOTAL:
                    raise GuionNoAdmitido(
                        "el paquete descomprimido pasa del tope de tamaño"
                    )
                ficheros[nombre] = contenido
    except (tarfile.TarError, OSError, EOFError) as e:
        raise GuionNoAdmitido(
            f"el paquete de la automatización no se puede leer: {e}"
        ) from e
    return ficheros


def comprobar_y_extraer(
    paquete: bytes,
    destino: Path,
    *,
    huellas: Mapping[str, frozenset[str]] | None = None,
) -> list[str]:
    """Extrae los ficheros admitidos del paquete en `destino`; devuelve sus nombres.

    No usa `extractall`: cada fichero se lee por su nombre, que tiene que estar en
    la lista, y se escribe en `destino/<nombre>`, así que ninguna ruta del paquete
    puede salirse de la carpeta. Nada se escribe hasta que todo el paquete pasa.
    `huellas` solo la cambian las pruebas; por defecto son las del producto.
    """
    ficheros = _leer_paquete(paquete)
    if "main.py" not in ficheros:
        raise GuionNoAdmitido("el paquete no trae main.py")
    admitidas = huellas if huellas is not None else huellas_admitidas()
    for nombre in GUIONES:
        if nombre not in ficheros:
            continue
        huella = hashlib.sha256(ficheros[nombre]).hexdigest()
        if huella not in admitidas[nombre]:
            raise GuionNoAdmitido(
                f"{nombre!r} no es el guion del producto (sha256 {huella[:12]}…): "
                "una automatización con guion propio, o creada con otra versión "
                "del producto, no se ejecuta; vuelve a crearla"
            )
    destino.mkdir(parents=True, exist_ok=True)
    escritos = []
    for nombre, contenido in ficheros.items():
        if nombre in IGNORADOS:
            continue
        (destino / nombre).write_bytes(contenido)
        escritos.append(nombre)
    return escritos
