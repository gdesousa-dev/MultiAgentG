// What a subagent waits to have confirmed, shown over whatever screen is open:
// its run is stopped until the user answers, and the conversation it works for
// shows nothing of it. The entries are those of the one tray of confirmations
// (ADR-0087), answered through the same routes.
import { useTranslation } from "react-i18next";
import { Button } from "@heroui/react";

import {
  useConfirmaciones,
  useResolverConfirmaciones,
} from "#/hooks/query/use-confirmaciones";
import { I18nKey } from "#/i18n/declaration";

export function MagSubagentAsks() {
  const { t } = useTranslation("openhands");
  const { data } = useConfirmaciones();
  const { aprobar, denegar } = useResolverConfirmaciones();
  const asks = (data ?? []).filter((entry) => entry.origen === "subagent");

  if (asks.length === 0) return null;
  return (
    <ul
      data-testid="mag-subagent-asks"
      role="alert"
      className="fixed bottom-4 right-4 z-50 flex max-h-[60vh] max-w-md flex-col gap-2 overflow-auto"
    >
      {asks.map((entry) => (
        <li key={entry.id} className="rounded-lg border bg-base p-3 shadow-lg">
          <p className="whitespace-pre-wrap break-all font-mono text-sm">
            {entry.operacion}
          </p>
          <div className="mt-2 flex gap-2">
            <Button
              color="primary"
              size="sm"
              onPress={() => aprobar.mutate(entry.id)}
            >
              {t(I18nKey.MAG$CONFIRMATIONS_APPROVE)}
            </Button>
            <Button size="sm" onPress={() => denegar.mutate(entry.id)}>
              {t(I18nKey.MAG$CONFIRMATIONS_DENY)}
            </Button>
          </div>
        </li>
      ))}
    </ul>
  );
}
