import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MAG_TOKEN_KEY } from "./mag-api";
import MagPreferences from "./mag-preferences";

// La bóveda limita los intentos de desbloqueo: tras 5 fallos responde 429 con
// `Retry-After` (P-056). La pantalla de Login tiene que decirlo con el tiempo
// de espera, y el mensaje no puede desaparecer cuando la pantalla se recarga.

const RESPUESTAS: Record<string, unknown> = {
  "/api/prefs": {
    appearance: { theme: "dark" },
    general: {},
    notifications: { enabled: false },
    shortcuts: {},
  },
  "/api/hooks": { hooks: [] },
  "/api/projects": { projects: [] },
  "/api/modos": { agent: "build", permission: "ask" },
  "/api/permisos": { reglas: [] },
  "/api/server_info": {},
  "/api/logs": { tail: "" },
  "/api/boveda": { existe: true, desbloqueada: false },
  "/api/themes": { themes: [] },
  "/api/actualizaciones": { hay_nueva: false, remota: null, estado: "ok" },
};

function json(cuerpo: unknown, init: ResponseInit = { status: 200 }) {
  return new Response(JSON.stringify(cuerpo), {
    ...init,
    headers: { "Content-Type": "application/json", ...init.headers },
  });
}

describe("MagPreferences — desbloquear la bóveda", () => {
  const fetchMock = vi.fn();
  let desbloquear: () => Response;

  beforeEach(() => {
    window.sessionStorage.setItem(MAG_TOKEN_KEY, "token-de-prueba");
    desbloquear = () => json({ desbloqueada: true });
    fetchMock.mockReset();
    fetchMock.mockImplementation((ruta: string) => {
      if (ruta === "/api/boveda/desbloquear")
        return Promise.resolve(desbloquear());
      return Promise.resolve(json(RESPUESTAS[ruta] ?? {}));
    });
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    window.sessionStorage.clear();
    window.localStorage.clear();
  });

  async function intentarDesbloquear() {
    const user = userEvent.setup();
    render(
      <MemoryRouter>
        <MagPreferences />
      </MemoryRouter>,
    );
    await user.click(await screen.findByText("Login"));
    await user.type(
      await screen.findByPlaceholderText("maestra"),
      "mi-maestra",
    );
    await user.click(screen.getByText("Desbloquear"));
  }

  it("con 429 dice cuánto esperar, con los segundos de Retry-After", async () => {
    desbloquear = () =>
      json(
        { detail: "demasiados intentos: reintenta en 42 s" },
        { status: 429, headers: { "Retry-After": "42" } },
      );

    await intentarDesbloquear();

    expect(await screen.findByTestId("mag-boveda-error")).toHaveTextContent(
      "Demasiados intentos: reintenta en 42 s.",
    );
  });

  it("el mensaje sigue ahí tras recargar la pantalla, que no lo borra", async () => {
    desbloquear = () =>
      json({}, { status: 429, headers: { "Retry-After": "7" } });

    await intentarDesbloquear();
    await screen.findByTestId("mag-boveda-error");
    // El desbloqueo fallido termina pidiendo de nuevo el estado de la bóveda.
    await vi.waitFor(() => {
      const pedidos = fetchMock.mock.calls.filter(
        ([ruta]) => ruta === "/api/boveda",
      );
      expect(pedidos.length).toBeGreaterThanOrEqual(2);
    });

    expect(screen.getByTestId("mag-boveda-error")).toHaveTextContent(
      "reintenta en 7 s",
    );
  });

  it("con 429 sin Retry-After no inventa un tiempo", async () => {
    desbloquear = () => json({}, { status: 429 });

    await intentarDesbloquear();

    expect(await screen.findByTestId("mag-boveda-error")).toHaveTextContent(
      "Demasiados intentos: espera un momento y reintenta.",
    );
  });

  it("un fallo que no es 429 también se queda a la vista", async () => {
    desbloquear = () => json({ detail: "maestra incorrecta" }, { status: 401 });

    await intentarDesbloquear();

    expect(await screen.findByTestId("mag-boveda-error")).toHaveTextContent(
      "401 en /api/boveda/desbloquear",
    );
  });

  it("si el desbloqueo sale bien no deja ningún mensaje", async () => {
    await intentarDesbloquear();

    await vi.waitFor(() => {
      expect(
        fetchMock.mock.calls.some(
          ([ruta]) => ruta === "/api/boveda/desbloquear",
        ),
      ).toBe(true);
    });
    expect(screen.queryByTestId("mag-boveda-error")).toBeNull();
  });
});
