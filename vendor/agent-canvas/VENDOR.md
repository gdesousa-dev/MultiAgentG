# Agent Canvas (vendido)

Interfaz de **OpenHands** (`All-Hands-AI/OpenHands`, commit `884372178d42f314576039bc9ecc48a62940f0b4`, MIT,
© 2026 OpenHands contributors), vendida tal cual por
`scripts/absorb_agent_canvas.py`. Sustituye a la UI propia del slice 7,
descartada el 2026-09-17.

**No editar a mano.** Cualquier cambio se hace en el script (lista `DROP`,
`KEEP_NPM_SCRIPTS`) o como parche explícito, y se re-genera.

## Construir

```bash
# Requisitos: Node >= 24 (su engine) y npm
cd vendor/agent-canvas
npm ci                # ~7,2 MB de fuentes, dependencias aparte
npm run build         # npm run make-i18n && react-router build  → salida en build/
```

`react-router.config.ts` tiene `ssr: false`: la salida es un SPA estático en
`build/` (su `buildEnd` mueve `build/client/*` arriba). Eso es lo que sirve
`mag server` en `/`.

## Apuntar al backend

La interfaz habla con el **agent-server** por HTTP y WebSocket:

- `VITE_BACKEND_HOST` (por defecto `127.0.0.1:8000`) en `vite.config.ts`
- `VITE_BACKEND_BASE_URL` para fijarlo sin tocar el fichero
- `VITE_MOCK_API=true` levanta la UI con datos falsos, sin backend

MultiAgentG vende también ese agent-server (`openhands/agent_server`), así que
el par UI + servidor encaja sin tocar la capa de API. Si algún día se sirve
desde el `mag server`, este debe reenviar `/api` y `/sockets` al agent-server.

## Qué NO está aquí (y por qué)

- `.github`: CI de su repo: no aplica aquí.
- `electron`: Envoltorio de escritorio (Electron): MultiAgentG sirve por HTTP.
- `helm`: Despliegue en Kubernetes.
- `docker`: Recetas de contenedor del proyecto original.
- `docs`: Documentación propia: se consulta, no se vende.
- `specs`: Especificaciones internas del proyecto original.
- `scripts`: Automatización de su desarrollo (dev, docker, iconos, vercel).
- `electron-builder.config.mjs`: Configuración de escritorio.
- `vercel.json`: Despliegue en Vercel.
- `stryker.config.mjs`: Mutation testing de su pipeline.
- `release-please-config.json`: Versionado de su repo.
- `.release-please-manifest.json`: Versionado de su repo.

## Atribución

MIT. Al ser una copia sustancial, conserva el copyright original. El bloque
para `ATTRIBUTION.md` se genera con `uv run mag donors --attribution`.

Sin `--with-tests` no se copian sus tests: usa `--with-tests` si vas a tocar la UI.
