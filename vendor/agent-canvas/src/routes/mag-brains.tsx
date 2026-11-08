// MultiAgentG: "Cerebros" management screen.
// Talks to OUR backend (GET/PATCH/POST /api/brains/*, Bearer mag token
// asked once, kept in sessionStorage). Vendor provider system untouched.
//
// Every visible string of this screen lives in src/i18n/translation.json under
// the MAG$* keys: the canvas's own i18n rule has no exemption for our files, so
// the text is translated the same way the vendor's is.
import React from "react";
import { Link } from "react-router";
import { useTranslation } from "react-i18next";
import { Button, Input, Switch } from "@heroui/react";
import { ApiKeyModalBase } from "#/components/features/settings/api-key-modal-base";
import { I18nKey } from "#/i18n/declaration";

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

import {
  magLlamada as llamada,
  borrador,
  intentar,
  magToken,
  mensajeDeFallo,
  saveMagToken,
  tipoDeCerebro,
} from "./mag-api";

// Lo que responde POST /api/brains/connect: `aviso` solo viene cuando el
// servidor no listó ningún modelo en vivo.
interface MagConexion {
  name: string;
  models: string[];
  base_url: string;
  vivos: number;
  aviso?: string;
}

export default function MagBrains() {
  const { t } = useTranslation("openhands");
  const [token, setToken] = React.useState(magToken);
  const [providers, setProviders] = React.useState<MagProvider[]>([]);
  const [predeterminado, setPredeterminado] = React.useState("");
  const [busqueda, setBusqueda] = React.useState("");
  const [abiertos, setAbiertos] = React.useState<Record<string, boolean>>({});
  const [modalAbierto, setModalAbierto] = React.useState(false);
  const [nombre, setNombre] = React.useState(() => borrador("connect-nombre"));
  const [baseUrl, setBaseUrl] = React.useState(() => borrador("connect-url"));
  const [clave, setClave] = React.useState("");
  const [error, setError] = React.useState("");
  // Aparte de `error`: el diálogo de conexión tapa la página, y el motivo de
  // que no se pueda conectar tiene que verse dentro de él.
  const [errorConexion, setErrorConexion] = React.useState("");
  const [aviso, setAviso] = React.useState("");

  const recargar = React.useCallback(async () => {
    if (!token) return;
    try {
      setError("");
      const datos = (await llamada("/api/brains")) as {
        default: string;
        providers: MagProvider[];
      };
      setPredeterminado(datos.default);
      setProviders(datos.providers);
      setAbiertos((prev) => {
        const siguiente = { ...prev };
        for (const p of datos.providers) {
          if (!(p.name in siguiente)) siguiente[p.name] = true;
        }
        return siguiente;
      });
    } catch (e) {
      setError(mensajeDeFallo(e, t(I18nKey.MAG$FAILED_LOAD)));
    }
  }, [token]);

  React.useEffect(() => {
    void recargar();
  }, [recargar]);

  const guardarToken = (valor: string) => {
    saveMagToken(valor);
    setToken(valor);
  };

  const conmutar = (proveedor: string, modelo: string, enabled: boolean) =>
    intentar(
      async () => {
        await llamada(`/api/brains/${proveedor}/${modelo}`, {
          method: "PATCH",
          body: JSON.stringify({ enabled }),
        });
        setProviders((prev) =>
          prev.map((p) =>
            p.name !== proveedor
              ? p
              : {
                  ...p,
                  models: p.models.map((m) =>
                    m.id === modelo ? { ...m, enabled } : m,
                  ),
                },
          ),
        );
      },
      setError,
      t(I18nKey.MAG$BRAINS_FAILED_MODEL),
    );

  const conectar = () => {
    setError("");
    setAviso("");
    return intentar(
      async () => {
        const conexion = (await llamada("/api/brains/connect", {
          method: "POST",
          body: JSON.stringify({
            name: nombre,
            base_url: baseUrl,
            key: clave,
            kind: tipoDeCerebro(nombre, baseUrl, clave),
          }),
        })) as MagConexion;
        setAviso(conexion.aviso ?? "");
        setNombre("");
        setBaseUrl("");
        setClave("");
        borrador("connect-nombre", "");
        borrador("connect-url", "");
        setModalAbierto(false);
        await recargar();
      },
      setErrorConexion,
      t(I18nKey.MAG$BRAINS_FAILED_CONNECT),
    );
  };

  const usar = (proveedor: string, modelo: string) =>
    intentar(
      async () => {
        await llamada("/api/brains/use", {
          method: "POST",
          body: JSON.stringify({ perfil: proveedor, modelo }),
        });
        await recargar();
      },
      setError,
      t(I18nKey.MAG$BRAINS_FAILED_USE),
    );

  if (!token) {
    return (
      <div className="flex flex-col gap-4 p-6 max-w-md">
        <h1 className="text-xl font-semibold">
          {t(I18nKey.MAG$BRAINS_MANAGE_MODELS)}
        </h1>
        <p className="text-sm opacity-70">
          {t(I18nKey.MAG$TOKEN_HINT_PREFIX)}
          <code>{t(I18nKey.MAG$MAG_SERVER_CODE)}</code>
          {t(I18nKey.MAG$TOKEN_HINT_SUFFIX)}
        </p>
        <Input
          type="password"
          placeholder={t(I18nKey.MAG$TOKEN_PLACEHOLDER)}
          onChange={(e) => guardarToken(e.target.value)}
        />
        <Link to="/settings/llm" className="text-sm underline">
          {t(I18nKey.MAG$BRAINS_BACK_TO_LLM)}
        </Link>
      </div>
    );
  }

  const texto = busqueda.toLowerCase();
  const filtrados = providers
    .map((p) => ({
      ...p,
      models: p.models.filter((m) => m.id.toLowerCase().includes(texto)),
    }))
    .filter((p) => p.name.toLowerCase().includes(texto) || p.models.length > 0);

  return (
    <div className="flex flex-col gap-4 p-6 max-w-2xl">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-semibold">
            {t(I18nKey.MAG$BRAINS_MANAGE_MODELS)}
          </h1>
          <p className="text-sm opacity-70">{t(I18nKey.MAG$BRAINS_SUBTITLE)}</p>
        </div>
        <Button
          color="primary"
          onPress={() => {
            setErrorConexion("");
            setModalAbierto(true);
          }}
        >
          {t(I18nKey.MAG$BRAINS_CONNECT_PROVIDER_ACTION)}
        </Button>
      </div>
      {error !== "" && (
        <p
          role="alert"
          data-testid="mag-brains-error"
          className="text-sm text-danger"
        >
          {error}
        </p>
      )}
      {aviso !== "" && (
        <p
          role="status"
          data-testid="mag-brains-aviso"
          className="text-sm text-warning"
        >
          {aviso}
        </p>
      )}
      <Input
        placeholder={t(I18nKey.MAG$BRAINS_SEARCH)}
        value={busqueda}
        onChange={(e) => setBusqueda(e.target.value)}
      />
      {filtrados.map((p) => (
        <div key={p.name} className="rounded-lg border p-3">
          <button
            type="button"
            className="flex w-full items-center justify-between"
            onClick={() =>
              setAbiertos((prev) => ({ ...prev, [p.name]: !prev[p.name] }))
            }
          >
            <span className="font-medium">
              {p.name}
              {p.name === predeterminado && t(I18nKey.MAG$BRAINS_STAR_DEFAULT)}
            </span>
            <span className="text-xs opacity-60">
              {p.kind}/{p.band}
              {t(I18nKey.MAG$BRAINS_KEY_HINT)}
              {p.key}
            </span>
          </button>
          {abiertos[p.name] !== false &&
            p.models.map((m) => (
              <div
                key={m.id}
                className="flex items-center justify-between border-t py-2"
              >
                <span className="text-sm">{m.id}</span>
                <span className="flex items-center gap-2">
                  <button
                    type="button"
                    className="text-xs underline"
                    onClick={() => void usar(p.name, m.id)}
                  >
                    {t(I18nKey.MAG$BRAINS_USE)}
                  </button>
                  <Switch
                    size="sm"
                    isSelected={m.enabled}
                    onValueChange={(v) => void conmutar(p.name, m.id, v)}
                    aria-label={t(I18nKey.MAG$MODEL_ENABLED_ARIA, {
                      model: m.id,
                    })}
                  />
                </span>
              </div>
            ))}
        </div>
      ))}
      <Link to="/settings/llm" className="text-sm underline">
        {t(I18nKey.MAG$BRAINS_LLM_SETTINGS_LINK)}
      </Link>
      <ApiKeyModalBase
        isOpen={modalAbierto}
        title={t(I18nKey.MAG$BRAINS_CONNECT_PROVIDER_TITLE)}
        onClose={() => setModalAbierto(false)}
        footer={
          <Button color="primary" onPress={() => void conectar()}>
            {t(I18nKey.MAG$BRAINS_CONNECT_BUTTON)}
          </Button>
        }
      >
        <div className="flex flex-col gap-3">
          <Input
            label={t(I18nKey.MAG$BRAINS_NAME_LABEL)}
            placeholder={t(I18nKey.MAG$BRAINS_NAME_PLACEHOLDER)}
            value={nombre}
            onChange={(e) => {
              setNombre(e.target.value);
              borrador("connect-nombre", e.target.value);
            }}
          />
          <Input
            label={t(I18nKey.MAG$BRAINS_BASE_URL_LABEL)}
            placeholder={t(I18nKey.MAG$BRAINS_BASE_URL_PLACEHOLDER)}
            value={baseUrl}
            onChange={(e) => {
              setBaseUrl(e.target.value);
              borrador("connect-url", e.target.value);
            }}
          />
          <Input
            label={t(I18nKey.MAG$BRAINS_KEY_INPUT_LABEL)}
            type="password"
            value={clave}
            onChange={(e) => setClave(e.target.value)}
          />
          {errorConexion !== "" && (
            <p
              role="alert"
              data-testid="mag-brains-error-conexion"
              className="text-sm text-danger"
            >
              {errorConexion}
            </p>
          )}
        </div>
      </ApiKeyModalBase>
    </div>
  );
}
