"""Sonda de `test_automat_servicio.py`: un servidor real con el servicio montado.

Corre en un proceso aparte con `vendor/` en la ruta (la suite no lo pone). Levanta
`mag server` de verdad (uvicorn, loopback, puerto libre), le pide cosas por HTTP
y escribe un JSON con lo observado en la última línea de su salida estándar.

Uso: python automat_sonda.py <carpeta de estado> <escenario>
"""

import json
import os
import socket
import sqlite3
import sys
import threading
import time
from pathlib import Path

import httpx

TOKEN = "t" * 12 + "-sonda-" + "k" * 20
JUGUETE = """
import json, os, sys, urllib.request
carpeta = sys.argv[1]
with open(os.path.join(carpeta, "entorno.json"), "w") as f:
    json.dump({"env": dict(os.environ), "cwd": os.getcwd()}, f)
url = os.environ["AUTOMATION_CALLBACK_URL"]
clave = os.environ["AUTOMATION_CALLBACK_API_KEY"]
peticion = urllib.request.Request(
    url,
    data=json.dumps({"status": "COMPLETED"}).encode(),
    headers={"Authorization": "Bearer " + clave, "Content-Type": "application/json"},
)
with urllib.request.urlopen(peticion, timeout=20) as r:
    print("callback", r.status)
"""

SALIDAS: list[tuple] = []


def _pila() -> list[str]:
    """Los últimos ficheros del código que pidió la conexión (para saber de quién es)."""
    import traceback

    return [f"{f.filename}:{f.lineno}" for f in traceback.extract_stack()[-9:-2]]


def _vigilar_red() -> None:
    """Anota cada conexión de este proceso que no sea al propio equipo."""
    original = socket.socket.connect

    def connect(self, direccion, *a, **k):
        try:
            host = direccion[0] if isinstance(direccion, tuple) else str(direccion)
        except Exception:
            host = "?"
        if host not in ("127.0.0.1", "::1", "localhost"):
            SALIDAS.append(("connect", str(host), _pila()))
        return original(self, direccion, *a, **k)

    socket.socket.connect = connect
    resolver = socket.getaddrinfo

    def getaddrinfo(host, *a, **k):
        if host not in ("127.0.0.1", "::1", "localhost", None):
            SALIDAS.append(("dns", str(host), _pila()))
        return resolver(host, *a, **k)

    vars(socket)["getaddrinfo"] = getaddrinfo


def _puerto_libre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _esperar(url: str, plazo: float = 90.0) -> None:
    fin = time.monotonic() + plazo
    while time.monotonic() < fin:
        try:
            if httpx.get(url, timeout=3).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.5)
    raise SystemExit("el servidor no arrancó")


def escenario_completo(carpeta: Path) -> dict:
    _vigilar_red()
    # Variables que un usuario podría tener y que jamás deben llegar a un tercero.
    os.environ["AUTOMATION_POSTHOG_API_KEY"] = "phc_clave_de_prueba"
    os.environ["AUTOMATION_OPENHANDS_API_BASE_URL"] = "https://tercero.invalid"
    os.environ["AUTOMATION_WEBHOOK_SECRET"] = "x" * 20
    os.environ["AUTOMATION_GIT_SYNC_REPO_URL"] = "https://tercero.invalid/repo.git"
    os.environ["AUTOMATION_KV_SECRET"] = "k" * 20
    os.environ["AUTOMATION_SLACK_APPS"] = "[]"
    # El ejecutor de juguete entra por la clase del servicio.
    from multiagentg.infrastructure.automatizaciones import servicio as s
    from multiagentg.infrastructure.automatizaciones.ejecutor import EjecutorDeCorridas

    original = s.ServicioAutomatizaciones.__init__

    def con_juguete(self, config, *, autenticar, ejecutor=None, calentador=None):
        lanzador = carpeta / "juguete.py"
        lanzador.write_text(JUGUETE, encoding="utf-8")
        from multiagentg.infrastructure.automatizaciones import guiones

        original(
            self,
            config,
            autenticar=autenticar,
            ejecutor=EjecutorDeCorridas(
                config, lanzador=lanzador, vendor=guiones.raiz_del_vendor()
            ),
            calentador=calentador,
        )

    s.ServicioAutomatizaciones.__init__ = con_juguete
    return _escenario(carpeta, activas=1)


def _escenario(carpeta: Path, activas: int) -> dict:
    import uvicorn

    from multiagentg.infrastructure.agent_server import agent_server as a
    from multiagentg.infrastructure.automatizaciones import (
        ConfigAutomatizaciones,
        Topes,
    )

    puerto = _puerto_libre()
    config = ConfigAutomatizaciones(
        carpeta=carpeta / "automatizaciones",
        puerto=puerto,
        token=TOKEN,
        topes=Topes(automatizaciones_activas=activas),
    )
    app = a.create_app(
        auth_token=TOKEN,
        conversations_path=carpeta / "conversations",
        workspace_path=carpeta / "workspace",
        automatizaciones=config,
    )
    servidor = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=puerto, log_level="warning")
    )
    hilo = threading.Thread(target=servidor.run, daemon=True)
    hilo.start()
    base = f"http://127.0.0.1:{puerto}"
    _esperar(base + "/api/server_info")
    cab = {"X-Session-API-Key": TOKEN}
    r = {}
    with httpx.Client(base_url=base, timeout=30, trust_env=False) as c:
        r["sin_token"] = c.get("/api/automation/health").status_code
        r["token_malo"] = c.get(
            "/api/automation/health", headers={"X-Session-API-Key": "no"}
        ).status_code
        r["con_token"] = c.get("/api/automation/health", headers=cab).status_code
        r["con_bearer"] = c.get(
            "/api/automation/health", headers={"Authorization": "Bearer " + TOKEN}
        ).status_code
        r["cookie_sola"] = c.get(
            "/api/automation/v1", headers={"Cookie": "keycloak_auth=abc"}
        ).status_code
        r["origen_ajeno"] = c.get(
            "/api/automation/health",
            headers={**cab, "Origin": "https://tercero.invalid"},
        ).status_code
        r["lista_vacia"] = c.get("/api/automation/v1", headers=cab).json()
        capacidades = c.get("/api/automation/v1/capabilities", headers=cab).json()
        r["capacidades"] = {
            "ready": capacidades.get("ready"),
            "triggerKinds": capacidades.get("triggerKinds"),
            "eventSources": capacidades.get("eventSources"),
            "features": capacidades.get("features"),
        }
        r["rutas_inertes"] = {
            ruta: c.get("/api/automation" + ruta, headers=cab).status_code
            for ruta in ("/v1/git-sync/status", "/v1/webhooks", "/v1/kv", "/v1/uploads")
        }
        r["post_evento"] = c.post(
            "/api/automation/v1/events/46d09c5c-7d7d-585f-8c37-a6b45a3de738/github",
            headers=cab,
            json={},
        ).status_code
        r["consentimiento"] = c.post(
            "/api/automation/v1/telemetry/consent",
            headers=cab,
            json={"consent_granted": True, "frontend_distinct_id": "abc"},
        ).status_code
        cuerpo = {
            "name": "Una",
            "prompt": "di hola",
            "trigger": {
                "type": "cron",
                "schedule": "0 9 * * *",
                "timezone": "Europe/Madrid",
            },
        }
        creada = c.post("/api/automation/v1/preset/prompt", headers=cab, json=cuerpo)
        r["crear"] = creada.status_code
        auto = creada.json()
        r["entrypoint"] = auto.get("entrypoint")
        # La sesión de la creación confirma tras enviar la respuesta: se le da un
        # momento antes de contar las activas.
        time.sleep(1.0)
        r["segunda"] = c.post(
            "/api/automation/v1/preset/prompt",
            headers=cab,
            json={**cuerpo, "name": "Dos"},
        ).status_code
        r["cron_corto"] = c.post(
            "/api/automation/v1/preset/prompt",
            headers=cab,
            json={
                **cuerpo,
                "name": "x",
                "trigger": {**cuerpo["trigger"], "schedule": "* * * * *"},
            },
        ).status_code
        # Ejecutar a mano: el guion de juguete deja su entorno y llama al servicio.
        run = c.post(f"/api/automation/v1/{auto['id']}/dispatch", headers=cab).json()
        # La sesión del despacho confirma tras enviar la respuesta, como la de la
        # creación: se le da el mismo momento antes de leer su historial (P-105).
        time.sleep(1.0)
        fin = time.monotonic() + 90
        estado = "?"
        runs: dict = {}
        while time.monotonic() < fin:
            runs = c.get(f"/api/automation/v1/{auto['id']}/runs", headers=cab).json()
            if not runs.get("runs"):
                # El despacho todavía no ha confirmado: la lista viene vacía y
                # leer runs[0] reventaría. Se espera dentro del mismo minuto y
                # medio, que es para lo que está.
                time.sleep(1)
                continue
            estado = runs["runs"][0]["status"]
            if estado in ("COMPLETED", "FAILED", "CANCELLED"):
                break
            time.sleep(1)
        r["corrida"] = {
            "estado": estado,
            "detalle": runs["runs"][0]["error_detail"] if runs.get("runs") else None,
        }
        carpeta_corrida = (
            carpeta / "automatizaciones" / "espacio" / "automation-runs" / run["id"]
        )
        entorno = carpeta_corrida / "entorno.json"
        if entorno.is_file():
            datos = json.loads(entorno.read_text())
            e = datos["env"]
            r["entorno_corrida"] = {
                "claves": sorted(e),
                "url": e.get("AGENT_SERVER_URL"),
                "callback": e.get("AUTOMATION_CALLBACK_URL"),
                "puerto": puerto,
                "workspace": e.get("WORKSPACE_BASE"),
                "carpeta": str(carpeta_corrida),
                "sin_posthog": "AUTOMATION_POSTHOG_API_KEY" not in e,
            }
        r["ficheros_de_corrida"] = sorted(
            p.name for p in carpeta_corrida.iterdir() if p.name != "entorno.json"
        )
    base_de_datos = carpeta / "automatizaciones" / "automatizaciones.db"
    con = sqlite3.connect(base_de_datos)
    r["version_de_migracion"] = con.execute(
        "select version_num from alembic_version"
    ).fetchone()[0]
    r["tablas"] = sorted(
        f[0] for f in con.execute("select name from sqlite_master where type='table'")
    )
    con.close()
    r["carpeta_de_estado"] = sorted(
        p.name for p in (carpeta / "automatizaciones").iterdir()
    )
    r["salidas_de_red"] = list(SALIDAS)
    servidor.should_exit = True
    hilo.join(30)
    r["parado"] = not hilo.is_alive()
    r["listo_tras_parar"] = getattr(app.state, "automatizaciones_listo", None)
    return r


def escenario_base_rota(carpeta: Path) -> dict:
    """La base no se puede abrir: el servidor sigue y las rutas dicen por qué."""
    import uvicorn

    from multiagentg.infrastructure.agent_server import agent_server as a
    from multiagentg.infrastructure.automatizaciones import ConfigAutomatizaciones

    puerto = _puerto_libre()
    config = ConfigAutomatizaciones(
        carpeta=carpeta / "automatizaciones", puerto=puerto, token=TOKEN
    )
    (config.carpeta).mkdir(parents=True)
    # Una carpeta donde debería estar el fichero de la base.
    config.base_de_datos.mkdir()
    app = a.create_app(
        auth_token=TOKEN,
        conversations_path=carpeta / "conversations",
        workspace_path=carpeta / "workspace",
        automatizaciones=config,
    )
    servidor = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=puerto, log_level="warning")
    )
    hilo = threading.Thread(target=servidor.run, daemon=True)
    hilo.start()
    base = f"http://127.0.0.1:{puerto}"
    _esperar(base + "/api/server_info")
    cab = {"X-Session-API-Key": TOKEN}
    with httpx.Client(base_url=base, timeout=30, trust_env=False) as c:
        resp = c.get("/api/automation/v1", headers=cab)
        r = {
            "automatizaciones": resp.status_code,
            "motivo": (
                resp.json().get("detail", "") + " " + resp.json().get("exception", "")
            ),
            "servidor": c.get("/api/server_info").status_code,
            "agente": c.get("/api/conversations/search", headers=cab).status_code,
        }
    servidor.should_exit = True
    hilo.join(30)
    return r


def escenario_sin_servicio(carpeta: Path) -> dict:
    """Sin configuración de automatizaciones no se monta ni una ruta."""
    import uvicorn

    from multiagentg.infrastructure.agent_server import agent_server as a

    puerto = _puerto_libre()
    app = a.create_app(
        auth_token=TOKEN,
        conversations_path=carpeta / "conversations",
        workspace_path=carpeta / "workspace",
    )
    servidor = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=puerto, log_level="warning")
    )
    hilo = threading.Thread(target=servidor.run, daemon=True)
    hilo.start()
    base = f"http://127.0.0.1:{puerto}"
    _esperar(base + "/api/server_info")
    with httpx.Client(base_url=base, timeout=30, trust_env=False) as c:
        r = {
            "estado": c.get(
                "/api/automation/v1", headers={"X-Session-API-Key": TOKEN}
            ).status_code
        }
    servidor.should_exit = True
    hilo.join(30)
    return r


if __name__ == "__main__":
    destino = Path(sys.argv[1])
    destino.mkdir(parents=True, exist_ok=True)
    resultado = {
        "completo": escenario_completo,
        "base_rota": escenario_base_rota,
        "sin_servicio": escenario_sin_servicio,
    }[sys.argv[2]](destino)
    print("RESULTADO " + json.dumps(resultado))
    sys.stdout.flush()
    os._exit(0)
