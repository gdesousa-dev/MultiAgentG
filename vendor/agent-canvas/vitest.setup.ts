// Preparación común de la suite del canvas (vite.config.ts → test.setupFiles).
// Se ejecuta antes de cada fichero de test, dentro de jsdom.
import "@testing-library/jest-dom/vitest";
import { afterAll, afterEach, beforeAll, beforeEach, vi } from "vitest";
import { cleanup } from "@testing-library/react";
import { server } from "#/mocks/node";

// Con esta clave el registro de backends siembra el backend local por defecto
// (sin ella queda vacío y toda llamada al servidor lanza NoBackendAvailableError).
// Se fija antes de que se importe ningún módulo porque se lee al cargarlo, y se
// repone en cada test porque algunos llaman a `vi.unstubAllEnvs()`.
const CLAVE_DE_SESION = vi.hoisted(() => {
  const clave = "test-session-key";
  vi.stubEnv("VITE_SESSION_API_KEY", clave);
  return clave;
});
beforeEach(() => {
  vi.stubEnv("VITE_SESSION_API_KEY", CLAVE_DE_SESION);
});

// Los tests comprueban textos de interfaz por su clave de traducción, sin
// cargar los ficheros de idioma: `t` devuelve la clave tal cual. Los tests que
// necesitan otra cosa vuelven a simular `react-i18next` por su cuenta.
vi.mock("react-i18next", async (importOriginal) => ({
  ...(await importOriginal<typeof import("react-i18next")>()),
  useTranslation: () => ({
    t: (key: string) => key,
    i18n: { language: "en", exists: () => false },
  }),
}));

// Devuelve cada store de zustand a su estado inicial entre tests.
vi.mock("zustand");

// Las peticiones HTTP del canvas las responde MSW con los manejadores de
// `src/mocks`; lo que no tenga manejador sale tal cual.
beforeAll(() => {
  server.listen({ onUnhandledRequest: "bypass" });
});

afterEach(() => {
  server.resetHandlers();
  // Con `globals` desactivado, testing-library no se limpia sola.
  cleanup();
});

afterAll(() => {
  server.close();
});
