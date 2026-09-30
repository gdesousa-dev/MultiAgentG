import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  MAG_TOKEN_KEY,
  borrador,
  magDescarga,
  magLlamada,
  saveMagToken,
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
});
