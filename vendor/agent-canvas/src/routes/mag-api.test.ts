import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  MAG_TOKEN_KEY,
  MagError,
  borrador,
  intentar,
  magDescarga,
  magLlamada,
  mensajeDeEspera,
  mensajeDeFallo,
  saveMagToken,
  tipoDeCerebro,
} from "./mag-api";

describe("mag-api", () => {
  const fetchMock = vi.fn();

  beforeEach(() => {
    saveMagToken("tok");
    fetchMock.mockReset();
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    window.sessionStorage.clear();
    window.localStorage.clear();
  });

  it("magLlamada envía el token como Bearer y devuelve el JSON", async () => {
    fetchMock.mockResolvedValue(new Response('{"ok":true}', { status: 200 }));

    await expect(magLlamada("/api/prefs")).resolves.toEqual({ ok: true });

    const [ruta, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(ruta).toBe("/api/prefs");
    expect(init.headers).toMatchObject({
      "Content-Type": "application/json",
      Authorization: "Bearer tok",
    });
  });

  it("magLlamada respeta método y cuerpo del llamador", async () => {
    fetchMock.mockResolvedValue(new Response("{}", { status: 200 }));

    await magLlamada("/api/hooks/x", { method: "POST", body: "{}" });

    const [, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(init.method).toBe("POST");
    expect(init.body).toBe("{}");
  });

  it("magLlamada falla con el estado y la ruta cuando el servidor no da 2xx", async () => {
    fetchMock.mockResolvedValue(new Response("no", { status: 401 }));

    await expect(magLlamada("/api/prefs")).rejects.toThrow("401 en /api/prefs");
  });

  it("magDescarga devuelve el cuerpo binario con el mismo token", async () => {
    fetchMock.mockResolvedValue(
      new Response(new Uint8Array([80, 75, 3, 4]), { status: 200 }),
    );

    const zip = await magDescarga("/api/diagnostico");

    expect(zip.size).toBe(4);
    const [ruta, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(ruta).toBe("/api/diagnostico");
    expect(init.headers).toMatchObject({ Authorization: "Bearer tok" });
  });

  it("magDescarga falla con el estado cuando el servidor no da 2xx", async () => {
    fetchMock.mockResolvedValue(new Response("no", { status: 403 }));

    await expect(magDescarga("/api/diagnostico")).rejects.toThrow(
      "403 en /api/diagnostico",
    );
  });

  it("saveMagToken guarda y borra el token solo en sessionStorage", () => {
    expect(window.sessionStorage.getItem(MAG_TOKEN_KEY)).toBe("tok");
    saveMagToken("");
    expect(window.sessionStorage.getItem(MAG_TOKEN_KEY)).toBeNull();
  });

  it("borrador guarda, lee y borra en localStorage", () => {
    borrador("campo", "valor");
    expect(borrador("campo")).toBe("valor");
    borrador("campo", "");
    expect(borrador("campo")).toBe("");
  });

  it("el fallo trae el estado y los segundos de Retry-After (429 de la bóveda)", async () => {
    fetchMock.mockResolvedValue(
      new Response("{}", { status: 429, headers: { "Retry-After": "42" } }),
    );

    const fallo = await magLlamada("/api/boveda/desbloquear").catch(
      (e: unknown) => e,
    );

    expect(fallo).toBeInstanceOf(MagError);
    expect(fallo).toMatchObject({ status: 429, retryAfter: 42 });
    expect((fallo as MagError).message).toBe("429 en /api/boveda/desbloquear");
  });

  it("el fallo trae el `detail` de texto del servidor, también en el mensaje", async () => {
    fetchMock.mockResolvedValue(
      new Response(
        JSON.stringify({ detail: "sin modelos: revisa base_url/clave" }),
        { status: 400 },
      ),
    );

    const fallo = await magLlamada("/api/brains/connect").catch(
      (e: unknown) => e,
    );

    expect(fallo).toBeInstanceOf(MagError);
    expect(fallo).toMatchObject({
      status: 400,
      detail: "sin modelos: revisa base_url/clave",
    });
    expect((fallo as MagError).message).toBe(
      "400 en /api/brains/connect: sin modelos: revisa base_url/clave",
    );
  });

  it("magDescarga también trae el `detail` del servidor", async () => {
    fetchMock.mockResolvedValue(
      new Response(JSON.stringify({ detail: "no hay diagnóstico" }), {
        status: 500,
      }),
    );

    const fallo = await magDescarga("/api/diagnostico").catch(
      (e: unknown) => e,
    );

    expect(fallo).toMatchObject({ status: 500, detail: "no hay diagnóstico" });
    expect((fallo as MagError).message).toBe(
      "500 en /api/diagnostico: no hay diagnóstico",
    );
  });

  it.each([
    [
      "error y motivo de la puerta de ejecución",
      {
        error: "requiere_confirmacion",
        motivo: "el comando es de riesgo alto",
        comando: "rm -rf x",
      },
      "requiere confirmacion: el comando es de riesgo alto",
    ],
    [
      "solo motivo",
      { motivo: "comando denegado por regla" },
      "comando denegado por regla",
    ],
    ["solo error", { error: "comando_denegado" }, "comando denegado"],
    ["un objeto sin motivo ni error", { comando: "ls" }, ""],
    ["un motivo que no es texto", { error: "", motivo: { a: 1 } }, ""],
    [
      "la lista de errores de validación de FastAPI",
      [{ loc: ["body", "name"], msg: "Field required", type: "missing" }],
      "name: Field required",
    ],
    ["una lista vacía", [], ""],
    ["un número", 42, ""],
    ["null", null, ""],
    ["texto solo con espacios", "   ", ""],
    ["texto con espacios alrededor", "  maestra corta \n", "maestra corta"],
  ])("`detail` como %s", async (_caso, detail, esperado) => {
    fetchMock.mockResolvedValue(
      new Response(JSON.stringify({ detail }), { status: 409 }),
    );

    const fallo = (await magLlamada("/api/x").catch(
      (e: unknown) => e,
    )) as MagError;

    expect(fallo.detail).toBe(esperado);
    expect(fallo.message).toBe(
      esperado === "" ? "409 en /api/x" : `409 en /api/x: ${esperado}`,
    );
  });

  it.each([
    ["un cuerpo que no es JSON", "no"],
    ["un cuerpo vacío", ""],
    ["un JSON sin `detail`", '{"otro": "x"}'],
    ["un JSON que es una cadena", '"solo texto"'],
    ["un JSON que es null", "null"],
  ])(
    "%s deja el `detail` vacío y el mensaje de siempre",
    async (_caso, cuerpo) => {
      fetchMock.mockResolvedValue(new Response(cuerpo, { status: 500 }));

      const fallo = (await magLlamada("/api/x").catch(
        (e: unknown) => e,
      )) as MagError;

      expect(fallo).toBeInstanceOf(MagError);
      expect(fallo.detail).toBe("");
      expect(fallo.message).toBe("500 en /api/x");
    },
  );

  // El 422 de validación de FastAPI trae `detail` como una lista de
  // `{type, loc, msg, input, ctx, url}`: enseña qué campo falló y por qué, sin
  // volcar el esquema.
  describe("el `detail` de validación (422)", () => {
    async function fallar422(detail: unknown) {
      fetchMock.mockResolvedValue(
        new Response(JSON.stringify({ detail }), { status: 422 }),
      );
      return (await magLlamada("/api/projects", { method: "POST" }).catch(
        (e: unknown) => e,
      )) as MagError;
    }

    it("dice el campo y el motivo, y lo lleva también al mensaje", async () => {
      const fallo = await fallar422([
        { type: "missing", loc: ["body", "path"], msg: "Field required" },
      ]);

      expect(fallo).toBeInstanceOf(MagError);
      expect(fallo.status).toBe(422);
      expect(fallo.detail).toBe("path: Field required");
      expect(fallo.message).toBe("422 en /api/projects: path: Field required");
    });

    it("con varios campos los enseña todos, separados", async () => {
      const fallo = await fallar422([
        { loc: ["body", "name"], msg: "Field required" },
        { loc: ["body", "path"], msg: "Input should be a valid string" },
      ]);

      expect(fallo.detail).toBe(
        "name: Field required; path: Input should be a valid string",
      );
    });

    it("quita de `loc` el origen (body, query, path…) y conserva lo anidado", async () => {
      const fallo = await fallar422([
        { loc: ["query", "project"], msg: "Field required" },
        {
          loc: ["body", "reglas", 0, "veredicto"],
          msg: "Input should be allow",
        },
        { loc: ["body", 2, "patron"], msg: "Field required" },
      ]);

      expect(fallo.detail).toBe(
        "project: Field required; reglas[0].veredicto: Input should be allow; [2].patron: Field required",
      );
    });

    it.each([
      [
        "un `loc` que solo dice el origen",
        { loc: ["body"], msg: "Input should be a valid list" },
      ],
      ["un `loc` vacío", { loc: [], msg: "Input should be a valid list" }],
      ["sin `loc`", { msg: "Input should be a valid list" }],
      [
        "un `loc` que no es una lista",
        { loc: "body", msg: "Input should be a valid list" },
      ],
    ])("%s deja solo el motivo", async (_caso, entrada) => {
      const fallo = await fallar422([entrada]);

      expect(fallo.detail).toBe("Input should be a valid list");
    });

    it("no vuelca el esquema: ni `input` (puede llevar la maestra), ni `type`, `ctx` ni `url`", async () => {
      const fallo = await fallar422([
        {
          type: "string_too_short",
          loc: ["body", "clave"],
          msg: "String should have at least 8 characters",
          input: "secreta",
          ctx: { min_length: 8 },
          url: "https://errors.pydantic.dev/2.11/v/string_too_short",
        },
      ]);

      expect(fallo.message).toBe(
        "422 en /api/projects: clave: String should have at least 8 characters",
      );
      expect(fallo.message).not.toContain("secreta");
      expect(fallo.message).not.toContain("string_too_short");
      expect(fallo.message).not.toContain("pydantic");
    });

    it("con más de tres errores enseña tres y cuenta los demás", async () => {
      const fallo = await fallar422(
        ["a", "b", "c", "d", "e"].map((campo) => ({
          loc: ["body", campo],
          msg: "Field required",
        })),
      );

      expect(fallo.detail).toBe(
        "a: Field required; b: Field required; c: Field required; … y 2 más",
      );
    });

    it("con exactamente tres no dice que falten más", async () => {
      const fallo = await fallar422(
        ["a", "b", "c"].map((campo) => ({
          loc: ["body", campo],
          msg: "Field required",
        })),
      );

      expect(fallo.detail).toBe(
        "a: Field required; b: Field required; c: Field required",
      );
    });

    it("no repite un mismo error (una unión de tipos lo da una vez por rama)", async () => {
      const fallo = await fallar422([
        { loc: ["body", "port"], msg: "Input should be a valid integer" },
        { loc: ["body", "port"], msg: "Input should be a valid integer" },
        { loc: ["body", "port"], msg: "Input should be a valid string" },
      ]);

      expect(fallo.detail).toBe(
        "port: Input should be a valid integer; port: Input should be a valid string",
      );
    });

    it("salta las entradas que no son un error legible y sigue con las demás", async () => {
      const fallo = await fallar422([
        42,
        null,
        "texto",
        { loc: ["body", "x"] },
        { loc: ["body", "y"], msg: 7 },
        { loc: ["body", "z"], msg: "   " },
        { loc: ["body", "w"], msg: " Field required " },
      ]);

      expect(fallo.detail).toBe("w: Field required");
    });

    it("si ninguna entrada se lee, el mensaje es el de siempre", async () => {
      const fallo = await fallar422([42, null, { loc: ["body", "x"] }]);

      expect(fallo.detail).toBe("");
      expect(fallo.message).toBe("422 en /api/projects");
    });

    it("mensajeDeFallo lo da a la pantalla tal cual", async () => {
      const fallo = await fallar422([
        { loc: ["body", "name"], msg: "Field required" },
      ]);

      expect(mensajeDeFallo(fallo, "respaldo")).toBe(
        "422 en /api/projects: name: Field required",
      );
    });
  });

  it("un cuerpo que no se puede leer no tapa el fallo con otro", async () => {
    const ilegible = new Response("x", { status: 502 });
    vi.spyOn(ilegible, "text").mockRejectedValue(new Error("cortado"));
    fetchMock.mockResolvedValue(ilegible);

    const fallo = (await magLlamada("/api/x").catch(
      (e: unknown) => e,
    )) as MagError;

    expect(fallo).toBeInstanceOf(MagError);
    expect(fallo.status).toBe(502);
    expect(fallo.message).toBe("502 en /api/x");
  });

  it("con `detail` el 429 sigue diciendo la espera sin repetir el texto", async () => {
    fetchMock.mockResolvedValue(
      new Response(
        JSON.stringify({ detail: "demasiados intentos: reintenta en 42 s" }),
        { status: 429, headers: { "Retry-After": "42" } },
      ),
    );

    const fallo = await magLlamada("/api/boveda/desbloquear").catch(
      (e: unknown) => e,
    );

    expect(fallo).toMatchObject({ status: 429, retryAfter: 42 });
    expect(mensajeDeEspera(fallo)).toBe(
      "Demasiados intentos: reintenta en 42 s.",
    );
  });

  it.each([
    ["sin la cabecera", undefined],
    [
      "con una fecha HTTP que no se interpreta",
      "Wed, 21 Oct 2026 07:28:00 GMT",
    ],
    ["vacía", ""],
  ])("Retry-After %s queda en null", async (_caso, valor) => {
    fetchMock.mockResolvedValue(
      new Response("{}", {
        status: 429,
        headers: valor === undefined ? {} : { "Retry-After": valor },
      }),
    );

    const fallo = await magLlamada("/api/x").catch((e: unknown) => e);

    expect(fallo).toMatchObject({ status: 429, retryAfter: null });
  });
});

describe("mensajeDeEspera", () => {
  it("dice cuánto esperar cuando el servidor lo indica", () => {
    expect(mensajeDeEspera(new MagError(429, "/api/x", 42))).toBe(
      "Demasiados intentos: reintenta en 42 s.",
    );
  });

  it("sin tiempo indicado pide esperar sin inventarse uno", () => {
    expect(mensajeDeEspera(new MagError(429, "/api/x", null))).toBe(
      "Demasiados intentos: espera un momento y reintenta.",
    );
  });

  it("deja pasar lo que no es un 429", () => {
    expect(mensajeDeEspera(new MagError(401, "/api/x", null))).toBeNull();
    expect(mensajeDeEspera(new Error("429 en /api/x"))).toBeNull();
    expect(mensajeDeEspera("429")).toBeNull();
  });
});

describe("mensajeDeFallo", () => {
  it("un fallo de nuestro servidor da su mensaje, con el motivo", () => {
    expect(
      mensajeDeFallo(
        new MagError(400, "/api/x", null, "sin modelos"),
        "respaldo",
      ),
    ).toBe("400 en /api/x: sin modelos");
  });

  it("el 429 manda con su espera", () => {
    expect(
      mensajeDeFallo(new MagError(429, "/api/x", 9, "da igual"), "respaldo"),
    ).toBe("Demasiados intentos: reintenta en 9 s.");
  });

  it("cualquier otro Error da su mensaje", () => {
    expect(mensajeDeFallo(new TypeError("Failed to fetch"), "respaldo")).toBe(
      "Failed to fetch",
    );
  });

  it.each([
    ["algo que no es un Error", "cortado"],
    ["un Error sin mensaje", new Error("")],
    ["undefined", undefined],
  ])("%s da el texto de respaldo", (_caso, lanzado) => {
    expect(mensajeDeFallo(lanzado, "fallo al guardar")).toBe(
      "fallo al guardar",
    );
  });
});

describe("intentar", () => {
  it("si sale bien devuelve true y solo borra el aviso anterior", async () => {
    const mostrar = vi.fn();
    const accion = vi.fn().mockResolvedValue("ok");

    await expect(intentar(accion, mostrar, "fallo")).resolves.toBe(true);

    expect(accion).toHaveBeenCalledTimes(1);
    expect(mostrar.mock.calls).toEqual([[""]]);
  });

  it("si falla devuelve false, deja el motivo y no rechaza", async () => {
    const mostrar = vi.fn();
    const accion = () =>
      Promise.reject(new MagError(400, "/api/x", null, "sin modelos"));

    await expect(intentar(accion, mostrar, "fallo")).resolves.toBe(false);

    expect(mostrar.mock.calls).toEqual([[""], ["400 en /api/x: sin modelos"]]);
  });

  it("un fallo sin mensaje da el texto de respaldo", async () => {
    const mostrar = vi.fn();

    await intentar(
      () => Promise.reject(new Error("")),
      mostrar,
      "fallo al guardar",
    );

    expect(mostrar).toHaveBeenLastCalledWith("fallo al guardar");
  });

  it("un fallo al ejecutar la acción, no solo al esperarla, también se captura", async () => {
    const mostrar = vi.fn();
    const accion = (): Promise<void> => {
      throw new Error("antes de esperar nada");
    };

    await expect(intentar(accion, mostrar, "fallo")).resolves.toBe(false);

    expect(mostrar).toHaveBeenLastCalledWith("antes de esperar nada");
  });

  it("con una llamada real al servidor deja el detail en pantalla", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify({ detail: "maestra demasiado corta" }), {
          status: 400,
        }),
      ),
    );
    saveMagToken("tok");
    const mostrar = vi.fn();

    try {
      await intentar(() => magLlamada("/api/boveda/crear"), mostrar, "fallo");
    } finally {
      vi.unstubAllGlobals();
      window.sessionStorage.clear();
    }

    expect(mostrar).toHaveBeenLastCalledWith(
      "400 en /api/boveda/crear: maestra demasiado corta",
    );
  });
});

describe("tipoDeCerebro", () => {
  it.each([
    ["Ollama por nombre", "ollama", "http://gpu-box:11434", "", "local"],
    ["Ollama con otra grafía", " Ollama ", "http://gpu-box:11434", "", "local"],
    ["localhost", "lmstudio", "http://localhost:1234/v1", "", "local"],
    ["127.0.0.1", "llamacpp", "http://127.0.0.1:8080/v1", "", "local"],
    ["otra dirección de 127.x", "vllm", "http://127.1.2.3:8000", "", "local"],
    ["IPv6 de bucle", "vllm", "http://[::1]:8000/v1", "", "local"],
    ["sin esquema", "lmstudio", "localhost:1234/v1", "", "local"],
    [
      "remoto con clave",
      "nvidia",
      "https://integrate.api.nvidia.com/v1",
      "k",
      "openai_compatible",
    ],
    [
      "remoto sin clave",
      "openrouter",
      "https://openrouter.ai/api/v1",
      "",
      "openai_compatible",
    ],
    [
      "Ollama remoto con clave",
      "ollama",
      "https://ollama.com/v1",
      "k",
      "openai_compatible",
    ],
    [
      "local pero con clave",
      "proxy",
      "http://localhost:4000/v1",
      "k",
      "openai_compatible",
    ],
    [
      "dominio que solo empieza por localhost",
      "x",
      "https://localhost.example.com",
      "",
      "openai_compatible",
    ],
    ["url vacía", "nvidia", "", "", "openai_compatible"],
  ])("%s", (_caso, nombre, url, clave, esperado) => {
    expect(tipoDeCerebro(nombre, url, clave)).toBe(esperado);
  });
});
