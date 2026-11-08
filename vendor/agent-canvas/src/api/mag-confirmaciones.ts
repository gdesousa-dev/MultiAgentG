// MultiAgentG: the single tray of pending confirmations (P-044).
//
// One list gathers what every surface of the gate asks for —the bash route,
// the MCP servers, the command hooks, the skills commands and the message
// hooks— with the same id, the same single use and the same expiry. The
// interface reads it here and resolves each entry with the same routes an API
// client resolves the 409 it got: there is no second mechanism.

import { magLlamada } from "#/routes/mag-api";

export interface ConfirmacionPendiente {
  id: string;
  /** Which surface asked: bash, mcp, hook, skill, mensaje or cerebro. */
  origen: string;
  /** What is being confirmed, in text: the command or the turn point. */
  operacion: string;
  /** Where it comes from: the command's directory or the conversation. */
  contexto: string;
  /** Stable fingerprint of the approved arguments. */
  huella: string;
  hook?: string;
  comando?: string;
  riesgo?: string;
  modo?: { agente: string; permiso: string };
  motivo?: string;
  /** Seconds left before the pending one expires. */
  caduca_en_s: number;
  confirmar: { metodo: string; ruta: string };
  denegar: { metodo: string; ruta: string };
}

/** Every confirmation still waiting for an answer. */
export async function listarConfirmaciones(): Promise<ConfirmacionPendiente[]> {
  const datos = (await magLlamada("/api/confirmaciones")) as {
    pendientes: ConfirmacionPendiente[];
  };
  return datos.pendientes;
}

/**
 * Approves it: the request that got the 409 goes through once, and once only.
 * The caller has to repeat that request —approving here does not run anything.
 */
export async function aprobarConfirmacion(id: string): Promise<void> {
  await magLlamada(`/api/confirmaciones/${encodeURIComponent(id)}`, {
    method: "POST",
  });
}

/**
 * Denies it: the pending one leaves the tray and nothing is remembered as
 * refused, so the next attempt asks again with a new id.
 */
export async function denegarConfirmacion(id: string): Promise<void> {
  await magLlamada(
    `/api/confirmaciones/${encodeURIComponent(id)}/denegar`,
    { method: "POST" },
  );
}
