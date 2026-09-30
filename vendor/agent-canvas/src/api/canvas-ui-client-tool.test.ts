import { describe, expect, it } from "vitest";
import { CANVAS_UI_CLIENT_TOOL } from "./canvas-ui-client-tool";

// El agente solo puede pedir abrir pestañas que existen (P-049): sin navegador
// del agente no hay pestaña Browser a la que mandarlo.

describe("herramienta de cliente canvas_ui_control", () => {
  const propiedades = CANVAS_UI_CLIENT_TOOL.parameters.properties as {
    tab: { enum: string[] };
  };

  it("no deja abrir la pestaña Browser", () => {
    expect(propiedades.tab.enum).toEqual([
      "files",
      "vscode",
      "terminal",
      "planner",
      "tasklist",
    ]);
  });

  it("su descripción no manda al agente a un navegador que no tiene", () => {
    expect(CANVAS_UI_CLIENT_TOOL.description).not.toMatch(/browser/i);
  });
});
