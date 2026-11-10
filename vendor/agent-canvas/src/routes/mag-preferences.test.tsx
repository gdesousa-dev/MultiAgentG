import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MAG_TOKEN_KEY } from "./mag-api";
import MagPreferences from "./mag-preferences";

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

// Las preferencias con un atajo, que es lo que la pantalla de Shortcuts lista.
const PREFS_CON_ATAJO = {
  appearance: { theme: "dark" },
  general: {},
  notifications: { enabled: false },
  shortcuts: { command_menu: "ctrl+k" },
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

// Un 4xx/5xx del servidor en cualquier manejador tiene que verse en pantalla,
// con el `detail` que el servidor explica, y no terminar en un rechazo de
// promesa sin capturar.

type Usuario = ReturnType<typeof userEvent.setup>;

interface Caso {
  nombre: string;
  metodo: string;
  // La ruta tal como se pide, con su consulta: es la del mensaje de error.
  ruta: string;
  estado: number;
  // Respuestas de lectura que este caso cambia respecto de RESPUESTAS.
  respuestas?: Record<string, unknown>;
  accion: (user: Usuario) => Promise<void>;
  // Dónde se enseña el fallo: el de su sección, el de cargar la pantalla o el
  // de la bóveda.
  zona?: "mag-error" | "mag-error-carga" | "mag-boveda-error";
  // Lo que antepone la pantalla al mensaje del servidor, si antepone algo.
  prefijo?: string;
}

async function irA(user: Usuario, seccion: string) {
  await user.click(await screen.findByRole("button", { name: seccion }));
}

async function pulsar(user: Usuario, nombre: string) {
  await user.click(await screen.findByRole("button", { name: nombre }));
}

async function escribir(user: Usuario, marcador: string, texto: string) {
  await user.type(await screen.findByPlaceholderText(marcador), texto);
}

const CASOS: Caso[] = [
  {
    nombre: "cargar la pantalla",
    metodo: "GET",
    ruta: "/api/prefs",
    estado: 500,
    zona: "mag-error-carga",
    accion: async () => undefined,
  },
  {
    nombre: "guardar una preferencia con su interruptor",
    metodo: "PUT",
    ruta: "/api/prefs",
    estado: 500,
    accion: async (user) => {
      await user.click((await screen.findAllByRole("switch"))[0]);
    },
  },
  {
    nombre: "guardar el tema",
    metodo: "PUT",
    ruta: "/api/prefs",
    estado: 400,
    accion: async (user) => {
      await irA(user, "Appearance");
      await user.selectOptions(await screen.findByRole("combobox"), "light");
    },
  },
  {
    nombre: "guardar un atajo",
    metodo: "PUT",
    ruta: "/api/prefs",
    estado: 400,
    respuestas: { "/api/prefs": PREFS_CON_ATAJO },
    accion: async (user) => {
      await irA(user, "Shortcuts");
      const campo = await screen.findByDisplayValue("ctrl+k");
      await user.clear(campo);
      await user.type(campo, "ctrl+j");
      await user.tab();
    },
  },
  {
    nombre: "cambiar el modo de un hook",
    metodo: "PATCH",
    ruta: "/api/hooks/pre_tool",
    estado: 400,
    respuestas: {
      "/api/hooks": { hooks: [{ name: "pre_tool", mode: "ask" }] },
    },
    accion: async (user) => {
      await irA(user, "Hooks");
      await user.selectOptions(await screen.findByRole("combobox"), "deny");
    },
  },
  {
    nombre: "añadir un proyecto",
    metodo: "POST",
    ruta: "/api/projects",
    estado: 400,
    accion: async (user) => {
      await irA(user, "Projects");
      await escribir(user, "nombre", "demo");
      await escribir(user, "ruta local", "/no/existe");
      await pulsar(user, "Add");
    },
  },
  {
    nombre: "listar los worktrees de un proyecto",
    metodo: "GET",
    ruta: "/api/worktrees?project=demo",
    estado: 500,
    respuestas: {
      "/api/projects": { projects: [{ name: "demo", path: "/x/demo" }] },
    },
    accion: async (user) => {
      await irA(user, "Projects");
      await pulsar(user, "Worktrees");
    },
  },
  {
    nombre: "crear un worktree",
    metodo: "POST",
    ruta: "/api/worktrees",
    estado: 400,
    accion: async (user) => {
      await irA(user, "Projects");
      await escribir(user, "proyecto", "demo");
      await escribir(user, "rama worktree", "rama-x");
      await pulsar(user, "Create");
    },
  },
  {
    nombre: "cambiar el modo del agente",
    metodo: "PUT",
    ruta: "/api/modos",
    estado: 400,
    accion: async (user) => {
      await irA(user, "Modos");
      await user.selectOptions(
        (await screen.findAllByRole("combobox"))[0],
        "plan",
      );
    },
  },
  {
    nombre: "cambiar el modo de permisos",
    metodo: "PUT",
    ruta: "/api/modos",
    estado: 500,
    accion: async (user) => {
      await irA(user, "Modos");
      await user.selectOptions(
        (await screen.findAllByRole("combobox"))[1],
        "bypass",
      );
    },
  },
  {
    nombre: "cambiar el veredicto de una regla",
    metodo: "PUT",
    ruta: "/api/permisos",
    estado: 400,
    respuestas: {
      "/api/permisos": {
        reglas: [{ herramienta: "bash", patron: "ls *", veredicto: "ask" }],
      },
    },
    accion: async (user) => {
      await irA(user, "Permisos");
      await user.selectOptions(await screen.findByRole("combobox"), "deny");
    },
  },
  {
    nombre: "quitar una regla",
    metodo: "PUT",
    ruta: "/api/permisos",
    estado: 500,
    respuestas: {
      "/api/permisos": {
        reglas: [{ herramienta: "bash", patron: "ls *", veredicto: "ask" }],
      },
    },
    accion: async (user) => {
      await irA(user, "Permisos");
      await pulsar(user, "Quitar");
    },
  },
  {
    nombre: "añadir una regla",
    metodo: "PUT",
    ruta: "/api/permisos",
    estado: 400,
    accion: async (user) => {
      await irA(user, "Permisos");
      await escribir(user, "patrón (ej. winget install *)", "rm *");
      await pulsar(user, "Añadir");
    },
  },
  {
    nombre: "hacer una foto",
    metodo: "POST",
    ruta: "/api/deshacer/foto",
    estado: 400,
    accion: async (user) => {
      await irA(user, "Deshacer");
      await escribir(user, "proyecto", "demo");
      await pulsar(user, "Foto");
    },
  },
  {
    nombre: "listar las instantáneas",
    metodo: "GET",
    ruta: "/api/deshacer?project=demo",
    estado: 500,
    accion: async (user) => {
      await irA(user, "Deshacer");
      await escribir(user, "proyecto", "demo");
      await pulsar(user, "Listar");
    },
  },
  {
    nombre: "restaurar una instantánea",
    metodo: "POST",
    ruta: "/api/deshacer/volver",
    estado: 400,
    respuestas: {
      "/api/deshacer": { instantaneas: [{ ref: "abc123", mensaje: "turno" }] },
    },
    accion: async (user) => {
      await irA(user, "Deshacer");
      await escribir(user, "proyecto", "demo");
      await pulsar(user, "Listar");
      await pulsar(user, "Restaurar");
    },
  },
  {
    nombre: "crear la bóveda",
    metodo: "POST",
    ruta: "/api/boveda/crear",
    estado: 400,
    respuestas: { "/api/boveda": { existe: false, desbloqueada: false } },
    zona: "mag-boveda-error",
    accion: async (user) => {
      await irA(user, "Login");
      await escribir(user, "maestra", "corta");
      await pulsar(user, "Crear");
    },
  },
  {
    nombre: "desbloquear la bóveda",
    metodo: "POST",
    ruta: "/api/boveda/desbloquear",
    estado: 401,
    zona: "mag-boveda-error",
    accion: async (user) => {
      await irA(user, "Login");
      await escribir(user, "maestra", "mi-maestra");
      await pulsar(user, "Desbloquear");
    },
  },
  {
    nombre: "bloquear la bóveda",
    metodo: "POST",
    ruta: "/api/boveda/bloquear",
    estado: 500,
    respuestas: { "/api/boveda": { existe: true, desbloqueada: true } },
    zona: "mag-boveda-error",
    accion: async (user) => {
      await irA(user, "Login");
      await pulsar(user, "Bloquear");
    },
  },
  {
    nombre: "empezar la autorización de GitHub",
    metodo: "POST",
    ruta: "/api/github/iniciar",
    estado: 400,
    accion: async (user) => {
      await irA(user, "GitHub");
      await pulsar(user, "Empezar");
    },
  },
  {
    nombre: "sondear la autorización de GitHub",
    metodo: "POST",
    ruta: "/api/github/sondear",
    estado: 502,
    accion: async (user) => {
      await irA(user, "GitHub");
      await pulsar(user, "Ya autoricé");
    },
  },
  {
    nombre: "recargar los comandos",
    metodo: "GET",
    ruta: "/api/comandos",
    estado: 500,
    accion: async (user) => {
      await irA(user, "Comandos");
      await pulsar(user, "Recargar");
    },
  },
  {
    nombre: "investigar",
    metodo: "POST",
    ruta: "/api/investigar",
    estado: 400,
    accion: async (user) => {
      await irA(user, "Investigar");
      await pulsar(user, "Buscar");
    },
  },
  {
    nombre: "descargar el diagnóstico",
    metodo: "GET",
    ruta: "/api/diagnostico",
    estado: 500,
    prefijo: "diagnóstico: ",
    accion: async (user) => {
      await irA(user, "Server");
      await pulsar(user, "Descargar diagnóstico (zip)");
    },
  },
];

describe("MagPreferences — los fallos del servidor se ven", () => {
  const fetchMock = vi.fn();
  // Claves "MÉTODO ruta" que responden con un fallo, y con qué cuerpo.
  let fallos: Map<string, { estado: number; cuerpo: unknown }>;
  let respuestas: Record<string, unknown>;
  let rechazos: unknown[];
  const alRechazar = (motivo: unknown) => {
    rechazos.push(motivo);
  };

  const clave = (metodo: string, ruta: string) => `${metodo} ${ruta}`;

  function llamadas(metodo: string, ruta: string) {
    return (fetchMock.mock.calls as [string, RequestInit | undefined][]).filter(
      ([r, init]) => clave(init?.method ?? "GET", r) === clave(metodo, ruta),
    );
  }

  beforeEach(() => {
    window.sessionStorage.setItem(MAG_TOKEN_KEY, "token-de-prueba");
    fallos = new Map();
    respuestas = { ...RESPUESTAS };
    rechazos = [];
    process.on("unhandledRejection", alRechazar);
    fetchMock.mockReset();
    fetchMock.mockImplementation((ruta: string, init?: RequestInit) => {
      const fallo = fallos.get(clave(init?.method ?? "GET", ruta));
      if (fallo !== undefined) {
        return Promise.resolve(json(fallo.cuerpo, { status: fallo.estado }));
      }
      return Promise.resolve(json(respuestas[ruta.split("?")[0]] ?? {}));
    });
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    process.off("unhandledRejection", alRechazar);
    vi.unstubAllGlobals();
    window.sessionStorage.clear();
    window.localStorage.clear();
  });

  function preparar(caso: Caso) {
    respuestas = { ...respuestas, ...caso.respuestas };
    fallos.set(clave(caso.metodo, caso.ruta), {
      estado: caso.estado,
      cuerpo: { detail: `detalle de «${caso.nombre}»` },
    });
  }

  function pintar() {
    const user = userEvent.setup();
    render(
      <MemoryRouter>
        <MagPreferences />
      </MemoryRouter>,
    );
    return user;
  }

  // Un rechazo sin capturar se anuncia cuando la cola de microtareas se vacía:
  // hay que dejar pasar un turno del bucle de eventos antes de mirar.
  async function dejarPasarUnTurno() {
    await new Promise((resolver) => {
      setTimeout(resolver, 20);
    });
  }

  it.each(CASOS)(
    "$nombre: un $estado enseña su detail en pantalla",
    async (caso) => {
      preparar(caso);
      const user = pintar();

      await caso.accion(user);

      expect(
        await screen.findByTestId(caso.zona ?? "mag-error"),
      ).toHaveTextContent(
        `${caso.prefijo ?? ""}${caso.estado} en ${caso.ruta}: detalle de «${caso.nombre}»`,
      );
    },
  );

  it.each(CASOS)(
    "$nombre: un $estado no deja un rechazo sin capturar",
    async (caso) => {
      preparar(caso);
      const user = pintar();

      await caso.accion(user);
      await vi.waitFor(() => {
        expect(llamadas(caso.metodo, caso.ruta).length).toBeGreaterThan(0);
      });
      await dejarPasarUnTurno();

      expect(rechazos).toEqual([]);
    },
  );

  it("el detail de la puerta de ejecución (un objeto) sale legible", async () => {
    fallos.set(clave("PUT", "/api/modos"), {
      estado: 409,
      cuerpo: {
        detail: {
          error: "requiere_confirmacion",
          motivo: "el comando necesita confirmación",
          comando: "rm -rf x",
        },
      },
    });
    const user = pintar();

    await irA(user, "Modos");
    await user.selectOptions(
      (await screen.findAllByRole("combobox"))[0],
      "plan",
    );

    expect(await screen.findByTestId("mag-error")).toHaveTextContent(
      "409 en /api/modos: requiere confirmacion: el comando necesita confirmación",
    );
  });

  it("un 422 de validación (una lista en `detail`) enseña los campos que fallaron", async () => {
    fallos.set(clave("POST", "/api/projects"), {
      estado: 422,
      cuerpo: {
        detail: [
          {
            type: "missing",
            loc: ["body", "path"],
            msg: "Field required",
            input: { name: "demo" },
          },
          {
            type: "string_type",
            loc: ["body", "name"],
            msg: "Input should be a valid string",
            input: 7,
          },
        ],
      },
    });
    const user = pintar();
    await irA(user, "Projects");
    await escribir(user, "nombre", "demo");

    await pulsar(user, "Add");

    const aviso = await screen.findByTestId("mag-error");
    expect(aviso).toHaveTextContent(
      "422 en /api/projects: path: Field required; name: Input should be a valid string",
    );
    expect(aviso).not.toHaveTextContent("string_type");
    await dejarPasarUnTurno();
    expect(rechazos).toEqual([]);
  });

  it("un fallo de red, sin respuesta del servidor, también se ve", async () => {
    const user = pintar();
    await irA(user, "Comandos");
    fetchMock.mockImplementation(() =>
      Promise.reject(new TypeError("Failed to fetch")),
    );

    await pulsar(user, "Recargar");

    expect(await screen.findByTestId("mag-error")).toHaveTextContent(
      "Failed to fetch",
    );
    await dejarPasarUnTurno();
    expect(rechazos).toEqual([]);
  });

  // El fallo de una acción es de la sección donde se hizo: pasar a otra no lo
  // arrastra. El de cargar la pantalla no es de ninguna y sigue a la vista.
  async function anadirProyectoQueFalla(user: Usuario) {
    fallos.set(clave("POST", "/api/projects"), {
      estado: 400,
      cuerpo: { detail: "el path no existe" },
    });
    await irA(user, "Projects");
    await escribir(user, "nombre", "demo");
    await pulsar(user, "Add");
    await screen.findByTestId("mag-error");
  }

  it("el fallo de una sección no se ve al pasar a otra", async () => {
    const user = pintar();
    await anadirProyectoQueFalla(user);

    await irA(user, "Login");

    expect(screen.queryByTestId("mag-error")).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("el fallo sigue en su sección al volver a ella", async () => {
    const user = pintar();
    await anadirProyectoQueFalla(user);
    await irA(user, "Login");

    await irA(user, "Projects");

    expect(await screen.findByTestId("mag-error")).toHaveTextContent(
      "400 en /api/projects: el path no existe",
    );
  });

  it("cada sección guarda su propio fallo", async () => {
    fallos.set(clave("GET", "/api/comandos"), {
      estado: 500,
      cuerpo: { detail: "sin comandos" },
    });
    const user = pintar();
    await anadirProyectoQueFalla(user);
    await irA(user, "Comandos");
    await pulsar(user, "Recargar");
    expect(await screen.findByTestId("mag-error")).toHaveTextContent(
      "500 en /api/comandos: sin comandos",
    );

    await irA(user, "Projects");

    expect(screen.getByTestId("mag-error")).toHaveTextContent(
      "400 en /api/projects: el path no existe",
    );
  });

  it("un fallo que llega cuando la persona ya cambió de sección se queda en la suya", async () => {
    let responder: (respuesta: Response) => void = () => undefined;
    const normal = fetchMock.getMockImplementation();
    fetchMock.mockImplementation((ruta: string, init?: RequestInit) =>
      ruta === "/api/investigar"
        ? new Promise<Response>((resolver) => {
            responder = resolver;
          })
        : normal?.(ruta, init),
    );
    const user = pintar();
    await irA(user, "Investigar");
    await pulsar(user, "Buscar");
    await vi.waitFor(() => {
      expect(llamadas("POST", "/api/investigar")).toHaveLength(1);
    });
    await irA(user, "Login");

    responder(json({ detail: "falta TAVILY_API_KEY" }, { status: 400 }));
    await dejarPasarUnTurno();

    expect(screen.queryByTestId("mag-error")).toBeNull();
    await irA(user, "Investigar");
    expect(await screen.findByTestId("mag-error")).toHaveTextContent(
      "400 en /api/investigar: falta TAVILY_API_KEY",
    );
  });

  it("el fallo de cargar la pantalla sigue a la vista en cualquier sección", async () => {
    fallos.set(clave("GET", "/api/prefs"), {
      estado: 500,
      cuerpo: { detail: "base de datos cerrada" },
    });
    const user = pintar();
    await screen.findByRole("alert");

    await irA(user, "Projects");
    expect(screen.getByRole("alert")).toHaveTextContent(
      "500 en /api/prefs: base de datos cerrada",
    );
    await irA(user, "Login");
    expect(screen.getByRole("alert")).toHaveTextContent(
      "500 en /api/prefs: base de datos cerrada",
    );
  });

  it("el fallo de una acción no tapa el de cargar la pantalla", async () => {
    fallos.set(clave("GET", "/api/prefs"), {
      estado: 500,
      cuerpo: { detail: "base de datos cerrada" },
    });
    const user = pintar();
    await screen.findByTestId("mag-error-carga");

    await anadirProyectoQueFalla(user);

    expect(screen.getByTestId("mag-error-carga")).toHaveTextContent(
      "500 en /api/prefs: base de datos cerrada",
    );
    expect(screen.getByTestId("mag-error")).toHaveTextContent(
      "400 en /api/projects: el path no existe",
    );
  });

  it("el fallo de cargar se va cuando la carga siguiente sale bien", async () => {
    fallos.set(clave("GET", "/api/prefs"), {
      estado: 500,
      cuerpo: { detail: "base de datos cerrada" },
    });
    const user = pintar();
    await screen.findByTestId("mag-error-carga");

    fallos.clear();
    await irA(user, "Projects");
    await escribir(user, "nombre", "demo");
    // Un alta que sale bien recarga la pantalla.
    await pulsar(user, "Add");

    await vi.waitFor(() => {
      expect(screen.queryByTestId("mag-error-carga")).toBeNull();
    });
  });

  // El campo de un atajo enseña siempre el que tiene el servidor: lo tecleado
  // que no se guardó (un fallo, o nada que guardar) no se queda en pantalla.
  function conAtajoGuardable() {
    respuestas = { ...respuestas, "/api/prefs": PREFS_CON_ATAJO };
    const normal = fetchMock.getMockImplementation();
    // Como el servidor de verdad: guarda lo que recibe y devuelve las
    // preferencias resultantes, salvo que el caso haya registrado un fallo.
    fetchMock.mockImplementation((ruta: string, init?: RequestInit) => {
      if (
        ruta === "/api/prefs" &&
        init?.method === "PUT" &&
        !fallos.has(clave("PUT", "/api/prefs"))
      ) {
        const { shortcuts } = JSON.parse(init.body as string) as {
          shortcuts: Record<string, string>;
        };
        return Promise.resolve(
          json({
            ...PREFS_CON_ATAJO,
            shortcuts: { ...PREFS_CON_ATAJO.shortcuts, ...shortcuts },
          }),
        );
      }
      return normal?.(ruta, init);
    });
  }

  async function abrirAtajo(user: Usuario) {
    await irA(user, "Shortcuts");
    return screen.findByDisplayValue("ctrl+k");
  }

  async function teclearAtajo(
    user: Usuario,
    campo: HTMLElement,
    texto: string,
  ) {
    await user.clear(campo);
    if (texto !== "") await user.type(campo, texto);
    await user.tab();
  }

  it("si el servidor no acepta el atajo, el campo vuelve al que tenía", async () => {
    conAtajoGuardable();
    fallos.set(clave("PUT", "/api/prefs"), {
      estado: 400,
      cuerpo: { detail: "shortcuts.command_menu no es un atajo" },
    });
    const user = pintar();
    const campo = await abrirAtajo(user);

    await teclearAtajo(user, campo, "ctrl+j");

    expect(await screen.findByTestId("mag-error")).toHaveTextContent(
      "400 en /api/prefs: shortcuts.command_menu no es un atajo",
    );
    await vi.waitFor(() => {
      expect(campo).toHaveValue("ctrl+k");
    });
    const [, init] = llamadas("PUT", "/api/prefs")[0];
    expect(JSON.parse(init?.body as string)).toEqual({
      shortcuts: { command_menu: "ctrl+j" },
    });
  });

  it("un atajo que se guarda se ve como lo guardó el servidor, sin los espacios", async () => {
    conAtajoGuardable();
    const user = pintar();
    const campo = await abrirAtajo(user);

    await teclearAtajo(user, campo, "  ctrl+j  ");

    await vi.waitFor(() => {
      expect(campo).toHaveValue("ctrl+j");
    });
    expect(screen.queryByTestId("mag-error")).toBeNull();
  });

  it("un atajo vacío no se guarda y el campo vuelve al que tenía", async () => {
    conAtajoGuardable();
    const user = pintar();
    const campo = await abrirAtajo(user);

    await teclearAtajo(user, campo, "");

    await vi.waitFor(() => {
      expect(campo).toHaveValue("ctrl+k");
    });
    expect(llamadas("PUT", "/api/prefs")).toHaveLength(0);
  });

  it("tras un fallo se puede guardar otro atajo, y el aviso se va", async () => {
    conAtajoGuardable();
    fallos.set(clave("PUT", "/api/prefs"), {
      estado: 400,
      cuerpo: { detail: "no es un atajo" },
    });
    const user = pintar();
    const campo = await abrirAtajo(user);
    await teclearAtajo(user, campo, "ctrl+j");
    await screen.findByTestId("mag-error");
    await vi.waitFor(() => {
      expect(campo).toHaveValue("ctrl+k");
    });

    fallos.clear();
    await teclearAtajo(user, campo, "ctrl+m");

    await vi.waitFor(() => {
      expect(campo).toHaveValue("ctrl+m");
    });
    expect(screen.queryByTestId("mag-error")).toBeNull();
  });

  it("lo que se sigue tecleando mientras el servidor contesta no se pierde", async () => {
    conAtajoGuardable();
    let responder: (respuesta: Response) => void = () => undefined;
    const normal = fetchMock.getMockImplementation();
    fetchMock.mockImplementation((ruta: string, init?: RequestInit) =>
      ruta === "/api/prefs" && init?.method === "PUT"
        ? new Promise<Response>((resolver) => {
            responder = resolver;
          })
        : normal?.(ruta, init),
    );
    const user = pintar();
    const campo = await abrirAtajo(user);
    await teclearAtajo(user, campo, "ctrl+j");
    await vi.waitFor(() => {
      expect(llamadas("PUT", "/api/prefs")).toHaveLength(1);
    });

    await user.type(campo, "x");
    responder(json({ detail: "no es un atajo" }, { status: 400 }));
    await screen.findByTestId("mag-error");
    await dejarPasarUnTurno();

    expect(campo).toHaveValue("ctrl+jx");
  });

  it("el fallo es un aviso accesible (role=alert)", async () => {
    preparar(CASOS[1]);
    const user = pintar();

    await CASOS[1].accion(user);

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "500 en /api/prefs",
    );
  });

  it("el mensaje se va cuando la siguiente acción sale bien", async () => {
    const hooks = CASOS.find((c) => c.nombre === "cambiar el modo de un hook");
    if (hooks === undefined) throw new Error("falta el caso de los hooks");
    preparar(hooks);
    const user = pintar();
    await hooks.accion(user);
    await screen.findByTestId("mag-error");

    fallos.clear();
    await user.selectOptions(await screen.findByRole("combobox"), "allow");

    await vi.waitFor(() => {
      expect(screen.queryByTestId("mag-error")).toBeNull();
    });
  });

  it("si la bóveda no se crea, el mensaje no lo borra la recarga y lo dice el servidor", async () => {
    const crear = CASOS.find((c) => c.nombre === "crear la bóveda");
    if (crear === undefined) throw new Error("falta el caso de la bóveda");
    preparar(crear);
    fallos.set(clave("POST", "/api/boveda/crear"), {
      estado: 400,
      cuerpo: { detail: "la maestra necesita al menos 8 caracteres" },
    });
    const user = pintar();

    await crear.accion(user);

    expect(await screen.findByTestId("mag-boveda-error")).toHaveTextContent(
      "400 en /api/boveda/crear: la maestra necesita al menos 8 caracteres",
    );
    expect(screen.getByPlaceholderText("maestra")).toHaveValue("corta");
  });

  it("si la bóveda se crea, no deja mensaje y recarga su estado", async () => {
    respuestas["/api/boveda"] = { existe: false, desbloqueada: false };
    const user = pintar();
    await irA(user, "Login");
    await escribir(user, "maestra", "una-maestra-larga");

    await pulsar(user, "Crear");

    await vi.waitFor(() => {
      expect(llamadas("POST", "/api/boveda/crear")).toHaveLength(1);
      expect(llamadas("GET", "/api/boveda").length).toBeGreaterThanOrEqual(2);
    });
    expect(screen.queryByTestId("mag-boveda-error")).toBeNull();
    expect(screen.getByPlaceholderText("maestra")).toHaveValue("");
  });
});

// Las reglas read y edit gobiernan también lo que lee y escribe el terminal del
// agente (P-041, P-078): la pantalla no puede decir que solo valen para el
// editor de ficheros (P-093).
describe("MagPreferences — texto de Permisos", () => {
  beforeEach(() => {
    window.sessionStorage.setItem(MAG_TOKEN_KEY, "token-de-prueba");
    vi.stubGlobal(
      "fetch",
      vi.fn((ruta: string) => Promise.resolve(json(RESPUESTAS[ruta] ?? {}))),
    );
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    window.sessionStorage.clear();
  });

  it("dice que read y edit valen también para el terminal", async () => {
    const user = userEvent.setup();
    render(
      <MemoryRouter>
        <MagPreferences />
      </MemoryRouter>,
    );
    await user.click(await screen.findByText("Permisos"));
    const texto = (await screen.findByText(/Gana la última coincidente/))
      .textContent;
    expect(texto).toMatch(/read y edit[^.;]*terminal/);
    expect(texto).not.toMatch(/con read y edit, al editor de ficheros/);
  });
});
