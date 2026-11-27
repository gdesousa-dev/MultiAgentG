// MultiAgentG: the automations as the canvas manages them (P-103).
//
// A section of OUR Preferences screen, over OUR surface (`/api/automatizaciones`),
// which is the product's own half of the automation story: which of the brains
// of `brains.toml` an automation runs with, and what the state directory declares
// about it. The vendored service keeps the record, the trigger and the runs; this
// screen is where the user creates one, sees it, edits it and deletes it without
// opening a TOML by hand.
//
// Every visible string lives in src/i18n/translation.json under the MAG$AUTOMATIONS
// keys, like everything else this screen shows.
import React from "react";
import { useTranslation } from "react-i18next";
import { Button, Input } from "@heroui/react";
import { I18nKey } from "#/i18n/declaration";
import { borrador, intentar, magLlamada, magToken } from "./mag-api";

/** What OUR surface answers: the switch, the brains and the declared rows. */
interface Cerebro {
  name: string;
  modelos: string[];
}

interface Automatizacion {
  id: string;
  name: string;
  brain: string;
  model: string;
}

interface Estado {
  on: boolean;
  cerebros: Cerebro[];
  automatizaciones: Automatizacion[];
}

interface Borrador {
  name: string;
  prompt: string;
  programa: string;
  brain: string;
  model: string;
}

const VACIO: Borrador = {
  name: "",
  prompt: "",
  programa: "0 9 * * *",
  brain: "",
  model: "",
};

/** What the person was typing, recovered from the draft store. */
function borradorGuardado(): Borrador {
  return {
    name: borrador("automatizacion-name"),
    prompt: borrador("automatizacion-prompt"),
    programa: borrador("automatizacion-programa") || VACIO.programa,
    brain: borrador("automatizacion-brain"),
    model: borrador("automatizacion-model"),
  };
}

export default function MagAutomatizaciones() {
  const { t } = useTranslation("openhands");
  const [estado, setEstado] = React.useState<Estado | null>(null);
  const [lista, setLista] = React.useState<Automatizacion[]>([]);
  const [nuevo, setNuevo] = React.useState<Borrador>(borradorGuardado);
  const [error, setError] = React.useState("");
  const [errorCarga, setErrorCarga] = React.useState("");

  const cargar = React.useCallback(async () => {
    const e = (await magLlamada("/api/automatizaciones")) as Estado;
    setEstado(e);
    setLista(e.automatizaciones);
    setErrorCarga("");
    // The first declared brain until the user says otherwise: an automation
    // without one is a draft the product refuses, and the selector should not
    // offer an empty option the server is going to reject.
    setNuevo((previo) =>
      previo.brain === "" && e.cerebros.length > 0
        ? { ...previo, brain: e.cerebros[0].name }
        : previo,
    );
  }, []);

  React.useEffect(() => {
    if (!magToken()) return;
    void intentar(() => cargar(), setErrorCarga, t(I18nKey.MAG$FAILED_LOAD));
  }, [cargar, t]);

  const actuar = (accion: () => Promise<void>) =>
    void intentar(accion, setError, t(I18nKey.MAG$GENERIC_FAILURE));

  const guardarBorrador = (cambio: Partial<Borrador>) => {
    const siguiente = { ...nuevo, ...cambio };
    setNuevo(siguiente);
    for (const [clave, valor] of Object.entries(cambio)) {
      borrador(`automatizacion-${clave}`, String(valor));
    }
  };

  if (!estado) {
    return (
      <div>
        <p role="status" className="text-sm opacity-70">
          {t(I18nKey.MAG$AUTOMATIONS_LOADING)}
        </p>
        {errorCarga !== "" && (
          <p
            role="alert"
            data-testid="mag-automatizaciones-error"
            className="text-sm text-danger"
          >
            {errorCarga}
          </p>
        )}
      </div>
    );
  }

  if (!estado.on) {
    return (
      <p
        role="alert"
        data-testid="mag-automatizaciones-off"
        className="text-sm text-danger"
      >
        {t(I18nKey.MAG$AUTOMATIONS_OFF)}
      </p>
    );
  }

  return (
    <div data-testid="mag-automatizaciones">
      <h1 className="text-xl font-semibold">{t(I18nKey.MAG$AUTOMATIONS)}</h1>
      <p className="text-sm opacity-70">{t(I18nKey.MAG$AUTOMATIONS_INTRO)}</p>
      {error !== "" && (
        <p
          role="alert"
          data-testid="mag-automatizaciones-error"
          className="text-sm text-danger"
        >
          {error}
        </p>
      )}
      <ul className="mt-2">
        {lista.map((a) => (
          <li
            key={a.id}
            data-testid="mag-automatizacion"
            className="flex items-center justify-between border-b py-1"
          >
            <span className="text-sm">
              {a.name} · {a.brain}
              {a.model ? ` · ${a.model}` : ""}
            </span>
            <button
              type="button"
              data-testid="mag-automatizacion-borrar"
              className="text-xs underline"
              onClick={() =>
                actuar(async () => {
                  await magLlamada(`/api/automatizaciones/${a.id}`, {
                    method: "DELETE",
                  });
                  await cargar();
                })
              }
            >
              {t(I18nKey.MAG$AUTOMATIONS_DELETE)}
            </button>
          </li>
        ))}
        {lista.length === 0 && (
          <li className="text-sm opacity-60">
            {t(I18nKey.MAG$AUTOMATIONS_EMPTY)}
          </li>
        )}
      </ul>
      <div className="mt-4 flex flex-col gap-2">
        <Input
          data-testid="mag-automatizacion-nombre"
          placeholder={t(I18nKey.MAG$AUTOMATIONS_NAME_PLACEHOLDER)}
          value={nuevo.name}
          onChange={(e) => guardarBorrador({ name: e.target.value })}
        />
        <Input
          data-testid="mag-automatizacion-prompt"
          placeholder={t(I18nKey.MAG$AUTOMATIONS_PROMPT_PLACEHOLDER)}
          value={nuevo.prompt}
          onChange={(e) => guardarBorrador({ prompt: e.target.value })}
        />
        <Input
          data-testid="mag-automatizacion-programa"
          placeholder={t(I18nKey.MAG$AUTOMATIONS_SCHEDULE_PLACEHOLDER)}
          value={nuevo.programa}
          onChange={(e) => guardarBorrador({ programa: e.target.value })}
        />
        <select
          data-testid="mag-automatizacion-cerebro"
          aria-label={t(I18nKey.MAG$AUTOMATIONS_BRAIN)}
          value={nuevo.brain}
          onChange={(e) => guardarBorrador({ brain: e.target.value })}
        >
          <option value="">
            {t(I18nKey.MAG$AUTOMATIONS_BRAIN_PLACEHOLDER)}
          </option>
          {estado.cerebros.map((c) => (
            <option key={c.name} value={c.name}>
              {c.name}
            </option>
          ))}
        </select>
        <Button
          data-testid="mag-automatizacion-crear"
          onPress={() =>
            actuar(async () => {
              await magLlamada("/api/automatizaciones", {
                method: "POST",
                body: JSON.stringify(nuevo),
              });
              setNuevo({ ...VACIO, programa: nuevo.programa });
              await cargar();
            })
          }
        >
          {t(I18nKey.MAG$AUTOMATIONS_CREATE)}
        </Button>
      </div>
    </div>
  );
}
