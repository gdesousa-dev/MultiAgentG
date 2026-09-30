import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ConversationTabs } from "./conversation-tabs";
import { ConversationTabsContextMenu } from "./conversation-tabs-context-menu";

// El servidor ya no ofrece navegador del agente (P-028): ni la barra de
// pestañas ni el menú de pestañas pueden enseñar «Browser» (P-049).

vi.mock("#/hooks/use-conversation-id", () => ({
  useConversationId: () => ({ conversationId: "conv-1" }),
  useOptionalConversationId: () => ({ conversationId: "conv-1" }),
}));
vi.mock("#/hooks/use-task-list", () => ({
  useTaskList: () => ({ hasTaskList: false }),
}));
vi.mock("#/hooks/use-is-archived-conversation", () => ({
  useIsArchivedConversation: () => false,
}));
vi.mock("#/contexts/active-backend-context", () => ({
  useActiveBackend: () => ({ backend: { kind: "local" } }),
}));
vi.mock("#/hooks/use-handle-build-plan-click", () => ({
  useHandleBuildPlanClick: () => ({ handleBuildPlanClick: vi.fn() }),
}));
vi.mock("#/hooks/use-agent-state", () => ({
  useAgentState: () => ({ curAgentState: "awaiting_user_input" }),
  usePlanningAgentState: () => ({ isPlanningAgentRunning: false }),
}));
vi.mock("./drawer-vscode-link", () => ({ DrawerVSCodeLink: () => null }));

afterEach(() => {
  window.localStorage.clear();
});

describe("pestañas de la conversación", () => {
  it("la barra no ofrece la pestaña Browser", () => {
    render(<ConversationTabs />);

    expect(screen.getByTestId("conversation-tab-files")).toBeInTheDocument();
    expect(screen.getByTestId("conversation-tab-terminal")).toBeInTheDocument();
    expect(screen.queryByTestId("conversation-tab-browser")).toBeNull();
  });

  it("el menú de pestañas no ofrece abrir ni fijar Browser", async () => {
    const user = userEvent.setup();
    render(<ConversationTabsContextMenu isOpen onClose={() => {}} />);

    expect(
      await screen.findByTestId("conversation-tabs-menu-open-files"),
    ).toBeInTheDocument();
    expect(
      screen.queryByTestId("conversation-tabs-menu-open-browser"),
    ).toBeNull();
    expect(
      screen.queryByTestId("conversation-tabs-menu-pin-browser"),
    ).toBeNull();
    expect(screen.queryByText("COMMON$BROWSER")).toBeNull();

    // El menú sigue siendo interactivo: fijar y desfijar otra pestaña funciona.
    await user.click(screen.getByTestId("conversation-tabs-menu-pin-usage"));
    expect(
      screen.getByTestId("conversation-tabs-menu-pin-usage"),
    ).toHaveAttribute("aria-pressed", "false");
  });
});
