import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MAG_TOKEN_KEY } from "#/routes/mag-api";
import { TranscriptExportModal } from "./transcript-export-modal";

// La exportación no pide nada al runtime vendido: la transcripción la sirve
// NUESTRO servidor (`/api/conversaciones/<id>/transcripcion`) con el Bearer de
// la sesión, igual que `/api/prefs` o `/api/brains`, y el md/zip lo monta esta
// pantalla con su propio exportador.

const displayErrorToast = vi.hoisted(() => vi.fn());
const displaySuccessToast = vi.hoisted(() => vi.fn());

vi.mock("#/utils/custom-toast-handlers", () => ({
  displayErrorToast,
  displaySuccessToast,
}));

vi.mock("#/hooks/use-tracking", () => ({
  useTracking: () => ({ trackConversationExported: vi.fn() }),
}));

// El exportador escribe los textos con `t`: se simula igual que su propio test.
vi.mock("#/i18n", () => ({
  default: {
    exists: () => false,
    language: "en",
    resolvedLanguage: "en",
    t: (key: string, values?: Record<string, string>) => {
      const translations: Record<string, string> = {
        CHAT_INTERFACE$ASSISTANT: "Assistant",
        COMMON$ERROR: "Error",
        TRANSCRIPT_EXPORT$DEFAULT_TITLE: "Conversation transcript",
        TRANSCRIPT_EXPORT$MODEL: "Model",
        TRANSCRIPT_EXPORT$TOOL: "Tool",
        TRANSCRIPT_EXPORT$USER: "User",
      };
      return translations[key] ?? values?.name ?? key;
    },
  },
}));

const CONVERSACION = "abc123";
const RUTA = `/api/conversaciones/${CONVERSACION}/transcripcion`;

// Eventos como los devuelve el servidor: dos mensajes, el del usuario y el del
// agente, tal cual quedaron persistidos en la conversación.
const TRANSCRIPCION = {
  items: [
    {
      id: "a1b2c3d4-0000-0000-0000-000000000001",
      kind: "MessageEvent",
      timestamp: "2026-10-29T10:00:00.000Z",
      source: "user",
      llm_message: {
        role: "user",
        content: [{ type: "text", text: "hola" }],
      },
      activated_skills: [],
      extended_content: [],
    },
    {
      id: "a1b2c3d4-0000-0000-0000-000000000002",
      kind: "MessageEvent",
      timestamp: "2026-10-29T10:00:01.000Z",
      source: "agent",
      llm_message: {
        role: "assistant",
        content: [{ type: "text", text: "listo" }],
      },
      activated_skills: [],
      extended_content: [],
    },
  ],
  next_page_id: null,
};

function json(cuerpo: unknown): Response {
  return new Response(JSON.stringify(cuerpo), {
    status: 200,
    headers: { "Content-Type": "application/json" },
  });
}

describe("TranscriptExportModal", () => {
  const fetchMock = vi.fn();
  const descargas: Blob[] = [];

  beforeEach(() => {
    window.sessionStorage.setItem(MAG_TOKEN_KEY, "tok");
    descargas.length = 0;
    displayErrorToast.mockReset();
    fetchMock.mockReset();
    fetchMock.mockResolvedValue(json(TRANSCRIPCION));
    vi.stubGlobal("fetch", fetchMock);
    // `downloadBlob` necesita un objeto URL que jsdom no crea.
    window.URL.createObjectURL = vi.fn((blob: Blob) => {
      descargas.push(blob);
      return "blob:transcripcion";
    });
    window.URL.revokeObjectURL = vi.fn();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    window.sessionStorage.clear();
    window.localStorage.clear();
  });

  async function exportar(titulo?: string) {
    const user = userEvent.setup();
    render(
      <TranscriptExportModal
        conversationId={CONVERSACION}
        conversationTitle={titulo}
        onClose={vi.fn()}
      />,
    );
    await user.click(screen.getByTestId("confirm-transcript-export"));
  }

  it("pide la transcripción a nuestro servidor, con el Bearer de la sesión", async () => {
    await exportar();

    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    const [ruta, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(ruta).toBe(RUTA);
    expect(init?.headers).toMatchObject({
      "Content-Type": "application/json",
      Authorization: "Bearer tok",
    });
  });

  it("descarga el markdown con los mensajes de la conversación", async () => {
    await exportar("Revisión del fallo");

    await waitFor(() => expect(descargas).toHaveLength(1));
    const texto = await descargas[0].text();
    expect(texto).toContain("Revisión del fallo");
    expect(texto).toContain("hola");
    expect(texto).toContain("listo");
  });

  it("en html descarga el documento con los mismos mensajes", async () => {
    const user = userEvent.setup();
    render(
      <TranscriptExportModal conversationId={CONVERSACION} onClose={vi.fn()} />,
    );
    await user.click(
      screen.getByRole("radio", { name: "TRANSCRIPT_EXPORT$HTML" }),
    );
    await user.click(screen.getByTestId("confirm-transcript-export"));

    await waitFor(() => expect(descargas).toHaveLength(1));
    const texto = await descargas[0].text();
    expect(texto).toContain("<!doctype html>");
    expect(texto).toContain("hola");
    expect(texto).toContain("listo");
  });

  it("si el servidor no da la transcripción, avisa y no descarga nada", async () => {
    fetchMock.mockResolvedValue(
      new Response(
        JSON.stringify({ detail: "conversación abc123 no encontrada" }),
        { status: 404, headers: { "Content-Type": "application/json" } },
      ),
    );

    await exportar();

    await waitFor(() => expect(displayErrorToast).toHaveBeenCalledTimes(1));
    expect(descargas).toHaveLength(0);
  });
});
