import { afterEach, describe, expect, it } from "vitest";
import {
  LOCAL_STORAGE_KEYS,
  getConversationState,
} from "./conversation-local-storage";

// Quien usó la pestaña Browser antes de retirarla (P-049) conserva en su
// navegador `selectedTab: "browser"` o la pestaña entre las desfijadas: no
// debe quedar ninguna referencia a una pestaña que la interfaz ya no ofrece.

const ID = "conv-almacenada";

function guardar(estado: Record<string, unknown>) {
  window.localStorage.setItem(
    `${LOCAL_STORAGE_KEYS.CONVERSATION_STATE}-${ID}`,
    JSON.stringify(estado),
  );
}

describe("estado persistido de la conversación", () => {
  afterEach(() => {
    window.localStorage.clear();
  });

  it("descarta la pestaña seleccionada si era Browser", () => {
    guardar({ selectedTab: "browser" });

    expect(getConversationState(ID).selectedTab).toBe("files");
  });

  it("quita Browser de las pestañas desfijadas y conserva las demás", () => {
    guardar({ unpinnedTabs: ["browser", "usage"] });

    expect(getConversationState(ID).unpinnedTabs).toEqual(["usage"]);
  });

  it("conserva una pestaña seleccionada que sigue existiendo", () => {
    guardar({ selectedTab: "terminal", unpinnedTabs: ["usage"] });

    const estado = getConversationState(ID);
    expect(estado.selectedTab).toBe("terminal");
    expect(estado.unpinnedTabs).toEqual(["usage"]);
  });
});
