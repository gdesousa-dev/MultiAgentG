// MultiAgentG addition (not donor code): "Cerebros" management route.
// Talks to OUR backend (GET/PATCH/POST /api/brains/*, Bearer mag token
// asked once, kept in sessionStorage). Vendor provider system untouched.
import React from "react";
import { Link } from "react-router";

interface MagModel {
  id: string;
  enabled: boolean;
  status: string;
  origen: string;
}

interface MagProvider {
  name: string;
  kind: string;
  band: string;
  key: string;
  model: string;
  models: MagModel[];
}

interface MagProviderModels {
  [name: string]: MagModel[];
}

const TOKEN_KEY = "mag-brain-token";

async function llamada(
  token: string,
  ruta: string,
  init?: RequestInit,
): Promise<unknown> {
  const respuesta = await fetch(ruta, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${token}`,
      ...(init?.headers ?? {}),
    },
  });
  if (!respuesta.ok) {
    throw new Error(`${respuesta.status} en ${ruta}`);
  }
  return respuesta.json() as Promise<unknown>;
}

export default function MagBrains() {
  const [token, setToken] = React.useState(
    () => window.sessionStorage.getItem(TOKEN_KEY) ?? "",
  );
  const [ providers, setProviders ] = React.useState<MagProvider[]>([]);
  const [detalles, setDetalles] = React.useState<MagProviderModels>({});
  const [predeterminado, setPredeterminado] = React.useState("");
  const [busqueda, setBusqueda] = React.useState("");
  const [nombre, setNombre] = React.useState("");
  const [baseUrl, setBaseUrl] = React.useState("");
  const [clave, setClave] = React.useState("");
  const [error, setError] = React.useState("");

  const recargar = React.useCallback(async () => {
    if (!token) return;
    try {
      setError("");
      const datos = (await llamada(token, "/api/brains")) as {
        default: string;
        providers: MagProvider[];
      };
      setPredeterminado(datos.default);
      setProviders(datos.providers);
    } catch (e) {
      setError(e instanceof Error ? e.message : "fallo al cargar");
    }
  }, [token]);

  React.useEffect(() => {
    void recargar();
  }, [recargar]);

  const guardarToken = (valor: string) => {
    setToken(valor);
    if (valor) window.sessionStorage.setItem(TOKEN_KEY, valor);
    else window.sessionStorage.removeItem(TOKEN_KEY);
  };

  const verModelos = async (proveedor: string) => {
    const datos = (await llamada(token, "/api/brains")) as {
      providers: (MagProvider & { models: MagModel[] })[];
    };
    const mapa: MagProviderModels = {};
    for (const p of datos.providers) {
      if (p.name !== proveedor) continue;
      mapa[proveedor] = p.models;
    }
    setDetalles((prev) => ({ ...prev, ...mapa }));
  };

  const conmutar = async (proveedor: string, modelo: string, enabled: boolean) => {
    await llamada(token, `/api/brains/${proveedor}/${modelo}`, {
      method: "PATCH",
      body: JSON.stringify({ enabled }),
    });
    setDetalles((prev) => ({
      ...prev,
      [proveedor]: (prev[proveedor] ?? []).map((m) =>
        m.id === modelo ? { ...m, enabled } : m,
      ),
    }));
  };

  const conectar = async () => {
    setError("");
    try {
      await llamada(token, "/api/brains/connect", {
        method: "POST",
        body: JSON.stringify({ name: nombre, base_url: baseUrl, key: clave }),
      });
      setNombre("");
      setBaseUrl("");
      setClave("");
      await recargar();
    } catch (e) {
      setError(e instanceof Error ? e.message : "fallo al conectar");
    }
  };

  const usar = async (proveedor: string, modelo: string) => {
    await llamada(token, "/api/brains/use", {
      method: "POST",
      body: JSON.stringify({ perfil: proveedor, modelo }),
    });
    await recargar();
  };

  if (!token) {
    return (
      <div style={{ padding: 24, maxWidth: 480 }}>
        <h1>Cerebros MultiAgentG</h1>
        <p>Pega el token de <code>mag server</code> (solo esta pestaña).</p>
        <input
          type="password"
          placeholder="token mag"
          onChange={(e) => guardarToken(e.target.value)}
          style={{ width: "100%", padding: 8 }}
        />
        <p>
          <Link to="/settings/llm">Volver a ajustes LLM</Link>
        </p>
      </div>
    );
  }

  const filtrados = providers.filter((p) =>
    p.name.toLowerCase().includes(busqueda.toLowerCase()),
  );

  return (
    <div style={{ padding: 24, maxWidth: 720 }}>
      <h1>Cerebros MultiAgentG</h1>
      {error !== "" && <p style={{ color: "red" }}>{error}</p>}
      <p>
        Por defecto: <strong>{predeterminado}</strong> ·{" "}
        <Link to="/settings/llm">Ajustes LLM</Link>
      </p>
      <input
        placeholder="Buscar proveedor"
        value={busqueda}
        onChange={(e) => setBusqueda(e.target.value)}
        style={{ width: "100%", padding: 8, marginBottom: 12 }}
      />
      {filtrados.map((p) => (
        <div
          key={p.name}
          style={{ border: "1px solid #444", padding: 12, marginBottom: 12 }}
        >
          <strong>{p.name}</strong> [{p.kind}/{p.band}] clave: {p.key}
          <div>
            <button type="button" onClick={() => void verModelos(p.name)}>
              Ver modelos
            </button>
          </div>
          {(detalles[p.name] ?? []).map((m) => (
            <div
              key={m.id}
              style={{ display: "flex", gap: 8, alignItems: "center" }}
            >
              <input
                type="checkbox"
                checked={m.enabled}
                onChange={(e) => void conmutar(p.name, m.id, e.target.checked)}
              />
              <span>{m.id}</span>
              <button type="button" onClick={() => void usar(p.name, m.id)}>
                Usar
              </button>
            </div>
          ))}
        </div>
      ))}
      <h2>Conectar proveedor</h2>
      <input
        placeholder="nombre (ej. nvidia)"
        value={nombre}
        onChange={(e) => setNombre(e.target.value)}
        style={{ display: "block", width: "100%", padding: 8, marginBottom: 8 }}
      />
      <input
        placeholder="base_url https://…/v1"
        value={baseUrl}
        onChange={(e) => setBaseUrl(e.target.value)}
        style={{ display: "block", width: "100%", padding: 8, marginBottom: 8 }}
      />
      <input
        type="password"
        placeholder="clave (no se guarda)"
        value={clave}
        onChange={(e) => setClave(e.target.value)}
        style={{ display: "block", width: "100%", padding: 8, marginBottom: 8 }}
      />
      <button type="button" onClick={() => void conectar()}>
        Conectar
      </button>
    </div>
  );
}
