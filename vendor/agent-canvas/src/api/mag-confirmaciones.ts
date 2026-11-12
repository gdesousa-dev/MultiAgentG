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
  /** Which surface asked: bash, mcp, hook, skill, mensaje, cerebro or pregunta. */
  origen: string;
  /** What is being confirmed, in text: the command or the turn point. */
  operacion: string;
  /** Where it comes from: the command's directory or the conversation. */
  contexto: string;
  /** Stable fingerprint of the approved arguments. */
  huella: string;
  /**
   * The options of a question of the agent (`pregunta`): with them the tray
   * offers one button per option instead of approve/deny, because that is the
   * only way it can be answered.
   */
  opciones?: string[];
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
  await magLlamada(`/api/confirmaciones/${encodeURIComponent(id)}/denegar`, {
    method: "POST",
  });
}

/**
 * Answers a question of the agent with the chosen option: the same route an
 * approval uses, with the option in the body. It is not an approval —a
 * question is never approved without an option— and the answer of another
 * question answers nothing here.
 */
export async function responderConfirmacion(
  id: string,
  opcion: string,
): Promise<void> {
  await magLlamada(`/api/confirmaciones/${encodeURIComponent(id)}`, {
    method: "POST",
    body: JSON.stringify({ opcion }),
  });
}
