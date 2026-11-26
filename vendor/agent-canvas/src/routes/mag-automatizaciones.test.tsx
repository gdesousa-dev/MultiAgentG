import {
  render,
  screen,
  fireEvent,
  act,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import MagAutomatizaciones from "./mag-automatizaciones";

// The screen's visible text comes from the translation keys, so the tests read
// the real translations rather than the keys back (P-087).
vi.mock("react-i18next", async (importOriginal) => {
  const original = await importOriginal<typeof import("react-i18next")>();
  const { tDePrueba, i18nDePrueba } = await import("./mag-test-i18n");
  return {
    ...original,
    useTranslation: () => ({ t: tDePrueba, i18n: i18nDePrueba }),
  };
});

const llamada = vi.fn();

vi.mock("./mag-api", () => ({
  magLlamada: (ruta: string, init?: RequestInit) => llamada(ruta, init),
  magToken: () => "token-de-mentira",
  borrador: () => "",
  intentar: async (
    accion: () => Promise<void>,
    mostrar: (texto: string) => void,
  ) => {
    mostrar("");
    try {
      await accion();
      return true;
    } catch (e) {
      mostrar(e instanceof Error ? e.message : "fallo");
      return false;
    }
  },
  mensajeDeFallo: (_e: unknown, respaldo: string) => respaldo,
}));

const ESTADO = {
  on: true,
  cerebros: [{ name: "local", modelos: ["qwen2.5-coder"] }],
  automatizaciones: [{ id: "abc", name: "Resumen", brain: "local", model: "" }],
};

beforeEach(() => {
  llamada.mockReset();
  llamada.mockImplementation((ruta: string) => {
    if (ruta === "/api/automatizaciones") return Promise.resolve(ESTADO);
    return Promise.resolve({});
  });
});

afterEach(() => {
  vi.clearAllMocks();
});

describe("las automatizaciones desde la pantalla del producto (P-103)", () => {
  it("enseña lo que el servicio declara, con sus cerebros", async () => {
    render(<MagAutomatizaciones />);
    await waitFor(() =>
      expect(screen.getByTestId("mag-automatizacion")).toBeTruthy(),
    );
    expect(screen.getByText(/Resumen/)).toBeTruthy();
    expect(
      screen.getByTestId("mag-automatizacion-cerebro").textContent,
    ).toContain("local");
  });

  it("crea una automatización por la superficie propia", async () => {
    render(<MagAutomatizaciones />);
    await waitFor(() =>
      expect(screen.getByTestId("mag-automatizacion-crear")).toBeTruthy(),
    );
    await act(async () => {
      fireEvent.change(screen.getByTestId("mag-automatizacion-nombre"), {
        target: { value: "Informe" },
      });
      fireEvent.change(screen.getByTestId("mag-automatizacion-prompt"), {
        target: { value: "escribe el informe" },
      });
      fireEvent.change(screen.getByTestId("mag-automatizacion-cerebro"), {
        target: { value: "local" },
      });
      fireEvent.click(screen.getByTestId("mag-automatizacion-crear"));
    });
    const creada = llamada.mock.calls.find(
      ([ruta, init]) =>
        ruta === "/api/automatizaciones" && init?.method === "POST",
    );
    expect(creada).toBeTruthy();
    const cuerpo = JSON.parse(String(creada?.[1]?.body));
    expect(cuerpo.name).toBe("Informe");
    expect(cuerpo.brain).toBe("local");
  });

  it("borra una automatización por su id", async () => {
    render(<MagAutomatizaciones />);
    await waitFor(() =>
      expect(screen.getByTestId("mag-automatizacion-borrar")).toBeTruthy(),
    );
    await act(async () => {
      fireEvent.click(screen.getByTestId("mag-automatizacion-borrar"));
    });
    const borrada = llamada.mock.calls.find(
      ([ruta, init]) =>
        ruta === "/api/automatizaciones/abc" && init?.method === "DELETE",
    );
    expect(borrada).toBeTruthy();
  });

  it("dice que el servicio no está cuando no lo está", async () => {
    llamada.mockImplementation((ruta: string) => {
      if (ruta === "/api/automatizaciones")
        return Promise.resolve({
          on: false,
          cerebros: [],
          automatizaciones: [],
        });
      return Promise.resolve({});
    });
    render(<MagAutomatizaciones />);
    await waitFor(() =>
      expect(screen.getByTestId("mag-automatizaciones-off")).toBeTruthy(),
    );
  });

  it("enseña el motivo cuando el servidor rechaza el borrador", async () => {
    llamada.mockImplementation((ruta: string) => {
      if (ruta === "/api/automatizaciones")
        return Promise.reject(
          new Error("400 en /api/automatizaciones: el cerebro 'nube' no está"),
        );
      return Promise.resolve({});
    });
    render(<MagAutomatizaciones />);
    await waitFor(() =>
      expect(screen.getByTestId("mag-automatizaciones-error")).toBeTruthy(),
    );
    expect(
      screen.getByTestId("mag-automatizaciones-error").textContent,
    ).toContain("nube");
  });
});
