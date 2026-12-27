"""Una conversación arrendada por un servidor que murió se puede abrir ya.

El servidor vendido marca cada conversación abierta con su pid y un plazo de
45 s. Quien llega después puede tomarla antes del plazo si ese proceso ya no
existe; en Windows la pregunta por un proceso muerto fallaba y se leía como
«vivo», así que tras un cierre forzado la conversación contestaba 404 hasta que
vencía (spec 028, A028-behaviour-02). El vendor se importa en un proceso aparte,
como en `test_vendor_estado.py`.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

from tests.multiagentg.plazos import PLAZO_PROCESO_S

RAIZ = Path(__file__).resolve().parents[2]

SONDA = r"""
import json, socket, subprocess, sys, time
from pathlib import Path

from openhands.agent_server.conversation_lease import (
    ConversationLease,
    ConversationLeaseHeldError,
    _is_pid_alive,
)

carpeta = Path(sys.argv[1])
visto = {}


def hijo():
    proceso = subprocess.Popen(
        [sys.executable, "-c", "print('listo', flush=True); input()"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
    )
    proceso.stdout.readline()
    return proceso


def arrendada_por(pid):
    (carpeta / "owner_lease.json").write_text(json.dumps({
        "owner_instance_id": "otro", "generation": 3,
        "expires_at": time.time() + 3600,
        "owner_host": socket.gethostname(), "owner_pid": pid,
    }))
    try:
        return ConversationLease(
            conversation_dir=carpeta, owner_instance_id="yo"
        ).claim().generation
    except ConversationLeaseHeldError:
        return "arrendada"


vivo = hijo()
visto["de_un_vivo"] = arrendada_por(vivo.pid)
visto["sigue_vivo"] = vivo.poll() is None
vivo.kill()
vivo.wait()
# Con el proceso muerto y su identificador todavía en manos de su padre.
visto["de_un_muerto"] = arrendada_por(vivo.pid)
vivo.stdin.close()
vivo.stdout.close()
muerto = vivo.pid
del vivo
visto["de_un_muerto_olvidado"] = arrendada_por(muerto)
visto["de_nadie"] = [_is_pid_alive(0), _is_pid_alive(-1)]
print("RESULTADO " + json.dumps(visto))
"""


def test_el_arrendamiento_de_un_proceso_muerto_no_cierra_la_conversacion(
    tmp_path: Path,
) -> None:
    hecho = subprocess.run(
        [sys.executable, "-c", SONDA, str(tmp_path)],
        env=os.environ
        | {"PYTHONPATH": os.pathsep.join([str(RAIZ / "src"), str(RAIZ / "vendor")])},
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=PLAZO_PROCESO_S,
    )
    lineas = [x for x in hecho.stdout.splitlines() if x.startswith("RESULTADO ")]
    assert lineas, hecho.stdout + hecho.stderr
    assert json.loads(lineas[0].removeprefix("RESULTADO ")) == {
        "de_un_vivo": "arrendada",
        "sigue_vivo": True,
        "de_un_muerto": 4,
        "de_un_muerto_olvidado": 4,
        "de_nadie": [False, False],
    }
