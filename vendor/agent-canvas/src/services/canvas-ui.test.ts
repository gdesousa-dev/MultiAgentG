import { afterEach, describe, expect, it, vi } from "vitest";
import type { CanvasUIAction } from "#/types/agent-server/core";
import { useConversationStore } from "#/stores/conversation-store";
import { handleCanvasUIAction } from "./canvas-ui";

vi.mock("#/api/conversation-service/conversation-service.api", () => ({
  default: { getCurrentConversation: () => null },
}));

function abrirPestana(tab: string) {
  handleCanvasUIAction({
    kind: "CanvasUIAction",
    command: "open_tab",
    tab,
  } as CanvasUIAction);
}

describe("handleCanvasUIAction — open_tab", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("abre una pestaña que existe", () => {
    abrirPestana("terminal");

    expect(useConversationStore.getState().selectedTab).toBe("terminal");
  });

  it("ignora la pestaña Browser, que ya no existe (P-049)", () => {
    const aviso = vi.spyOn(console, "warn").mockImplementation(() => {});

    abrirPestana("browser");

    expect(useConversationStore.getState().selectedTab).not.toBe("browser");
    expect(aviso).toHaveBeenCalledWith(expect.stringContaining("browser"));
  });
});
