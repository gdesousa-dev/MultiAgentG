import { describe, expect, it } from "vitest";
import {
  ABSENT_CAPABILITY_TEXT,
  TOOL_CAPABILITIES,
  adaptSkillText,
  capabilityIsGated,
  describeSkillNeeds,
  detectToolReferences,
  identifyCapability,
  mapToCurrentTool,
} from "./skill-adapters";

// P-085's six steps, on text that says the things the bundled catalog really
// says. The Cartesian habit of the upstream package is what makes a blind
// replace dangerous: the same name appears in a capability table, in a prose
// menu and inside a JSON example, and only one of the three is a tool list the
// agent would follow.

describe("detectar referencias (paso 1)", () => {
  it("encuentra un nombre de herramienta retirada como token completo", () => {
    const references = detectToolReferences(
      "Web research, fetching URLs | `browser_tool_set` |",
    );

    expect(references).toHaveLength(1);
    expect(references[0].tool).toBe("browser_tool_set");
    expect(references[0].capability.capability).toContain("browser");
  });

  it("cuenta cada aparición y las devuelve en orden", () => {
    const text = "a browser_tool_set, luego otra browser_tool_set";
    expect(detectToolReferences(text)).toHaveLength(2);
    expect(detectToolReferences(text)[1].offset).toBeGreaterThan(
      detectToolReferences(text)[0].offset,
    );
  });

  it("no confunde el nombre con un identificador que lo contiene", () => {
    expect(detectToolReferences("browser_tool_set_extra")).toHaveLength(0);
    expect(detectToolReferences("xbrowser_tool_set")).toHaveLength(0);
  });

  it("no ve nada en una skill que no nombra herramientas retiradas", () => {
    expect(
      detectToolReferences("Run `git status` and read AGENTS.md."),
    ).toEqual([]);
  });
});

describe("identificar la capacidad y mapearla (pasos 2 y 3)", () => {
  const referencia = { tool: "browser_tool_set" };

  it("identifica la capacidad que el nombre designa", () => {
    expect(identifyCapability(referencia)?.capability).toContain("web page");
    expect(identifyCapability(referencia)?.kind).toBe("browser");
  });

  it("no inventa un equivalente donde no lo hay", () => {
    // El navegador del agente se retiró (P-028, P-049) y ninguna herramienta de
    // este producto abre una página: el mapeo honesto es "no hay".
    expect(mapToCurrentTool(referencia)).toBeNull();
  });

  it("no deja gobernar por la puerta una capacidad sin herramienta", () => {
    expect(capabilityIsGated(referencia)).toBe(false);
  });

  it("una capacidad sin tabla no es un pase: se devuelve null", () => {
    expect(identifyCapability({ tool: "herramienta_ninguna" })).toBeNull();
  });
});

describe("adaptar el texto (pasos 4 y 5)", () => {
  it("una mención en prosa pasa a decir que la capacidad no está", () => {
    const { content } = adaptSkillText(
      "agent-creator",
      "| Web research, fetching URLs | `browser_tool_set` |",
    );

    expect(content).toBe(
      `| Web research, fetching URLs | \`${ABSENT_CAPABILITY_TEXT}\` |`,
    );
    expect(content).not.toContain("browser_tool_set");
  });

  it("un menú en prosa conserva las opciones que sí existen", () => {
    const { content } = adaptSkillText(
      "agent-creator",
      "8. **Tools** — `file_editor`, `terminal`, `browser_tool_set`, or none?",
    );

    expect(content).toContain("`file_editor`");
    expect(content).toContain("`terminal`");
    expect(content).toContain("or none?");
    expect(content).not.toContain("browser_tool_set");
  });

  it("un elemento JSON que solo nombra la herramienta desaparece entero", () => {
    const { content } = adaptSkillText(
      "agent-canvas-environment",
      [
        "Use `terminal` for commands:",
        '      {name: "browser_tool_set", params: {}},',
        "and `file_editor` for edits.",
      ].join("\n"),
    );

    expect(content).not.toContain("browser_tool_set");
    // El elemento no sequeda a medias: no queda un `{name: ""}` huérfano.
    expect(content).not.toContain('{name: ""');
    expect(content).toContain("Use `terminal` for commands:");
    expect(content).toContain("and `file_editor` for edits.");
  });

  it("registra cada transformación con su motivo", () => {
    const { adaptations } = adaptSkillText(
      "agent-creator",
      [
        "| Web research | `browser_tool_set` |",
        '      {name: "browser_tool_set", params: {}},',
      ].join("\n"),
    );

    expect(adaptations).toHaveLength(2);
    const porTipo = Object.fromEntries(
      adaptations.map((record) => [record.adaptation, record]),
    );
    expect(porTipo["state-absent"].occurrences).toBe(1);
    expect(porTipo["drop-option"].occurrences).toBe(1);
    for (const record of adaptations) {
      expect(record.skill).toBe("agent-creator");
      expect(record.tool).toBe("browser_tool_set");
      expect(record.reason).toContain("retired");
    }
  });

  it("la suma de ocurrencias registradas es la que había", () => {
    const text = [
      "| Web research, fetching URLs | `browser_tool_set` |",
      '      {name: "browser_tool_set", params: {}},',
      "8. **Tools** — `file_editor`, `terminal`, `browser_tool_set`, or none?",
    ].join("\n");

    const { adaptations, incompatibilities } = adaptSkillText(
      "agent-creator",
      text,
    );

    const total = adaptations.reduce(
      (sum, record) => sum + record.occurrences,
      0,
    );
    expect(total).toBe(3);
    expect(incompatibilities).not.toContain(
      expect.stringContaining("accounts for"),
    );
  });

  it("una skill sin referencia queda compatible y sin cambios", () => {
    const content = "Run `git status -sb` before mutating the repository.";
    expect(adaptSkillText("docker", content)).toEqual({
      content,
      status: "compatible",
      adaptations: [],
      incompatibilities: [],
    });
  });

  it("una skill que usaba la capacidad retirada queda incompatible, no borrada", () => {
    const { status, incompatibilities, content } = adaptSkillText(
      "agent-creator",
      "8. **Tools** — `file_editor`, `terminal`, `browser_tool_set`, or none?",
    );

    expect(status).toBe("incompatible");
    expect(incompatibilities.join(" ")).toContain("does not offer");
    expect(content).toContain("8. **Tools**");
  });
});

describe("lo que una skill necesita", () => {
  it("ve el shell en la sintaxis que el SDK ejecuta al renderizar", () => {
    const needs = describeSkillNeeds("antes !`echo hola > fichero` despues");
    expect(needs.shell).toBe(true);
  });

  it("ve el shell en un directorio scripts/ de la skill", () => {
    const needs = describeSkillNeeds("Run the bundled script.", [
      "scripts/fetch_skill.py",
    ]);
    expect(needs.shell).toBe(true);
  });

  it("ve la red en una URL y en un curl", () => {
    expect(describeSkillNeeds("POST https://api.example.com/v1").network).toBe(
      true,
    );
    expect(describeSkillNeeds("Use `curl -sS`").network).toBe(true);
    expect(describeSkillNeeds("Read the file and edit it").network).toBe(false);
  });

  it("ve las variables en la misma forma que extract_variables", () => {
    expect(describeSkillNeeds("Clona ${REPO} en ${DESTINO}").variables).toEqual(
      ["REPO", "DESTINO"],
    );
  });

  it("marca el navegador solo cuando la capacidad está en el texto", () => {
    expect(describeSkillNeeds("Use a web browser for research.").browser).toBe(
      false,
    );
    expect(describeSkillNeeds("| Web | `browser_tool_set` |").browser).toBe(
      true,
    );
  });

  it("una skill sin ficheros propios no necesita ficheros", () => {
    expect(describeSkillNeeds("Nothing but prose.", []).files).toBe(false);
    expect(describeSkillNeeds("prose", ["references/x.md"]).files).toBe(true);
  });
});

describe("la tabla declarada", () => {
  it("cada entrada tiene capacidad, motivo y mapeo explícito", () => {
    for (const capability of TOOL_CAPABILITIES) {
      expect(capability.capability.length).toBeGreaterThan(0);
      expect(capability.reason.length).toBeGreaterThan(0);
      expect(
        capability.currentTool === null ||
          typeof capability.currentTool === "string",
      ).toBe(true);
    }
  });

  it("el navegador retirado es la entrada de P-085", () => {
    expect(TOOL_CAPABILITIES.map((entry) => entry.tool)).toEqual([
      "browser_tool_set",
    ]);
  });
});
