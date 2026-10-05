import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { TelemetryConsentBanner } from "./telemetry-consent-banner";

const mocks = vi.hoisted(() => ({
  disabled: false,
}));

vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (clave: string) => clave, ready: true }),
}));

vi.mock("#/api/agent-server-config", () => ({
  getLockedCloudHost: () => null,
}));

vi.mock("#/contexts/active-backend-context", () => ({
  useActiveBackend: () => ({
    backend: {
      id: "b1",
      kind: "local",
      name: "Local",
      host: "http://127.0.0.1:8099",
    },
  }),
}));

vi.mock("#/hooks/query/use-backends-health", () => ({
  useBackendsHealth: () => ({ b1: { isConnected: true } }),
}));

vi.mock("#/hooks/query/use-settings", () => ({
  useSettings: () => ({
    data: { user_consents_to_analytics: null },
    isSuccess: true,
  }),
}));

vi.mock("#/hooks/mutation/use-save-settings", () => ({
  useSaveSettings: () => ({ mutateAsync: vi.fn(), isPending: false }),
}));

vi.mock("#/services/telemetry", () => ({
  isTelemetryOptedOut: () => mocks.disabled,
  setTelemetryConsent: vi.fn(),
}));

describe("TelemetryConsentBanner", () => {
  beforeEach(() => {
    mocks.disabled = false;
  });

  it("pregunta por el consentimiento cuando la telemetría puede activarse", async () => {
    render(<TelemetryConsentBanner />);

    expect(
      await screen.findByTestId("telemetry-consent-form"),
    ).toBeInTheDocument();
  });

  it("no pregunta nada cuando la telemetría está desactivada del todo", async () => {
    mocks.disabled = true;
    render(<TelemetryConsentBanner />);

    // El banner espera 50 ms antes de enseñarse: se deja pasar ese tiempo.
    await new Promise((resolver) => {
      setTimeout(resolver, 150);
    });

    expect(screen.queryByTestId("telemetry-consent-form")).toBeNull();
  });
});
