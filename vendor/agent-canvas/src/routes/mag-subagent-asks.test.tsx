import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { MAG_TOKEN_KEY } from "./mag-api";
import { MagSubagentAsks } from "./mag-subagent-asks";

vi.mock("react-i18next", async (importOriginal) => {
  const original = await importOriginal<typeof import("react-i18next")>();
  const { tDePrueba, i18nDePrueba } = await import("./mag-test-i18n");
  return {
    ...original,
    useTranslation: () => ({ t: tDePrueba, i18n: i18nDePrueba }),
  };
});

function entry(id: string, origen: string, operacion: string) {
  return {
    id,
    origen,
    operacion,
    contexto: "",
    huella: "",
    caduca_en_s: 200,
    confirmar: { metodo: "POST", ruta: `/api/confirmaciones/${id}` },
    denegar: { metodo: "POST", ruta: `/api/confirmaciones/${id}/denegar` },
  };
}

describe("MagSubagentAsks", () => {
  const fetchMock = vi.fn();

  beforeEach(() => {
    window.sessionStorage.setItem(MAG_TOKEN_KEY, "test-token");
    fetchMock.mockReset();
    fetchMock.mockImplementation(() =>
      Promise.resolve(
        new Response(
          JSON.stringify({
            pendientes: [
              entry(
                "s1",
                "subagent",
                "subagent 'aide' wants to run terminal: ls",
              ),
              entry("b1", "bash", "echo other"),
            ],
          }),
          { headers: { "Content-Type": "application/json" } },
        ),
      ),
    );
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    window.sessionStorage.clear();
  });

  it("shows only what subagents ask and answers it", async () => {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <MagSubagentAsks />
      </QueryClientProvider>,
    );

    expect(
      await screen.findByText("subagent 'aide' wants to run terminal: ls"),
    ).toBeInTheDocument();
    expect(screen.queryByText("echo other")).not.toBeInTheDocument();

    const [approve] = screen.getAllByRole("button");
    await userEvent.click(approve);

    await waitFor(() =>
      expect(
        fetchMock.mock.calls.some(
          ([path, init]) =>
            path === "/api/confirmaciones/s1" && init?.method === "POST",
        ),
      ).toBe(true),
    );
  });
});
