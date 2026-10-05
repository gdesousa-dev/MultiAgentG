import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { McpLogoBadge } from "./mcp-logo-badge";

// MultiAgentG no carga imágenes de terceros: el logo remoto del catálogo no se
// pide nunca y la insignia se queda con su marca de reserva.
describe("McpLogoBadge", () => {
  it("no pinta ninguna imagen remota aunque el catálogo traiga una URL", () => {
    const { container } = render(
      <McpLogoBadge
        testId="insignia"
        entry={{
          id: "github",
          name: "GitHub",
          iconBg: "#000000",
          iconColor: "#FFFFFF",
          logoUrl: "https://cdn.simpleicons.org/github",
        }}
      />,
    );

    expect(screen.getByTestId("insignia")).toBeInTheDocument();
    expect(container.querySelector("img")).toBeNull();
  });

  it("usa el logo empaquetado cuando lo hay (Slack)", () => {
    const { container } = render(
      <McpLogoBadge
        entry={{
          id: "slack",
          name: "Slack",
          iconBg: "#4A154B",
          iconColor: "#FFFFFF",
          logoUrl: "https://cdn.simpleicons.org/slack",
        }}
      />,
    );

    expect(container.querySelector("img")).toBeNull();
    expect(container.querySelector("svg")).not.toBeNull();
  });
});
