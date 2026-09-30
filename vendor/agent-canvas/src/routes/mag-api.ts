// MultiAgentG addition (not donor code): shared fetch for OUR backend.

export const MAG_TOKEN_KEY = "mag-brain-token";

export function magToken(): string {
  return window.sessionStorage.getItem(MAG_TOKEN_KEY) ?? "";
}

export function borrador(clave: string, valor?: string): string {
  const k = `mag-borrador-${clave}`;
  if (valor !== undefined) {
    if (valor) window.localStorage.setItem(k, valor);
    else window.localStorage.removeItem(k);
    return valor;
  }
  return window.localStorage.getItem(k) ?? "";
}

export function saveMagToken(valor: string): void {
  if (valor) window.sessionStorage.setItem(MAG_TOKEN_KEY, valor);
  else window.sessionStorage.removeItem(MAG_TOKEN_KEY);
}

async function magPeticion(
  ruta: string,
  init?: RequestInit,
): Promise<Response> {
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
  return respuesta;
}

export async function magLlamada(
  ruta: string,
  init?: RequestInit,
): Promise<unknown> {
  return (await magPeticion(ruta, init)).json() as Promise<unknown>;
}

// Para las rutas que devuelven un fichero (p. ej. el zip de diagnóstico).
export async function magDescarga(
  ruta: string,
  init?: RequestInit,
): Promise<Blob> {
  return (await magPeticion(ruta, init)).blob();
}
