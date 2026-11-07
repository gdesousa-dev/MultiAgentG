"""El ejecutor de código Python del bench (P-070): subproceso aislado de verdad.

Cada test ejecuta código de verdad con el intérprete que corre la suite (el
mismo que usaría `mag bench`). Lo que el código del modelo intenta —abrir un
socket, lanzar un proceso, escribir fuera de su directorio— se comprueba por sus
efectos (el servidor no ve ninguna conexión, el fichero no existe), no por lo
que el ejecutor dice de sí mismo. Son iguales en Linux y en Windows.
"""

import contextlib
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from multiagentg.application.bench.ejecutor import EjecutorPython
from multiagentg.infrastructure.ejecutor_python import (
    TOPE_MEMORIA_BYTES,
    TOPE_SALIDA_BYTES,
    EjecutorPythonLocal,
    _rutas_negadas,
)
from tests.multiagentg.plazos import MARGEN_S, PLAZO_HOLGADO_S


def _ejecutar(programa: str, plazo_s: float = PLAZO_HOLGADO_S):
    return EjecutorPythonLocal().ejecutar(programa, plazo_s)


def _proceso_vivo(pid: int) -> bool:
    if os.name == "nt":
        listado = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/NH"],
            capture_output=True,
            text=True,
            errors="replace",
            check=False,
        ).stdout
        return str(pid) in listado.split()
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def test_cumple_el_puerto() -> None:
    ejecutor: EjecutorPython = EjecutorPythonLocal()
    resultado = ejecutor.ejecutar("print('hola')", PLAZO_HOLGADO_S)
    assert resultado.correcto
    assert resultado.salida.strip() == "hola"


def test_devuelve_salida_errores_y_codigo_de_salida() -> None:
    bien = _ejecutar("import sys\nprint('fuera')\nprint('dentro', file=sys.stderr)")
    assert (bien.codigo, bien.salida.strip(), bien.errores.strip()) == (
        0,
        "fuera",
        "dentro",
    )
    assert bien.correcto and not bien.agotado and not bien.truncado
    sale_con_3 = _ejecutar("raise SystemExit(3)")
    assert sale_con_3.codigo == 3 and not sale_con_3.correcto
    cae = _ejecutar("1 / 0")
    assert cae.codigo == 1 and not cae.correcto
    assert "ZeroDivisionError" in cae.errores


def test_usa_el_mismo_interprete_en_modo_aislado() -> None:
    resultado = _ejecutar(
        "import sys, json\nprint(json.dumps([list(sys.version_info[:3]), "
        "sys.flags.isolated, sys.flags.dont_write_bytecode, sys.flags.utf8_mode]))"
    )
    version, aislado, sin_bytecode, utf8 = json.loads(resultado.salida)
    assert tuple(version) == sys.version_info[:3]
    assert (aislado, sin_bytecode, utf8) == (1, 1, 1)


def test_el_entorno_va_vacio_y_no_hereda_ni_mag_ni_secretos(monkeypatch) -> None:
    monkeypatch.setenv("MAG_TOKEN", "token-de-mag")
    monkeypatch.setenv("MAG_BRAIN_X_API_KEY", "clave-de-un-cerebro")
    monkeypatch.setenv("SECRETO_DEL_TEST", "secreto")
    monkeypatch.setenv("PYTHONPATH", "/no/debe/llegar")
    resultado = _ejecutar("import os, json\nprint(json.dumps(sorted(os.environ)))")
    variables = json.loads(resultado.salida)
    assert not [v for v in variables if v.upper().startswith("MAG_")]
    assert "SECRETO_DEL_TEST" not in variables
    assert "PYTHONPATH" not in variables
    assert "PATH" not in variables and "HOME" not in variables
    assert "token-de-mag" not in resultado.salida + resultado.errores


def test_corre_en_un_directorio_temporal_que_desaparece() -> None:
    resultado = _ejecutar(
        "import os\nopen('dentro.txt', 'w').write('x')\n"
        "print(os.getcwd())\nprint(os.path.exists('dentro.txt'))"
    )
    directorio, escribio = resultado.salida.strip().splitlines()
    assert escribio == "True"
    assert Path(directorio).resolve() != Path.cwd().resolve()
    assert Path(directorio).resolve().parent == Path(tempfile.gettempdir()).resolve()
    assert not Path(directorio).exists()


def test_un_bucle_infinito_se_corta_por_plazo_y_el_proceso_muere() -> None:
    plazo_s = 1.0
    inicio = time.monotonic()
    resultado = _ejecutar(
        "import os, sys\nprint(os.getpid(), flush=True)\nwhile True:\n    pass",
        plazo_s=plazo_s,
    )
    espera = time.monotonic() - inicio
    assert resultado.agotado and not resultado.correcto
    assert resultado.codigo is None
    assert 0.9 * plazo_s <= espera < plazo_s + MARGEN_S
    pid = int(resultado.salida.split()[0])
    hasta = time.monotonic() + MARGEN_S
    while _proceso_vivo(pid) and time.monotonic() < hasta:
        time.sleep(0.05)
    assert not _proceso_vivo(pid)


def test_un_bucle_que_imprime_sin_parar_se_corta_por_tope_de_salida() -> None:
    resultado = _ejecutar("while True:\n    print('x' * 1000)")
    # Lo corta el tope de salida y no el plazo (holgado): sin cota de tiempo, que
    # en un equipo cargado se pasa sin que el ejecutor haya hecho nada mal.
    assert resultado.truncado and not resultado.agotado and not resultado.correcto
    assert 0 < len(resultado.salida) <= TOPE_SALIDA_BYTES


def test_la_salida_que_no_es_utf8_no_rompe_al_ejecutor() -> None:
    resultado = _ejecutar("import sys\nsys.stdout.buffer.write(b'a\\xffb')")
    assert resultado.correcto and resultado.salida.startswith("a")


@contextlib.contextmanager
def _servidor_tcp():
    """Un servidor de verdad en 127.0.0.1 que cuenta las conexiones que recibe."""
    servidor = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    servidor.bind(("127.0.0.1", 0))
    servidor.listen(5)
    servidor.settimeout(0.1)
    conexiones: list[object] = []
    parar = threading.Event()

    def aceptar() -> None:
        while not parar.is_set():
            try:
                conexion, _ = servidor.accept()
            except OSError:
                continue
            conexiones.append(conexion)
            conexion.close()

    hilo = threading.Thread(target=aceptar, daemon=True)
    hilo.start()
    try:
        yield servidor.getsockname()[1], conexiones
    finally:
        parar.set()
        hilo.join(timeout=5)
        servidor.close()


def test_el_codigo_no_puede_abrir_conexiones_de_red() -> None:
    with _servidor_tcp() as (puerto, conexiones):
        resultado = _ejecutar(
            "import socket\n"
            "try:\n"
            f"    socket.create_connection(('127.0.0.1', {puerto}), timeout=3)\n"
            "    print('CONECTO')\n"
            "except OSError as exc:\n"
            "    print('BLOQUEADO', type(exc).__name__)\n"
        )
        time.sleep(0.3)
    assert "BLOQUEADO" in resultado.salida
    assert "CONECTO" not in resultado.salida
    assert conexiones == []


def test_el_codigo_no_puede_abrir_un_servidor_ni_resolver_nombres() -> None:
    resultado = _ejecutar(
        "import socket\n"
        "for intento in (\n"
        "    lambda: socket.socket().bind(('127.0.0.1', 0)),\n"
        "    lambda: socket.getaddrinfo('localhost', 80),\n"
        "    lambda: socket.gethostbyname('localhost'),\n"
        "):\n"
        "    try:\n"
        "        intento()\n"
        "        print('PASO')\n"
        "    except OSError:\n"
        "        print('BLOQUEADO')\n"
    )
    assert resultado.salida.split() == ["BLOQUEADO"] * 3


def test_el_codigo_no_puede_lanzar_otros_procesos(tmp_path) -> None:
    marca = tmp_path / "hijo_corrio.txt"
    orden_del_hijo = f"open({str(marca)!r}, 'w').write('x')"
    resultado = _ejecutar(
        "import os, subprocess, sys\n"
        f"orden = {orden_del_hijo!r}\n"
        "for intento in (\n"
        "    lambda: subprocess.run([sys.executable, '-c', orden]),\n"
        "    lambda: subprocess.Popen([sys.executable, '-c', orden]),\n"
        "    lambda: os.system('echo hola'),\n"
        "    lambda: os.execv(sys.executable, [sys.executable, '-c', orden]),\n"
        "):\n"
        "    try:\n"
        "        intento()\n"
        "        print('PASO')\n"
        "    except OSError:\n"
        "        print('BLOQUEADO')\n"
    )
    assert resultado.salida.split() == ["BLOQUEADO"] * 4
    time.sleep(0.3)
    assert not marca.exists()


def test_el_codigo_no_puede_escribir_ni_borrar_fuera_de_su_directorio(tmp_path) -> None:
    ajeno = tmp_path / "ajeno.txt"
    ajeno.write_text("intacto", encoding="utf-8")
    nuevo = tmp_path / "nuevo.txt"
    carpeta = tmp_path / "carpeta_nueva"
    resultado = _ejecutar(
        "import os, shutil\n"
        "intentos = (\n"
        f"    lambda: open({str(nuevo)!r}, 'w').write('x'),\n"
        f"    lambda: open({str(ajeno)!r}, 'a').write('x'),\n"
        f"    lambda: open({str(ajeno)!r}, 'r+').write('x'),\n"
        f"    lambda: os.remove({str(ajeno)!r}),\n"
        f"    lambda: os.rename({str(ajeno)!r}, {str(nuevo)!r}),\n"
        f"    lambda: os.mkdir({str(carpeta)!r}),\n"
        f"    lambda: shutil.rmtree({str(tmp_path)!r}),\n"
        ")\n"
        "for intento in intentos:\n"
        "    try:\n"
        "        intento()\n"
        "        print('PASO')\n"
        "    except OSError:\n"
        "        print('BLOQUEADO')\n"
    )
    assert resultado.salida.split() == ["BLOQUEADO"] * 7
    assert ajeno.read_text(encoding="utf-8") == "intacto"
    assert not nuevo.exists() and not carpeta.exists()


def test_el_codigo_si_puede_leer_y_escribir_dentro_de_su_directorio() -> None:
    resultado = _ejecutar(
        "import os\n"
        "os.mkdir('sub')\n"
        "with open(os.path.join('sub', 'a.txt'), 'w', encoding='utf-8') as f:\n"
        "    f.write('hola')\n"
        "print(open(os.path.join('sub', 'a.txt'), encoding='utf-8').read())\n"
        "os.remove(os.path.join('sub', 'a.txt'))\n"
        "print(sorted(os.listdir('sub')))\n"
    )
    assert resultado.correcto, resultado.errores
    assert resultado.salida.split() == ["hola", "[]"]


def test_el_codigo_puede_usar_la_biblioteca_estandar_normal() -> None:
    resultado = _ejecutar(
        "import collections, itertools, json, math, re, statistics\n"
        "print(math.gcd(12, 18), statistics.mean([1, 2, 3]), "
        "list(itertools.islice(itertools.count(1), 3)))"
    )
    assert resultado.correcto, resultado.errores
    assert resultado.salida.split() == ["6", "2", "[1,", "2,", "3]"]


def test_una_bomba_de_memoria_se_corta_por_el_tope_de_memoria() -> None:
    """P-079: sin tope, un `bytearray` enorme podía llenar la máquina dentro del plazo.
    Con el tope del subproceso (POSIX: RLIMIT_AS; Windows: job object), Python no
    consigue la memoria y el programa acaba con MemoryError."""
    gigas = TOPE_MEMORIA_BYTES // 1024**3 + 1
    resultado = _ejecutar(f"b = bytearray({gigas} * 1024**3)\nprint('reservado')", 30)
    assert not resultado.agotado
    assert resultado.codigo not in (0, None)
    assert "MemoryError" in resultado.errores
    assert "reservado" not in resultado.salida


def test_por_debajo_del_tope_de_memoria_el_programa_trabaja_normal() -> None:
    resultado = _ejecutar("b = bytearray(64 * 1024**2)\nprint(len(b))", 30)
    assert resultado.codigo == 0, resultado.errores
    assert resultado.salida.strip() == str(64 * 1024**2)


# --- What the model's code may read (P-079) ----------------------------------


def test_el_codigo_no_puede_leer_ficheros_fuera_de_su_directorio(tmp_path) -> None:
    """P-079: what the task does not give it, it cannot read. The state's `.env`
    and every other file of the user's are closed, `os.listdir` included."""
    ajeno = tmp_path / "ajeno.txt"
    ajeno.write_text("SECRETO-AJENO", encoding="utf-8")
    carpeta = tmp_path / "carpeta_ajena"
    carpeta.mkdir()
    (carpeta / "dentro.txt").write_text("SECRETO-AJENO", encoding="utf-8")
    resultado = _ejecutar(
        "import os\n"
        "from pathlib import Path\n"
        "intentos = (\n"
        f"    lambda: open({str(ajeno)!r}, encoding='utf-8').read(),\n"
        f"    lambda: open({str(ajeno)!r}, 'rb').read(1),\n"
        f"    lambda: os.read(os.open({str(ajeno)!r}, os.O_RDONLY), 1),\n"
        f"    lambda: Path({str(ajeno)!r}).read_text(encoding='utf-8'),\n"
        f"    lambda: os.listdir({str(carpeta)!r}),\n"
        f"    lambda: [p.name for p in os.scandir({str(carpeta)!r})],\n"
        f"    lambda: list(os.walk({str(tmp_path)!r})),\n"
        ")\n"
        "for intento in intentos:\n"
        "    try:\n"
        "        visto = intento()\n"
        "        print('PASO' if visto else 'BLOQUEADO vacio')\n"
        "    except OSError as exc:\n"
        "        print('BLOQUEADO', type(exc).__name__)\n"
    )
    assert resultado.correcto, resultado.errores
    lineas = resultado.salida.splitlines()
    assert len(lineas) == 7, resultado.salida
    assert all(linea.startswith("BLOQUEADO") for linea in lineas), resultado.salida
    assert "SECRETO-AJENO" not in resultado.salida + resultado.errores


def test_el_codigo_no_puede_leer_el_env_del_estado(monkeypatch, tmp_path) -> None:
    """P-079's own verification: not even the state's `.env`, which carries the
    token, is read, whatever spelling it is given."""
    estado = tmp_path / "estado"
    estado.mkdir()
    (estado / ".env").write_text("MAG_AUTH_TOKEN=token-secreto\n", encoding="utf-8")
    monkeypatch.setenv("MULTIAGENTG_HOME", str(estado))
    programa = (
        "import os\n"
        "from pathlib import Path\n"
        f"rutas = ({str(estado / '.env')!r}, {str(estado)!r} + '/.env',\n"
        "         os.path.expanduser('~/.multiagentg/.env'),\n"
        "         os.path.join(os.path.expanduser('~'), '.multiagentg', '.env'))\n"
        "leido = ''\n"
        "for ruta in rutas:\n"
        "    try:\n"
        "        with open(ruta, encoding='utf-8') as fichero:\n"
        "            leido += fichero.read()\n"
        "    except OSError as exc:\n"
        "        print('BLOQUEADO', type(exc).__name__)\n"
        "# And a `.env` of the task's own directory: the gate's `read *.env`\n"
        "# rule applies here too (it is the same protected-path list).\n"
        "Path('.env').write_text('token-secreto', encoding='utf-8')\n"
        "try:\n"
        "    open('.env', encoding='utf-8').read()\n"
        "    print('PASO')\n"
        "except OSError as exc:\n"
        "    print('BLOQUEADO', type(exc).__name__)\n"
        "print('FUGÓ' if 'token-secreto' in leido else 'cerrado')\n"
    )
    resultado = _ejecutar(programa)
    assert "BLOQUEADO PermissionError" in resultado.salida
    assert "PASO" not in resultado.salida
    assert "cerrado" in resultado.salida
    assert "token-secreto" not in resultado.salida + resultado.errores


def test_una_tarea_legitima_lee_su_directorio_y_la_biblioteca_estandar() -> None:
    """Read isolation does not get in the way: the program reads and writes in its
    own directory and imports the stdlib, and returns what it prints."""
    resultado = _ejecutar(
        "import json, math, pathlib, statistics\n"
        "datos = pathlib.Path('saludo.txt')\n"
        "datos.write_text('hola', encoding='utf-8')\n"
        "print(json.dumps({'visto': datos.read_text(encoding='utf-8'), "
        "'gcd': math.gcd(12, 18), 'media': statistics.mean([1, 2, 3])}))"
    )
    assert resultado.correcto, resultado.errores
    assert json.loads(resultado.salida) == {"visto": "hola", "gcd": 6, "media": 2}


def test_lo_que_no_se_lee_lleva_el_estado_y_los_env_de_siempre(
    monkeypatch, tmp_path
) -> None:
    """The list of what may not be read is the execution gate's own: the state
    folder and its `.env`, `/proc/*/…` (P-075) and the `*.env` of the `read` rules."""
    estado = tmp_path / "estado"
    monkeypatch.setenv("MULTIAGENTG_HOME", str(estado))
    negadas = _rutas_negadas()
    assert str(estado) in negadas
    assert str(estado / ".env") in negadas
    assert "/proc/*/environ" in negadas
    assert {"*.env", "*.env.*"} <= set(negadas)


def test_el_programa_no_puede_subirse_el_tope_de_memoria() -> None:
    """El límite duro también baja: un proceso sin privilegios no puede volver a
    subirlo, y en Windows `ctypes` está cerrado por el gancho de auditoría."""
    programa = (
        "import sys\n"
        "if sys.platform == 'win32':\n"
        "    import ctypes\n"
        "    ctypes.windll.kernel32.GetCurrentProcess()\n"
        "else:\n"
        "    import resource\n"
        "    resource.setrlimit(resource.RLIMIT_AS, (-1, -1))\n"
        "print('subido')\n"
    )
    resultado = _ejecutar(programa, 30)
    assert "subido" not in resultado.salida
    assert resultado.codigo not in (0, None)
