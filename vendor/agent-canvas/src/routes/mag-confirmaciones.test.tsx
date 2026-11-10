// MultiAgentG: la bandeja única de confirmaciones pendientes (P-044).
//
// Lo que la pantalla tiene que hacer es listar lo que la puerta está esperando
// y resolverlo: aprobar gasta la confirmación una sola vez (y la petición que
// recibió el 409 se repite), denegar solo la quita. Aquí se simula el servidor
// con `fetch` y se comprueba que la pantalla enseña cada origen con su operación
// y que las dos acciones llaman a la ruta que les toca.
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { MAG_TOKEN_KEY } from "./mag-api";
import MagConfirmaciones from "./mag-confirmaciones";
import type { ConfirmacionPendiente } from "#/api/mag-confirmaciones";

// The screen's visible text comes from the translation keys now (P-087), so the
// tests resolve the real translations instead of reading the keys back.
vi.mock("react-i18next", async (importOriginal) => {
  const original = await importOriginal<typeof import("react-i18next")>();
  const { tDePrueba, i18nDePrueba } = await import("./mag-test-i18n");
  return {
    ...original,
    useTranslation: () => ({
      t: tDePrueba,
      i18n: i18nDePrueba,
    }),
  };
});

const PENDIENTE: ConfirmacionPendiente = {
  id: "abc123",
  origen: "bash",
  operacion: "echo hola > uno.txt",
  contexto: "D:/trabajo",
  huella: "0".repeat(32),
  comando: "echo hola > uno.txt",
  riesgo: "UNKNOWN",
  modo: { agente: "build", permiso: "preguntar" },
  motivo: "modo preguntar: riesgo UNKNOWN",
  caduca_en_s: 287,
  confirmar: { metodo: "POST", ruta: "/api/confirmaciones/abc123" },
  denegar: { metodo: "POST", ruta: "/api/confirmaciones/abc123/denegar" },
};

const DE_MCP: ConfirmacionPendiente = {
  ...PENDIENTE,
  id: "mcp456",
  origen: "mcp",
  operacion: "npx -y @x/servidor",
  contexto: "",
};

function json(cuerpo: unknown, init: ResponseInit = { status: 200 }) {
  return new Response(JSON.stringify(cuerpo), {
    ...init,
    headers: { "Content-Type": "application/json", ...init.headers },
  });
}

function montar() {
  const cliente = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={cliente}>
      <MemoryRouter>
        <MagConfirmaciones />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("MagConfirmaciones — la bandeja", () => {
  const fetchMock = vi.fn();

  beforeEach(() => {
    window.sessionStorage.setItem(MAG_TOKEN_KEY, "token-de-prueba");
    fetchMock.mockReset();
    fetchMock.mockImplementation((ruta: string) => {
      if (ruta === "/api/confirmaciones") {
        return Promise.resolve(json({ pendientes: [PENDIENTE, DE_MCP] }));
      }
      return Promise.resolve(json({ ok: true }));
    });
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    window.sessionStorage.clear();
    window.localStorage.clear();
  });

  it("sin token lo pide antes de enseñar nada", () => {
    window.sessionStorage.removeItem(MAG_TOKEN_KEY);
    montar();
    expect(screen.getByText(/Pega el token/)).toBeTruthy();
    expect(
      fetchMock.mock.calls.filter(([ruta]) => ruta === "/api/confirmaciones"),
    ).toHaveLength(0);
  });

  it("lista cada pendiente con su origen y su operación", async () => {
    montar();

    const filas = await screen.findAllByTestId("mag-confirmacion");
    expect(filas).toHaveLength(2);
    expect(filas[0].getAttribute("data-origen")).toBe("bash");
    expect(filas[1].getAttribute("data-origen")).toBe("mcp");
    expect(screen.getByText("Comando")).toBeTruthy();
    expect(screen.getByText("Servidor MCP")).toBeTruthy();
    expect(screen.getByText("echo hola > uno.txt")).toBeTruthy();
    expect(screen.getByText("npx -y @x/servidor")).toBeTruthy();
    expect(screen.getAllByText(/caduca en 287 s/)).toHaveLength(2);
  });

  it("con la bandeja vacía lo dice", async () => {
    fetchMock.mockImplementation((ruta: string) =>
      ruta === "/api/confirmaciones"
        ? Promise.resolve(json({ pendientes: [] }))
        : Promise.resolve(json({ ok: true })),
    );
    montar();

    expect(await screen.findByTestId("mag-confirmaciones-vacio")).toBeTruthy();
    expect(screen.queryAllByTestId("mag-confirmacion")).toHaveLength(0);
  });

  it("aprobar llama a la ruta de esa confirmación y la quita de la lista", async () => {
    const user = userEvent.setup();
    montar();
    await screen.findAllByTestId("mag-confirmacion");

    await user.click(screen.getAllByText("Aprobar")[0]);

    await waitFor(() =>
      expect(
        fetchMock.mock.calls.filter(
          ([ruta, init]) =>
            ruta === "/api/confirmaciones/abc123" &&
            (init as RequestInit | undefined)?.method === "POST",
        ),
      ).toHaveLength(1),
    );
    // Resuelta, la lista se vuelve a pedir: es lo que la saca de la pantalla.
    await waitFor(() => {
      const lecturas = fetchMock.mock.calls.filter(
        ([ruta]) => ruta === "/api/confirmaciones",
      );
      expect(lecturas.length).toBeGreaterThanOrEqual(2);
    });
    expect(screen.queryByTestId("mag-confirmaciones-error")).toBeNull();
  });

  it("denegar llama a su ruta y no aprueba nada", async () => {
    const user = userEvent.setup();
    montar();
    await screen.findAllByTestId("mag-confirmacion");

    await user.click(screen.getAllByText("Denegar")[1]);

    await waitFor(() =>
      expect(
        fetchMock.mock.calls.filter(
          ([ruta, init]) =>
            ruta === "/api/confirmaciones/mcp456/denegar" &&
            (init as RequestInit | undefined)?.method === "POST",
        ),
      ).toHaveLength(1),
    );
    expect(
      fetchMock.mock.calls.filter(
        ([ruta, init]) =>
          ruta === "/api/confirmaciones/mcp456" &&
          (init as RequestInit | undefined)?.method === "POST",
      ),
    ).toHaveLength(0);
  });

  it("un fallo al resolver se ve con su motivo", async () => {
    fetchMock.mockImplementation((ruta: string) =>
      ruta === "/api/confirmaciones"
        ? Promise.resolve(json({ pendientes: [PENDIENTE] }))
        : Promise.resolve(
            json(
              { detail: "confirmación desconocida o caducada" },
              { status: 404 },
            ),
          ),
    );
    const user = userEvent.setup();
    montar();
    await screen.findByTestId("mag-confirmacion");

    await user.click(screen.getByText("Aprobar"));

    expect(
      await screen.findByTestId("mag-confirmaciones-error"),
    ).toHaveTextContent("confirmación desconocida o caducada");
  });
});
