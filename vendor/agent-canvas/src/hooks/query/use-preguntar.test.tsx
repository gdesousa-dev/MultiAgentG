// MultiAgentG: lo que la interfaz necesita para funcionar con el modo por
// defecto del servidor, `preguntar` (P-044).
//
// Con `preguntar` la puerta de ejecución no deja pasar un comando sin que
// alguien lo confirme, así que todo lo que la interfaz lanza sola tiene que ser
// de dos clases: una sonda de solo lectura (el servidor las reconoce por texto
// exacto y las deja pasar) o un agente que no puede cambiar nada (el
// planificador). Este test fija esos dos contratos del lado del canvas: si el
// listado de ficheros cambia su comando, o si el planificador recibe una
// herramienta que escriba, la interfaz se quedaría esperando una confirmación
// que no tiene dónde resolverse —y aquí falla antes de que eso pase.
import { renderHook, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  setActiveSelection,
  setRegisteredBackends,
} from "#/api/backend-registry/active-store";
import type { Backend } from "#/api/backend-registry/types";
import { ActiveBackendProvider } from "#/contexts/active-backend-context";
import { NavigationProvider } from "#/context/navigation-context";
import AgentServerRuntimeService from "#/api/runtime-service/agent-server-runtime-service";
import { useWorkspaceFiles } from "./use-workspace-files";
import {
  buildStartPlanningConversationRequest,
} from "#/api/agent-server-adapter";
import { PLANNING_FILE_EDITOR_TOOL_NAME } from "#/utils/plan-file";

vi.mock("#/api/runtime-service/agent-server-runtime-service", () => ({
  default: { executeCommand: vi.fn() },
}));

// Lo que el servidor deja pasar con `preguntar` sin pedir confirmación
// (`domain/commands/sondas.py`, que `tests/multiagentg/test_sondas_ui.py` lee de
// este mismo fichero fuente).
const LISTADO_DE_FICHEROS =
  "find . \\( -name '.git' -prune -o -name 'node_modules' -prune -o -name '.venv' -prune -o -name 'venv' -prune -o -name '__pycache__' -prune -o -name 'dist' -prune -o -name 'build' -prune -o -name '.next' -prune -o -name '.cache' -prune -o -name '.pytest_cache' -prune -o -name '.mypy_cache' -prune -o -name '.turbo' -prune -o -name '.parcel-cache' -prune -o -name 'target' -prune \\) -o -type f -print 2>/dev/null | sort | head -n 2000";

// Las herramientas con las que un agente no puede cambiar nada fuera del plan:
// la puerta no les pide confirmación ni con `preguntar`.
const SIN_EFECTOS = [
  "finish",
  "think",
  "glob",
  "grep",
  PLANNING_FILE_EDITOR_TOOL_NAME,
  "task_tracker",
];

const CONVERSACION = "conv-1";
const TRABAJO = "D:/trabajo";

const localBackend: Backend = {
  id: "test-local",
  name: "Test Local",
  host: "http://127.0.0.1:8001",
  apiKey: "test-key",
  kind: "local",
};

function envoltorio({ children }: { children: ReactNode }) {
  const cliente = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return (
    <QueryClientProvider client={cliente}>
      <ActiveBackendProvider>
        <NavigationProvider
          value={{
            currentPath: `/conversations/${CONVERSACION}`,
            conversationId: CONVERSACION,
            isNavigating: false,
            navigate: () => {},
          }}
        >
          {children}
        </NavigationProvider>
      </ActiveBackendProvider>
    </QueryClientProvider>
  );
}

describe("la interfaz con el servidor en preguntar", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    setRegisteredBackends([localBackend]);
    setActiveSelection({ backendId: localBackend.id });
  });

  it("el árbol de ficheros manda la sonda que la puerta deja pasar", async () => {
    const cliente = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    // La conversación activa, tal como la devuelve el servidor: en marcha y con
    // su directorio de trabajo, que es lo que activa la consulta.
    cliente.setQueryData(
      ["user", "conversation", CONVERSACION, localBackend.id, null],
      {
        id: CONVERSACION,
        conversation_url: localBackend.host,
        session_api_key: "clave",
        execution_status: "running",
        workspace: { working_dir: TRABAJO },
      },
    );
    vi.mocked(AgentServerRuntimeService.executeCommand).mockResolvedValue({
      exit_code: 0,
      stdout: "src/index.ts\nREADME.md\n",
      stderr: "",
    });

    const { result } = renderHook(() => useWorkspaceFiles(), {
      wrapper: ({ children }) => (
        <QueryClientProvider client={cliente}>
          <ActiveBackendProvider>
            <NavigationProvider
              value={{
                currentPath: `/conversations/${CONVERSACION}`,
                conversationId: CONVERSACION,
                isNavigating: false,
                navigate: () => {},
              }}
            >
              {children}
            </NavigationProvider>
          </ActiveBackendProvider>
        </QueryClientProvider>
      ),
    });

    await waitFor(() =>
      expect(AgentServerRuntimeService.executeCommand).toHaveBeenCalledTimes(1),
    );
    const llamada = vi.mocked(AgentServerRuntimeService.executeCommand).mock
      .calls[0];
    // El comando es el que la puerta reconoce: ni un carácter de más.
    expect(llamada[2]).toBe(LISTADO_DE_FICHEROS);
    expect(llamada[3]).toBe(TRABAJO);
    await waitFor(() => expect(result.current.data).toHaveLength(2));
    expect(result.current.data).toEqual(["src/index.ts", "README.md"]);
  });

  it("el planificador no lleva ninguna herramienta que cambie algo", () => {
    const payload = buildStartPlanningConversationRequest({
      encryptedAgentSettings: {
        agent_kind: "openhands",
        llm: { model: "openhands/falso" },
      },
      workingDir: TRABAJO,
      parentConversationId: CONVERSACION,
    });

    const herramientas = (
      (payload.agent as { tools?: Array<{ name: string }> }).tools ?? []
    ).map((tool) => tool.name);
    // Ninguna de fuera de la lista: con `terminal` o `file_editor` la puerta le
    // pediría confirmar cada acción y el planificador se quedaría colgado.
    expect(herramientas.every((nombre) => SIN_EFECTOS.includes(nombre))).toBe(
      true,
    );
    expect(herramientas).toContain(PLANNING_FILE_EDITOR_TOOL_NAME);
    // Y su conversación nace sin pedir confirmación, que es lo que la puerta
    // respeta para un agente que no puede cambiar nada.
    expect(payload.confirmation_policy).toEqual({ kind: "NeverConfirm" });
  });
});
