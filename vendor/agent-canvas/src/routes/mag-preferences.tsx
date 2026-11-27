// MultiAgentG: unified Preferences shell.
// A sidebar of sections; entries reuse existing canvas pages by link and
// embed OUR pages (brains, hooks, projects, appearance) inline.
//
// Every visible string of this screen lives in src/i18n/translation.json under
// the MAG$* keys: the canvas's own i18n rule has no exemption for our files, so
// the text is translated the same way the vendor's is.
import React from "react";
import { Link } from "react-router";
import { useTranslation } from "react-i18next";
import { Button, Input, Switch } from "@heroui/react";
import MagBrains from "./mag-brains";
import MagAutomatizaciones from "./mag-automatizaciones";
import { I18nKey } from "#/i18n/declaration";
import {
  AVAILABLE_COLOR_THEMES,
  applyColorTheme,
  persistColorTheme,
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
  | "automatizaciones"
  | "deshacer"
  | "server"
  | "about";

// The sidebar order. The title of each entry is a translation key, like
// everything else the screen shows.
const ENTRADAS: { id: Seccion; titulo: I18nKey }[] = [
  { id: "general", titulo: I18nKey.MAG$PREFERENCES },
  { id: "appearance", titulo: I18nKey.MAG$APPEARANCE },
  { id: "providers", titulo: I18nKey.MAG$PROVIDERS },
  { id: "models", titulo: I18nKey.MAG$MODELS },
  { id: "extensions", titulo: I18nKey.MAG$EXTENSIONS },
  { id: "hooks", titulo: I18nKey.MAG$HOOKS },
  { id: "projects", titulo: I18nKey.MAG$PROJECTS },
  { id: "shortcuts", titulo: I18nKey.MAG$SHORTCUTS },
  { id: "modos", titulo: I18nKey.MAG$MODES },
  { id: "permisos", titulo: I18nKey.MAG$PERMISSIONS },
  { id: "investigar", titulo: I18nKey.MAG$RESEARCH },
  { id: "login", titulo: I18nKey.MAG$LOGIN },
  { id: "github", titulo: I18nKey.MAG$GITHUB },
  { id: "comandos", titulo: I18nKey.MAG$COMMANDS },
  { id: "automatizaciones", titulo: I18nKey.MAG$AUTOMATIONS },
  { id: "deshacer", titulo: I18nKey.MAG$UNDO },
  { id: "server", titulo: I18nKey.MAG$SERVER },
  { id: "about", titulo: I18nKey.MAG$ABOUT },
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
const DESCRIPCION_HOOK: Record<string, I18nKey> = {
  pre_tool: I18nKey.MAG$HOOK_PRE_TOOL_HELP,
};
const DESCRIPCION_HOOK_SIN_EFECTO = I18nKey.MAG$HOOK_NO_EFFECT_HELP;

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
  const { t } = useTranslation("openhands");
  const [token, setToken] = React.useState(magToken);
  const [seccion, setSeccion] = React.useState<Seccion>("general");
  const [prefs, setPrefs] = React.useState<Prefs | null>(null);
  const [hooks, setHooks] = React.useState<HookFila[]>([]);
  const [proyectos, setProyectos] = React.useState<Proyecto[]>([]);
  const [worktrees, setWorktrees] = React.useState<Worktree[]>([]);
  const [servidor, setServidor] = React.useState<Record<string, unknown>>({});
  const [busqueda, setBusqueda] = React.useState("");
  const [nuevoProyecto, setNuevoProyecto] = React.useState({
    name: "",
    path: "",
  });
  const [nuevoWt, setNuevoWt] = React.useState({ project: "", branch: "" });
  const [modos, setModos] = React.useState<Modos | null>(null);
  const [reglas, setReglas] = React.useState<ReglaPermiso[]>([]);
  const [nuevaRegla, setNuevaRegla] = React.useState({
    herramienta: "bash",
    patron: "",
    veredicto: "ask",
  });
  const [consulta, setConsulta] = React.useState(() =>
    borrador("investigar-q"),
  );
  const [hallazgos, setHallazgos] = React.useState<Hallazgo[]>([]);
  const [temas, setTemas] = React.useState<Tema[]>([]);
  const [actualizacion, setActualizacion] = React.useState("");
  const [colaLogs, setColaLogs] = React.useState("");
  const [boveda, setBoveda] = React.useState({
    existe: false,
    desbloqueada: false,
  });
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
  const [instants, setInstants] = React.useState<
    { ref: string; mensaje: string }[]
  >([]);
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
      const pr = (await magLlamada("/api/projects")) as {
        projects: Proyecto[];
      };
      setProyectos(pr.projects);
      const md = (await magLlamada("/api/modos")) as Modos;
      setModos(md);
      const pm = (await magLlamada("/api/permisos")) as {
        reglas: ReglaPermiso[];
      };
      setReglas(pm.reglas);
      const s = (await magLlamada("/api/server_info")) as Record<
        string,
        unknown
      >;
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
      const temas = (await magLlamada("/api/themes")) as { themes: Tema[] };
      setTemas(temas.themes);
      try {
        const a = (await magLlamada("/api/actualizaciones")) as {
          hay_nueva: boolean;
          remota: string | null;
          estado: string;
        };
        setActualizacion(
          a.estado === "ok"
            ? a.hay_nueva
              ? t(I18nKey.MAG$UPDATE_AVAILABLE, { version: a.remota })
              : t(I18nKey.MAG$UPDATE_UP_TO_DATE)
            : t(I18nKey.MAG$UPDATE_OFFLINE),
        );
      } catch {
        setActualizacion(t(I18nKey.MAG$UPDATE_OFFLINE));
      }
    } catch (e) {
      setErrorCarga(mensajeDeFallo(e, t(I18nKey.MAG$FAILED_LOAD)));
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
      t(I18nKey.MAG$FAILED_SAVE_PREFERENCES),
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
      t(I18nKey.MAG$FAILED_LIST_WORKTREES),
    );

  if (!token) {
    return (
      <div className="flex flex-col gap-4 p-6 max-w-md">
        <h1 className="text-xl font-semibold">{t(I18nKey.MAG$PREFERENCES)}</h1>
        <p className="text-sm opacity-70">
          {t(I18nKey.MAG$TOKEN_HINT_PREFIX)}
          <code>{t(I18nKey.MAG$MAG_SERVER_CODE)}</code>
          {t(I18nKey.MAG$TOKEN_HINT_SUFFIX)}
        </p>
        <Input
          type="password"
          placeholder={t(I18nKey.MAG$TOKEN_PLACEHOLDER)}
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
    t(e.titulo).toLowerCase().includes(texto),
  );

  return (
    <div className="flex gap-6 p-6">
      <div className="w-56 shrink-0">
        <Link to="/" className="text-sm underline">
          {t(I18nKey.MAG$BACK_TO_APP)}
        </Link>
        <Input
          placeholder={t(I18nKey.MAG$SEARCH)}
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
              {t(e.titulo)}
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
            <h1 className="text-xl font-semibold">
              {t(I18nKey.MAG$PREFERENCES)}
            </h1>
            <Fila
              titulo={t(I18nKey.MAG$AUTO_ACCEPT)}
              descripcion={t(I18nKey.MAG$AUTO_ACCEPT_HELP)}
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
              titulo={t(I18nKey.MAG$WRAP_LINES)}
              descripcion={t(I18nKey.MAG$WRAP_LINES_HELP)}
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
              titulo={t(I18nKey.MAG$NOTIFICATIONS)}
              descripcion={t(I18nKey.MAG$NOTIFICATIONS_HELP)}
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
            <h1 className="text-xl font-semibold">
              {t(I18nKey.MAG$APPEARANCE)}
            </h1>
            <Fila
              titulo={t(I18nKey.MAG$THEME)}
              descripcion={t(I18nKey.MAG$THEME_HELP)}
              control={
                <select
                  value={prefs.appearance.theme}
                  onChange={(e) =>
                    void guardarPrefs({
                      appearance: { theme: e.target.value },
                    })
                  }
                >
                  <option value="dark">{t(I18nKey.MAG$THEME_DARK)}</option>
                  <option value="light">{t(I18nKey.MAG$THEME_LIGHT)}</option>
                  <option value="auto">{t(I18nKey.MAG$THEME_AUTO)}</option>
                </select>
              }
            />
            <p className="mt-4 text-sm opacity-70">{t(I18nKey.MAG$PALETTES)}</p>
            <p className="text-xs opacity-50">
              {t(I18nKey.MAG$PALETTES_CUSTOM)}
            </p>
            {temas
              .filter((tema) => tema.origen !== "built-in")
              .map((tema) => (
                <div
                  key={tema.name}
                  className="flex items-center justify-between py-1"
                >
                  <span className="text-sm">
                    {t(I18nKey.MAG$THEME_WITH_ORIGIN, {
                      name: tema.name,
                      origen: tema.origen,
                    })}
                  </span>
                  <Button
                    size="sm"
                    variant="flat"
                    onPress={() => aplicarTemaJson(tema)}
                  >
                    {t(I18nKey.MAG$APPLY)}
                  </Button>
                </div>
              ))}
            {AVAILABLE_COLOR_THEMES.map((tema) => (
              <div
                key={tema.key}
                className="flex items-center justify-between py-1"
              >
                <span className="text-sm">{tema.label}</span>
                <Button
                  size="sm"
                  variant="flat"
                  onPress={() => {
                    applyColorTheme(tema.key);
                    persistColorTheme(tema.key);
                  }}
                >
                  {t(I18nKey.MAG$APPLY)}
                </Button>
              </div>
            ))}
          </>
        )}
        {(seccion === "providers" || seccion === "models") && <MagBrains />}
        {seccion === "extensions" && (
          <>
            <h1 className="text-xl font-semibold">
              {t(I18nKey.MAG$EXTENSIONS)}
            </h1>
            <p className="text-sm opacity-70">
              <Link to="/apps" className="underline">
                {t(I18nKey.MAG$EXTENSIONS_HUB)}
              </Link>{" "}
              ·{" "}
              <Link to="/mcp" className="underline">
                {t(I18nKey.MAG$MCP)}
              </Link>{" "}
              ·{" "}
              <Link to="/skills" className="underline">
                {t(I18nKey.MAG$SKILLS)}
              </Link>{" "}
              ·{" "}
              <Link to="/plugins" className="underline">
                {t(I18nKey.MAG$PLUGINS)}
              </Link>
            </p>
          </>
        )}
        {seccion === "hooks" && (
          <>
            <h1 className="text-xl font-semibold">{t(I18nKey.MAG$HOOKS)}</h1>
            {hooks.map((h) => {
              const claveHook = DESCRIPCION_HOOK[h.name];
              return (
                <Fila
                  key={h.name}
                  titulo={h.name}
                  descripcion={
                    claveHook !== undefined
                      ? t(claveHook)
                      : t(DESCRIPCION_HOOK_SIN_EFECTO)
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
                          t(I18nKey.MAG$FAILED_CHANGE_HOOK_MODE),
                        );
                      }}
                    >
                      <option value="allow">{t(I18nKey.MAG$MODE_ALLOW)}</option>
                      <option value="deny">{t(I18nKey.MAG$MODE_DENY)}</option>
                      <option value="ask">{t(I18nKey.MAG$MODE_ASK)}</option>
                    </select>
                  }
                />
              );
            })}
          </>
        )}
        {seccion === "projects" && (
          <>
            <h1 className="text-xl font-semibold">{t(I18nKey.MAG$PROJECTS)}</h1>
            {proyectos.map((p) => (
              <div key={p.name} className="border-b py-2">
                <strong className="text-sm">{p.name}</strong>
                <div className="text-xs opacity-60">{p.path}</div>
                <button
                  type="button"
                  className="text-xs underline"
                  onClick={() => void verWorktrees(p.name)}
                >
                  {t(I18nKey.MAG$WORKTREES)}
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
                placeholder={t(I18nKey.MAG$PROJECT_NAME_PLACEHOLDER)}
                value={nuevoProyecto.name}
                onChange={(e) =>
                  setNuevoProyecto({ ...nuevoProyecto, name: e.target.value })
                }
              />
              <Input
                placeholder={t(I18nKey.MAG$PROJECT_PATH_PLACEHOLDER)}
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
                    t(I18nKey.MAG$FAILED_ADD_PROJECT),
                  )
                }
              >
                {t(I18nKey.MAG$ADD)}
              </Button>
            </div>
            <div className="mt-2 flex gap-2">
              <Input
                placeholder={t(I18nKey.MAG$WORKTREE_PROJECT_PLACEHOLDER)}
                value={nuevoWt.project}
                onChange={(e) =>
                  setNuevoWt({ ...nuevoWt, project: e.target.value })
                }
              />
              <Input
                placeholder={t(I18nKey.MAG$WORKTREE_BRANCH_PLACEHOLDER)}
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
                    t(I18nKey.MAG$FAILED_CREATE_WORKTREE),
                  )
                }
              >
                {t(I18nKey.MAG$CREATE)}
              </Button>
            </div>
          </>
        )}
        {seccion === "server" && (
          <>
            <h1 className="text-xl font-semibold">{t(I18nKey.MAG$SERVER)}</h1>
            <pre className="text-xs opacity-70">
              {JSON.stringify(servidor, null, 2)}
            </pre>
            <h2 className="mt-4 text-sm font-semibold">
              {t(I18nKey.MAG$LOGS)}
            </h2>
            <pre className="max-h-64 overflow-auto text-xs opacity-70">
              {colaLogs || t(I18nKey.MAG$NO_STARTUPS_LOGGED)}
            </pre>
            <button
              type="button"
              className="text-xs underline"
              onClick={() =>
                void (async () => {
                  if (!magToken()) {
                    mostrarError(t(I18nKey.MAG$TOKEN_FIRST_WARNING));
                    return;
                  }
                  let zip: Blob;
                  try {
                    zip = await magDescarga("/api/diagnostico");
                  } catch (e) {
                    mostrarError(
                      t(I18nKey.MAG$DIAGNOSTIC_RESULT, {
                        reason: mensajeDeFallo(
                          e,
                          t(I18nKey.MAG$GENERIC_FAILURE),
                        ),
                      }),
                    );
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
              {t(I18nKey.MAG$DOWNLOAD_DIAGNOSTIC)}
            </button>
          </>
        )}
        {seccion === "automatizaciones" && <MagAutomatizaciones />}
        {seccion === "deshacer" && (
          <>
            <h1 className="text-xl font-semibold">{t(I18nKey.MAG$UNDO)}</h1>
            <p className="text-sm opacity-70">{t(I18nKey.MAG$UNDO_INTRO)}</p>
            <div className="mt-2 flex gap-2">
              <Input
                placeholder={t(I18nKey.MAG$WORKTREE_PROJECT_PLACEHOLDER)}
                value={proyectoUndo}
                onChange={(e) => setProyectoUndo(e.target.value)}
              />
              <Input
                placeholder={t(I18nKey.MAG$UNDO_MESSAGE_PLACEHOLDER)}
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
                          mensaje:
                            mensajeUndo || t(I18nKey.MAG$UNDO_DEFAULT_MESSAGE),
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
                    t(I18nKey.MAG$FAILED_SNAPSHOT),
                  )
                }
              >
                {t(I18nKey.MAG$SNAPSHOT)}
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
                    t(I18nKey.MAG$FAILED_LIST_SNAPSHOTS),
                  )
                }
              >
                {t(I18nKey.MAG$LIST_SNAPSHOTS)}
              </Button>
            </div>
            {instants.map((ins) => (
              <div
                key={ins.ref}
                className="flex items-center justify-between border-b py-1"
              >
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
                      t(I18nKey.MAG$FAILED_RESTORE_SNAPSHOT),
                    )
                  }
                >
                  {t(I18nKey.MAG$RESTORE_SNAPSHOT)}
                </button>
              </div>
            ))}
          </>
        )}
        {seccion === "login" && (
          <>
            <h1 className="text-xl font-semibold">{t(I18nKey.MAG$LOGIN)}</h1>
            <p className="text-sm opacity-70">
              {boveda.existe
                ? boveda.desbloqueada
                  ? t(I18nKey.MAG$VAULT_UNLOCKED)
                  : t(I18nKey.MAG$VAULT_CREATED)
                : t(I18nKey.MAG$VAULT_ABSENT)}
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
                placeholder={t(I18nKey.MAG$VAULT_MASTER_PLACEHOLDER)}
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
                      t(I18nKey.MAG$FAILED_CREATE_VAULT),
                    )
                  }
                >
                  {t(I18nKey.MAG$VAULT_CREATE_BUTTON)}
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
                        t(I18nKey.MAG$VAULT_WRONG_MASTER),
                      );
                      await recargar();
                    })()
                  }
                >
                  {t(I18nKey.MAG$VAULT_UNLOCK_BUTTON)}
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
                      t(I18nKey.MAG$FAILED_LOCK_VAULT),
                    )
                  }
                >
                  {t(I18nKey.MAG$VAULT_LOCK_BUTTON)}
                </Button>
              )}
            </div>
          </>
        )}
        {seccion === "github" && (
          <>
            <h1 className="text-xl font-semibold">{t(I18nKey.MAG$GITHUB)}</h1>
            <p className="text-sm opacity-70">
              {t(I18nKey.MAG$GITHUB_NO_BACKEND)}
            </p>
            <div className="mt-2 flex gap-2">
              <Input
                placeholder={t(I18nKey.MAG$GITHUB_CLIENT_ID_PLACEHOLDER)}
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
                        t(I18nKey.MAG$GITHUB_STARTED, {
                          url: p.verification_uri,
                          code: p.user_code,
                        }),
                      );
                    },
                    mostrarError,
                    t(I18nKey.MAG$FAILED_START_GITHUB),
                  )
                }
              >
                {t(I18nKey.MAG$GITHUB_START)}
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
                          ? t(I18nKey.MAG$GITHUB_PENDING)
                          : t(I18nKey.MAG$GITHUB_CONNECTED, {
                              login: String(r.login ?? ""),
                            }),
                      );
                    },
                    mostrarError,
                    t(I18nKey.MAG$FAILED_CHECK_GITHUB),
                  )
                }
              >
                {t(I18nKey.MAG$GITHUB_ALREADY)}
              </Button>
            </div>
            {ghStatus !== "" && <p className="text-sm">{ghStatus}</p>}
          </>
        )}
        {seccion === "comandos" && (
          <>
            <h1 className="text-xl font-semibold">{t(I18nKey.MAG$COMMANDS)}</h1>
            <p className="text-sm opacity-70">
              {t(I18nKey.MAG$COMMANDS_HINT_PREFIX)}
              <code>{t(I18nKey.MAG$COMMANDS_INIT_CODE)}</code>
              {t(I18nKey.MAG$COMMANDS_HINT_MIDDLE)}
              <code>{t(I18nKey.MAG$COMMANDS_RUN_CODE)}</code>
              {t(I18nKey.MAG$COMMANDS_HINT_SUFFIX)}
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
                  t(I18nKey.MAG$FAILED_RELOAD_COMMANDS),
                )
              }
            >
              {t(I18nKey.MAG$COMMANDS_RELOAD)}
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
            <h1 className="text-xl font-semibold">{t(I18nKey.MAG$RESEARCH)}</h1>
            <p className="text-sm opacity-70">
              {t(I18nKey.MAG$RESEARCH_REQUIRES_KEY)}
            </p>
            <div className="mt-2 flex gap-2">
              <Input
                placeholder={t(I18nKey.MAG$RESEARCH_QUERY_PLACEHOLDER)}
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
                    t(I18nKey.MAG$FAILED_RESEARCH),
                  )
                }
              >
                {t(I18nKey.MAG$RESEARCH_SEARCH)}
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
            <h1 className="text-xl font-semibold">{t(I18nKey.MAG$MODES)}</h1>
            <Fila
              titulo={t(I18nKey.MAG$AGENT)}
              descripcion={
                modos.puede_ejecutar
                  ? t(I18nKey.MAG$AGENT_BUILD_HELP)
                  : t(I18nKey.MAG$AGENT_PLAN_HELP)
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
                      t(I18nKey.MAG$FAILED_CHANGE_AGENT_MODE),
                    );
                  }}
                >
                  <option value="plan">
                    {t(I18nKey.MAG$AGENT_PLAN_OPTION)}
                  </option>
                  <option value="build">
                    {t(I18nKey.MAG$AGENT_BUILD_OPTION)}
                  </option>
                </select>
              }
            />
            <Fila
              titulo={t(I18nKey.MAG$PERMISSIONS)}
              descripcion={t(I18nKey.MAG$PERMISSIONS_DESC, {
                policy: modos.politica_vendor ?? "",
              })}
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
                      t(I18nKey.MAG$FAILED_CHANGE_PERMISSION_MODE),
                    );
                  }}
                >
                  <option value="preguntar">
                    {t(I18nKey.MAG$PERMISSION_ASK_OPTION)}
                  </option>
                  <option value="automatico">
                    {t(I18nKey.MAG$PERMISSION_AUTO_OPTION)}
                  </option>
                  <option value="bypass">
                    {t(I18nKey.MAG$PERMISSION_BYPASS_OPTION)}
                  </option>
                </select>
              }
            />
          </>
        )}
        {seccion === "permisos" && (
          <>
            <h1 className="text-xl font-semibold">
              {t(I18nKey.MAG$PERMISSIONS)}
            </h1>
            <p className="text-sm opacity-70">
              {t(I18nKey.MAG$PERMISSIONS_INTRO)}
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
                      t(I18nKey.MAG$FAILED_CHANGE_RULE_VERDICT),
                    );
                  }}
                >
                  <option value="allow">{t(I18nKey.MAG$MODE_ALLOW)}</option>
                  <option value="ask">{t(I18nKey.MAG$MODE_ASK)}</option>
                  <option value="deny">{t(I18nKey.MAG$MODE_DENY)}</option>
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
                      t(I18nKey.MAG$FAILED_REMOVE_RULE),
                    )
                  }
                >
                  {t(I18nKey.MAG$REMOVE_RULE)}
                </button>
              </div>
            ))}
            <div className="mt-2 flex gap-2">
              <Input
                placeholder={t(I18nKey.MAG$TOOL_PLACEHOLDER)}
                value={nuevaRegla.herramienta}
                onChange={(e) =>
                  setNuevaRegla({ ...nuevaRegla, herramienta: e.target.value })
                }
              />
              <Input
                placeholder={t(I18nKey.MAG$PATTERN_PLACEHOLDER)}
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
                    t(I18nKey.MAG$FAILED_ADD_RULE),
                  )
                }
              >
                {t(I18nKey.MAG$ADD_RULE)}
              </Button>
            </div>
          </>
        )}
        {seccion === "shortcuts" && prefs && (
          <>
            <h1 className="text-xl font-semibold">
              {t(I18nKey.MAG$SHORTCUTS)}
            </h1>
            <p className="text-sm opacity-70">
              {t(I18nKey.MAG$SHORTCUTS_FORMAT)}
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
            <h1 className="text-xl font-semibold">{t(I18nKey.MAG$ABOUT)}</h1>
            <p className="text-sm opacity-70">
              {t(I18nKey.MAG$ABOUT_LINE, {
                version: (servidor.version as string) ?? "",
              })}
            </p>
            <p className="text-sm opacity-70">{actualizacion}</p>
          </>
        )}
      </div>
    </div>
  );
}
