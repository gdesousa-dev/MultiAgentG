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

// Un fallo de OUR backend: el mensaje sigue siendo "<estado> en <ruta>" y el
// estado y la espera indicada por el servidor (`Retry-After`, en segundos)
// quedan a mano para quien quiera explicarlos.
export class MagError extends Error {
  readonly status: number;

  readonly retryAfter: number | null;

  constructor(status: number, ruta: string, retryAfter: number | null = null) {
    super(`${status} en ${ruta}`);
    this.name = "MagError";
    this.status = status;
    this.retryAfter = retryAfter;
  }
}

// `Retry-After` admite segundos o una fecha HTTP; nuestro servidor manda
// segundos enteros y solo esos se interpretan.
function segundosDeEspera(cabecera: string | null): number | null {
  return cabecera !== null && /^\d+$/.test(cabecera.trim())
    ? Number.parseInt(cabecera, 10)
    : null;
}

// El texto para un 429 (demasiados intentos), o null si el fallo es otro.
export function mensajeDeEspera(e: unknown): string | null {
  if (!(e instanceof MagError) || e.status !== 429) return null;
  return e.retryAfter === null
    ? "Demasiados intentos: espera un momento y reintenta."
    : `Demasiados intentos: reintenta en ${e.retryAfter} s.`;
}

// El `kind` con que conectar un cerebro (BRAIN_KINDS del servidor). `local` es
// el que no lleva clave: Ollama o cualquier servidor en esta máquina, siempre
// que no se dé clave. Con clave, el perfil la espera en una variable de
// entorno, que es lo que hace `openai_compatible`.
export function tipoDeCerebro(
  nombre: string,
  baseUrl: string,
  clave: string,
): "local" | "openai_compatible" {
  if (clave !== "") return "openai_compatible";
  return nombre.trim().toLowerCase() === "ollama" || esDireccionLocal(baseUrl)
    ? "local"
    : "openai_compatible";
}

function esDireccionLocal(baseUrl: string): boolean {
  const url = baseUrl.trim();
  if (url === "") return false;
  try {
    const { hostname } = new URL(
      /^[a-z][a-z0-9+.-]*:\/\//i.test(url) ? url : `http://${url}`,
    );
    return (
      hostname === "localhost" ||
      hostname === "[::1]" ||
      hostname === "0.0.0.0" ||
      /^127(\.\d{1,3}){3}$/.test(hostname)
    );
  } catch {
    return false;
  }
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
    throw new MagError(
      respuesta.status,
      ruta,
      segundosDeEspera(respuesta.headers.get("Retry-After")),
    );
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
