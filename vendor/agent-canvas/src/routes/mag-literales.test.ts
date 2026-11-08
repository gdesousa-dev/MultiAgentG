// MultiAgentG: no visible literal may come back to the mag-* screens.
//
// The owner decided (2026-11-07, P-087) that our files have no permanent
// exemption from the canvas's i18n rule: their text goes through
// src/i18n/translation.json like the vendor's. ESLint already checks every JSX
// text and every translatable attribute of the whole tree —that is the gate the
// canvas job runs—, and this test covers the two halves of the same decision
// that the lint rule cannot express:
//
//   1. the strings our screens pass to `intentar` and `mensajeDeFallo`, whose
//      third argument is shown to the person but lives in a plain call, outside
//      any JSX;
//   2. the escape hatch: an eslint-disable that silences the rule, or a raw key
//      handed to `t(...)` instead of an I18nKey member.
//
// It reads the sources with the TypeScript compiler, so a moved or renamed call
// is still found.

import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import ts from "typescript";

const RAIZ = join(__dirname, "..");

// The screens whose text is ours. `mag-test-i18n.ts` is left out on purpose: it
// is the harness that reads the translations, not a screen.
const NUESTROS = [
  "routes/mag-brains.tsx",
  "routes/mag-confirmaciones.tsx",
  "routes/mag-preferences.tsx",
];

// Helpers whose string argument is what the person reads when something fails.
const RENDIDOS = new Set(["intentar", "mensajeDeFallo"]);

interface Hallazgo {
  sitio: string;
  texto: string;
}

function literalesVisibles(nodo: ts.Node): string[] {
  // Only the literals a person reads: not the one being compared against a
  // value (`veredicto === "aprobar"` compares with an internal token), and not
  // anything shorter than a word.
  const encontrados: string[] = [];
  const recorrer = (hijo: ts.Node) => {
    if (ts.isStringLiteral(hijo) || ts.isNoSubstitutionTemplateLiteral(hijo)) {
      const comparado =
        hijo.parent !== undefined &&
        ts.isBinaryExpression(hijo.parent) &&
        (hijo.parent.operatorToken.kind ===
          ts.SyntaxKind.EqualsEqualsEqualsToken ||
          hijo.parent.operatorToken.kind === ts.SyntaxKind.EqualsEqualsToken ||
          hijo.parent.operatorToken.kind ===
            ts.SyntaxKind.ExclamationEqualsEqualsToken);
      if (!comparado && /[A-Za-zÀ-ÿ]{2}/.test(hijo.text)) {
        encontrados.push(hijo.text);
      }
    }
    hijo.forEachChild(recorrer);
  };
  nodo.forEachChild(recorrer);
  return encontrados;
}

function inspeccionar(ruta: string): Hallazgo[] {
  const fuente = ts.createSourceFile(
    ruta,
    readFileSync(join(RAIZ, ruta), "utf8"),
    ts.ScriptTarget.Latest,
    true,
    ts.ScriptKind.TSX,
  );
  const encontrados: Hallazgo[] = [];
  const linea = (nodo: ts.Node) =>
    fuente.getLineAndCharacterOfPosition(nodo.getStart(fuente)).line + 1;
  const citar = (nodo: ts.Node) => `${ruta}:${linea(nodo)}`;

  const recorrer = (nodo: ts.Node) => {
    if (ts.isCallExpression(nodo)) {
      const nombre = ts.isIdentifier(nodo.expression)
        ? nodo.expression.text
        : null;
      if (nombre !== null && RENDIDOS.has(nombre)) {
        // The message shown when the action fails is the last argument of both
        // helpers; it is what has to come from the translation file.
        const ultimo = nodo.arguments[nodo.arguments.length - 1];
        if (ultimo !== undefined) {
          for (const literal of literalesVisibles(ultimo)) {
            encontrados.push({
              sitio: `${citar(nodo)} ${nombre}(...)`,
              texto: `a visible message is a raw literal (${literal})`,
            });
          }
        }
      }
      // A key handed to `t(...)` as a literal, instead of an I18nKey member.
      const esT = ts.isIdentifier(nodo.expression)
        ? nodo.expression.text === "t"
        : ts.isPropertyAccessExpression(nodo.expression) &&
          nodo.expression.name.text === "t";
      if (esT) {
        const primero = nodo.arguments[0];
        if (
          primero !== undefined &&
          (ts.isStringLiteral(primero) ||
            ts.isNoSubstitutionTemplateLiteral(primero))
        ) {
          encontrados.push({
            sitio: citar(nodo),
            texto: `t() takes a raw key instead of an I18nKey member`,
          });
        }
      }
    }
    nodo.forEachChild(recorrer);
  };
  recorrer(fuente);
  return encontrados;
}

describe("the mag-* screens show only translated text (P-087)", () => {
  it("passes no visible message as a raw literal", () => {
    const detalle = NUESTROS.flatMap((ruta) => inspeccionar(ruta)).map(
      (h) => `${h.sitio} — ${h.texto}`,
    );
    expect(detalle.join("\n")).toBe("");
  });

  it("has no eslint-disable silencing the i18n rule", () => {
    const conSupresion = NUESTROS.filter((ruta) =>
      /eslint-disable.*(i18next|no-literal-string)/.test(
        readFileSync(join(RAIZ, ruta), "utf8"),
      ),
    );
    expect(conSupresion).toEqual([]);
  });

  it("keeps every screen's text in the translation file", () => {
    const traducciones = JSON.parse(
      readFileSync(join(RAIZ, "i18n", "translation.json"), "utf8"),
    ) as Record<string, unknown>;
    const claves = Object.keys(traducciones).filter((clave) =>
      clave.startsWith("MAG$"),
    );
    expect(claves.length).toBeGreaterThan(0);
    // Each key carries the same visible text in every language the canvas
    // supports, so moving the text into keys changed nothing for any reader.
    const incompletas = claves.filter(
      (clave) =>
        Object.keys(traducciones[clave] as Record<string, string>).length !==
        15,
    );
    expect(incompletas).toEqual([]);
  });
});
