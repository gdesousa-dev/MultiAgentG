"""The persisted state is read as UTF-8, whatever the platform's default is.

The vendored service read `base_state.json` with `read_text()` and no encoding,
so on Windows it decoded a UTF-8 file with cp1252 and a state carrying its own
characters failed with `'charmap' codec can't decode byte 0x9d` — a 500 on
`GET /api/conversations/{id}`, which is what killed the automation run of P-103's
end-to-end proof. On Linux the platform encoding is already UTF-8, so the defect
is invisible there.

The second test is the cheap invariant, and the first one proves the same thing
end to end: what the loader hands to the schema is UTF-8 text, not the platform's
decoding of it.
"""

import json
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
SERVICIO = RAIZ / "vendor" / "openhands" / "agent_server" / "conversation_service.py"


def test_el_estado_con_sus_caracteres_se_lee_por_el_cargador_del_servicio(tmp_path):
    """The loader hands UTF-8 text to the schema, whatever the platform default.

    It runs in a subprocess because the vendored tree is not on the suite's path
    (the pattern of `test_vendor_estado.py`). The schema validator is spied on
    instead of fed a real state, so what is measured is exactly the invariant:
    what `_load_persisted_state_sync` READS, not the shape of a state.
    """
    import os

    conversaciones = tmp_path / "conversations"
    carpeta = conversaciones / ("a" * 32)
    carpeta.mkdir(parents=True)
    texto = "turno con — guion y acento: sí"
    (carpeta / "base_state.json").write_text(
        json.dumps({"nota": texto}, ensure_ascii=False), encoding="utf-8"
    )

    soneda = (
        "import sys\n"
        "from pathlib import Path\n"
        f"sys.path.insert(0, {str(RAIZ / 'vendor')!r})\n"
        f"sys.path.insert(0, {str(RAIZ / 'src')!r})\n"
        "from multiagentg.infrastructure.agent_server import agent_server\n"
        "import openhands.agent_server.conversation_service as cs\n"
        "vistos = []\n"
        "def espia(carga, **kwargs):\n"
        "    vistos.append(carga)\n"
        "    return None\n"
        "cs.ConversationState.model_validate_json = staticmethod(espia)\n"
        "servicio = cs.ConversationService(Path(sys.argv[1]))\n"
        "from uuid import UUID\n"
        "servicio._load_persisted_state_sync(UUID('a' * 32))\n"
        "print('OK', bool(vistos) and '\\u2014' in vistos[0] and 's\\u00ed' in vistos[0])\n"
        "print('LEIDO', repr(vistos[0])[:80] if vistos else 'NADA')\n"
    )
    entorno = dict(os.environ)
    entorno["PYTHONPATH"] = os.pathsep.join([str(RAIZ / "vendor"), str(RAIZ / "src")])
    resultado = subprocess.run(
        [sys.executable, "-c", soneda, str(conversaciones)],
        env=entorno,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
    )
    assert "OK True" in resultado.stdout, resultado.stdout + resultado.stderr[-2000:]


def test_El_fichero_del_estado_se_lee_con_utf8_explicito():
    """The reads of the state and the meta say which encoding they use."""
    texto = SERVICIO.read_text(encoding="utf-8")
    for linea in texto.splitlines():
        pelada = linea.strip()
        if pelada.startswith("#") or "read_text()" in pelada:
            continue
        if ".read_text(" in pelada:
            assert "encoding=" in pelada, (
                f"a read without its encoding, the trap of this defect: {pelada!r}"
            )
