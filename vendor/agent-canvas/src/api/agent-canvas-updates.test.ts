import { afterEach, describe, expect, it, vi } from "vitest";
import { fetchLatestAgentCanvasVersion } from "#/api/agent-canvas-updates";

// MultiAgentG no consulta a terceros: las actualizaciones las gestiona el
// instalador del producto, no el registro de npm del canvas original.
describe("fetchLatestAgentCanvasVersion", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("no hace ninguna petición de red", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);

    await expect(fetchLatestAgentCanvasVersion()).rejects.toThrow();

    expect(fetchMock).not.toHaveBeenCalled();
  });
});
