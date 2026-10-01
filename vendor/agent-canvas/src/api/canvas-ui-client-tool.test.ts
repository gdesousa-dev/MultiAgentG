import { describe, expect, it } from "vitest";
import { CANVAS_UI_CLIENT_TOOL } from "./canvas-ui-client-tool";

// El agente solo puede pedir abrir pestañas que existen: sin navegador del
// agente no hay pestaña Browser (P-049), y el servidor de VS Code está apagado
// en mag (P-052), así que tampoco hay `vscode`.

describe("herramienta de cliente canvas_ui_control", () => {
  const propiedades = CANVAS_UI_CLIENT_TOOL.parameters.properties as {
    tab: { enum: string[] };
  };

  it("no deja abrir la pestaña Browser", () => {
    expect(propiedades.tab.enum).toEqual([
      "files",
      "terminal",
      "planner",
      "tasklist",
    ]);
  });

  it("su descripción no manda al agente a un navegador que no tiene", () => {
    expect(CANVAS_UI_CLIENT_TOOL.description).not.toMatch(/browser/i);
  });

  it("no ofrece la pestaña vscode, que en mag no existe", () => {
    expect(propiedades.tab.enum).not.toContain("vscode");
    expect(CANVAS_UI_CLIENT_TOOL.description).not.toMatch(/vscode/i);
  });
});
