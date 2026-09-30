import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  MAG_TOKEN_KEY,
  MagError,
  borrador,
  magDescarga,
  magLlamada,
  mensajeDeEspera,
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
