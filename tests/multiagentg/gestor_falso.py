"""Gestores de paquetes y agentes falsos, pero reales como procesos.

`npm` y `uv` falsos son ejecutables de verdad en una carpeta temporal que es el
único PATH del test: el instalador los lanza como lanzaría los de verdad (lista
de argumentos, sin shell). «Instalar» un paquete crea en esa misma carpeta un
ejecutable que responde a `--version`; «desinstalar» lo borra. Así los tests
comprueban qué se ejecutó, con qué argumentos y con qué entorno, sin instalar
nada en la máquina.

Se controlan con variables `FAKE_*` (no empiezan por `MAG_`: el instalador las
quita del entorno de los gestores).
"""

import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path

from multiagentg.domain import agents

_GESTOR = """
import json, os, sys

nombre, args = sys.argv[1], sys.argv[2:]
if args and args[0] == "view":
    # La consulta de integridad (`npm view <paquete>@<versión> dist.integridad`)
    # no es una instalación: no pasa por el registro de `FAKE_LOG`.
    registro = json.loads(os.environ.get("FAKE_REGISTRO", "{}"))
    clave = args[1] if len(args) > 1 else ""
    if clave not in registro:
        sys.stderr.write("ERR! 404 Not Found: %s\\n" % clave)
        sys.exit(1)
    sys.stdout.write(registro[clave] + "\\n")
    consultas = os.environ.get("FAKE_CONSULTAS")
    if consultas:
        with open(consultas, "a", encoding="utf-8") as f:
            f.write(json.dumps({"gestor": nombre, "argv": args}) + "\\n")
    sys.exit(0)
log = os.environ.get("FAKE_LOG")
if log:
    with open(log, "a", encoding="utf-8") as fichero:
        fichero.write(
            json.dumps(
                {
                    "gestor": nombre,
                    "argv": args,
                    "mag_token": os.environ.get("MAG_AUTH_TOKEN"),
                    "secreto": os.environ.get("FAKE_SECRETO_VISIBLE"),
                }
            )
            + "\\n"
        )
if os.environ.get("FAKE_GESTOR_FALLA"):
    sys.stderr.write("ERR! fallo simulado del gestor\\n")
    sys.exit(1)
carpeta = os.environ["FAKE_BIN"]
ejecutable = json.loads(os.environ["FAKE_MAPA"])[args[-1]]
destino = os.path.join(carpeta, ejecutable)
if os.name == "nt":
    destino += ".cmd"
if "uninstall" in args:
    if os.environ.get("FAKE_GESTOR_NO_QUITA"):
        sys.exit(0)
    if os.path.exists(destino):
        os.remove(destino)
    sys.exit(0)
if os.environ.get("FAKE_GESTOR_SIN_BIN"):
    sys.exit(0)
agente = os.environ["FAKE_AGENTE_PY"]
with open(destino, "w", encoding="utf-8") as fichero:
    if os.name == "nt":
        fichero.write('@"%s" "%s" %%*\\r\\n' % (sys.executable, agente))
    else:
        fichero.write('#!/bin/sh\\nexec "%s" "%s" "$@"\\n' % (sys.executable, agente))
os.chmod(destino, 0o755)
"""

_AGENTE = """
import os, sys

if os.environ.get("FAKE_AGENTE_ROTO"):
    sys.stderr.write("el agente no arranca\\n")
    sys.exit(1)
sys.stdout.write("fake-agent 1.2.3\\n")
"""


@dataclass
class GestoresFalsos:
    bin: Path
    log: Path
    consultas: Path

    def llamadas(self) -> list[dict[str, object]]:
        if not self.log.exists():
            return []
        lineas = self.log.read_text(encoding="utf-8").splitlines()
        return [json.loads(linea) for linea in lineas]

    def consultadas(self) -> list[dict[str, object]]:
        """Las consultas de integridad hechas al registro, que no instalan nada."""
        if not self.consultas.exists():
            return []
        lineas = self.consultas.read_text(encoding="utf-8").splitlines()
        return [json.loads(linea) for linea in lineas if linea.strip()]

    def presentes(self) -> list[str]:
        sufijo = ".cmd" if os.name == "nt" else ""
        return sorted(
            agente.nombre
            for agente in agents.AGENTS
            if (self.bin / (agente.ejecutable + sufijo)).exists()
        )

    def poner_agente(self, nombre: str) -> None:
        """Deja un agente ya instalado, sin pasar por ningún gestor."""
        agente = agents.buscar(nombre)
        assert agente is not None
        destino = self.bin / (agente.ejecutable + (".cmd" if os.name == "nt" else ""))
        ruta_agente = self.bin.parent / "agente_falso.py"
        if os.name == "nt":
            destino.write_text(f'@"{sys.executable}" "{ruta_agente}" %*\r\n')
        else:
            destino.write_text(
                f'#!/bin/sh\nexec "{sys.executable}" "{ruta_agente}" "$@"\n'
            )
            destino.chmod(0o755)


def montar(
    tmp_path: Path,
    monkeypatch,
    registro: dict[str, str] | None = None,
) -> GestoresFalsos:
    """`npm` y `uv` falsos como único contenido del PATH de este test.

    `registro` es lo que el registro publica para cada `paquete@versión` de npm
    (su `dist.integrity`). Por defecto, los hashes reales del catálogo; un test
    puede pasar uno con un hash cambiado para ver cómo reacciona el instalador.
    """
    raiz = tmp_path / "falsos"
    carpeta = raiz / "bin"
    carpeta.mkdir(parents=True)
    (raiz / "gestor_falso.py").write_text(_GESTOR, encoding="utf-8")
    (raiz / "agente_falso.py").write_text(_AGENTE, encoding="utf-8")
    for nombre in ("npm", "uv"):
        if os.name == "nt":
            lanzador = carpeta / (nombre + ".cmd")
            lanzador.write_text(
                f'@"{sys.executable}" "{raiz / "gestor_falso.py"}" {nombre} %*\r\n'
            )
        else:
            lanzador = carpeta / nombre
            lanzador.write_text(
                f'#!/bin/sh\nexec "{sys.executable}" "{raiz / "gestor_falso.py"}" {nombre} "$@"\n'
            )
            lanzador.chmod(0o755)
    mapa = {agente.paquete: agente.ejecutable for agente in agents.AGENTS} | {
        agents.especificacion(agente): agente.ejecutable for agente in agents.AGENTS
    }
    if registro is None:
        registro = {
            agents.especificacion(agente): agente.hash
            for agente in agents.AGENTS
            if agente.gestor == agents.NPM
        }
    log = raiz / "llamadas.jsonl"
    consultas = raiz / "consultas.jsonl"
    monkeypatch.setenv("PATH", str(carpeta))
    monkeypatch.setenv("FAKE_BIN", str(carpeta))
    monkeypatch.setenv("FAKE_LOG", str(log))
    monkeypatch.setenv("FAKE_CONSULTAS", str(consultas))
    monkeypatch.setenv("FAKE_REGISTRO", json.dumps(registro))
    monkeypatch.setenv("FAKE_MAPA", json.dumps(mapa))
    monkeypatch.setenv("FAKE_AGENTE_PY", str(raiz / "agente_falso.py"))
    return GestoresFalsos(bin=carpeta, log=log, consultas=consultas)
