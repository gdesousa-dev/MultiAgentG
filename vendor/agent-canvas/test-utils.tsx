// Utilidades de render compartidas por los tests (se importa como
// "test-utils": `baseUrl: "."` de tsconfig.json lo resuelve en la raíz).
import type { ReactElement } from "react";
import { render, type RenderOptions } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

interface RenderWithProvidersOptions extends Omit<RenderOptions, "wrapper"> {
  // Cliente propio cuando el test necesita sembrar o inspeccionar la caché.
  queryClient?: QueryClient;
}

// Monta `ui` bajo un QueryClientProvider sin reintentos: un fallo de red
// simulado falla en el acto en vez de esperar a los reintentos de react-query.
export function renderWithProviders(
  ui: ReactElement,
  { queryClient, ...options }: RenderWithProvidersOptions = {},
) {
  const client =
    queryClient ??
    new QueryClient({
      defaultOptions: {
        queries: { retry: false },
        mutations: { retry: false },
      },
    });

  return {
    queryClient: client,
    ...render(ui, {
      wrapper: ({ children }) => (
        <QueryClientProvider client={client}>{children}</QueryClientProvider>
      ),
      ...options,
    }),
  };
}
