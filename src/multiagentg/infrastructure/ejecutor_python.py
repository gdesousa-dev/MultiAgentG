"""Adaptador del puerto EjecutorPython: el código del modelo, en un subproceso aislado.

`mag bench` ejecuta el código que escribe el modelo (P-070). Es código ajeno, así
que corre así:

- en un intérprete aparte, el mismo que ejecuta a mag (`sys.executable`), con
  `-I` (modo aislado: ni `PYTHON*` ni el directorio del usuario en la ruta),
  `-B` (no escribe bytecode) y `-X utf8`;
- con el entorno VACÍO: nada de `MAG_*`, claves ni rutas heredadas. Solo lo que
  el propio Python necesita para arrancar en Windows (`SYSTEMROOT`) y los
  directorios temporales apuntando al suyo;
- con un directorio temporal como cwd, que desaparece al terminar;
- con tope de memoria (ver abajo);
- con plazo: pasado el tiempo se mata el proceso (y su grupo) y se devuelve
  `agotado`; y con tope de salida: lo que escribe por stdout/stderr se lee con
  un máximo y, si lo pasa, se corta (un `while True: print(...)` no llena la
  memoria);
- sin red, sin procesos hijos y sin escribir fuera de su directorio, vigilado
  por un gancho de auditoría de Python (PEP 578) que se instala antes de que
  corra ni una línea del modelo: `socket`, `subprocess`, `os.system`, `exec*`,
  `fork`, `ctypes` y las escrituras o borrados fuera del directorio temporal
  levantan PermissionError.

NO es un sandbox. El gancho frena el código que un modelo escribe sin mala
intención (abrir un socket, `rm -rf`, lanzar un proceso), no a uno que busque
escaparse: quedan fuera el acceso de lectura a cualquier fichero que el usuario
pueda leer, las operaciones con descriptores de directorio ya abiertos y todo
lo que se haga por código nativo. La memoria tiene tope (`TOPE_MEMORIA_BYTES`,
P-079): el propio subproceso se lo pone antes de correr el modelo, con
`RLIMIT_AS` en POSIX (blando y duro) y un job object con límite de memoria por
proceso en Windows; pasado el tope, Python da MemoryError. El tiempo de CPU lo
acota el plazo de pared, que mata el proceso. Un aislamiento fuerte
(contenedor, namespaces) es otra decisión, y está apuntada en `PROBLEMAS.md`.
"""

import contextlib
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from multiagentg.application.bench.ejecutor import ResultadoEjecucion

#: Lo máximo que se lee de cada salida (stdout y stderr); pasado esto se corta.
TOPE_SALIDA_BYTES = 256 * 1024

#: La memoria que puede reservar el subproceso (P-079). Las tareas del bench
#: usan unos pocos MB; 1 GiB deja margen sin dejar que un programa llene la
#: máquina dentro del plazo.
TOPE_MEMORIA_BYTES = 1024**3

#: Arranque (`arranque.py`) que corre en el subproceso: instala el gancho de
#: auditoría y luego ejecuta `programa.py` con `runpy`, de modo que un
#: `from __future__` del modelo siga siendo legal y sus trazas apunten a sus
#: propias líneas.
_ARRANQUE = r"""
def _aislar():
    import os
    import sys

    realpath = os.path.realpath
    normcase = os.path.normcase
    commonpath = os.path.commonpath
    fsdecode = os.fsdecode
    raiz = normcase(realpath(os.getcwd()))
    nulo = normcase(os.devnull)
    escribe = (
        os.O_WRONLY | os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_TRUNC
    )
    prohibidos = frozenset(
        (
            "socket.__new__", "socket.connect", "socket.bind", "socket.sendto",
            "socket.sendmsg", "socket.getaddrinfo", "socket.gethostbyname",
            "socket.gethostbyaddr", "socket.getnameinfo",
            "subprocess.Popen", "os.system", "os.exec", "os.spawn",
            "os.posix_spawn", "os.fork", "os.forkpty", "os.startfile",
            "_winapi.CreateProcess", "ctypes.dlopen", "ctypes.dlsym",
            "ctypes.call_function", "resource.setrlimit", "resource.prlimit",
        )
    )
    # evento -> posiciones de sus argumentos que son rutas que se modifican
    mutaciones = {
        "os.remove": (0,), "os.rmdir": (0,), "os.mkdir": (0,),
        "os.rename": (0, 1), "os.link": (0, 1), "os.symlink": (1,),
        "os.chmod": (0,), "os.chown": (0,), "os.truncate": (0,),
        "os.utime": (0,), "os.mkfifo": (0,), "os.mknod": (0,),
        "os.chdir": (0,), "os.chroot": (0,),
        "shutil.rmtree": (0,), "shutil.copyfile": (1,), "shutil.copymode": (1,),
        "shutil.copystat": (1,), "shutil.copytree": (1,), "shutil.move": (0, 1),
    }

    def dentro(ruta):
        if isinstance(ruta, int):
            return True
        try:
            texto = fsdecode(ruta)
        except TypeError:
            return True
        if normcase(texto) == nulo:
            return True
        real = normcase(realpath(texto))
        try:
            return commonpath([raiz, real]) == raiz
        except ValueError:
            return False

    def gancho(evento, args):
        if evento in prohibidos:
            raise PermissionError(13, "bloqueado en el bench: " + evento)
        if evento == "open":
            if isinstance(args[2], int) and args[2] & escribe and not dentro(args[0]):
                raise PermissionError(13, "bloqueado en el bench: escribir fuera de su directorio")
            return
        posiciones = mutaciones.get(evento)
        if posiciones is not None:
            for i in posiciones:
                if i < len(args) and not dentro(args[i]):
                    raise PermissionError(13, "bloqueado en el bench: " + evento + " fuera de su directorio")

    sys.addaudithook(gancho)


def _limitar_memoria(tope):
    # Antes de que corra el modelo y antes del gancho (que luego cierra ctypes y
    # setrlimit): el proceso se pone su propio tope y no hay carrera con el padre.
    import sys

    if sys.platform != "win32":
        import resource

        # Blando y duro: sin privilegios, el duro ya no se puede volver a subir.
        resource.setrlimit(resource.RLIMIT_AS, (tope, tope))
        return
    import ctypes
    from ctypes import wintypes

    class Basica(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class Contadores(ctypes.Structure):
        _fields_ = [
            (nombre, ctypes.c_uint64)
            for nombre in (
                "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                "ReadTransferCount", "WriteTransferCount", "OtherTransferCount",
            )
        ]

    class Extendida(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", Basica),
            ("IoInfo", Contadores),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateJobObjectW.restype = wintypes.HANDLE
    k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    k32.SetInformationJobObject.argtypes = [
        wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD
    ]
    k32.GetCurrentProcess.restype = wintypes.HANDLE
    k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    trabajo = k32.CreateJobObjectW(None, None)
    if not trabajo:
        raise OSError(ctypes.get_last_error(), "CreateJobObjectW")
    limites = Extendida()
    limites.BasicLimitInformation.LimitFlags = 0x100  # JOB_OBJECT_LIMIT_PROCESS_MEMORY
    limites.ProcessMemoryLimit = tope
    # 9 = JobObjectExtendedLimitInformation
    if not k32.SetInformationJobObject(
        trabajo, 9, ctypes.byref(limites), ctypes.sizeof(limites)
    ):
        raise OSError(ctypes.get_last_error(), "SetInformationJobObject")
    if not k32.AssignProcessToJobObject(trabajo, k32.GetCurrentProcess()):
        raise OSError(ctypes.get_last_error(), "AssignProcessToJobObject")


def _correr():
    import runpy
    import sys

    sys.argv = ["programa.py"]
    _limitar_memoria(__TOPE_MEMORIA__)
    _aislar()
    runpy.run_path("programa.py", run_name="__main__")


_correr()
"""


def _entorno(directorio: str) -> dict[str, str]:
    """El entorno del subproceso: vacío, salvo lo que Python necesita para arrancar."""
    entorno = {"TMPDIR": directorio, "TMP": directorio, "TEMP": directorio}
    raiz_sistema = os.environ.get("SYSTEMROOT")
    if raiz_sistema:
        entorno["SYSTEMROOT"] = raiz_sistema
    return entorno


def _drenar(tubo, destino: bytearray, tope: int, desborde: threading.Event) -> None:
    """Lee el tubo hasta su fin guardando `tope` bytes; avisa si hubo más."""
    with contextlib.suppress(OSError, ValueError):
        while trozo := tubo.read(65536):
            hueco = tope - len(destino)
            if hueco > 0:
                destino += trozo[:hueco]
            if len(trozo) > hueco:
                desborde.set()
                return


def _matar(proceso: subprocess.Popen) -> None:
    """Mata el proceso y lo que haya colgado de él."""
    with contextlib.suppress(OSError):
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/PID", str(proceso.pid), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
        else:
            os.killpg(proceso.pid, signal.SIGKILL)
    with contextlib.suppress(OSError):
        proceso.kill()


def _texto(datos: bytearray) -> str:
    return bytes(datos).decode("utf-8", errors="replace")


class EjecutorPythonLocal:
    """Ejecuta un programa Python en un subproceso aislado (ver el módulo)."""

    def ejecutar(self, programa: str, plazo_s: float) -> ResultadoEjecucion:
        with tempfile.TemporaryDirectory(prefix="mag-bench-") as directorio:
            raiz = Path(directorio)
            (raiz / "programa.py").write_text(
                programa, encoding="utf-8", errors="replace"
            )
            (raiz / "arranque.py").write_text(
                _ARRANQUE.replace("__TOPE_MEMORIA__", str(TOPE_MEMORIA_BYTES)),
                encoding="utf-8",
            )
            proceso = subprocess.Popen(
                [sys.executable, "-I", "-B", "-X", "utf8", "arranque.py"],
                cwd=directorio,
                env=_entorno(directorio),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                # Su propio grupo: se mata entero (POSIX: sesión nueva; Windows:
                # grupo de procesos, y `taskkill /T` se lleva el árbol).
                start_new_session=True,
                creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
            )
            salida, errores = bytearray(), bytearray()
            desborde = threading.Event()
            lectores = [
                threading.Thread(
                    target=_drenar,
                    args=(tubo, destino, TOPE_SALIDA_BYTES, desborde),
                    daemon=True,
                )
                for tubo, destino in (
                    (proceso.stdout, salida),
                    (proceso.stderr, errores),
                )
            ]
            for lector in lectores:
                lector.start()
            limite = time.monotonic() + plazo_s
            agotado = False
            while proceso.poll() is None:
                if desborde.is_set():
                    break
                if time.monotonic() >= limite:
                    agotado = True
                    break
                desborde.wait(0.01)
            cortado = agotado or desborde.is_set()
            if cortado:
                _matar(proceso)
            proceso.wait()
            for lector in lectores:
                lector.join(timeout=5)
            for tubo in (proceso.stdout, proceso.stderr):
                if tubo is not None:
                    tubo.close()
            return ResultadoEjecucion(
                codigo=None if cortado else proceso.returncode,
                salida=_texto(salida),
                errores=_texto(errores),
                agotado=agotado,
                truncado=desborde.is_set() and not agotado,
            )
