/**
 * The manifest of the bundled public skills: what each one is, what it needs,
 * and what the adaptation did to it (P-050, P-085).
 *
 * The catalog the canvas bundles is third-party (`@openhands/extensions`, an npm
 * snapshot pinned by the lock: P-050), so a skill that runs shell is one whose
 * instructions come from outside this repository. This module is the record
 * that makes that governable:
 *
 * - `origin` / `version` / `content_sha256` / `source_sha256` — which package
 *   entry a skill came from and what its bytes were, so a change upstream is a
 *   change in a recorded hash rather than a silent one;
 * - `needs` — the capabilities the skill really asks for (shell, network, files,
 *   browser, MCP, variables), each read from the text or from its own files;
 * - `status` + `adaptations` — what `./skill-adapters` changed, and why.
 *
 * The record travels with the skill itself, in the extensible `metadata` field
 * the AgentSkills standard already defines on `Skill` (`name`/`version`/`license`
 * /`compatibility`/`metadata`) and that the GUI's `SkillInfo` already mirrors:
 * no parallel metadata model is introduced here.
 *
 * The manifest is generated from the installed package by the plugin in
 * `vite.config.ts` and committed, so `npm run typecheck` reads the same record
 * the app ships and `src/api/public-skills-manifest.test.ts` can check it
 * against the live catalog.
 */

import manifest from "#/manifests/public-skills-manifest.json";
import type {
  AdaptationRecord,
  SkillCompatibilityStatus,
  SkillNeeds,
} from "./skill-adapters";
import { detectToolReferences } from "./skill-adapters";

/** The catalog the manifest was taken from. */
export interface PublicSkillsSource {
  /** Where the skills come from, as an npm specifier. */
  readonly origin: string;
  /** The pinned version, from the package's own `package.json`. */
  readonly version: string;
  /** The tarball hash the lock records, which is what pins the whole package. */
  readonly integrity: string | null;
  /** The package's license. */
  readonly license: string | null;
  /** How many entries the catalog carried when the manifest was generated. */
  readonly catalog_entries: number;
}

/** One public skill, as the manifest describes it. */
export interface PublicSkillRecord {
  readonly name: string;
  /** `<npm specifier>@<version>`: the entry this skill came from. */
  readonly origin: string;
  readonly version: string;
  /** Hash of the content this product sends, after the adaptation. */
  readonly content_sha256: string;
  /** Hash of the third-party `SKILL.md` the package ships, when it is on disk. */
  readonly source_sha256: string | null;
  readonly license: string | null;
  readonly compatibility: string | null;
  readonly category: string;
  /** Files of its own the skill carries, relative to its directory. */
  readonly files: readonly string[];
  readonly needs: SkillNeeds;
  readonly status: SkillCompatibilityStatus;
  readonly adaptations: readonly AdaptationRecord[];
  readonly incompatibilities: readonly string[];
}

export interface PublicSkillsManifest {
  readonly generated_from: PublicSkillsSource;
  readonly skills: readonly PublicSkillRecord[];
}

const RECORD_BY_NAME = new Map(
  (manifest as PublicSkillsManifest).skills.map((skill) => [skill.name, skill]),
);

/** The manifest the app ships. */
export const PUBLIC_SKILLS_MANIFEST = manifest as PublicSkillsManifest;

/** The record of one public skill, or `undefined` when the manifest has none. */
export function publicSkillRecord(name: string): PublicSkillRecord | undefined {
  return RECORD_BY_NAME.get(name);
}

/**
 * The manifest record of one skill as the `metadata` the AgentSkills standard
 * carries on `Skill`.
 *
 * Keys are namespaced under `mag.` so they cannot collide with a skill's own
 * frontmatter metadata, and values are strings because the field is a string
 * map on the wire.
 */
export function publicSkillMetadata(
  record: PublicSkillRecord,
): Record<string, string> {
  return {
    "mag.origin": record.origin,
    "mag.version": record.version,
    "mag.content_sha256": record.content_sha256,
    "mag.compatibility_status": record.status,
    "mag.needs": JSON.stringify(record.needs),
    "mag.adaptations": JSON.stringify(record.adaptations),
  };
}

/**
 * Step 6 of P-085: after a package update, which public skills no longer fit.
 *
 * Run against the catalog the app actually holds. Three things are checked, and
 * each one is a difference the product can act on:
 *
 * - a catalog entry with no record arrived: it was never validated, so it is
 *   reported as unvalidated rather than trusted;
 * - the entry's own metadata no longer matches the record (a new version of the
 *   same skill changed its license or its compatibility note);
 * - the text the app holds still names a retired capability after the
 *   adaptation, which means the shipped adaptation no longer covers it.
 *
 * The hash comparison is the generator's and the tests' job: the app cannot
 * hash, and a build regenerates the manifest anyway (see `vite.config.ts`).
 */
export function validatePublicSkillsAgainstManifest(
  entries: readonly { name: string; content: string; license?: string }[],
): string[] {
  const problems: string[] = [];
  for (const entry of entries) {
    const record = publicSkillRecord(entry.name);
    if (!record) {
      problems.push(
        `public skill ${entry.name} has no manifest record: it was never validated`,
      );
      continue;
    }
    if ((entry.license ?? null) !== (record.license ?? null)) {
      problems.push(
        `public skill ${entry.name} changed its license (${record.license ?? "none"} → ` +
          `${entry.license ?? "none"}): regenerate the manifest`,
      );
    }
    // The catalog the build resolves is already adapted (see the plugin in
    // `vite.config.ts`), so a retired name here means the adaptation did not
    // run — no `npm ci`, or a package update nobody regenerated.
    const references = detectToolReferences(entry.content);
    if (references.length > 0) {
      problems.push(
        `public skill ${entry.name} names ${references
          .map((reference) => reference.tool)
          .join(", ")} without the adaptation: regenerate the manifest`,
      );
    }
  }
  return problems;
}
