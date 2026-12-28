import { renderHook, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AgentState } from "#/types/agent-state";
import { magLlamada } from "#/routes/mag-api";
import { useAgentNotification } from "./use-agent-notification";

vi.mock("#/hooks/query/use-settings", () => ({
  useSettings: () => ({ data: { enable_sound_notifications: false } }),
}));
vi.mock("#/routes/mag-api", () => ({ magLlamada: vi.fn() }));

const shown = vi.fn();

class FakeNotification {
  static permission = "granted";

  constructor(title: string) {
    shown(title);
  }
}

describe("useAgentNotification — the Notifications preference", () => {
  beforeEach(() => {
    shown.mockClear();
    vi.stubGlobal("Notification", FakeNotification);
    vi.spyOn(document, "hidden", "get").mockReturnValue(true);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  const finish = async (enabled: boolean) => {
    vi.mocked(magLlamada).mockResolvedValue({ notifications: { enabled } });
    renderHook(() => useAgentNotification(AgentState.FINISHED));
    await waitFor(() => expect(magLlamada).toHaveBeenCalledWith("/api/prefs"));
  };

  it("shows a notification when it is on and the tab is hidden", async () => {
    await finish(true);

    await waitFor(() => expect(shown).toHaveBeenCalledWith("MultiAgentG"));
  });

  it("shows nothing when it is off", async () => {
    await finish(false);

    expect(shown).not.toHaveBeenCalled();
  });
});
