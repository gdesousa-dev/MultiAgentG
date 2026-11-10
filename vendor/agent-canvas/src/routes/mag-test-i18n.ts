// MultiAgentG: the real translations, for the tests of the mag-* screens.
//
// vitest.setup.ts mocks `react-i18next` so that `t(key)` returns the key, which
// is how the vendor's own tests are written. The mag-* screens used to show
// their text as hardcoded Spanish, and their tests still assert those exact
// strings; this helper lets them keep doing it, so nothing else about the
// rendered text changes with the migration to translation keys (P-087).
//
// The MAG$* values carry the same visible text in every language the canvas
// supports, so reading `en` here shows the same string every user sees.

import { translationResources } from "#/i18n/resources";

type Opciones = Record<string, string | number>;

const IDIOMA_DE_PRUEBA = "en";

// The canvas has no other translation namespace.
const traducciones = translationResources[IDIOMA_DE_PRUEBA] ?? {};

function interpolar(texto: string, opciones?: Opciones): string {
  if (opciones === undefined) return texto;
  return texto.replace(/\{\{(\w+)\}\}/g, (completo, nombre: string) =>
    nombre in opciones ? String(opciones[nombre]) : completo,
  );
}

/** `t` for the tests: the same string the screen shows, with interpolations. */
export function tDePrueba(clave: string, opciones?: Opciones): string {
  const texto = traducciones[clave];
  if (texto === undefined) return clave;
  return interpolar(texto, opciones);
}

/** The i18n object the tests hand to the components that ask for it. */
export const i18nDePrueba = {
  language: IDIOMA_DE_PRUEBA,
  exists: (clave: string) => clave in traducciones,
};
