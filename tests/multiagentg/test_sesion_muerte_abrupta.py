"""The live session survives a process that dies without saying goodbye (P-118).

The other file, `test_vendor_sesion_restaurada.py`, proves the session across two
processes that end cleanly: `subprocess.run` waits for the first one to finish
before the second one starts against the same data dir. A reboot of the machine
is not that: the process is gone with no chance to flush anything, and whatever
is on disk is what the next start finds. This file measures that case, which is
the one the owner's requirement means by "restart the PC and continue where it
was".

What is measured, and why each half matters:

- **The record is written atomically**, so a process killed in the middle of
  writing it leaves the previous one whole, not a half file. The mechanism is a
  temporary file plus `os.replace`, and this is the proof it works: the probe
  kills the writer while it writes in a loop, and the reader must find either
  the previous record or the new one, never a truncated one.
- **A record left by a dead process is read as a session**, not discarded: the
  conversation and the tray entries it names come back, which is exactly what
  makes the app reopen where the user was.
- **A record that is genuinely half-written is read as no session**, not as a
  broken one: the server still starts, and the next start simply does not resume
  instead of failing to boot.
- **The session token never comes back from disk**: it travels by the private
  channel (P-075), and the record holds no credential of any kind.

The API this file drives is the real one: `marcar_conversacion` and
`fijar_pendientes` each write the record themselves, because the tray and the
live conversation are two things the server updates as they change.
"""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

from multiagentg.infrastructure.agent_server.sesion_viva import (
    NOMBRE_DEL_FICHERO,
    SesionViva,
    abrir,
)

RAIZ = Path(__file__).resolve().parents[2]

UNA_CONVERSACION = "11111111-2222-3333-4444-555555555555"


# --- The probe: a writer that dies while writing ----------------------------


SONDA_ESCRITORA = r"""
import json
import os
import sys
from pathlib import Path

from multiagentg.infrastructure.agent_server.sesion_viva import (
    NOMBRE_DEL_FICHERO,
    SesionViva,
)

datos = Path(sys.argv[1])
vueltas = int(sys.argv[2])
# The conversation on disk, so the record the writer leaves is not stale when
# the reader in another process checks it against the same folder.
(datos / "conversations" / "11111111222233334444555555555555").mkdir(
    parents=True, exist_ok=True
)
sesion = SesionViva(datos / NOMBRE_DEL_FICHERO)
# The same conversation over and over, changing only the tray entry, so every
# write is a full record like the one the server leaves behind.
for i in range(vueltas):
    sesion.marcar_conversacion("11111111-2222-3333-4444-555555555555")
    sesion.fijar_pendientes(
        [{"tipo": "bash", "comando": "ls", "huella": "permiso-%d" % i}]
    )
# And it answers with what a reader in another process would find on disk, so
# the reboot side of the proof reads the same thing the writer left.
print("RESULTADO " + json.dumps({
    "conversacion": sesion.conversacion(),
    "pendientes": list(sesion.pendientes()),
    "existe": os.path.exists(sesion.ruta),
}))
"""


# --- The probe: a reader that reports what it found --------------------------


SONDA_LECTORA = r"""
import json
import os
import sys
from pathlib import Path

from multiagentg.infrastructure.agent_server.sesion_viva import (
    NOMBRE_DEL_FICHERO,
    SesionViva,
)

datos = Path(sys.argv[1])
sesion = SesionViva(datos / NOMBRE_DEL_FICHERO)
sesion.restaurar()
print("RESULTADO " + json.dumps({
    "conversacion": sesion.conversacion(),
    "pendientes": list(sesion.pendientes()),
    "existe": os.path.exists(sesion.ruta),
}))
"""


def _entorno(datos: Path) -> dict:
    entorno = dict(os.environ)
    entorno["PYTHONPATH"] = os.pathsep.join([str(RAIZ / "src"), str(RAIZ / "vendor")])
    entorno["MULTIAGENTG_HOME"] = str(datos / "home")
    entorno["HOME"] = str(datos / "home")
    entorno["USERPROFILE"] = str(datos / "home")
    entorno.pop("OH_PERSISTENCE_DIR", None)
    (datos / "home").mkdir(parents=True, exist_ok=True)
    return entorno


def _correr(sonda: str, datos: Path, *args: str) -> dict:
    proceso = subprocess.run(
        [sys.executable, "-c", sonda, str(datos), *args],
        cwd=datos,
        env=_entorno(datos),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
    )
    linea = [x for x in proceso.stdout.splitlines() if x.startswith("RESULTADO ")]
    assert linea, proceso.stdout[-3000:] + proceso.stderr[-3000:]
    return json.loads(linea[-1][len("RESULTADO ") :])


def _datos(tmp_path: Path) -> Path:
    d = tmp_path / "datos"
    d.mkdir()
    return d


def _carpeta_de_conversacion(datos: Path) -> Path:
    """The conversation on disk, the way the vendor names it: the id without
    dashes. A restored session points at a conversation that exists, which is
    what `restaurar` checks before trusting the record: without the folder the
    pointer is dropped as stale."""
    carpeta = datos / "conversations" / UNA_CONVERSACION.replace("-", "")
    carpeta.mkdir(parents=True, exist_ok=True)
    return carpeta


# --- The record is atomic: a death mid-write leaves no half file --------------


def test_una_muerte_a_mitad_de_escritura_no_deja_medio_fichero(tmp_path):
    datos = _datos(tmp_path)
    ruta = datos / NOMBRE_DEL_FICHERO

    # A writer that leaves records and is killed while it is still writing: the
    # probe is stopped by the OS, with no chance to clean up, which is what a
    # reboot of the machine looks like from inside the process.
    proceso = subprocess.Popen(
        [sys.executable, "-c", SONDA_ESCRITORA, str(datos), "4000"],
        cwd=datos,
        env=_entorno(datos),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    try:
        # Wait for the record, never for a fixed time: the file on disk is what
        # says the writer has started, and a container on Linux needs longer to
        # boot Python than a bare Windows start. A writer killed before its
        # first write would prove nothing about the atomicity of the record.
        plazo = 90
        hasta = time.monotonic() + plazo
        while time.monotonic() < hasta and not ruta.exists():
            time.sleep(0.05)
    finally:
        proceso.kill()
        # Wait for the child to be gone BEFORE closing any pipe of it: closing
        # one it is still writing to raises, and an exception raised from a
        # finalizer is an unraisable one that lands on whichever test happens
        # to be running when the collector reaches it (P-130). The order here
        # is the fix, not the suppression.
        try:
            proceso.wait(timeout=30)
        except subprocess.TimeoutExpired:  # pragma: no cover - stuck
            proceso.kill()
            proceso.wait(timeout=30)
        salida, errores = proceso.communicate()
        for tubo in (proceso.stdin, proceso.stdout, proceso.stderr):
            if tubo is not None:
                tubo.close()

    # If the record never arrived, the child's own words are the diagnosis, not
    # a bare assertion: a loaded machine can make a bare Windows start slow, and
    # a probe that cannot import would say so here.
    assert ruta.exists(), (
        "the killed writer left no record at all after 90 s\n"
        f"stdout: {salida[-2000:]}\nstderr: {errores[-2000:]}"
    )
    # The file on disk is whole: a reader can parse it as JSON. A half-written
    # record would fail here, which is the whole point of the atomic write.
    carga = json.loads(ruta.read_text(encoding="utf-8"))
    assert carga["version"] == 1
    assert carga["conversation_id"], (
        "the record left by the dead process names a conversation"
    )
    # And the next start opens the session over what the dead process left:
    # the conversation it names comes back, which is what makes the app reopen
    # where the user was.
    sesion = abrir(datos / "conversations")
    assert sesion.conversacion() == UNA_CONVERSACION.replace("-", "")
    # What is NOT asserted here is that no temporary file is left behind:
    # whether the kill lands between the temporary file and the rename is a
    # window of microseconds, so demanding one would make this proof a race.
    # The sweep of a dead writer's file has its own two proofs below, one per
    # direction, and neither depends on where the kill lands.


def test_el_registro_de_un_proceso_muerto_se_lee_como_sesion(tmp_path):
    """What the dead process left is what the next start resumes from."""
    datos = _datos(tmp_path)
    _correr(SONDA_ESCRITORA, datos, "3")
    # A reader in a different process, which is the reboot: it never saw the
    # writer and has nothing but the file on disk.
    leido = _correr(SONDA_LECTORA, datos)
    # The record keeps the id without dashes, the way the vendor names the
    # conversation folder on disk: one form, not two.
    assert leido["conversacion"] == UNA_CONVERSACION.replace("-", "")
    assert leido["pendientes"], "the tray entries the dead process left come back"


def test_un_registro_realmente_a_mitad_se_lee_como_no_haber_sesion(tmp_path):
    """A truncated record is no session, and the server still starts."""
    datos = _datos(tmp_path)
    _carpeta_de_conversacion(datos)
    sesion = SesionViva(datos / NOMBRE_DEL_FICHERO)
    sesion.restaurar()
    sesion.marcar_conversacion(UNA_CONVERSACION)
    ruta = datos / NOMBRE_DEL_FICHERO

    # Cut the record in half, the way a crash mid-write would leave it if the
    # write were not atomic: the reader must see no session, not a broken one.
    texto = ruta.read_text(encoding="utf-8")
    ruta.write_text(texto[: len(texto) // 2], encoding="utf-8")

    otra = SesionViva(datos / NOMBRE_DEL_FICHERO)
    otra.restaurar()
    assert otra.conversacion() == ""
    assert otra.pendientes() == ()
    # And a fresh record can be written over it, which is what the next start
    # does when the user opens a conversation.
    otra.marcar_conversacion("66666666-7777-8888-9999-000000000000")
    assert json.loads(ruta.read_text(encoding="utf-8"))["conversation_id"] == (
        "66666666-7777-8888-9999-000000000000".replace("-", "")
    )


def test_la_escritura_no_deja_el_fichero_temporal_de_por_medio(tmp_path):
    """The atomic write leaves one file, not two."""
    datos = _datos(tmp_path)
    _carpeta_de_conversacion(datos)
    sesion = SesionViva(datos / NOMBRE_DEL_FICHERO)
    sesion.restaurar()
    sesion.marcar_conversacion(UNA_CONVERSACION)
    nombres = sorted(p.name for p in datos.iterdir())
    assert NOMBRE_DEL_FICHERO in nombres
    assert not [n for n in nombres if ".tmp" in n], (
        f"a temporary file was left: {nombres}"
    )


def test_el_token_de_sesion_nunca_entra_en_el_registro(tmp_path):
    """The one thing a reboot must never bring back from disk is the token."""
    datos = _datos(tmp_path)
    _carpeta_de_conversacion(datos)
    sesion = SesionViva(datos / NOMBRE_DEL_FICHERO)
    sesion.restaurar()
    sesion.marcar_conversacion(UNA_CONVERSACION)
    sesion.fijar_pendientes([{"tipo": "bash", "comando": "ls", "huella": "permiso-1"}])
    carga = json.loads((datos / NOMBRE_DEL_FICHERO).read_text(encoding="utf-8"))
    texto = json.dumps(carga).lower()
    for prohibido in ("token", "authorization", "bearer", "secret", "password"):
        assert prohibido not in texto, f"{prohibido} in the record"
    # And the shape is exactly what the tray already showed on screen: a
    # command, a path and a fingerprint, not a credential.
    assert set(carga) == {
        "version",
        "conversation_id",
        "workspace",
        "updated_at",
        "confirmations",
    }


# --- The sweep of a dead writer's temporary file ----------------------------


#: A writer whose parent exits first. On Windows a pid answers "alive" while
#: ANY process still holds a handle to it, so the only shape a pid can be
#: verifiably dead in -- the shape of a server left behind by a previous boot,
#: with nobody holding its handle -- is to let the process that spawned it exit.
CODIGO_NIETO = (
    "import subprocess, sys, time\n"
    "h = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(0.4)'])\n"
    "print(h.pid, flush=True)\n"
    "time.sleep(1.0)\n"
)


def _pid_ya_muerto(pid: int, plazo_s: float = 10.0) -> bool:
    """Wait until a pid is verifiably gone, not merely unreachable by us."""
    limite = time.monotonic() + plazo_s
    while time.monotonic() < limite:
        try:
            os.kill(pid, 0)
        except OSError:
            return True
        time.sleep(0.1)
    return False


def _huerfano(datos: Path, pid: int) -> Path:
    """A temporary file with the name a writer that died leaves behind."""
    ruta = datos / NOMBRE_DEL_FICHERO
    temporal = ruta.with_name(f"{ruta.name}.{pid}.tmp")
    temporal.write_text("medio registro", encoding="utf-8")
    return temporal


def test_el_barrido_quita_el_temporal_de_una_escritora_muerta(tmp_path):
    """A temporary file no live process owns is one no run will adopt.

    The name carries the pid of the process that was writing it, so a run that
    opens the session can tell a dead writer's file from a live one. A pid that
    was a real process and is already gone is the deterministic version of the
    kill: this proof does not depend on the kill landing inside the write.
    """
    datos = _datos(tmp_path)
    _carpeta_de_conversacion(datos)
    salida = subprocess.run(
        [sys.executable, "-c", CODIGO_NIETO],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        check=True,
    )
    pid = int(salida.stdout.strip())
    assert _pid_ya_muerto(pid), "the pid of the dead writer never freed"
    temporal = _huerfano(datos, pid)
    assert temporal.exists()
    abrir(datos / "conversations")
    assert not temporal.exists(), "the sweep left a dead writer's temporary file"


#: A writer that announces itself and then waits on stdin: the survival proof
#: is its own answer after `abrir()`, not a poll that could win a race against an
#: asynchronous termination. When its stdin closes it prints its last word and
#: exits with status 0, so the process is provably still alive afterwards.
CODIGO_ESCRITORA_VIVA = (
    "import sys\n"
    "print('LISTA', flush=True)\n"
    "linea = sys.stdin.readline()\n"
    "print('RESPONDO', flush=True)\n"
)


def test_el_barrido_no_toca_el_temporal_de_una_escritora_viva(tmp_path):
    """The sweep is selective: a live writer keeps its own temporary file.

    Removing every `sesion.json.*.tmp` on sight would sweep the file of a
    writer that is in the middle of writing it, and the next record would then
    race with a run that already had the file open. The pid is what tells them
    apart, and this is the proof it is used.
    """
    datos = _datos(tmp_path)
    _carpeta_de_conversacion(datos)
    viva = subprocess.Popen(
        [sys.executable, "-c", CODIGO_ESCRITORA_VIVA],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    try:
        # The pipes are how the proof reads the writer: assert them, which also
        # tells the type checker they are not `None`.
        assert viva.stdin is not None, "the writer has no stdin to answer on"
        assert viva.stdout is not None, "the writer has no stdout to announce on"
        assert viva.stdout.readline().strip() == "LISTA", (
            "the writer never announced itself"
        )
        temporal = _huerfano(datos, viva.pid)
        abrir(datos / "conversations")
        assert temporal.exists(), "the sweep removed a live writer's temporary file"
        viva.stdin.write("responde\n")
        viva.stdin.flush()
        assert viva.stdout.readline().strip() == "RESPONDO", (
            "the writer did not answer after the sweep"
        )
        viva.stdin.close()
        assert viva.wait(timeout=60) == 0, "the sweep ended the live writer"
    finally:
        if viva.poll() is None:
            viva.kill()
            viva.wait(timeout=60)
        # Wait for the child to be gone BEFORE closing any pipe of it: closing
        # one it is still writing to raises, and an exception raised from a
        # finalizer is an unraisable one that lands on whichever test happens
        # to be running when the collector reaches it (P-130).
        for tubo in (viva.stdin, viva.stdout, viva.stderr):
            if tubo is not None:
                tubo.close()


def test_un_pid_reusado_no_se_barre(tmp_path):
    """A stale filename naming a pid that is alive right now is kept: the file
    belongs to whoever owns the pid now, not to whoever wrote the filename."""
    datos = _datos(tmp_path)
    _carpeta_de_conversacion(datos)
    temporal = _huerfano(datos, os.getpid())
    abrir(datos / "conversations")
    assert temporal.exists(), "the sweep removed the file of a live pid (mine)"


def test_un_permiso_denegado_no_es_una_muerte(tmp_path, monkeypatch):
    """A pid we cannot be asked about keeps its file: a permission error is not a
    death. On POSIX it is a PermissionError; on Windows the query fails with
    access denied (the System process, pid 4), and the file is kept the same way.
    """
    datos = _datos(tmp_path)
    _carpeta_de_conversacion(datos)
    pid = 2**31 - 1 if sys.platform != "win32" else 4
    temporal = _huerfano(datos, pid)
    if sys.platform != "win32":

        def denegado(*args, **kwargs):
            raise PermissionError("EPERM")

        monkeypatch.setattr(os, "kill", denegado)
    abrir(datos / "conversations")
    assert temporal.exists(), (
        "the sweep deleted the file of a process we cannot ask about"
    )


def test_una_consulta_fallida_no_es_una_muerte(tmp_path, monkeypatch):
    """A failed query is not a death: the file of a live pid is kept.

    On Windows it is `GetExitCodeProcess` returning zero, where the output exit
    code is meaningless and a zero-initialized one would read as dead. On POSIX
    it is any OSError that is not a lookup error. Both are the same rule: an
    answer we cannot get keeps the file.
    """
    datos = _datos(tmp_path)
    _carpeta_de_conversacion(datos)
    temporal = _huerfano(datos, os.getpid())
    if sys.platform == "win32":
        from multiagentg.infrastructure.agent_server import sesion_viva as sv

        real = sv._kernel32()

        class _ConsultaQueFalla:
            def OpenProcess(self, *args):
                return real.OpenProcess(*args)

            def GetExitCodeProcess(self, *args):
                return 0

            def CloseHandle(self, *args):
                return real.CloseHandle(*args)

        monkeypatch.setattr(sv, "_kernel32", lambda: _ConsultaQueFalla())
    else:

        def error(*args, **kwargs):
            raise OSError("la consulta fallo")

        monkeypatch.setattr(os, "kill", error)
    abrir(datos / "conversations")
    assert temporal.exists(), "a failed query deleted a live writer's file"
