// MultiAgentG: the screen of pending confirmations (P-044).
//
// One tray for every surface of the execution gate: the bash route, the MCP
// servers, the command hooks, the skills commands, the message hooks and the
// questions of the agent all leave their confirmation here, and all of them
// are resolved with the same routes. Approving spends the confirmation once
// and the request that got the 409 has to be repeated —nothing runs from this
// screen—; denying only takes the pending one away. A question of the agent
// (P-123) carries its options: the row offers one button per option instead of
// approve/deny, and pressing one answers it with that option —the same route an
// approval uses, with the option in the body—, which is the only way it can be
// answered: a question is never approved without an option.
import React from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@heroui/react";

import {
  useConfirmaciones,
  useRecordadas,
  useResolverConfirmaciones,
} from "#/hooks/query/use-confirmaciones";
import { intentar, magToken, saveMagToken } from "./mag-api";
import type { ConfirmacionPendiente } from "#/api/mag-confirmaciones";
import { I18nKey } from "#/i18n/declaration";

// What each origin is called on the screen. An unknown one —a surface added
// later— shows its own name instead of disappearing. Both the name and the
// colour of every button live in the translation file, like the rest of the
// canvas's visible text (P-087).
const CLAVE_DE_ORIGEN: Record<string, I18nKey> = {
  bash: I18nKey.MAG$CONFIRMATIONS_ORIGIN_BASH,
  mcp: I18nKey.MAG$CONFIRMATIONS_ORIGIN_MCP,
  hook: I18nKey.MAG$CONFIRMATIONS_ORIGIN_HOOK,
  skill: I18nKey.MAG$CONFIRMATIONS_ORIGIN_SKILL,
  mensaje: I18nKey.MAG$CONFIRMATIONS_ORIGIN_MESSAGE,
  cerebro: I18nKey.MAG$CONFIRMATIONS_ORIGIN_BRAIN,
  pregunta: I18nKey.MAG$CONFIRMATIONS_ORIGIN_QUESTION,
};

// A question is the only one with options: with them the row is answered with
// one of them, not approved. An empty list is the rest of the origins.
function esPregunta(pendiente: ConfirmacionPendiente): boolean {
  return (pendiente.opciones?.length ?? 0) > 0;
}

function Fila({
  pendiente,
  onResolver,
  t,
}: {
  pendiente: ConfirmacionPendiente;
  onResolver: (pendiente: ConfirmacionPendiente, veredicto: string) => void;
  t: (clave: I18nKey, opciones?: Record<string, unknown>) => string;
}) {
  const [ocupada, setOcupada] = React.useState("");
  // `veredicto` is "aprobar", "denegar" or, for a question, the chosen option.
  const resolver = (veredicto: string) => {
    setOcupada(veredicto);
    onResolver(pendiente, veredicto);
  };
  const clave = CLAVE_DE_ORIGEN[pendiente.origen];
  const pregunta = esPregunta(pendiente);
  const resuelta =
    ocupada === "denegar"
      ? t(I18nKey.MAG$CONFIRMATIONS_DENIED)
      : ocupada === "aprobar" || ocupada === "siempre"
        ? t(I18nKey.MAG$CONFIRMATIONS_APPROVED)
        : ocupada === ""
          ? ""
          : t(I18nKey.MAG$CONFIRMATIONS_ANSWERED);

  return (
    <li
      data-testid="mag-confirmacion"
      data-origen={pendiente.origen}
      className="rounded-lg border p-3"
    >
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs font-medium uppercase opacity-70">
          {clave ? t(clave) : pendiente.origen}
        </span>
        <span className="text-xs opacity-60">
          {t(I18nKey.MAG$CONFIRMATIONS_EXPIRES, {
            seconds: pendiente.caduca_en_s,
          })}
        </span>
      </div>
      <p
        className="mt-1 font-mono text-sm break-all"
        data-testid="mag-confirmacion-operacion"
      >
        {pendiente.operacion}
      </p>
      {pendiente.contexto !== "" && (
        <p className="text-xs opacity-60 break-all">{pendiente.contexto}</p>
      )}
      {pendiente.motivo !== "" && (
        <p className="mt-1 text-sm opacity-70">{pendiente.motivo}</p>
      )}
      <div className="mt-2 flex flex-wrap items-center gap-2">
        {pregunta
          ? (pendiente.opciones ?? []).map((opcion) => (
              <Button
                key={opcion}
                color="primary"
                size="sm"
                isDisabled={ocupada !== ""}
                onPress={() => resolver(opcion)}
              >
                {opcion}
              </Button>
            ))
          : null}
        {!pregunta && (
          <Button
            color="primary"
            size="sm"
            isDisabled={ocupada !== ""}
            onPress={() => resolver("aprobar")}
          >
            {t(I18nKey.MAG$CONFIRMATIONS_APPROVE)}
          </Button>
        )}
        {!pregunta && (pendiente.permisos?.length ?? 0) > 0 && (
          <Button
            size="sm"
            isDisabled={ocupada !== ""}
            onPress={() => resolver("siempre")}
          >
            {t(I18nKey.MAG$CONFIRMATIONS_ALWAYS)}
          </Button>
        )}
        <Button
          size="sm"
          isDisabled={ocupada !== ""}
          onPress={() => resolver("denegar")}
        >
          {t(I18nKey.MAG$CONFIRMATIONS_DENY)}
        </Button>
        {ocupada !== "" && (
          <span className="text-xs opacity-60">{resuelta}</span>
        )}
      </div>
    </li>
  );
}

export default function MagConfirmaciones() {
  const { t } = useTranslation("openhands");
  const [token, setToken] = React.useState(magToken);
  const [error, setError] = React.useState("");
  const { data: pendientes, isLoading } = useConfirmaciones();
  const { data: recordadas } = useRecordadas();
  const { aprobar, siempre, olvidar, denegar, responder } =
    useResolverConfirmaciones();

  const resolver = (pendiente: ConfirmacionPendiente, veredicto: string) => {
    const esPregunta = (pendiente.opciones?.length ?? 0) > 0;
    // A question is answered with its option through the same route an
    // approval uses; the rest is resolved as it always was.
    const accion =
      veredicto === "denegar"
        ? denegar.mutateAsync
        : esPregunta
          ? () => responder.mutateAsync({ id: pendiente.id, opcion: veredicto })
          : veredicto === "siempre"
            ? siempre.mutateAsync
            : aprobar.mutateAsync;
    const respaldo =
      veredicto === "denegar"
        ? t(I18nKey.MAG$CONFIRMATIONS_FAILED_DENY)
        : esPregunta
          ? t(I18nKey.MAG$CONFIRMATIONS_FAILED_ANSWER)
          : t(I18nKey.MAG$CONFIRMATIONS_FAILED_APPROVE);
    void intentar(
      async () => {
        await accion(pendiente.id);
      },
      (texto) => setError(texto),
      respaldo,
    );
  };

  if (!token) {
    return (
      <div className="flex flex-col gap-4 p-6 max-w-md">
        <h1 className="text-xl font-semibold">
          {t(I18nKey.MAG$CONFIRMATIONS_TITLE)}
        </h1>
        <p className="text-sm opacity-70">
          {t(I18nKey.MAG$TOKEN_HINT_PREFIX)}
          <code>{t(I18nKey.MAG$MAG_SERVER_CODE)}</code>
          {t(I18nKey.MAG$TOKEN_HINT_SUFFIX)}
        </p>
        <input
          type="password"
          aria-label={t(I18nKey.MAG$TOKEN_PLACEHOLDER)}
          placeholder={t(I18nKey.MAG$TOKEN_PLACEHOLDER)}
          className="border rounded px-2 py-1"
          onChange={(e) => {
            saveMagToken(e.target.value);
            setToken(e.target.value);
          }}
        />
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-4 p-6 max-w-2xl">
      <div>
        <h1 className="text-xl font-semibold">
          {t(I18nKey.MAG$CONFIRMATIONS_TITLE)}
        </h1>
        <p className="text-sm opacity-70">
          {t(I18nKey.MAG$CONFIRMATIONS_INTRO)}
        </p>
      </div>
      {error !== "" && (
        <p
          role="alert"
          data-testid="mag-confirmaciones-error"
          className="text-sm text-danger"
        >
          {error}
        </p>
      )}
      {isLoading && (
        <p className="text-sm opacity-60">
          {t(I18nKey.MAG$CONFIRMATIONS_LOADING)}
        </p>
      )}
      {!isLoading && (pendientes ?? []).length === 0 && (
        <p
          data-testid="mag-confirmaciones-vacio"
          className="text-sm opacity-70"
        >
          {t(I18nKey.MAG$CONFIRMATIONS_EMPTY)}
        </p>
      )}
      <ul className="flex flex-col gap-2">
        {(pendientes ?? []).map((pendiente) => (
          <Fila
            key={pendiente.id}
            pendiente={pendiente}
            onResolver={resolver}
            t={t}
          />
        ))}
      </ul>
      {(recordadas ?? []).length > 0 && (
        <div>
          <h2 className="text-base font-semibold">
            {t(I18nKey.MAG$CONFIRMATIONS_REMEMBERED)}
          </h2>
          <ul className="mt-2 flex flex-col gap-2">
            {(recordadas ?? []).map((recordada) => (
              <li
                key={recordada.huella}
                className="flex items-center justify-between gap-2"
              >
                <span className="font-mono text-sm break-all">
                  {recordada.operacion}
                </span>
                <Button
                  size="sm"
                  onPress={() => olvidar.mutate(recordada.huella)}
                >
                  {t(I18nKey.MAG$CONFIRMATIONS_FORGET)}
                </Button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
