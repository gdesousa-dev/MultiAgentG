import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook } from "@testing-library/react";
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
import { useSyncAutomationTelemetryConsent } from "#/hooks/use-sync-automation-telemetry-consent";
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

// MultiAgentG no lleva un servicio de automatizaciones: el servidor responde
// 404 a todo /api/automation/*. La interfaz no debe ofrecerlo ni preguntarle
// nada en cada pantalla.
describe("sin servicio de automatizaciones", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    setRegisteredBackends([localBackend]);
    setActiveSelection({ backendId: localBackend.id });
  });

  it("no ofrece la interfaz de automatizaciones", () => {
    expect(hasAutomationInterface()).toBe(false);
  });

  it("no consulta la salud del servicio", async () => {
    renderHook(() => useAutomationHealth(), { wrapper });
    await Promise.resolve();
    expect(AutomationService.checkHealth).not.toHaveBeenCalled();
  });

  it("no pide la lista de automatizaciones, ni aunque quien la usa la active", async () => {
    renderHook(() => useAutomations({ limit: 1, offset: 0, enabled: true }), {
      wrapper,
    });
    await Promise.resolve();
    expect(AutomationService.getAutomations).not.toHaveBeenCalled();
  });

  it("no pregunta la versión del SDK de automatizaciones", async () => {
    renderHook(() => useAutomationSdkVersion(), { wrapper });
    await Promise.resolve();
    expect(AutomationService.getSdkVersion).not.toHaveBeenCalled();
  });

  it("no le manda el consentimiento de telemetría", async () => {
    renderHook(() => useSyncAutomationTelemetryConsent(), { wrapper });
    await Promise.resolve();
    expect(AutomationService.syncTelemetryConsent).not.toHaveBeenCalled();
  });

  it("la lista «Getting started» no propone programar tareas ni unirse a Slack", () => {
    expect([...SIDEBAR_ONBOARDING_CHECKLIST_OFFERED_ITEM_IDS]).toEqual([
      "configure-llm",
      "start-conversation",
      "customize-agent",
      "connect-mcp",
    ]);
  });
});
