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

describe("MagBrains — conectar un proveedor (P-056)", () => {
  const fetchMock = vi.fn();
  let respuestaConnect: unknown;

  beforeEach(() => {
    window.sessionStorage.setItem(MAG_TOKEN_KEY, "token-de-prueba");
    respuestaConnect = { name: "x", models: ["m"], base_url: "u", vivos: 1 };
    fetchMock.mockReset();
    fetchMock.mockImplementation((ruta: string) =>
      respuestaJson(
        ruta === "/api/brains/connect" ? respuestaConnect : CEREBROS,
      ),
    );
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    window.sessionStorage.clear();
    window.localStorage.clear();
  });

  async function conectar(nombre: string, url: string, clave = "") {
    const user = userEvent.setup();
    renderizar();
    await screen.findByText("m-grande");
    await user.click(screen.getByText("+ Connect provider"));
    await user.type(await screen.findByLabelText("Nombre"), nombre);
    await user.type(screen.getByLabelText("base_url"), url);
    if (clave) await user.type(screen.getByLabelText(/Clave/), clave);
    await user.click(screen.getByText("Conectar"));
    await waitFor(() => {
      expect(cuerpoDelConnect()).toBeDefined();
    });
  }

  function cuerpoDelConnect() {
    const llamadas = fetchMock.mock.calls as [string, RequestInit][];
    const post = llamadas.find(([ruta]) => ruta === "/api/brains/connect");
    return post ? JSON.parse(post[1].body as string) : undefined;
  }

  it("Ollama se conecta como local: sin ello quedaba como openai_compatible", async () => {
    await conectar("ollama", "http://localhost:11434");

    expect(cuerpoDelConnect()).toEqual({
      name: "ollama",
      base_url: "http://localhost:11434",
      key: "",
      kind: "local",
    });
  });

  it("un proveedor remoto con clave se conecta como openai_compatible", async () => {
    await conectar("nvidia", "https://integrate.api.nvidia.com/v1", "nvapi-x");

    expect(cuerpoDelConnect()).toMatchObject({
      name: "nvidia",
      key: "nvapi-x",
      kind: "openai_compatible",
    });
  });

  it("enseña el aviso de «0 modelos en vivo» que devuelve el servidor", async () => {
    respuestaConnect = {
      name: "ollama",
      models: ["llama3"],
      base_url: "http://localhost:11434/v1",
      vivos: 0,
      aviso: "0 modelos en vivo: el servidor no respondió en /models.",
    };

    await conectar("ollama", "http://localhost:11434");

    expect(await screen.findByTestId("mag-brains-aviso")).toHaveTextContent(
      "0 modelos en vivo: el servidor no respondió en /models.",
    );
  });

  it("sin aviso del servidor no enseña ninguno", async () => {
    await conectar("ollama", "http://localhost:11434");

    await screen.findByText("m-grande");
    expect(screen.queryByTestId("mag-brains-aviso")).toBeNull();
  });

  it("el aviso de una conexión anterior se va al intentar otra", async () => {
    respuestaConnect = {
      name: "x",
      models: [],
      base_url: "u",
      vivos: 0,
      aviso: "viejo",
    };
    const user = userEvent.setup();
    renderizar();
    await screen.findByText("m-grande");
    await user.click(screen.getByText("+ Connect provider"));
    await user.type(await screen.findByLabelText("Nombre"), "uno");
    await user.type(screen.getByLabelText("base_url"), "http://localhost:1/v1");
    await user.click(screen.getByText("Conectar"));
    expect(await screen.findByTestId("mag-brains-aviso")).toBeInTheDocument();

    respuestaConnect = { name: "x", models: ["m"], base_url: "u", vivos: 1 };
    await user.click(screen.getByText("+ Connect provider"));
    await user.type(await screen.findByLabelText("Nombre"), "dos");
    await user.type(screen.getByLabelText("base_url"), "http://localhost:2/v1");
    await user.click(screen.getByText("Conectar"));

    await waitFor(() => {
      expect(screen.queryByTestId("mag-brains-aviso")).toBeNull();
    });
  });
});
