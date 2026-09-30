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

// Un fallo de OUR backend: el mensaje es "<estado> en <ruta>", con ": <detail>"
// detrás cuando el servidor explicó el motivo. El estado, el motivo y la espera
// indicada por el servidor (`Retry-After`, en segundos) quedan a mano para
// quien quiera explicarlos.
export class MagError extends Error {
  readonly status: number;

  readonly retryAfter: number | null;

  readonly detail: string;

  constructor(
    status: number,
    ruta: string,
    retryAfter: number | null = null,
    detail = "",
  ) {
    super(
      detail === ""
        ? `${status} en ${ruta}`
        : `${status} en ${ruta}: ${detail}`,
    );
    this.name = "MagError";
    this.status = status;
    this.retryAfter = retryAfter;
    this.detail = detail;
  }
}

// Cuántos errores de una lista de validación se enseñan; de los demás solo se
// dice cuántos son.
const ERRORES_VISIBLES = 3;

// El primer elemento de `loc` dice de dónde viene el campo, no cuál falló.
const ORIGENES_DE_CAMPO = new Set([
  "body",
  "query",
  "path",
  "header",
  "cookie",
]);

// El campo que falló, como lo escribiría quien llama: `["body", "reglas", 0,
// "veredicto"]` es `reglas[0].veredicto`. Vacío si `loc` no dice ninguno.
function campoDeLoc(loc: unknown): string {
  if (!Array.isArray(loc)) return "";
  const lista = loc as unknown[];
  const partes =
    typeof lista[0] === "string" && ORIGENES_DE_CAMPO.has(lista[0])
      ? lista.slice(1)
      : lista;
  return partes.reduce<string>((campo, parte) => {
    if (typeof parte === "number" && Number.isFinite(parte)) {
      return `${campo}[${parte}]`;
    }
    if (typeof parte !== "string" || parte === "") return campo;
    return campo === "" ? parte : `${campo}.${parte}`;
  }, "");
}

// Un error de la lista de validación: «campo: motivo». Solo `loc` y `msg`:
// `input` puede llevar lo que la persona tecleó (la maestra) y `type`, `ctx` y
// `url` son el esquema, no algo que leer.
function errorDeValidacion(entrada: unknown): string {
  if (typeof entrada !== "object" || entrada === null) return "";
  const { loc, msg } = entrada as { loc?: unknown; msg?: unknown };
  const motivo = typeof msg === "string" ? msg.trim() : "";
  if (motivo === "") return "";
  const campo = campoDeLoc(loc);
  return campo === "" ? motivo : `${campo}: ${motivo}`;
}

// La lista de errores que FastAPI da en un 422: los primeros, sin repetir, y
// cuántos quedan. Una lista sin ninguna entrada legible no da texto.
function detalleDeValidacion(lista: unknown[]): string {
  const errores = [...new Set(lista.map((e) => errorDeValidacion(e)))].filter(
    (texto) => texto !== "",
  );
  const visibles = errores.slice(0, ERRORES_VISIBLES).join("; ");
  const restantes = errores.length - ERRORES_VISIBLES;
  return restantes > 0 ? `${visibles}; … y ${restantes} más` : visibles;
}

// El motivo que el servidor manda en `detail`: una cadena (`HTTPException`), la
// lista de errores de validación (un 422 de FastAPI) o, en la puerta de
// ejecución, un objeto `{"error": <código>, "motivo": <texto>, …}`. Cualquier
// otra forma (un JSON sin `detail`) no da un texto que enseñar y queda vacía.
function detalleDeCuerpo(cuerpo: unknown): string {
  if (typeof cuerpo !== "object" || cuerpo === null) return "";
  const detail = (cuerpo as { detail?: unknown }).detail;
  if (typeof detail === "string") return detail.trim();
  if (Array.isArray(detail)) return detalleDeValidacion(detail);
  if (typeof detail !== "object" || detail === null) return "";
  const { error, motivo } = detail as { error?: unknown; motivo?: unknown };
  const codigo =
    typeof error === "string" ? error.replace(/_/g, " ").trim() : "";
  const texto = typeof motivo === "string" ? motivo.trim() : "";
  return codigo !== "" && texto !== ""
    ? `${codigo}: ${texto}`
    : codigo || texto;
}

// Leer el cuerpo de un fallo nunca puede tapar el fallo: si no se lee o no es
// JSON, no hay motivo que añadir.
async function detalleDeRespuesta(respuesta: Response): Promise<string> {
  try {
    return detalleDeCuerpo(JSON.parse(await respuesta.text()));
  } catch {
    return "";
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

// El texto de un fallo para enseñárselo a la persona: la espera si es un 429;
// si no, el mensaje (con el `detail` del servidor, si lo dio) y, cuando ni eso
// hay, `respaldo`.
export function mensajeDeFallo(e: unknown, respaldo: string): string {
  return (
    mensajeDeEspera(e) ??
    (e instanceof Error && e.message !== "" ? e.message : respaldo)
  );
}

// Corre una acción contra el servidor sin dejar un rechazo sin capturar: si
// falla, deja el motivo en `mostrar` (la zona de error de la pantalla). Borra
// el aviso anterior al empezar. Devuelve si salió bien.
export async function intentar(
  accion: () => Promise<unknown>,
  mostrar: (texto: string) => void,
  respaldo: string,
): Promise<boolean> {
  mostrar("");
  try {
    await accion();
    return true;
  } catch (e) {
    mostrar(mensajeDeFallo(e, respaldo));
    return false;
  }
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
      await detalleDeRespuesta(respuesta),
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
