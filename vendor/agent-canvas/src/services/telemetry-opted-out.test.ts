import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { isTelemetryOptedOut } from "#/services/telemetry";

// MultiAgentG no manda telemetría a terceros: con el interruptor duro puesto
// (build, entorno o variable de ventana del shell de escritorio) el canvas no
// pregunta por el consentimiento ni ofrece activarlo.
describe("isTelemetryOptedOut", () => {
  beforeEach(() => {
    vi.stubEnv("VITE_DO_NOT_TRACK", "");
    vi.stubEnv("DO_NOT_TRACK", "");
    Reflect.deleteProperty(window, "__AGENT_CANVAS_DO_NOT_TRACK__");
  });

  afterEach(() => {
    vi.unstubAllEnvs();
    Reflect.deleteProperty(window, "__AGENT_CANVAS_DO_NOT_TRACK__");
  });

  it("es falso cuando nada la desactiva", () => {
    expect(isTelemetryOptedOut()).toBe(false);
  });

  it("es verdadero con VITE_DO_NOT_TRACK=1 del build", () => {
    vi.stubEnv("VITE_DO_NOT_TRACK", "1");
    expect(isTelemetryOptedOut()).toBe(true);
  });

  it("es verdadero con DO_NOT_TRACK=1 del entorno", () => {
    vi.stubEnv("DO_NOT_TRACK", "1");
    expect(isTelemetryOptedOut()).toBe(true);
  });

  it("es verdadero con la variable que inyecta el shell de escritorio", () => {
    Object.defineProperty(window, "__AGENT_CANVAS_DO_NOT_TRACK__", {
      value: true,
      configurable: true,
    });
    expect(isTelemetryOptedOut()).toBe(true);
  });
});
