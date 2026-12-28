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
  listarRecordadas,
  olvidarRecordada,
  responderConfirmacion,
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

export function useRecordadas() {
  return useQuery({
    queryKey: [...CONFIRMACIONES_QUERY_KEY, "recordadas"],
    queryFn: listarRecordadas,
    enabled: magToken() !== "",
    refetchInterval: REFRESCO_MS,
    retry: false,
  });
}

export function useResolverConfirmaciones() {
  const queryClient = useQueryClient();
  const alResolver = () =>
    queryClient.invalidateQueries({ queryKey: CONFIRMACIONES_QUERY_KEY });

  const aprobar = useMutation({
    mutationFn: (id: string) => aprobarConfirmacion(id),
    onSuccess: alResolver,
  });

  const siempre = useMutation({
    mutationFn: (id: string) => aprobarConfirmacion(id, true),
    onSuccess: alResolver,
  });

  const olvidar = useMutation({
    mutationFn: olvidarRecordada,
    onSuccess: alResolver,
  });

  const denegar = useMutation({
    mutationFn: denegarConfirmacion,
    onSuccess: alResolver,
  });

  // Answering a question is resolving it like approving: the list is asked
  // again, which is what takes the answered one off the screen.
  const responder = useMutation({
    mutationFn: ({ id, opcion }: { id: string; opcion: string }) =>
      responderConfirmacion(id, opcion),
    onSuccess: alResolver,
  });

  return { aprobar, siempre, olvidar, denegar, responder };
}
