// MultiAgentG: the tray of pending confirmations as the screens read it (P-044).
//
// The list is polled: a confirmation appears when some surface asks for it and
// expires on its own after five minutes, so the screen only has to keep asking.
// Resolving one invalidates the list, which is what removes it from the screen.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  aprobarConfirmacion,
  denegarConfirmacion,
  listarConfirmaciones,
} from "#/api/mag-confirmaciones";
import { magToken } from "#/routes/mag-api";

export const CONFIRMACIONES_QUERY_KEY = ["mag-confirmaciones"] as const;

// How often the tray is read again. A pending one lives five minutes, so this
// is about noticing it, not about precision.
const REFRESCO_MS = 5000;

export function useConfirmaciones() {
  // Without the token there is nothing to ask OUR backend for: the screen says
  // so instead of failing every poll.
  const conToken = magToken() !== "";

  return useQuery({
    queryKey: CONFIRMACIONES_QUERY_KEY,
    queryFn: listarConfirmaciones,
    enabled: conToken,
    refetchInterval: REFRESCO_MS,
    retry: false,
  });
}

export function useResolverConfirmaciones() {
  const queryClient = useQueryClient();
  const alResolver = () =>
    queryClient.invalidateQueries({ queryKey: CONFIRMACIONES_QUERY_KEY });

  const aprobar = useMutation({
    mutationFn: aprobarConfirmacion,
    onSuccess: alResolver,
  });

  const denegar = useMutation({
    mutationFn: denegarConfirmacion,
    onSuccess: alResolver,
  });

  return { aprobar, denegar };
}
