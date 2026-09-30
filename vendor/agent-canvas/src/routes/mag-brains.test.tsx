import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MAG_TOKEN_KEY } from "./mag-api";
import MagBrains from "./mag-brains";

const CEREBROS = {
  default: "nvidia",
  providers: [
    {
      name: "nvidia",
      kind: "openai",
      band: "A",
      key: "set",
      model: "m-grande",
      models: [
        { id: "m-grande", enabled: true, status: "ok", origen: "config" },
        { id: "m-chico", enabled: true, status: "ok", origen: "config" },
      ],
    },
  ],
};

function respuestaJson(cuerpo: unknown) {
  return Promise.resolve(
    new Response(JSON.stringify(cuerpo), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    }),
  );
}

function renderizar() {
  return render(
    <MemoryRouter>
      <MagBrains />
    </MemoryRouter>,
  );
}

describe("MagBrains", () => {
  const fetchMock = vi.fn();

  beforeEach(() => {
    window.sessionStorage.setItem(MAG_TOKEN_KEY, "token-de-prueba");
    fetchMock.mockReset();
    fetchMock.mockImplementation(() => respuestaJson(CEREBROS));
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    window.sessionStorage.clear();
    window.localStorage.clear();
  });

  it("pide los cerebros a /api/brains con el token como Bearer", async () => {
    renderizar();

    expect(await screen.findByText("m-grande")).toBeInTheDocument();
    expect(screen.getByText("m-chico")).toBeInTheDocument();

    const [ruta, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(ruta).toBe("/api/brains");
    expect(init.headers).toMatchObject({
      Authorization: "Bearer token-de-prueba",
    });
  });

  it("desactiva un modelo con PATCH a /api/brains/<proveedor>/<modelo>", async () => {
    const user = userEvent.setup();
    renderizar();
    await screen.findByText("m-chico");

    await user.click(screen.getByLabelText("m-chico enabled"));

    await waitFor(() => {
      const llamadas = fetchMock.mock.calls as [string, RequestInit][];
      const patch = llamadas.find(([, init]) => init?.method === "PATCH");
      expect(patch?.[0]).toBe("/api/brains/nvidia/m-chico");
      expect(JSON.parse(patch?.[1].body as string)).toEqual({ enabled: false });
    });
  });

  it("elige un modelo con POST a /api/brains/use", async () => {
    const user = userEvent.setup();
    renderizar();
    await screen.findByText("m-chico");

    await user.click(screen.getAllByText("Use")[1]);

    await waitFor(() => {
      const llamadas = fetchMock.mock.calls as [string, RequestInit][];
      const post = llamadas.find(([ruta]) => ruta === "/api/brains/use");
      expect(JSON.parse(post?.[1].body as string)).toEqual({
        perfil: "nvidia",
        modelo: "m-chico",
      });
    });
  });

  it("sin token pide pegarlo y no llama al servidor", () => {
    window.sessionStorage.clear();

    renderizar();

    expect(screen.getByPlaceholderText("token mag")).toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
