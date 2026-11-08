// MultiAgentG: the screen of pending confirmations (P-044).
//
// One tray for every surface of the execution gate: the bash route, the MCP
// servers, the command hooks, the skills commands and the message hooks all
// leave their confirmation here, and all of them are resolved with the same two
// routes. Approving spends the confirmation once and the request that got the
// 409 has to be repeated —nothing runs from this screen—; denying only takes
// the pending one away.
import React from "react";
import { Button } from "@heroui/react";

import { useConfirmaciones, useResolverConfirmaciones } from "#/hooks/query/use-confirmaciones";
import { intentar, magToken, mensajeDeFallo, saveMagToken } from "./mag-api";
import type { ConfirmacionPendiente } from "#/api/mag-confirmaciones";

// What each origin is called on the screen. An unknown one —a surface added
// later— shows its own name instead of disappearing.
const NOMBRE_DE_ORIGEN: Record<string, string> = {
  bash: "Comando",
  mcp: "Servidor MCP",
  hook: "Hook de comando",
  skill: "Comando de skill",
  mensaje: "Mensaje",
  cerebro: "Cerebro",
};

function origenDe(pendiente: ConfirmacionPendiente): string {
  return NOMBRE_DE_ORIGEN[pendiente.origen] ?? pendiente.origen;
}

function Fila({
  pendiente,
  onResolver,
}: {
  pendiente: ConfirmacionPendiente;
  onResolver: (pendiente: ConfirmacionPendiente, veredicto: string) => void;
}) {
  const [ocupada, setOcupada] = React.useState("");
  const resolver = (veredicto: string) => {
    setOcupada(veredicto);
    onResolver(pendiente, veredicto);
  };

  return (
    <li
      data-testid="mag-confirmacion"
      data-origen={pendiente.origen}
      className="rounded-lg border p-3"
    >
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs font-medium uppercase opacity-70">
          {origenDe(pendiente)}
        </span>
        <span className="text-xs opacity-60">
          caduca en {pendiente.caduca_en_s} s
        </span>
      </div>
      <p className="mt-1 font-mono text-sm break-all" data-testid="mag-confirmacion-operacion">
        {pendiente.operacion}
      </p>
      {pendiente.contexto !== "" && (
        <p className="text-xs opacity-60 break-all">{pendiente.contexto}</p>
      )}
      {pendiente.motivo !== "" && (
        <p className="mt-1 text-sm opacity-70">{pendiente.motivo}</p>
      )}
      <div className="mt-2 flex items-center gap-2">
        <Button
          color="primary"
          size="sm"
          isDisabled={ocupada !== ""}
          onPress={() => resolver("aprobar")}
        >
          Aprobar
        </Button>
        <Button
          size="sm"
          isDisabled={ocupada !== ""}
          onPress={() => resolver("denegar")}
        >
          Denegar
        </Button>
        {ocupada !== "" && (
          <span className="text-xs opacity-60">
            {ocupada === "aprobar" ? "aprobada" : "denegada"}
          </span>
        )}
      </div>
    </li>
  );
}

export default function MagConfirmaciones() {
  const [token, setToken] = React.useState(magToken);
  const [error, setError] = React.useState("");
  const { data: pendientes, isLoading } = useConfirmaciones();
  const { aprobar, denegar } = useResolverConfirmaciones();

  const resolver = (pendiente: ConfirmacionPendiente, veredicto: string) => {
    const accion =
      veredicto === "aprobar" ? aprobar.mutateAsync : denegar.mutateAsync;
    void intentar(
      async () => {
        await accion(pendiente.id);
      },
      (texto) => setError(texto),
      veredicto === "aprobar"
        ? "fallo al aprobar la confirmación"
        : "fallo al denegar la confirmación",
    );
  };

  if (!token) {
    return (
      <div className="flex flex-col gap-4 p-6 max-w-md">
        <h1 className="text-xl font-semibold">Confirmaciones pendientes</h1>
        <p className="text-sm opacity-70">
          Pega el token de <code>mag server</code> (solo esta pestaña).
        </p>
        <input
          type="password"
          aria-label="token mag"
          placeholder="token mag"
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
        <h1 className="text-xl font-semibold">Confirmaciones pendientes</h1>
        <p className="text-sm opacity-70">
          Lo que la puerta de ejecución está esperando que alguien confirme, de
          todas las superficies. Aprobarla la gasta una sola vez: repite la
          petición que la pidió.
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
      {isLoading && <p className="text-sm opacity-60">Cargando…</p>}
      {!isLoading && (pendientes ?? []).length === 0 && (
        <p data-testid="mag-confirmaciones-vacio" className="text-sm opacity-70">
          No hay nada pendiente.
        </p>
      )}
      <ul className="flex flex-col gap-2">
        {(pendientes ?? []).map((pendiente) => (
          <Fila
            key={pendiente.id}
            pendiente={pendiente}
            onResolver={resolver}
          />
        ))}
      </ul>
    </div>
  );
}
