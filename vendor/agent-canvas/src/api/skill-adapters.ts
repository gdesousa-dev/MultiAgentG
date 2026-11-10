/**
 * What a bundled public skill asks for, and what this product offers for it
 * (P-050, P-085).
 *
 * The canvas bundles the public skill catalog published by the third-party
 * `@openhands/extensions` npm package (P-050). Those skills are written against
 * the upstream product, not against this one: they name tools this deployment
 * retired. The owner's decision for P-085 is to *adapt* those references, never
 * to delete the skills, following six steps:
 *
 *   1. detect the references,
 *   2. identify the capability each one names,
 *   3. map it to the tool that provides it here,
 *   4. apply the permissions that tool needs,
 *   5. record the transformation,
 *   6. detect what no longer fits after a package update.
 *
 * Steps 1 to 5 are pure functions over text and live here, so the same rule
 * runs wherever a skill is read: the build (see the plugin in `vite.config.ts`),
 * the tests and the running app. Step 6 is `validatePublicSkillsAgainstManifest`
 * in `./public-skills-manifest`, which compares the live catalog against the
 * committed manifest.
 *
 * A reference with no safe equivalent is **not** rewritten into a different
 * tool: the skill is marked `incompatible` and kept, so it can be rebuilt
 * without losing the rest of the catalog. A mapping is never invented.
 */

/** Where the catalog the canvas bundles comes from. */
export const PUBLIC_SKILLS_ORIGIN = "npm:@openhands/extensions";

/** The kind of thing a capability is about: what a skill needs. */
export type CapabilityKind =
  | "browser"
  | "shell"
  | "files"
  | "network"
  | "mcp"
  | "none";

/** A capability a skill can name through a tool name. */
export interface ToolCapability {
  /** The tool name exactly as the third-party catalog spells it. */
  readonly tool: string;
  /** What the capability is, in one line a log or a manifest can carry. */
  readonly capability: string;
  /** What this capability is about, for the manifest's `needs` block. */
  readonly kind: CapabilityKind;
  /**
   * The tool that provides the capability in this deployment, or `null` when the
   * product does not offer it.
   *
   * `null` is the honest answer for the retired agent browser (P-028, P-049).
   * Shell `curl` is not a browser and naming a shell command here would teach
   * the agent a step it cannot complete, so a reference with no equivalent
   * states that the capability is absent and leaves the skill `incompatible`.
   */
  readonly currentTool: string | null;
  /** Why this mapping is what it is, for whoever reads the log or the manifest. */
  readonly reason: string;
}

/**
 * Every tool the bundled catalog can name that this product does not offer as
 * it stands. One entry per retired tool: adding a capability here is the whole
 * adaptation, and an occurrence the table does not classify is reported rather
 * than passed through (see `detectToolReferences`).
 */
export const TOOL_CAPABILITIES: readonly ToolCapability[] = [
  {
    tool: "browser_tool_set",
    capability: "open a web page and read it (the agent browser)",
    kind: "browser",
    currentTool: null,
    reason:
      "the agent's browser was retired from this product (P-028 and P-049) and no " +
      "remaining tool does the same thing: a shell command can fetch a page but " +
      "cannot render one, so mapping the reference to the terminal would teach the " +
      "agent a step it cannot finish. The reference says the capability is absent " +
      "and the skill is marked incompatible, kept for a rebuild.",
  },
];

const CAPABILITY_BY_TOOL = new Map(
  TOOL_CAPABILITIES.map((capability) => [capability.tool, capability]),
);

/**
 * How it renders when the tool exists upstream but not in this deployment.
 */
export const ABSENT_CAPABILITY_TEXT = "not available in this deployment";

/** What the adaptation did with one tool name of one skill. */
export type AdaptationKind =
  /** The mention was inside prose: the name became the capability statement. */
  | "state-absent"
  /** The whole line was an option (a table row, a JSON element, a list item)
   * naming only that tool: the option is gone, the rest of the line is not. */
  | "drop-option";

/** One transformation applied to one skill's text. */
export interface AdaptationRecord {
  readonly skill: string;
  readonly tool: string;
  readonly capability: string;
  readonly kind: CapabilityKind;
  readonly currentTool: string | null;
  readonly adaptation: AdaptationKind;
  readonly occurrences: number;
  readonly reason: string;
}

/**
 * Whether a public skill can do here what it was written to do upstream.
 *
 * - `compatible`: nothing in it names a capability this product lacks.
 * - `adapted`: it did, and the capability maps to a tool offered here.
 * - `incompatible`: it did, and there is no safe equivalent. The skill stays:
 *   it is only marked, never removed from the catalog.
 */
export type SkillCompatibilityStatus =
  | "compatible"
  | "adapted"
  | "incompatible";

/** The capabilities a skill needs, as the manifest records them. */
export interface SkillNeeds {
  /** Runs shell commands: `!`cmd`` in its text, or a `scripts/` directory. */
  shell: boolean;
  /** Reaches the network: URLs, `curl`, `fetch`. */
  network: boolean;
  /** Carries files of its own beyond `SKILL.md` (references, scripts, assets). */
  files: boolean;
  /** Names a capability that opens web pages. */
  browser: boolean;
  /** Declares MCP servers. */
  mcp: boolean;
  /** Variables its text expects in `${name}` form. */
  variables: string[];
}

/** An occurrence of a retired tool name inside a skill's text. */
export interface ToolReference {
  readonly tool: string;
  readonly capability: ToolCapability;
  /** Character offset of the name inside the text it was found in. */
  readonly offset: number;
}

/** The result of adapting one skill's text. */
export interface AdaptedSkillText {
  readonly content: string;
  readonly status: SkillCompatibilityStatus;
  readonly adaptations: AdaptationRecord[];
  readonly incompatibilities: string[];
}

/** The shape the bundled catalog entries have: everything else is metadata. */
export interface SkillText {
  readonly name: string;
  readonly content: string;
}

/**
 * Step 1: every occurrence of a retired tool name in *text*, in order.
 *
 * An occurrence is a whole-token match, so a tool name that appears inside a
 * longer identifier is not one.
 */
export function detectToolReferences(text: string): ToolReference[] {
  const references: ToolReference[] = [];
  for (const capability of TOOL_CAPABILITIES) {
    const pattern = new RegExp(
      `(?<![\\w-])${escapeRegExp(capability.tool)}(?![\\w-])`,
      "g",
    );
    for (const match of text.matchAll(pattern)) {
      references.push({
        tool: capability.tool,
        capability,
        offset: match.index ?? 0,
      });
    }
  }
  return references.sort((left, right) => left.offset - right.offset);
}

/**
 * Step 2: the capability a reference names, or `null` when the table has no
 * entry for it. A `null` here is not a pass-through: the caller marks the skill
 * incompatible instead of leaving a name nothing can resolve.
 */
export function identifyCapability(
  reference: Pick<ToolReference, "tool">,
): ToolCapability | null {
  return CAPABILITY_BY_TOOL.get(reference.tool) ?? null;
}

/**
 * Step 3: the tool that provides the capability in this deployment, or `null`
 * when there is none.
 */
export function mapToCurrentTool(
  reference: Pick<ToolReference, "tool">,
): string | null {
  return identifyCapability(reference)?.currentTool ?? null;
}

/**
 * Step 4: whether the mapped capability is something the execution gate can
 * govern here.
 *
 * Every sensitive operation a skill starts goes through the gate
 * (`gate_superficies._envolver_skills` for `!`cmd``, the bash route for the
 * scripts a skill ships, `ORIGEN_MCP` for its servers). A capability with no
 * tool has nothing to permit, so the answer is `false`: the reference is
 * rewritten and the skill is marked, never left pointing at a missing tool.
 */
export function capabilityIsGated(
  reference: Pick<ToolReference, "tool">,
): boolean {
  const capability = identifyCapability(reference);
  if (!capability) return false;
  return capability.currentTool !== null;
}

function escapeRegExp(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

/**
 * A line whose only content is the tool name is an *option* (a JSON array
 * element, a bare list item), so the line goes away with the tool. A line that
 * says something else is prose: only the name is replaced.
 */
function isOptionOnlyLine(line: string, tool: string): boolean {
  const withoutTool = line.split(tool).join("");
  return !/[a-zA-Z0-9]/.test(withoutTool);
}

function isJsonElementLine(line: string, tool: string): boolean {
  const trimmed = line.trim();
  return (
    trimmed.startsWith("{") &&
    trimmed.includes(`"${tool}"`) &&
    /name\s*:/.test(trimmed)
  );
}

/**
 * Steps 1 to 5 over one skill's text.
 *
 * Two transformations, both classified and both recorded — a skill can need
 * both, and each occurrence is counted once, in the kind it was changed by:
 *
 * - `drop-option` — the line was an option naming only that tool (a JSON array
 *   element, a bare list item) and disappears with it;
 * - `state-absent` — the name becomes `not available in this deployment`, or the
 *   tool that provides the capability when there is one.
 *
 * Neither is a blind replacement: the table decides what the name means, and
 * every change comes back in `adaptations` for the manifest and the log. A name
 * that survives the adaptation is reported as an incompatibility rather than
 * counted as adapted.
 */
export function adaptSkillText(
  name: string,
  content: string,
): AdaptedSkillText {
  const references = detectToolReferences(content);
  if (references.length === 0) {
    return {
      content,
      status: "compatible",
      adaptations: [],
      incompatibilities: [],
    };
  }

  const adaptations: AdaptationRecord[] = [];
  const incompatibilities: string[] = [];
  let adapted = content;

  for (const capability of TOOL_CAPABILITIES) {
    const total = references.filter(
      (reference) => reference.tool === capability.tool,
    ).length;
    if (total === 0) continue;

    const replacement = capability.currentTool ?? ABSENT_CAPABILITY_TEXT;

    // Option lines go away whole, with the occurrences they carried counted.
    let dropped = 0;
    const keptLines: string[] = [];
    for (const line of adapted.split("\n")) {
      const inLine = countOccurrences(line, capability.tool);
      if (
        inLine > 0 &&
        (isJsonElementLine(line, capability.tool) ||
          isOptionOnlyLine(line, capability.tool))
      ) {
        dropped += inLine;
        continue;
      }
      keptLines.push(line);
    }

    adapted = keptLines.join("\n");
    const stated = countOccurrences(adapted, capability.tool);
    adapted = adapted.split(capability.tool).join(replacement);
    const left = countOccurrences(adapted, capability.tool);

    if (dropped > 0) {
      adaptations.push({
        skill: name,
        tool: capability.tool,
        capability: capability.capability,
        kind: capability.kind,
        currentTool: capability.currentTool,
        adaptation: "drop-option",
        occurrences: dropped,
        reason: capability.reason,
      });
    }
    if (stated > 0) {
      adaptations.push({
        skill: name,
        tool: capability.tool,
        capability: capability.capability,
        kind: capability.kind,
        currentTool: capability.currentTool,
        adaptation: "state-absent",
        occurrences: stated,
        reason: capability.reason,
      });
    }

    const unaccounted = total - dropped - stated;
    if (unaccounted !== 0 || left > 0) {
      incompatibilities.push(
        `skill ${name} names ${capability.tool} ${total} times and the adaptation ` +
          `accounts for ${total - left - unaccounted}: it is left to a rebuild ` +
          `instead of claimed as adapted`,
      );
    }
    if (capability.currentTool === null) {
      incompatibilities.push(
        `skill ${name} uses ${capability.capability}, which this deployment does ` +
          `not offer: it is marked incompatible and kept for a rebuild`,
      );
    }
  }

  const status: SkillCompatibilityStatus =
    incompatibilities.length > 0
      ? "incompatible"
      : adaptations.length > 0
        ? "adapted"
        : "compatible";

  return { content: adapted, status, adaptations, incompatibilities };
}

function countOccurrences(text: string, tool: string): number {
  return text.split(tool).length - 1;
}

/** A catalog entry as the manifest and the adapter pass it around. */
export interface AdaptedCatalogEntry<E extends SkillText> {
  readonly entry: E;
  readonly content: string;
  readonly status: SkillCompatibilityStatus;
  readonly adaptations: AdaptationRecord[];
  readonly incompatibilities: string[];
}

/**
 * The whole catalog, adapted: no entry is dropped, each one carries what the
 * adaptation did to it. This is what `vite.config.ts` bundles instead of the
 * package's own catalog, so the retired names never reach the build.
 */
export function adaptCatalog<E extends SkillText>(
  entries: readonly E[],
): AdaptedCatalogEntry<E>[] {
  return entries.map((entry) => {
    const adapted = adaptSkillText(entry.name, entry.content);
    return {
      entry,
      content: adapted.content,
      status: adapted.status,
      adaptations: adapted.adaptations,
      incompatibilities: adapted.incompatibilities,
    };
  });
}

/**
 * The capabilities a skill needs, read from its text and its own files.
 *
 * Detection stays measurable on purpose: `shell` is the syntax the SDK really
 * executes at render time or a `scripts/` directory, `variables` is the same
 * `${name}` form `Skill.extract_variables` reads, and `browser` comes from the
 * capability table rather than from guessing at words in the prose.
 */
export function describeSkillNeeds(
  content: string,
  files: readonly string[] = [],
): SkillNeeds {
  const variables = [
    ...content.matchAll(/\$\{([a-zA-Z_][a-zA-Z0-9_]*)\}/g),
  ].map((match) => match[1]);
  return {
    shell:
      /!`[^`]+`/.test(content) ||
      files.some((file) => file.startsWith("scripts/")),
    network: /https?:\/\//.test(content) || /\b(curl|fetch)\b/.test(content),
    files: files.length > 0,
    browser: detectToolReferences(content).some(
      (reference) => reference.capability.kind === "browser",
    ),
    mcp: /"?(mcpServers|mcp_tools)"?/.test(content),
    variables: [...new Set(variables)],
  };
}
