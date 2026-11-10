import { createHash } from "node:crypto";
import { readFile } from "node:fs/promises";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { SKILLS_CATALOG } from "@openhands/extensions/skills";
import {
  PUBLIC_SKILLS_MANIFEST,
  publicSkillMetadata,
  publicSkillRecord,
  validatePublicSkillsAgainstManifest,
} from "./public-skills-manifest";
import { detectToolReferences } from "./skill-adapters";

// P-050: every bundled public skill is described by the committed manifest —
// origin, version, hash, license, what it needs and its compatibility state —
// and P-085: the adaptation covers the whole catalog, and a package bump the
// manifest did not follow is detected.

// The tests run from the canvas root, like the plugin in `vite.config.ts`.
const SKILLS_DIR = resolve(
  process.cwd(),
  "node_modules/@openhands/extensions/skills",
);

const sha256 = (text: string) =>
  createHash("sha256").update(text, "utf8").digest("hex");

describe("el manifiesto describe cada skill pública", () => {
  it("tiene un registro por cada entrada del catálogo, sin que sobre ninguna", () => {
    const names = PUBLIC_SKILLS_MANIFEST.skills.map((skill) => skill.name);

    expect(names).toEqual([...SKILLS_CATALOG].map((entry) => entry.name));
    expect(new Set(names).size).toBe(names.length);
  });

  it("declara el origen, la versión y el hash del paquete del que sale", () => {
    expect(PUBLIC_SKILLS_MANIFEST.generated_from.origin).toBe(
      "npm:@openhands/extensions",
    );
    expect(PUBLIC_SKILLS_MANIFEST.generated_from.version).toMatch(
      /^\d+\.\d+\.\d+$/,
    );
    // El hash del tarball que fija el lock: es lo que pinna la dependencia.
    expect(PUBLIC_SKILLS_MANIFEST.generated_from.integrity).toMatch(/^sha512-/);
    expect(PUBLIC_SKILLS_MANIFEST.generated_from.license).toBe("MIT");
    expect(PUBLIC_SKILLS_MANIFEST.generated_from.catalog_entries).toBe(
      SKILLS_CATALOG.length,
    );
  });

  it("cada registro lleva origen, versión y el hash de su contenido", () => {
    for (const record of PUBLIC_SKILLS_MANIFEST.skills) {
      expect(record.origin, record.name).toBe(
        `npm:@openhands/extensions@${record.version}`,
      );
      expect(record.content_sha256, record.name).toMatch(/^[0-9a-f]{64}$/);
      expect(record.source_sha256, record.name).toMatch(/^[0-9a-f]{64}$/);
    }
  });

  it("el hash del contenido coincide con el que la aplicación envía", () => {
    // El catálogo que el build resuelve es el adaptado (P-085): el manifiesto
    // commiteado tiene que describir exactamente ese texto.
    for (const entry of SKILLS_CATALOG) {
      const record = publicSkillRecord(entry.name);
      expect(record, entry.name).toBeDefined();
      expect(record?.content_sha256, entry.name).toBe(sha256(entry.content));
    }
  });

  it("el hash de origen coincide con el SKILL.md que el paquete publica", async () => {
    for (const record of PUBLIC_SKILLS_MANIFEST.skills) {
      const shipped = await readFile(
        resolve(SKILLS_DIR, record.name, "SKILL.md"),
        "utf8",
      );
      expect(record.source_sha256, record.name).toBe(sha256(shipped));
    }
  });

  it("declara lo que cada skill necesita", () => {
    for (const record of PUBLIC_SKILLS_MANIFEST.skills) {
      expect(record.needs, record.name).toEqual(
        expect.objectContaining({
          shell: expect.any(Boolean),
          network: expect.any(Boolean),
          files: expect.any(Boolean),
          browser: expect.any(Boolean),
          mcp: expect.any(Boolean),
          variables: expect.any(Array),
        }),
      );
    }
  });

  it("ninguna skill que necesita shell se queda sin marcarlo", () => {
    const withInlineCommands = PUBLIC_SKILLS_MANIFEST.skills.filter((record) =>
      record.files.some((file) => file.startsWith("scripts/")),
    );
    expect(withInlineCommands.length).toBeGreaterThan(0);
    for (const record of withInlineCommands) {
      expect(record.needs.shell, record.name).toBe(true);
    }
  });
});

describe("la adaptación cubre todo el catálogo (P-085)", () => {
  it("ninguna skill del catálogo nombra la herramienta retirada", () => {
    for (const entry of SKILLS_CATALOG) {
      expect(detectToolReferences(entry.content), entry.name).toEqual([]);
    }
  });

  it("las skills que la nombraban quedan marcadas, no borradas", () => {
    const affected = PUBLIC_SKILLS_MANIFEST.skills.filter(
      (record) => record.adaptations.length > 0,
    );

    expect(affected.length).toBeGreaterThan(0);
    for (const record of affected) {
      expect(record.status, record.name).toBe("incompatible");
      expect(record.incompatibilities.join(" "), record.name).toContain(
        "does not offer",
      );
      for (const adaptation of record.adaptations) {
        expect(adaptation.tool, record.name).toBe("browser_tool_set");
        expect(adaptation.occurrences, record.name).toBeGreaterThan(0);
        expect(adaptation.reason, record.name).toContain("retired");
      }
    }
  });

  it("el catálogo conserva el mismo número de entradas que el paquete", () => {
    // No se elimina el catálogo: P-085 adapta, no borra.
    expect(SKILLS_CATALOG.length).toBe(
      PUBLIC_SKILLS_MANIFEST.generated_from.catalog_entries,
    );
  });

  it("una referencia sin adaptar se detecta como incompatibilidad", () => {
    // Lo que llega a la aplicación cuando la adaptación no corrió (sin `npm ci`
    // el plugin no sustituye el catálogo) o cuando el paquete trajo el nombre
    // otra vez: el validador lo dice en lugar de darlo por bueno.
    const problems = validatePublicSkillsAgainstManifest([
      { name: "agent-creator", content: "Use `browser_tool_set` to research." },
    ]);

    expect(problems.join(" ")).toContain("without the adaptation");
  });

  it("una skill sin registro se declara no validada", () => {
    const problems = validatePublicSkillsAgainstManifest([
      { name: "skill-que-no-esta", content: "prosa" },
    ]);

    expect(problems.join(" ")).toContain("has no manifest record");
  });

  it("una licencia cambiada se detecta", () => {
    const record = publicSkillRecord("add-javadoc");
    expect(record).toBeDefined();

    const problems = validatePublicSkillsAgainstManifest([
      {
        name: "add-javadoc",
        content: "prosa",
        license: "Apache-2.0",
      },
    ]);

    expect(problems.join(" ")).toContain("changed its license");
  });

  it("el catálogo tal como está no da problemas", () => {
    expect(validatePublicSkillsAgainstManifest(SKILLS_CATALOG)).toEqual([]);
  });
});

describe("el registro viaja con la skill en metadata", () => {
  it("las claves van con prefijo para no chocar con el frontmatter", () => {
    const record = publicSkillRecord("agent-creator");
    expect(record).toBeDefined();
    const metadata = publicSkillMetadata(record!);

    expect(Object.keys(metadata).every((key) => key.startsWith("mag."))).toBe(
      true,
    );
    expect(metadata["mag.origin"]).toBe(record!.origin);
    expect(metadata["mag.version"]).toBe(record!.version);
    expect(metadata["mag.content_sha256"]).toBe(record!.content_sha256);
    expect(metadata["mag.compatibility_status"]).toBe(record!.status);
    expect(JSON.parse(metadata["mag.needs"])).toEqual(record!.needs);
    expect(JSON.parse(metadata["mag.adaptations"])).toEqual(
      record!.adaptations,
    );
  });

  it("el estado declarado es el de una skill que usa una capacidad ausente", () => {
    // El manifiesto se genera del texto original del paquete: la aplicación solo
    // ve ya el texto adaptado, así que el estado no se puede recalcular en caliente
    // y es el registro el que lo conserva.
    const record = publicSkillRecord("agent-creator");
    expect(record?.status).toBe("incompatible");
    expect(record?.adaptations.length).toBeGreaterThan(0);
    expect(publicSkillMetadata(record!)["mag.compatibility_status"]).toBe(
      "incompatible",
    );
  });
});
