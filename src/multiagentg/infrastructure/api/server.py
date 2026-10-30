"""API server for MultiAgentG — 10 routes + SSE + security.

Implements secure-by-default server:
- Default host 127.0.0.1, never 0.0.0.0
- Auth always active
- Triple loopback check

For production (Python 3.14 + FastAPI): uses FastAPI.
For testing (Python 3.11 without FastAPI): provides core logic testable via security module.
"""

import asyncio
import json
import secrets
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol, TypeAlias

from multiagentg import __version__
from multiagentg.domain.harness import CodeStore
from multiagentg.domain.models import CodeSession
from multiagentg.infrastructure import doctor
from multiagentg.infrastructure.api.security import (
    SecurityError,
    check_request_security,
)

JsonObject: TypeAlias = dict[str, Any]

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8082


class ServerConfig:
    """Server configuration — secure by default."""

    def __init__(
        self,
        host: str = DEFAULT_HOST,
        port: int = DEFAULT_PORT,
        auth_token: str | None = None,
        data_dir: Path | None = None,
    ):
        if host == "0.0.0.0":
            raise ValueError(
                "0.0.0.0 is not allowed by default for security. Use 127.0.0.1"
            )
        self.host = host
        self.port = port
        self.auth_token = auth_token or secrets.token_urlsafe(32)
        self.data_dir = data_dir or doctor.default_state_dir()

    @property
    def is_secure_default(self) -> bool:
        return self.host == DEFAULT_HOST


# Try to create FastAPI app if available
try:
    from fastapi import Depends, FastAPI, HTTPException, Request
    from sse_starlette.sse import EventSourceResponse

    HAS_FASTAPI = True
except ImportError:
    try:
        from fastapi import Depends, FastAPI, HTTPException, Request

        # Fallback SSE implementation if sse_starlette not available
        from starlette.responses import StreamingResponse

        class EventSourceResponse(StreamingResponse):
            def __init__(self, content, **kwargs):
                super().__init__(content, media_type="text/event-stream", **kwargs)

        HAS_FASTAPI = True
    except ImportError:
        # No se reasigna `FastAPI` a None: el nombre queda sin definir y la propia
        # bandera es la señal. Reasignarlo hacía que el comprobador viera
        # `FastAPI | None` donde el código solo usa la clase cuando la hay.
        HAS_FASTAPI = False


#: Contrato de la interfaz que el servidor sabe servir. Es un `Protocol` y no un
#: import a propósito: la interfaz es *presentación* y esta capa (infraestructura)
#: no puede importar hacia arriba. Quien arranca el servidor la pasa.
class UISource(Protocol):
    """Dónde está el build de la interfaz y qué decir si no está."""

    def is_built(self) -> bool: ...
    def ui_dir(self) -> Path: ...
    def build_hint(self) -> str: ...


def create_app(
    config: ServerConfig | None = None,
    store: CodeStore | None = None,
    ui: UISource | None = None,
):
    """Create FastAPI app with 10 routes + SSE + security.

    Args:
        config: configuración del servidor.
        store: almacén ya arrancado. Es el **puerto** `CodeStore` (declarado en
            `domain.harness`), no la implementación: quien lo construye es
            `presentation/cli.py`, y así este módulo no depende de
            `infrastructure.store` ni de sqlite.
        ui: quién sirve la interfaz (normalmente `multiagentg.presentation.ui`).
            Si no se pasa, `/` responde 503 con las instrucciones genéricas de
            construcción. La inversión es deliberada: infraestructura **recibe**
            la presentación, no la importa (ver docs/architecture/layers.md §6).

    Returns None if FastAPI not available (for testing in minimal env).
    """
    # `HAS_FASTAPI` es la señal para quien llama; se comprueba además el nombre
    # para que el analizador de tipos estreche `FastAPI` a la clase y no a None.
    if not HAS_FASTAPI or FastAPI is None:
        return None

    cfg = config or ServerConfig()
    st = store

    def _confine_to_data_dir(raw: object) -> Path:
        """Resuelve una ruta de la API dentro del data_dir (fail-closed).

        Las rutas relativas cuelgan de `cfg.data_dir`; las absolutas deben
        estar ya dentro. Cualquier escape (`..`, absoluta externa) o valor
        ausente/vacío se rechaza: estas rutas heredadas no salen del
        directorio de datos (F-06).
        """
        if not isinstance(raw, str) or not raw.strip():
            raise HTTPException(status_code=400, detail="path requerido")
        root = cfg.data_dir.resolve()
        candidate = Path(raw.strip())
        resolved = (
            candidate.resolve()
            if candidate.is_absolute()
            else (root / candidate).resolve()
        )
        try:
            resolved.relative_to(root)
        except ValueError:
            raise HTTPException(
                status_code=403, detail="path fuera del directorio de datos"
            ) from None
        return resolved

    from fastapi.responses import FileResponse, JSONResponse
    from fastapi.staticfiles import StaticFiles

    def _ui_dir() -> Path | None:
        return ui.ui_dir() if ui is not None else None

    def _ui_is_built() -> bool:
        if ui is None:
            return False
        return ui.is_built()

    def _ui_hint() -> str:
        if ui is None:
            return (
                "La interfaz (Agent Canvas) no está construida. Construirla una vez:\n"
                "  cd vendor/agent-canvas\n  npm ci\n  npm run build"
            )
        return ui.build_hint()

    app = FastAPI(title="MultiAgentG", version=__version__)

    # Interfaz: Agent Canvas vendido (vendor/agent-canvas/build). El slice 7
    # (HTML plano) se descartó; si no hay build, se dice cómo construirlo en vez
    # de servir una interfaz a medias.
    if _ui_is_built():
        app.mount("/static", StaticFiles(directory=str(_ui_dir())), name="static")

    @app.get("/")
    async def serve_index():
        directory = _ui_dir()
        index_file = directory / "index.html" if directory else None
        if index_file is not None and index_file.is_file():
            return FileResponse(index_file)
        return JSONResponse(
            status_code=503,
            content={"error": "interfaz no construida", "hint": _ui_hint()},
        )

    # Dependency to check security
    async def require_secure(request: Request):
        try:
            check_request_security(
                request.client.host if request.client else None,
                request.headers.get("host"),
                request.headers.get("origin"),
                request.headers.get("authorization"),
                cfg.auth_token,
            )
        except SecurityError as e:
            raise HTTPException(status_code=e.status_code, detail=e.detail) from e

    @app.get("/health")
    async def health():
        return {"status": "healthy", "version": __version__}

    @app.get("/admin/api/code/bootstrap")
    async def bootstrap(_: None = Depends(require_secure)):
        # Return initial state + catalog
        return {
            "default_model": "claude-sonnet-4-5",
            "models": [],
            "sessions": [],
            "epoch": str(uuid.uuid4().hex),
            "cursor": 0,
        }

    @app.post("/admin/api/code/folder-picker")
    async def folder_picker(_: None = Depends(require_secure)):
        # In real implementation, opens native dialog
        # For now, returns current dir
        return {"path": str(Path.cwd())}

    @app.get("/admin/api/code/events")
    async def events(_: None = Depends(require_secure)):
        async def event_generator():
            # Simple SSE that sends heartbeat
            for i in range(5):
                yield {"event": "heartbeat", "data": json.dumps({"cursor": i})}
                await asyncio.sleep(0.1)
            yield {"event": "close", "data": json.dumps({"reason": "done"})}

        return EventSourceResponse(event_generator())

    @app.get("/admin/api/code/sessions")
    async def list_sessions(_: None = Depends(require_secure)):
        if st:
            page = await st.list_sessions(cursor=None, limit=25)
            return {"sessions": [s.model_dump() for s in page.sessions]}
        return {"sessions": []}

    @app.post("/admin/api/code/sessions", status_code=201)
    async def create_session(request: Request, _: None = Depends(require_secure)):
        body = await request.json()
        cwd = body.get("cwd", str(Path.cwd()))
        session = CodeSession(cwd=cwd, model=body.get("model", "claude-sonnet-4-5"))
        if st:
            created = await st.create(session)
            return created.model_dump()
        return session.model_dump()

    @app.get("/admin/api/code/sessions/{session_id}")
    async def get_session(session_id: str, _: None = Depends(require_secure)):
        if st:
            try:
                sess = await st.get_session(session_id)
                return sess.model_dump()
            except Exception as e:
                raise HTTPException(status_code=404, detail=str(e)) from e
        raise HTTPException(status_code=404, detail="Session not found")

    @app.get("/admin/api/code/sessions/{session_id}/items")
    async def get_items(
        session_id: str, before: str | None = None, _: None = Depends(require_secure)
    ):
        if st:
            # Parse before as "ordinal,sequence"
            before_tuple = None
            if before:
                try:
                    o, s = before.split(",")
                    before_tuple = (int(o), int(s))
                except Exception:
                    pass
            page = await st.item_page(session_id, before=before_tuple, limit=50)
            return {
                "items": [i.model_dump() for i in page.items],
                "next_before": page.next_before,
            }
        return {"items": [], "next_before": None}

    @app.post("/admin/api/code/sessions/{session_id}/turns", status_code=202)
    async def start_turn(
        session_id: str, request: Request, _: None = Depends(require_secure)
    ):
        body = await request.json()
        text = body.get("text", "")
        # In real impl, would start a run via service
        # For now, return accepted
        return {"id": str(uuid.uuid4().hex), "status": "preparing", "text": text}

    @app.post("/admin/api/code/sessions/{session_id}/stop", status_code=202)
    async def stop_session(session_id: str, _: None = Depends(require_secure)):
        return {"id": session_id, "status": "stopping"}

    @app.delete("/admin/api/code/sessions/{session_id}", status_code=202)
    async def delete_session(session_id: str, _: None = Depends(require_secure)):
        if st:
            await st.delete(session_id)
        return {"id": session_id, "status": "deleting"}

    @app.post("/admin/api/files")
    async def list_files(request: Request, _: None = Depends(require_secure)):
        body = await request.json()
        # Como `/admin/api/file` y `/admin/api/instruction`: la carpeta se ciñe al
        # data_dir (F-06). Sin confinar, un `folder` absoluto o con `..` listaba
        # cualquier árbol de la máquina, y sin carpeta caía en el directorio del
        # proceso.
        folder_path = _confine_to_data_dir(body.get("folder") or str(cfg.data_dir))

        if not folder_path.exists():
            return {"files": []}

        files = [
            {
                "name": item.name,
                "path": str(item),
                "type": "folder" if item.is_dir() else "file",
            }
            for item in folder_path.iterdir()
        ]

        return {"files": sorted(files, key=lambda x: (x["type"] == "file", x["name"]))}

    @app.post("/admin/api/file")
    async def get_file(request: Request, _: None = Depends(require_secure)):
        body = await request.json()
        file_path = _confine_to_data_dir(body.get("path"))

        if not file_path.exists():
            raise HTTPException(status_code=404, detail="File not found")

        content = file_path.read_text(encoding="utf-8", errors="replace")
        return {"content": content, "path": str(file_path)}

    @app.put("/admin/api/file")
    async def save_file(request: Request, _: None = Depends(require_secure)):
        body = await request.json()
        file_path = _confine_to_data_dir(body.get("path"))
        content = body.get("content", "")

        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_text(content, encoding="utf-8")

        return {"status": "saved", "path": str(file_path)}

    @app.post("/admin/api/instruction")
    async def send_instruction(request: Request, _: None = Depends(require_secure)):
        body = await request.json()
        message = body.get("message", "")
        folder = _confine_to_data_dir(body.get("folder") or str(cfg.data_dir))

        # Guardar instrucción en INSTRUCCIONES.md
        instructions_file = folder / "INSTRUCCIONES.md"
        instructions_file.write_text(
            f"# Instrucción {datetime.now().isoformat()}\n\n{message}\n"
        )

        return {"status": "instruction_saved", "message": message}

    return app


# Minimal stdlib server for testing without FastAPI
class MinimalServer:
    """Minimal HTTP server for testing security without FastAPI."""

    def __init__(self, config: ServerConfig):
        self.config = config

    def check_security(
        self,
        client_host: str | None,
        host_header: str | None,
        origin_header: str | None,
        auth_header: str | None,
    ) -> tuple[int, str]:
        """Returns (status_code, message) — 200 if OK, 403/401 otherwise."""
        try:
            check_request_security(
                client_host,
                host_header,
                origin_header,
                auth_header,
                self.config.auth_token,
            )
            return 200, "OK"
        except SecurityError as e:
            return e.status_code, e.detail
