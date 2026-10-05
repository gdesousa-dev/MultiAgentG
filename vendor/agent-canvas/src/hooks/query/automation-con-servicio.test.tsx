import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import AutomationService from "#/api/automation-service/automation-service.api";
import {
  setActiveSelection,
  setRegisteredBackends,
} from "#/api/backend-registry/active-store";
import type { Backend } from "#/api/backend-registry/types";
import { ActiveBackendProvider } from "#/contexts/active-backend-context";
import { hasAutomationInterface } from "#/manifests/automation-interface";
import { SIDEBAR_ONBOARDING_CHECKLIST_OFFERED_ITEM_IDS } from "#/components/features/sidebar/sidebar-onboarding-checklist.constants";
import { useAutomationHealth } from "./use-automation-health";
import { useAutomationSdkVersion } from "./use-automation-sdk-version";
import { useAutomations } from "./use-automations";

vi.mock("#/api/automation-service/automation-service.api", () => ({
  default: {
    checkHealth: vi.fn(),
    getAutomations: vi.fn(),
    getSdkVersion: vi.fn(),
    syncTelemetryConsent: vi.fn(),
  },
}));

vi.mock("#/services/telemetry", () => ({
  getTelemetryConsent: () => "denied",
  subscribeTelemetryConsent: () => () => {},
  getPendingLocalTelemetryRevocationId: () => null,
}));

const localBackend: Backend = {
  id: "test-local",
  name: "Test Local",
  host: "http://127.0.0.1:8001",
  apiKey: "test-key",
  kind: "local",
};

function wrapper({ children }: { children: ReactNode }) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return (
    <QueryClientProvider client={queryClient}>
      <ActiveBackendProvider>{children}</ActiveBackendProvider>
    </QueryClientProvider>
  );
}

// MultiAgentG monta el servicio de automatizaciones en su servidor
// (/api/automation): la interfaz lo ofrece y le pregunta lo que necesita.
describe("con servicio de automatizaciones", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    setRegisteredBackends([localBackend]);
    setActiveSelection({ backendId: localBackend.id });
    vi.mocked(AutomationService.checkHealth).mockResolvedValue({
      status: "ok",
    });
    vi.mocked(AutomationService.getAutomations).mockResolvedValue({
      automations: [],
      total: 0,
    });
    vi.mocked(AutomationService.getSdkVersion).mockResolvedValue("1.0.0");
  });

  it("ofrece la interfaz de automatizaciones", () => {
    expect(hasAutomationInterface()).toBe(true);
  });

  it("consulta la salud del servicio", async () => {
    renderHook(() => useAutomationHealth(), { wrapper });
    await waitFor(() =>
      expect(AutomationService.checkHealth).toHaveBeenCalledTimes(1),
    );
  });

  it("pide la lista de automatizaciones cuando quien la usa la activa", async () => {
    renderHook(() => useAutomations({ limit: 1, offset: 0, enabled: true }), {
      wrapper,
    });
    await waitFor(() =>
      expect(AutomationService.getAutomations).toHaveBeenCalledTimes(1),
    );
  });

  it("no pide la lista si quien la usa no la activa", async () => {
    renderHook(() => useAutomations({ limit: 1, offset: 0, enabled: false }), {
      wrapper,
    });
    await Promise.resolve();
    expect(AutomationService.getAutomations).not.toHaveBeenCalled();
  });

  it("pregunta la versión del servicio", async () => {
    renderHook(() => useAutomationSdkVersion(), { wrapper });
    await waitFor(() =>
      expect(AutomationService.getSdkVersion).toHaveBeenCalledTimes(1),
    );
  });

  it("la lista «Getting started» propone programar una tarea pero no unirse a Slack", () => {
    expect([...SIDEBAR_ONBOARDING_CHECKLIST_OFFERED_ITEM_IDS]).toEqual([
      "configure-llm",
      "start-conversation",
      "schedule-task",
      "customize-agent",
      "connect-mcp",
    ]);
  });
});
