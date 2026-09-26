// MultiAgentG addition (not donor code): shared fetch for OUR backend.

export const MAG_TOKEN_KEY = "mag-brain-token";

export function magToken(): string {
  return window.sessionStorage.getItem(MAG_TOKEN_KEY) ?? "";
}

export function saveMagToken(valor: string): void {
  if (valor) window.sessionStorage.setItem(MAG_TOKEN_KEY, valor);
  else window.sessionStorage.removeItem(MAG_TOKEN_KEY);
}

export async function magLlamada(
  ruta: string,
  init?: RequestInit,
): Promise<unknown> {
  const respuesta = await fetch(ruta, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${magToken()}`,
      ...(init?.headers ?? {}),
    },
  });
  if (!respuesta.ok) {
    throw new Error(`${respuesta.status} en ${ruta}`);
  }
  return respuesta.json() as Promise<unknown>;
}
