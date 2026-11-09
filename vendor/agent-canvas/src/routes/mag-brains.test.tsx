import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MAG_TOKEN_KEY } from "./mag-api";
import MagBrains from "./mag-brains";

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

// Un 4xx/5xx del servidor en cualquier manejador tiene que verse en pantalla,
// con el `detail` que el servidor explica, y no terminar en un rechazo de
// promesa sin capturar.
describe("MagBrains — los fallos del servidor se ven", () => {
  const fetchMock = vi.fn();
  // Claves "MÉTODO ruta" que responden con un fallo, y con qué cuerpo.
  let fallos: Map<string, { estado: number; cuerpo: unknown }>;
  let rechazos: unknown[];
  const alRechazar = (motivo: unknown) => {
    rechazos.push(motivo);
  };

  beforeEach(() => {
    window.sessionStorage.setItem(MAG_TOKEN_KEY, "token-de-prueba");
    fallos = new Map();
    rechazos = [];
    process.on("unhandledRejection", alRechazar);
    fetchMock.mockReset();
    fetchMock.mockImplementation((ruta: string, init?: RequestInit) => {
      const fallo = fallos.get(`${init?.method ?? "GET"} ${ruta}`);
      if (fallo !== undefined) {
        return Promise.resolve(
          new Response(JSON.stringify(fallo.cuerpo), {
            status: fallo.estado,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }
      return respuestaJson(ruta === "/api/brains/connect" ? {} : CEREBROS);
    });
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    process.off("unhandledRejection", alRechazar);
    vi.unstubAllGlobals();
    window.sessionStorage.clear();
    window.localStorage.clear();
  });

  function fallar(
    metodo: string,
    ruta: string,
    estado: number,
    detail: unknown,
  ) {
    fallos.set(`${metodo} ${ruta}`, { estado, cuerpo: { detail } });
  }

  // Un rechazo sin capturar se anuncia cuando la cola de microtareas se vacía:
  // hay que dejar pasar un turno del bucle de eventos antes de mirar.
  async function dejarPasarUnTurno() {
    await new Promise((resolver) => {
      setTimeout(resolver, 20);
    });
  }

  async function abrirConectar(user: ReturnType<typeof userEvent.setup>) {
    await user.click(await screen.findByText("+ Connect provider"));
    await user.type(await screen.findByLabelText("Nombre"), "nvidia2");
    await user.type(screen.getByLabelText("base_url"), "https://x.test/v1");
  }

  it("cargar los cerebros con un 500 dice el detail", async () => {
    fallar("GET", "/api/brains", 500, "base de datos cerrada");

    renderizar();

    expect(await screen.findByTestId("mag-brains-error")).toHaveTextContent(
      "500 en /api/brains: base de datos cerrada",
    );
  });

  it("activar o desactivar un modelo con un 500 dice el detail y no cambia el interruptor", async () => {
    fallar("PATCH", "/api/brains/nvidia/m-chico", 500, "no se pudo guardar");
    const user = userEvent.setup();
    renderizar();
    await screen.findByText("m-chico");

    await user.click(screen.getByLabelText("m-chico enabled"));

    expect(await screen.findByTestId("mag-brains-error")).toHaveTextContent(
      "500 en /api/brains/nvidia/m-chico: no se pudo guardar",
    );
    expect(
      screen.getByRole("switch", { name: "m-chico enabled" }),
    ).toBeChecked();
    await dejarPasarUnTurno();
    expect(rechazos).toEqual([]);
  });

  it("elegir un modelo con un 404 dice el detail", async () => {
    fallar("POST", "/api/brains/use", 404, "perfil desconocido");
    const user = userEvent.setup();
    renderizar();
    await screen.findByText("m-chico");

    await user.click(screen.getAllByText("Use")[1]);

    expect(await screen.findByTestId("mag-brains-error")).toHaveTextContent(
      "404 en /api/brains/use: perfil desconocido",
    );
    await dejarPasarUnTurno();
    expect(rechazos).toEqual([]);
  });

  it("el mensaje de un fallo se va cuando la siguiente acción sale bien", async () => {
    fallar("POST", "/api/brains/use", 404, "perfil desconocido");
    const user = userEvent.setup();
    renderizar();
    await screen.findByText("m-chico");
    await user.click(screen.getAllByText("Use")[1]);
    await screen.findByTestId("mag-brains-error");

    fallos.clear();
    await user.click(screen.getAllByText("Use")[1]);

    await waitFor(() => {
      expect(screen.queryByTestId("mag-brains-error")).toBeNull();
    });
  });

  it("conectar con un 400 dice el detail dentro del diálogo, que sigue abierto con lo escrito", async () => {
    fallar(
      "POST",
      "/api/brains/connect",
      400,
      "sin modelos: revisa base_url/clave",
    );
    const user = userEvent.setup();
    renderizar();
    await screen.findByText("m-grande");
    await abrirConectar(user);

    await user.click(screen.getByText("Conectar"));

    const aviso = await screen.findByTestId("mag-brains-error-conexion");
    expect(aviso).toHaveTextContent(
      "400 en /api/brains/connect: sin modelos: revisa base_url/clave",
    );
    expect(aviso.closest('[role="dialog"]')).not.toBeNull();
    expect(screen.getByLabelText("Nombre")).toHaveValue("nvidia2");
    expect(screen.getByLabelText("base_url")).toHaveValue("https://x.test/v1");
    await dejarPasarUnTurno();
    expect(rechazos).toEqual([]);
  });

  it("el detail de la puerta de ejecución (un objeto) sale legible", async () => {
    fallar("POST", "/api/brains/connect", 409, {
      error: "requiere_confirmacion",
      motivo: "hay que confirmar",
    });
    const user = userEvent.setup();
    renderizar();
    await screen.findByText("m-grande");
    await abrirConectar(user);

    await user.click(screen.getByText("Conectar"));

    expect(
      await screen.findByTestId("mag-brains-error-conexion"),
    ).toHaveTextContent(
      "409 en /api/brains/connect: requiere confirmacion: hay que confirmar",
    );
  });

  it("conectar con un 422 de validación dice qué campos fallaron, dentro del diálogo", async () => {
    fallar("POST", "/api/brains/connect", 422, [
      { type: "missing", loc: ["body", "name"], msg: "Field required" },
      { type: "missing", loc: ["body", "base_url"], msg: "Field required" },
    ]);
    const user = userEvent.setup();
    renderizar();
    await screen.findByText("m-grande");
    await abrirConectar(user);

    await user.click(screen.getByText("Conectar"));

    const aviso = await screen.findByTestId("mag-brains-error-conexion");
    expect(aviso).toHaveTextContent(
      "422 en /api/brains/connect: name: Field required; base_url: Field required",
    );
    expect(aviso.closest('[role="dialog"]')).not.toBeNull();
    await dejarPasarUnTurno();
    expect(rechazos).toEqual([]);
  });

  it("el fallo de una conexión anterior no sigue en el diálogo al abrirlo de nuevo", async () => {
    fallar(
      "POST",
      "/api/brains/connect",
      400,
      "sin modelos: revisa base_url/clave",
    );
    const user = userEvent.setup();
    renderizar();
    await screen.findByText("m-grande");
    await abrirConectar(user);
    await user.click(screen.getByText("Conectar"));
    await screen.findByTestId("mag-brains-error-conexion");

    await user.keyboard("{Escape}");
    await user.click(await screen.findByText("+ Connect provider"));

    await screen.findByLabelText("Nombre");
    expect(screen.queryByTestId("mag-brains-error-conexion")).toBeNull();
  });

  it("un fallo de red al conectar también se ve", async () => {
    const user = userEvent.setup();
    renderizar();
    await screen.findByText("m-grande");
    await abrirConectar(user);
    fetchMock.mockImplementation(() =>
      Promise.reject(new TypeError("Failed to fetch")),
    );

    await user.click(screen.getByText("Conectar"));

    expect(
      await screen.findByTestId("mag-brains-error-conexion"),
    ).toHaveTextContent("Failed to fetch");
    await dejarPasarUnTurno();
    expect(rechazos).toEqual([]);
  });

  it("los fallos son avisos accesibles (role=alert)", async () => {
    fallar("POST", "/api/brains/use", 404, "perfil desconocido");
    const user = userEvent.setup();
    renderizar();
    await screen.findByText("m-chico");

    await user.click(screen.getAllByText("Use")[1]);

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "404 en /api/brains/use",
    );
  });
});
