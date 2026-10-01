// MultiAgentG: unified Preferences shell.
// A sidebar of sections; entries reuse existing canvas pages by link and
// embed OUR pages (brains, hooks, projects, appearance) inline.
import React from "react";
import { Link } from "react-router";
import { Button, Input, Switch } from "@heroui/react";
import MagBrains from "./mag-brains";
import {
  AVAILABLE_COLOR_THEMES,
  applyColorTheme,
  persistColorTheme,
  readPersistedColorTheme,
  type ColorThemeKey,
} from "#/themes/color-themes";
import {
  magDescarga,
  magLlamada,
  mensajeDeFallo,
  intentar,
  borrador,
  magToken,
  saveMagToken,
} from "./mag-api";

type Seccion =
  | "general"
  | "appearance"
  | "providers"
  | "models"
  | "extensions"
  | "hooks"
  | "projects"
  | "shortcuts"
  | "modos"
  | "permisos"
  | "investigar"
  | "login"
  | "github"
  | "comandos"
  | "deshacer"
  | "server"
  | "about";

const ENTRADAS: { id: Seccion; titulo: string }[] = [
  { id: "general", titulo: "Preferences" },
  { id: "appearance", titulo: "Appearance" },
  { id: "providers", titulo: "Providers" },
  { id: "models", titulo: "Models" },
  { id: "extensions", titulo: "Extensions" },
  { id: "hooks", titulo: "Hooks" },
  { id: "projects", titulo: "Projects" },
  { id: "shortcuts", titulo: "Shortcuts" },
  { id: "modos", titulo: "Modos" },
  { id: "permisos", titulo: "Permisos" },
  { id: "investigar", titulo: "Investigar" },
  { id: "login", titulo: "Login" },
  { id: "github", titulo: "GitHub" },
  { id: "comandos", titulo: "Comandos" },
  { id: "deshacer", titulo: "Deshacer" },
  { id: "server", titulo: "Server" },
  { id: "about", titulo: "About" },
];

interface Prefs {
  appearance: { theme: string };
  general: Record<string, string | boolean>;
  notifications: { enabled: boolean };
  shortcuts: Record<string, string>;
}

interface HookFila {
  name: string;
  mode: string;
}

// Qué hace cada hook de verdad. Solo `pre_tool` se aplica (ruta bash y acciones
// del agente); los otros tres se guardan pero nada los consulta todavía.
const DESCRIPCION_HOOK: Record<string, string> = {
  pre_tool:
    "Antes de ejecutar un comando o una acción del agente. allow: pasa · deny: lo bloquea · ask: pide confirmación",
};
const DESCRIPCION_HOOK_SIN_EFECTO =
  "Se guarda, pero todavía no se aplica: no cambia nada al ejecutar";

interface Proyecto {
  name: string;
  path: string;
}

interface Worktree {
  path: string;
  branch: string;
}

interface Modos {
  agent: string;
  permission: string;
  puede_ejecutar?: boolean;
  politica_vendor?: string;
}

interface ReglaPermiso {
  herramienta: string;
  patron: string;
  veredicto: string;
}

interface Hallazgo {
  titulo: string;
  url: string;
  resumen: string;
}

interface Tema {
  name: string;
  origen: string;
  vars: Record<string, string>;
}

function Fila({
  titulo,
  descripcion,
  control,
}: {
  titulo: string;
  descripcion: string;
  control: React.ReactNode;
}) {
  return (
    <div className="flex items-center justify-between border-b py-3">
      <div>
        <div className="font-medium">{titulo}</div>
        <div className="text-sm opacity-60">{descripcion}</div>
      </div>
      {control}
    </div>
  );
}

export default function MagPreferences() {
  const [token, setToken] = React.useState(magToken);
  const [seccion, setSeccion] = React.useState<Seccion>("general");
  const [prefs, setPrefs] = React.useState<Prefs | null>(null);
  const [hooks, setHooks] = React.useState<HookFila[]>([]);
  const [proyectos, setProyectos] = React.useState<Proyecto[]>([]);
  const [worktrees, setWorktrees] = React.useState<Worktree[]>([]);
  const [servidor, setServidor] = React.useState<Record<string, unknown>>({});
  const [busqueda, setBusqueda] = React.useState("");
  const [nuevoProyecto, setNuevoProyecto] = React.useState({ name: "", path: "" });
  const [nuevoWt, setNuevoWt] = React.useState({ project: "", branch: "" });
  const [modos, setModos] = React.useState<Modos | null>(null);
  const [reglas, setReglas] = React.useState<ReglaPermiso[]>([]);
  const [nuevaRegla, setNuevaRegla] = React.useState({
    herramienta: "bash",
    patron: "",
    veredicto: "ask",
  });
  const [consulta, setConsulta] = React.useState(() => borrador("investigar-q"));
  const [hallazgos, setHallazgos] = React.useState<Hallazgo[]>([]);
  const [temas, setTemas] = React.useState<Tema[]>([]);
  const [actualizacion, setActualizacion] = React.useState("");
  const [colaLogs, setColaLogs] = React.useState("");
  const [boveda, setBoveda] = React.useState({ existe: false, desbloqueada: false });
  const [maestra, setMaestra] = React.useState("");
  // Aparte de `errores`: la bóveda enseña el suyo dentro de Login, junto a su
  // estado, y el desbloqueo fallido recarga la pantalla.
  const [errorBoveda, setErrorBoveda] = React.useState("");
  const [ghStatus, setGhStatus] = React.useState("");
  const [ghCid, setGhCid] = React.useState("");
  const [ghPaso, setGhPaso] = React.useState<Record<string, string>>({});
  const [listaComandos, setListaComandos] = React.useState<string[]>([]);
  const [proyectoUndo, setProyectoUndo] = React.useState("");
  const [mensajeUndo, setMensajeUndo] = React.useState("");
  const [instants, setInstants] = React.useState<{ ref: string; mensaje: string }[]>(
    [],
  );
  // El fallo de cargar la pantalla no es de ninguna sección: sin esos datos no
  // hay nada que enseñar, así que se ve en todas hasta que una carga salga bien.
  const [errorCarga, setErrorCarga] = React.useState("");
  // El fallo de una acción es de la sección donde se hizo y solo se ve en ella.
  const [errores, setErrores] = React.useState<
    Partial<Record<Seccion, string>>
  >({});
  // Lo tecleado en un atajo y aún sin resolver; sin entrada, el campo enseña el
  // atajo que tiene el servidor.
  const [atajos, setAtajos] = React.useState<Record<string, string>>({});

  const recargar = React.useCallback(async () => {
    if (!magToken()) return;
    try {
      setErrorCarga("");
      const p = (await magLlamada("/api/prefs")) as Prefs;
      setPrefs(p);
      aplicarTema(p.appearance.theme);
      const h = (await magLlamada("/api/hooks")) as { hooks: HookFila[] };
      setHooks(h.hooks);
      const pr = (await magLlamada("/api/projects")) as { projects: Proyecto[] };
      setProyectos(pr.projects);
      const md = (await magLlamada("/api/modos")) as Modos;
      setModos(md);
      const pm = (await magLlamada("/api/permisos")) as { reglas: ReglaPermiso[] };
      setReglas(pm.reglas);
      const s = (await magLlamada("/api/server_info")) as Record<string, unknown>;
      setServidor(s);
      try {
        const l = (await magLlamada("/api/logs")) as { tail: string };
        setColaLogs(l.tail);
      } catch {
        setColaLogs("");
      }
      try {
        const b = (await magLlamada("/api/boveda")) as {
          existe: boolean;
          desbloqueada: boolean;
        };
        setBoveda(b);
      } catch {
        setBoveda({ existe: false, desbloqueada: false });
      }
      const t = (await magLlamada("/api/themes")) as { themes: Tema[] };
      setTemas(t.themes);
      try {
        const a = (await magLlamada("/api/actualizaciones")) as {
          hay_nueva: boolean;
          remota: string | null;
          estado: string;
        };
        setActualizacion(
          a.estado === "ok"
            ? a.hay_nueva
              ? `Hay nueva versión: ${a.remota}`
              : "Estás al día."
            : "Sin conexión para comprobar.",
        );
      } catch {
        setActualizacion("Sin conexión para comprobar.");
      }
    } catch (e) {
      setErrorCarga(mensajeDeFallo(e, "fallo al cargar"));
    }
  }, [token]);

  React.useEffect(() => {
    void recargar();
  }, [recargar]);

  // Cada manejador se crea con la sección que se ve al pulsar: un fallo que
  // llega cuando la persona ya cambió de sección se queda en la suya.
  const mostrarError = (texto: string) =>
    setErrores((previos) => ({ ...previos, [seccion]: texto }));

  const aplicarTema = (tema: string) => {
    if (tema === "auto") {
      const oscuro = window.matchMedia("(prefers-color-scheme: dark)").matches;
      const clave: ColorThemeKey = oscuro ? "openhands-neutral" : "mag-claro";
      applyColorTheme(clave);
      persistColorTheme(clave);
    } else if (tema === "light") {
      applyColorTheme("mag-claro");
      persistColorTheme("mag-claro");
    }
  };

  const guardarPrefs = (parche: object) =>
    intentar(
      async () => {
        const p = (await magLlamada("/api/prefs", {
          method: "PUT",
          body: JSON.stringify(parche),
        })) as Prefs;
        setPrefs(p);
        aplicarTema(p.appearance.theme);
      },
      mostrarError,
      "fallo al guardar las preferencias",
    );

  // Lo tecleado deja de mandar en el campo cuando el servidor ya contestó, sea
  // que guardó el atajo (el campo pasa a enseñar el suyo), lo rechazó (el campo
  // vuelve al que tenía) o no había nada que guardar. Si entretanto se siguió
  // tecleando, eso sí se conserva.
  const soltarAtajo = (accion: string, tecleado: string) =>
    setAtajos((previos) => {
      if (previos[accion] !== tecleado) return previos;
      const resto = { ...previos };
      delete resto[accion];
      return resto;
    });

  const aplicarTemaJson = (tema: Tema) => {
    let etiqueta = document.getElementById("mag-tema-json");
    if (!etiqueta) {
      etiqueta = document.createElement("style");
      etiqueta.id = "mag-tema-json";
      document.head.appendChild(etiqueta);
    }
    const reglas = Object.entries(tema.vars)
      .map(([k, v]) => `${k}: ${v};`)
      .join("\n");
    etiqueta.textContent = `:root {\n${reglas}\n}`;
  };

  const verWorktrees = (proyecto: string) =>
    intentar(
      async () => {
        const w = (await magLlamada(
          `/api/worktrees?project=${encodeURIComponent(proyecto)}`,
        )) as { worktrees: Worktree[] };
        setWorktrees(w.worktrees);
      },
      mostrarError,
      "fallo al listar los worktrees",
    );

  if (!token) {
    return (
      <div className="flex flex-col gap-4 p-6 max-w-md">
        <h1 className="text-xl font-semibold">Preferences</h1>
        <p className="text-sm opacity-70">
          Pega el token de <code>mag server</code> (solo esta pestaña).
        </p>
        <Input
          type="password"
          placeholder="token mag"
          onChange={(e) => {
            saveMagToken(e.target.value);
            setToken(e.target.value);
          }}
        />
      </div>
    );
  }

  const errorSeccion = errores[seccion] ?? "";
  const texto = busqueda.toLowerCase();
  const entradas = ENTRADAS.filter((e) =>
    e.titulo.toLowerCase().includes(texto),
  );

  return (
    <div className="flex gap-6 p-6">
      <div className="w-56 shrink-0">
        <Link to="/" className="text-sm underline">
          ← Back to app
        </Link>
        <Input
          placeholder="Search"
          value={busqueda}
          onChange={(e) => setBusqueda(e.target.value)}
          className="mt-4"
        />
        <div className="mt-2 flex flex-col">
          {entradas.map((e) => (
            <button
              key={e.id}
              type="button"
              onClick={() => setSeccion(e.id)}
              className={`rounded px-3 py-2 text-left text-sm ${
                seccion === e.id ? "bg-default-200 font-medium" : ""
              }`}
            >
              {e.titulo}
            </button>
          ))}
        </div>
      </div>
      <div className="max-w-2xl flex-1">
        {errorCarga !== "" && (
          <p
            role="alert"
            data-testid="mag-error-carga"
            className="text-sm text-danger"
          >
            {errorCarga}
          </p>
        )}
        {errorSeccion !== "" && (
          <p
            role="alert"
            data-testid="mag-error"
            className="text-sm text-danger"
          >
            {errorSeccion}
          </p>
        )}
        {seccion === "general" && prefs && (
          <>
            <h1 className="text-xl font-semibold">Preferences</h1>
            <Fila
              titulo="Auto-accept permissions"
              descripcion="Permission requests will be automatically approved"
              control={
                <Switch
                  size="sm"
                  isSelected={Boolean(prefs.general.auto_accept)}
                  onValueChange={(v) =>
                    void guardarPrefs({ general: { auto_accept: v } })
                  }
                />
              }
            />
            <Fila
              titulo="Wrap lines"
              descripcion="Wrap long lines instead of scrolling horizontally"
              control={
                <Switch
                  size="sm"
                  isSelected={Boolean(prefs.general.wrap_lines)}
                  onValueChange={(v) =>
                    void guardarPrefs({ general: { wrap_lines: v } })
                  }
                />
              }
            />
            <Fila
              titulo="Notifications"
              descripcion="Surface server notices in the UI"
              control={
                <Switch
                  size="sm"
                  isSelected={Boolean(prefs.notifications.enabled)}
                  onValueChange={(v) =>
                    void guardarPrefs({ notifications: { enabled: v } })
                  }
                />
              }
            />
          </>
        )}
        {seccion === "appearance" && prefs && (
          <>
            <h1 className="text-xl font-semibold">Appearance</h1>
            <Fila
              titulo="Theme"
              descripcion="Dark, light, or system"
              control={
                <select
                  value={prefs.appearance.theme}
                  onChange={(e) =>
                    void guardarPrefs({
                      appearance: { theme: e.target.value },
                    })
                  }
                >
                  <option value="dark">Dark</option>
                  <option value="light">Light</option>
                  <option value="auto">Auto</option>
                </select>
              }
            />
            <p className="mt-4 text-sm opacity-70">Palettes</p>
            <p className="text-xs opacity-50">Custom (JSON de usuario/proyecto)</p>
            {temas
              .filter((t) => t.origen !== "built-in")
              .map((t) => (
                <div key={t.name} className="flex items-center justify-between py-1">
                  <span className="text-sm">
                    {t.name} ({t.origen})
                  </span>
                  <Button size="sm" variant="flat" onPress={() => aplicarTemaJson(t)}>
                    Apply
                  </Button>
                </div>
              ))}
            {AVAILABLE_COLOR_THEMES.map((t) => (
              <div key={t.key} className="flex items-center justify-between py-1">
                <span className="text-sm">{t.label}</span>
                <Button
                  size="sm"
                  variant="flat"
                  onPress={() => {
                    applyColorTheme(t.key);
                    persistColorTheme(t.key);
                  }}
                >
                  Apply
                </Button>
              </div>
            ))}
          </>
        )}
        {(seccion === "providers" || seccion === "models") && <MagBrains />}
        {seccion === "extensions" && (
          <>
            <h1 className="text-xl font-semibold">Extensions</h1>
            <p className="text-sm opacity-70">
              <Link to="/apps" className="underline">
                Extension hub
              </Link>{" "}
              · <Link to="/mcp" className="underline">MCP</Link> ·{" "}
              <Link to="/skills" className="underline">
                Skills
              </Link>{" "}
              · <Link to="/plugins" className="underline">Plugins</Link>
            </p>
          </>
        )}
        {seccion === "hooks" && (
          <>
            <h1 className="text-xl font-semibold">Hooks</h1>
            {hooks.map((h) => (
              <Fila
                key={h.name}
                titulo={h.name}
                descripcion={
                  DESCRIPCION_HOOK[h.name] ?? DESCRIPCION_HOOK_SIN_EFECTO
                }
                control={
                  <select
                    value={h.mode}
                    onChange={(e) => {
                      const modo = e.target.value;
                      void intentar(
                        async () => {
                          await magLlamada(`/api/hooks/${h.name}`, {
                            method: "PATCH",
                            body: JSON.stringify({ mode: modo }),
                          });
                          await recargar();
                        },
                        mostrarError,
                        "fallo al cambiar el modo del hook",
                      );
                    }}
                  >
                    <option value="allow">allow</option>
                    <option value="deny">deny</option>
                    <option value="ask">ask</option>
                  </select>
                }
              />
            ))}
          </>
        )}
        {seccion === "projects" && (
          <>
            <h1 className="text-xl font-semibold">Projects</h1>
            {proyectos.map((p) => (
              <div key={p.name} className="border-b py-2">
                <strong className="text-sm">{p.name}</strong>
                <div className="text-xs opacity-60">{p.path}</div>
                <button
                  type="button"
                  className="text-xs underline"
                  onClick={() => void verWorktrees(p.name)}
                >
                  Worktrees
                </button>
              </div>
            ))}
            {worktrees.map((w) => (
              <div key={w.path} className="text-xs opacity-70">
                {w.branch} → {w.path}
              </div>
            ))}
            <div className="mt-4 flex gap-2">
              <Input
                placeholder="nombre"
                value={nuevoProyecto.name}
                onChange={(e) =>
                  setNuevoProyecto({ ...nuevoProyecto, name: e.target.value })
                }
              />
              <Input
                placeholder="ruta local"
                value={nuevoProyecto.path}
                onChange={(e) =>
                  setNuevoProyecto({ ...nuevoProyecto, path: e.target.value })
                }
              />
              <Button
                onPress={() =>
                  void intentar(
                    async () => {
                      await magLlamada("/api/projects", {
                        method: "POST",
                        body: JSON.stringify(nuevoProyecto),
                      });
                      setNuevoProyecto({ name: "", path: "" });
                      await recargar();
                    },
                    mostrarError,
                    "fallo al añadir el proyecto",
                  )
                }
              >
                Add
              </Button>
            </div>
            <div className="mt-2 flex gap-2">
              <Input
                placeholder="proyecto"
                value={nuevoWt.project}
                onChange={(e) =>
                  setNuevoWt({ ...nuevoWt, project: e.target.value })
                }
              />
              <Input
                placeholder="rama worktree"
                value={nuevoWt.branch}
                onChange={(e) =>
                  setNuevoWt({ ...nuevoWt, branch: e.target.value })
                }
              />
              <Button
                onPress={() =>
                  void intentar(
                    async () => {
                      await magLlamada("/api/worktrees", {
                        method: "POST",
                        body: JSON.stringify(nuevoWt),
                      });
                      setNuevoWt({ project: "", branch: "" });
                      await recargar();
                    },
                    mostrarError,
                    "fallo al crear el worktree",
                  )
                }
              >
                Create
              </Button>
            </div>
          </>
        )}
        {seccion === "server" && (
          <>
            <h1 className="text-xl font-semibold">Server</h1>
            <pre className="text-xs opacity-70">
              {JSON.stringify(servidor, null, 2)}
            </pre>
            <h2 className="mt-4 text-sm font-semibold">Logs</h2>
            <pre className="max-h-64 overflow-auto text-xs opacity-70">
              {colaLogs || "(sin arranques registrados)"}
            </pre>
            <button
              type="button"
              className="text-xs underline"
              onClick={() =>
                void (async () => {
                  if (!magToken()) {
                    mostrarError("pega el token mag primero (sección Login).");
                    return;
                  }
                  let zip: Blob;
                  try {
                    zip = await magDescarga("/api/diagnostico");
                  } catch (e) {
                    mostrarError(`diagnóstico: ${mensajeDeFallo(e, "fallo")}`);
                    return;
                  }
                  const url = URL.createObjectURL(zip);
                  const a = document.createElement("a");
                  a.href = url;
                  a.download = "mag-diagnostico.zip";
                  a.click();
                  URL.revokeObjectURL(url);
                })()
              }
            >
              Descargar diagnóstico (zip)
            </button>
          </>
        )}
        {seccion === "deshacer" && (
          <>
            <h1 className="text-xl font-semibold">Deshacer</h1>
            <p className="text-sm opacity-70">
              Instantáneas git del proyecto. Restaurar vuelve al estado exacto.
            </p>
            <div className="mt-2 flex gap-2">
              <Input
                placeholder="proyecto"
                value={proyectoUndo}
                onChange={(e) => setProyectoUndo(e.target.value)}
              />
              <Input
                placeholder="mensaje foto"
                value={mensajeUndo}
                onChange={(e) => setMensajeUndo(e.target.value)}
              />
              <Button
                onPress={() =>
                  void intentar(
                    async () => {
                      await magLlamada("/api/deshacer/foto", {
                        method: "POST",
                        body: JSON.stringify({
                          project: proyectoUndo,
                          mensaje: mensajeUndo || "turno",
                        }),
                      });
                      const l = (await magLlamada(
                        `/api/deshacer?project=${encodeURIComponent(proyectoUndo)}`,
                      )) as {
                        instantaneas: { ref: string; mensaje: string }[];
                      };
                      setInstants(l.instantaneas);
                    },
                    mostrarError,
                    "fallo al hacer la foto",
                  )
                }
              >
                Foto
              </Button>
              <Button
                variant="flat"
                onPress={() =>
                  void intentar(
                    async () => {
                      const l = (await magLlamada(
                        `/api/deshacer?project=${encodeURIComponent(proyectoUndo)}`,
                      )) as {
                        instantaneas: { ref: string; mensaje: string }[];
                      };
                      setInstants(l.instantaneas);
                    },
                    mostrarError,
                    "fallo al listar las instantáneas",
                  )
                }
              >
                Listar
              </Button>
            </div>
            {instants.map((ins) => (
              <div key={ins.ref} className="flex items-center justify-between border-b py-1">
                <span className="font-mono text-xs">
                  {ins.ref} {ins.mensaje}
                </span>
                <button
                  type="button"
                  className="text-xs underline"
                  onClick={() =>
                    void intentar(
                      async () => {
                        await magLlamada("/api/deshacer/volver", {
                          method: "POST",
                          body: JSON.stringify({
                            project: proyectoUndo,
                            ref: ins.ref,
                          }),
                        });
                        const l = (await magLlamada(
                          `/api/deshacer?project=${encodeURIComponent(proyectoUndo)}`,
                        )) as {
                          instantaneas: { ref: string; mensaje: string }[];
                        };
                        setInstants(l.instantaneas);
                      },
                      mostrarError,
                      "fallo al restaurar la instantánea",
                    )
                  }
                >
                  Restaurar
                </button>
              </div>
            ))}
          </>
        )}
        {seccion === "login" && (
          <>
            <h1 className="text-xl font-semibold">Login</h1>
            <p className="text-sm opacity-70">
              {boveda.existe
                ? boveda.desbloqueada
                  ? "Bóveda desbloqueada."
                  : "Bóveda creada: pega tu maestra."
                : "Sin bóveda: crea tu maestra (mínimo 8 caracteres)."}
            </p>
            {errorBoveda !== "" && (
              <p
                role="alert"
                data-testid="mag-boveda-error"
                className="mt-2 text-sm text-danger"
              >
                {errorBoveda}
              </p>
            )}
            <div className="mt-2 flex gap-2">
              <Input
                type="password"
                placeholder="maestra"
                value={maestra}
                onChange={(e) => setMaestra(e.target.value)}
              />
              {!boveda.existe && (
                <Button
                  onPress={() =>
                    void intentar(
                      async () => {
                        await magLlamada("/api/boveda/crear", {
                          method: "POST",
                          body: JSON.stringify({ clave: maestra }),
                        });
                        setMaestra("");
                        await recargar();
                      },
                      setErrorBoveda,
                      "fallo al crear la bóveda",
                    )
                  }
                >
                  Crear
                </Button>
              )}
              {boveda.existe && !boveda.desbloqueada && (
                <Button
                  onPress={() =>
                    void (async () => {
                      await intentar(
                        async () => {
                          await magLlamada("/api/boveda/desbloquear", {
                            method: "POST",
                            body: JSON.stringify({ clave: maestra }),
                          });
                          setMaestra("");
                        },
                        setErrorBoveda,
                        "maestra incorrecta",
                      );
                      await recargar();
                    })()
                  }
                >
                  Desbloquear
                </Button>
              )}
              {boveda.desbloqueada && (
                <Button
                  onPress={() =>
                    void intentar(
                      async () => {
                        await magLlamada("/api/boveda/bloquear", {
                          method: "POST",
                        });
                        await recargar();
                      },
                      setErrorBoveda,
                      "fallo al bloquear la bóveda",
                    )
                  }
                >
                  Bloquear
                </Button>
              )}
            </div>
          </>
        )}
        {seccion === "github" && (
          <>
            <h1 className="text-xl font-semibold">GitHub</h1>
            <p className="text-sm opacity-70">
              Sin backend: autoriza en github.com y el token queda en tu bóveda.
            </p>
            <div className="mt-2 flex gap-2">
              <Input
                placeholder="client_id (OAuth App) o vacío si hay env"
                value={ghCid}
                onChange={(e) => setGhCid(e.target.value)}
              />
              <Button
                onPress={() =>
                  void intentar(
                    async () => {
                      const p = (await magLlamada("/api/github/iniciar", {
                        method: "POST",
                        body: JSON.stringify({ client_id: ghCid }),
                      })) as Record<string, string>;
                      setGhPaso(p);
                      setGhStatus(
                        `Abre ${p.verification_uri} y mete ${p.user_code}`,
                      );
                    },
                    mostrarError,
                    "fallo al iniciar la autorización de GitHub",
                  )
                }
              >
                Empezar
              </Button>
              <Button
                onPress={() =>
                  void intentar(
                    async () => {
                      const r = (await magLlamada("/api/github/sondear", {
                        method: "POST",
                        body: JSON.stringify({
                          client_id: ghCid,
                          device_code: ghPaso.device_code ?? "",
                        }),
                      })) as Record<string, unknown>;
                      setGhStatus(
                        r.pendiente
                          ? "Pendiente: autoriza y reintenta."
                          : `Conectado como ${String(r.login ?? "")}.`,
                      );
                    },
                    mostrarError,
                    "fallo al comprobar la autorización de GitHub",
                  )
                }
              >
                Ya autoricé
              </Button>
            </div>
            {ghStatus !== "" && <p className="text-sm">{ghStatus}</p>}
          </>
        )}
        {seccion === "comandos" && (
          <>
            <h1 className="text-xl font-semibold">Comandos</h1>
            <p className="text-sm opacity-70">
              Custom (/test…) + <code>init</code>. Se ejecutan con{" "}
              <code>mag comando run</code>.
            </p>
            <Button
              size="sm"
              variant="flat"
              onPress={() =>
                void intentar(
                  async () => {
                    const r = (await magLlamada("/api/comandos")) as {
                      comandos: string[];
                    };
                    setListaComandos(r.comandos);
                  },
                  mostrarError,
                  "fallo al recargar los comandos",
                )
              }
            >
              Recargar
            </Button>
            {listaComandos.map((c) => (
              <div key={c} className="border-b py-1 text-sm">
                /{c}
              </div>
            ))}
          </>
        )}
        {seccion === "investigar" && (
          <>
            <h1 className="text-xl font-semibold">Investigar</h1>
            <p className="text-sm opacity-70">
              Requiere TAVILY_API_KEY en el servidor.
            </p>
            <div className="mt-2 flex gap-2">
              <Input
                placeholder="qué investigamos"
                value={consulta}
                onChange={(e) => {
                  setConsulta(e.target.value);
                  borrador("investigar-q", e.target.value);
                }}
              />
              <Button
                onPress={() =>
                  void intentar(
                    async () => {
                      const r = (await magLlamada("/api/investigar", {
                        method: "POST",
                        body: JSON.stringify({ consulta }),
                      })) as { resultados: Hallazgo[] };
                      setHallazgos(r.resultados);
                    },
                    mostrarError,
                    "fallo al investigar",
                  )
                }
              >
                Buscar
              </Button>
            </div>
            {hallazgos.map((h) => (
              <div key={h.url} className="border-b py-2">
                <div className="text-sm font-medium">{h.titulo}</div>
                <div className="text-xs opacity-60">{h.url}</div>
                <div className="text-xs">{h.resumen}</div>
              </div>
            ))}
          </>
        )}
        {seccion === "modos" && modos && (
          <>
            <h1 className="text-xl font-semibold">Modos</h1>
            <Fila
              titulo="Agente"
              descripcion={
                modos.puede_ejecutar
                  ? "build: ejecuta"
                  : "plan: propone, no ejecuta (solo lectura; se aplica a los comandos y a las acciones del agente)"
              }
              control={
                <select
                  value={modos.agent}
                  onChange={(e) => {
                    const agente = e.target.value;
                    void intentar(
                      async () => {
                        await magLlamada("/api/modos", {
                          method: "PUT",
                          body: JSON.stringify({ agent: agente }),
                        });
                        await recargar();
                      },
                      mostrarError,
                      "fallo al cambiar el modo del agente",
                    );
                  }}
                >
                  <option value="plan">plan</option>
                  <option value="build">build</option>
                </select>
              }
            />
            <Fila
              titulo="Permisos"
              descripcion={`preguntar: todo pide · automático: pide lo riesgoso · bypass: nada pide. Se aplica a los comandos (ruta bash) y a las acciones del agente, también en conversaciones ya abiertas. Política vendor equivalente: ${modos.politica_vendor ?? ""}`}
              control={
                <select
                  value={modos.permission}
                  onChange={(e) => {
                    const permiso = e.target.value;
                    void intentar(
                      async () => {
                        await magLlamada("/api/modos", {
                          method: "PUT",
                          body: JSON.stringify({ permission: permiso }),
                        });
                        await recargar();
                      },
                      mostrarError,
                      "fallo al cambiar el modo de permisos",
                    );
                  }}
                >
                  <option value="preguntar">preguntar</option>
                  <option value="automatico">automático</option>
                  <option value="bypass">bypass</option>
                </select>
              }
            />
          </>
        )}
        {seccion === "permisos" && (
          <>
            <h1 className="text-xl font-semibold">Permisos</h1>
            <p className="text-sm opacity-70">
              Gana la última coincidente; sin coincidencia, ask. deny: se
              niega siempre, también con bypass · allow: no pide confirmación
              (solo un comando simple y nunca uno de riesgo alto) · ask: lo
              que decida el modo. bash gobierna los comandos (la ruta bash y el
              terminal del agente); read y edit, lo que el agente lee y
              escribe, tanto con el editor de ficheros como con el terminal;
              las reglas de otras herramientas no se aplican todavía.
            </p>
            {reglas.map((r, i) => (
              <div key={i} className="flex items-center gap-2 border-b py-1">
                <span className="w-20 text-sm">{r.herramienta}</span>
                <span className="flex-1 font-mono text-xs">{r.patron}</span>
                <select
                  value={r.veredicto}
                  onChange={(e) => {
                    const veredicto = e.target.value;
                    const copia = reglas.map((x, j) =>
                      j === i ? { ...x, veredicto } : x,
                    );
                    void intentar(
                      async () => {
                        const g = (await magLlamada("/api/permisos", {
                          method: "PUT",
                          body: JSON.stringify(copia),
                        })) as { reglas: ReglaPermiso[] };
                        setReglas(g.reglas);
                      },
                      mostrarError,
                      "fallo al cambiar el veredicto de la regla",
                    );
                  }}
                >
                  <option value="allow">allow</option>
                  <option value="ask">ask</option>
                  <option value="deny">deny</option>
                </select>
                <button
                  type="button"
                  className="text-xs underline"
                  onClick={() =>
                    void intentar(
                      async () => {
                        const g = (await magLlamada("/api/permisos", {
                          method: "PUT",
                          body: JSON.stringify(
                            reglas.filter((_, j) => j !== i),
                          ),
                        })) as { reglas: ReglaPermiso[] };
                        setReglas(g.reglas);
                      },
                      mostrarError,
                      "fallo al quitar la regla",
                    )
                  }
                >
                  Quitar
                </button>
              </div>
            ))}
            <div className="mt-2 flex gap-2">
              <Input
                placeholder="herramienta"
                value={nuevaRegla.herramienta}
                onChange={(e) =>
                  setNuevaRegla({ ...nuevaRegla, herramienta: e.target.value })
                }
              />
              <Input
                placeholder="patrón (ej. winget install *)"
                value={nuevaRegla.patron}
                onChange={(e) =>
                  setNuevaRegla({ ...nuevaRegla, patron: e.target.value })
                }
              />
              <Button
                onPress={() =>
                  void intentar(
                    async () => {
                      const g = (await magLlamada("/api/permisos", {
                        method: "PUT",
                        body: JSON.stringify([...reglas, nuevaRegla]),
                      })) as { reglas: ReglaPermiso[] };
                      setReglas(g.reglas);
                      setNuevaRegla({
                        herramienta: "bash",
                        patron: "",
                        veredicto: "ask",
                      });
                    },
                    mostrarError,
                    "fallo al añadir la regla",
                  )
                }
              >
                Añadir
              </Button>
            </div>
          </>
        )}
        {seccion === "shortcuts" && prefs && (
          <>
            <h1 className="text-xl font-semibold">Shortcuts</h1>
            <p className="text-sm opacity-70">
              Formato: ctrl, shift, alt + tecla (ej. ctrl+shift+l).
            </p>
            {Object.entries(prefs.shortcuts).map(([accion, combo]) => (
              <div
                key={accion}
                className="flex items-center justify-between border-b py-2"
              >
                <span className="text-sm">{accion}</span>
                <input
                  value={atajos[accion] ?? combo}
                  data-shortcut={accion}
                  id={`atajo-${accion}`}
                  className="rounded border px-2 py-1 text-sm"
                  onChange={(e) =>
                    setAtajos((previos) => ({
                      ...previos,
                      [accion]: e.target.value,
                    }))
                  }
                  onBlur={(e) => {
                    const tecleado = e.target.value;
                    const valor = tecleado.trim();
                    void (async () => {
                      if (valor && valor !== combo) {
                        await guardarPrefs({ shortcuts: { [accion]: valor } });
                      }
                      soltarAtajo(accion, tecleado);
                    })();
                  }}
                />
              </div>
            ))}
          </>
        )}
        {seccion === "about" && (
          <>
            <h1 className="text-xl font-semibold">About</h1>
            <p className="text-sm opacity-70">
              MultiAgentG {(servidor.version as string) ?? ""} · sin telemetría ·
              loopback + auth siempre.
            </p>
            <p className="text-sm opacity-70">{actualizacion}</p>
          </>
        )}
      </div>
    </div>
  );
}
