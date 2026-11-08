/**
 * The build half of the public-skills manifest (P-050, P-085).
 *
 * The canvas bundles the catalog published by the third-party
 * `@openhands/extensions` npm package. This plugin is where that catalog becomes
 * ours to ship:
 *
 * - it reads the installed package once (catalog, version, tarball hash from the
 *   lock, and each skill's own files), runs `adaptSkillText` over every entry and
 *   writes `src/manifests/public-skills-manifest.json` — the committed record
 *   with origin, version, hash, license, needs, status and the adaptations;
 * - it resolves `@openhands/extensions/skills` to a module of our own that
 *   exports the *adapted* catalog, so the retired tool names never enter the
 *   bundle. The adaptation is real code (`../src/api/skill-adapters`), not a
 *   textual pass over the package: no file of the package is touched, and every
 *   change it makes is recorded in the manifest and in the build's log.
 *
 * Without the package installed (no `npm ci`) the plugin stays out of the way:
 * the import resolves to the package's own module, exactly as before.
 */

import { createHash } from "node:crypto";
import { readdir, readFile, writeFile } from "node:fs/promises";
import { createRequire } from "node:module";
import { dirname, relative, resolve } from "node:path";
import type { Plugin } from "vite";

import {
  PUBLIC_SKILLS_ORIGIN,
  adaptSkillText,
  describeSkillNeeds,
  type SkillNeeds,
} from "../src/api/skill-adapters";
import type {
  PublicSkillRecord,
  PublicSkillsManifest,
  PublicSkillsSource,
} from "../src/api/public-skills-manifest";

// `process.cwd()` and not `import.meta.url`: vite bundles this file before
// running it, so the URL points at its own temporary copy. The rest of
// `vite.config.ts` already reads the project the same way.
const CANVAS_ROOT = process.cwd();
const MANIFEST_PATH = resolve(
  CANVAS_ROOT,
  "src/manifests/public-skills-manifest.json",
);
const PACKAGE_LOCK = resolve(CANVAS_ROOT, "package-lock.json");

/** The module this plugin replaces with the adapted catalog. */
export const PUBLIC_SKILLS_SPECIFIER = "@openhands/extensions/skills";

const require_ = createRequire(import.meta.url);

/** What the installed package gives us, before adapting. */
interface SourceCatalogEntry {
  name: string;
  description: string;
  triggers: string[];
  content: string;
  category: string;
  defaultEnabled?: boolean;
  license?: string;
  compatibility?: string;
}

interface InstalledPackage {
  readonly version: string;
  readonly license: string | null;
  readonly integrity: string | null;
  readonly skillsDir: string;
  readonly catalog: readonly SourceCatalogEntry[];
  readonly categoryIds: readonly string[];
  readonly defaultEnabledNames: readonly string[];
}

function sha256(text: string): string {
  return createHash("sha256").update(text, "utf8").digest("hex");
}

/** Every file a skill's own directory carries, relative to it, sorted. */
async function filesUnder(dir: string): Promise<string[]> {
  const found: string[] = [];
  const walk = async (current: string, prefix: string): Promise<void> => {
    let entries;
    try {
      entries = await readdir(current, { withFileTypes: true });
    } catch {
      return;
    }
    for (const entry of entries) {
      const child = resolve(current, entry.name);
      if (entry.isDirectory()) await walk(child, `${prefix}${entry.name}/`);
      else found.push(`${prefix}${entry.name}`);
    }
  };
  await walk(dir, "");
  return found.sort();
}

/**
 * The package as installed, or the reason there is none (no `npm ci` run, or
 * the package no longer publishes the catalog). The reason is reported instead
 * of swallowed: an absent package must not silently skip the adaptation.
 */
async function loadInstalledPackage(): Promise<
  { package: InstalledPackage } | { reason: string }
> {
  try {
    const packageJson = require_("@openhands/extensions/package.json") as {
      version?: string;
      license?: string;
    };
    const module = (await import(PUBLIC_SKILLS_SPECIFIER)) as {
      SKILLS_CATALOG: SourceCatalogEntry[];
      SKILL_CATEGORY_IDS: readonly string[];
      DEFAULT_ENABLED_SKILL_NAMES: readonly string[];
    };
    const skillsDir = resolve(
      dirname(require_.resolve("@openhands/extensions/package.json")),
      "skills",
    );
    return {
      package: {
        version: packageJson.version ?? "unknown",
        license: packageJson.license ?? null,
        integrity: await readTarballIntegrity(),
        skillsDir,
        catalog: module.SKILLS_CATALOG,
        categoryIds: module.SKILL_CATEGORY_IDS,
        defaultEnabledNames: module.DEFAULT_ENABLED_SKILL_NAMES,
      },
    };
  } catch (error) {
    return { reason: error instanceof Error ? error.message : String(error) };
  }
}

/**
 * The tarball hash the lock records for the package, which is what pins the
 * whole dependency (P-050: the skills are an npm snapshot, not a live fetch).
 */
async function readTarballIntegrity(): Promise<string | null> {
  try {
    const lock = JSON.parse(await readFile(PACKAGE_LOCK, "utf8")) as {
      packages?: Record<string, { integrity?: string }>;
    };
    const entry = lock.packages?.["node_modules/@openhands/extensions"];
    return entry?.integrity ?? null;
  } catch {
    return null;
  }
}

async function recordFor(
  entry: SourceCatalogEntry,
  source: PublicSkillsSource,
  skillsDir: string,
): Promise<PublicSkillRecord> {
  const skillDir = resolve(skillsDir, entry.name);
  const files = await filesUnder(skillDir);
  const skillMd = resolve(skillDir, "SKILL.md");
  let sourceHash: string | null = null;
  try {
    sourceHash = sha256(await readFile(skillMd, "utf8"));
  } catch {
    sourceHash = null;
  }

  const adapted = adaptSkillText(entry.name, entry.content);
  const needs: SkillNeeds = describeSkillNeeds(adapted.content, files);

  return {
    name: entry.name,
    origin: `${source.origin}@${source.version}`,
    version: source.version,
    content_sha256: sha256(adapted.content),
    source_sha256: sourceHash,
    license: entry.license ?? null,
    compatibility: entry.compatibility ?? null,
    category: entry.category,
    files,
    needs,
    status: adapted.status,
    adaptations: adapted.adaptations,
    incompatibilities: adapted.incompatibilities,
  };
}

/** How the plugin reports what it did, taken from the build's own logger. */
interface Reporter {
  warn?: (message: string) => void;
}

/** The manifest of the installed package, entry by entry, in catalog order. */
export async function buildPublicSkillsManifest(
  report: Reporter = {},
): Promise<{
  manifest: PublicSkillsManifest;
  package: InstalledPackage;
  adapted: readonly {
    entry: SourceCatalogEntry;
    content: string;
  }[];
} | null> {
  const loaded = await loadInstalledPackage();
  if (!("package" in loaded)) {
    report.warn?.(
      "public skills manifest: the @openhands/extensions package could not be read " +
        `(${loaded.reason}). The bundled catalog ships as published, without the ` +
        "adaptation or the manifest record.",
    );
    return null;
  }
  const installed = loaded.package;
  if (installed.catalog.length === 0) return null;

  const source: PublicSkillsSource = {
    origin: PUBLIC_SKILLS_ORIGIN,
    version: installed.version,
    integrity: installed.integrity,
    license: installed.license,
    catalog_entries: installed.catalog.length,
  };

  const skills: PublicSkillRecord[] = [];
  const adapted: { entry: SourceCatalogEntry; content: string }[] = [];
  for (const entry of installed.catalog) {
    skills.push(await recordFor(entry, source, installed.skillsDir));
    const result = adaptSkillText(entry.name, entry.content);
    adapted.push({ entry, content: result.content });
  }

  return {
    manifest: { generated_from: source, skills },
    package: installed,
    adapted,
  };
}

/** The module the bundle imports instead of the package's own catalog. */
function virtualModule(
  catalog: readonly SourceCatalogEntry[],
  adapted: readonly { entry: SourceCatalogEntry; content: string }[],
  packageInfo: InstalledPackage,
): string {
  const entries = catalog.map((entry, index) => ({
    name: entry.name,
    description: entry.description,
    triggers: entry.triggers,
    content: adapted[index].content,
    category: entry.category,
    ...(entry.defaultEnabled ? { defaultEnabled: true } : {}),
    ...(entry.license ? { license: entry.license } : {}),
    ...(entry.compatibility ? { compatibility: entry.compatibility } : {}),
  }));
  return [
    "// Generated by scripts/build-public-skills-manifest.ts: the public skill",
    "// catalog of @openhands/extensions with P-085's adaptation applied. Do not",
    "// edit: change src/api/skill-adapters.ts and rebuild.",
    `export const SKILL_CATEGORY_IDS = ${JSON.stringify(packageInfo.categoryIds)};`,
    `export const SKILLS_CATALOG = ${JSON.stringify(entries)};`,
    `export const DEFAULT_ENABLED_SKILL_NAMES = ${JSON.stringify(packageInfo.defaultEnabledNames)};`,
    "export default SKILLS_CATALOG;",
    "",
  ].join("\n");
}

/**
 * The plugin. Registered from `vite.config.ts` for every command, so `vitest`,
 * `react-router dev` and the production build all see the same catalog.
 */
export function publicSkillsManifestPlugin(): Plugin {
  let moduleCode: string | null = null;

  return {
    name: "multiagentg-public-skills-manifest",
    // Before Vite's own resolver: the bare specifier has to reach this plugin
    // as a specifier, not as the node_modules path it would already be.
    enforce: "pre",
    async config(config) {
      const logger = (config as ConfigWithLogger).logger;
      const built = await buildPublicSkillsManifest({
        warn: (message) => logger?.warn(message),
      });
      if (!built) {
        moduleCode = null;
        return;
      }
      // The manifest is committed, so `npm run typecheck` reads the record the
      // app ships. A build or a dev server rewrites it: a stale record then shows
      // up as a dirty tree, the rule `make-i18n` already follows. `vitest` never
      // writes it, so its test can compare the committed copy against the live
      // catalog and catch a package bump nobody regenerated.
      if (!process.env.VITEST) {
        await writeFile(
          MANIFEST_PATH,
          `${JSON.stringify(built.manifest, null, 2)}\n`,
          "utf8",
        );
      }
      moduleCode = virtualModule(
        built.package.catalog,
        built.adapted,
        built.package,
      );
      // Leave what changed in the build's own log; the manifest carries the same
      // record for whoever reads it later.
      logger?.info(
        `public skills: ${built.manifest.skills.length} bundled skills, ` +
          `${built.manifest.skills.flatMap((skill) => skill.adaptations).length} ` +
          `transformations recorded in ${relative(CANVAS_ROOT, MANIFEST_PATH)}`,
      );
    },
    resolveId(id) {
      return id === PUBLIC_SKILLS_SPECIFIER && moduleCode
        ? `\0${PUBLIC_SKILLS_SPECIFIER}`
        : null;
    },
    load(id) {
      return id === `\0${PUBLIC_SKILLS_SPECIFIER}`
        ? (moduleCode ?? null)
        : null;
    },
  };
}

/** The build's logger, which the `config` hook receives without the defaults. */
interface ConfigWithLogger {
  logger?: { info(message: string): void; warn(message: string): void };
}
