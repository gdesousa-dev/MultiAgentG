"""El entorno que hereda el bash del agente no lleva credenciales del producto.

`sanitized_env` es una función pura del vendor. Se carga desde su fichero con
dos módulos mínimos (logger y redact, ajenos a lo que se comprueba) para no
depender de que el SDK completo sea importable en el entorno de pruebas.
"""

import importlib.util
import logging
import sys
from pathlib import Path
from types import ModuleType

COMMAND = (
    Path(__file__).resolve().parents[2]
    / "vendor"
    / "openhands"
    / "sdk"
    / "utils"
    / "command.py"
)


def _cargar(monkeypatch):
    logger = ModuleType("openhands.sdk.logger")
    logger.get_logger = logging.getLogger
    redact = ModuleType("openhands.sdk.utils.redact")
    redact.redact_text_secrets = lambda texto, *args, **kwargs: texto
    monkeypatch.setitem(sys.modules, "openhands.sdk.logger", logger)
    monkeypatch.setitem(sys.modules, "openhands.sdk.utils.redact", redact)
    spec = importlib.util.spec_from_file_location("_command_bajo_prueba", COMMAND)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def test_el_hijo_no_hereda_credenciales_del_producto(monkeypatch):
    modulo = _cargar(monkeypatch)
    entorno = {
        "PATH": "/bin",
        "HOME": "/home/u",
        "MAG_AUTH_TOKEN": "token-del-servidor",
        "MAG_BRAIN_NVIDIA_API_KEY": "clave-de-proveedor",
        "MAG_GITHUB_TOKEN": "token-de-github",
        "OH_SECRET_KEY": "clave-de-cifrado",
        "OH_SESSION_API_KEYS_0": "sesion",
    }
    limpio = modulo.sanitized_env(entorno)
    assert limpio["PATH"] == "/bin"
    assert limpio["HOME"] == "/home/u"
    for nombre in (
        "MAG_AUTH_TOKEN",
        "MAG_BRAIN_NVIDIA_API_KEY",
        "MAG_GITHUB_TOKEN",
        "OH_SECRET_KEY",
        "OH_SESSION_API_KEYS_0",
    ):
        assert nombre not in limpio, nombre
