// MultiAgentG addition (not donor code): custom keybinds from /api/prefs.
// Additive: the vendor Ctrl+K listener stays; these are extra bindings.
import React from "react";
import { useCommandMenuStore } from "#/stores/command-menu-store";
import {
  applyColorTheme,
  persistColorTheme,
  readPersistedColorTheme,
} from "#/themes/color-themes";
import { magLlamada, magToken } from "#/routes/mag-api";

function coincide(e: KeyboardEvent, combo: string): boolean {
  const partes = combo.toLowerCase().split("+");
  const tecla = partes[partes.length - 1];
  const quiereCtrl = partes.includes("ctrl");
  const quiereShift = partes.includes("shift");
  const quiereAlt = partes.includes("alt");
  return (
    e.key.toLowerCase() === tecla &&
    (e.ctrlKey || e.metaKey) === quiereCtrl &&
    e.shiftKey === quiereShift &&
    e.altKey === quiereAlt
  );
}

export function alternarTema() {
  const actual = readPersistedColorTheme();
  const siguiente = actual === "mag-claro" ? "openhands-neutral" : "mag-claro";
  applyColorTheme(siguiente);
  persistColorTheme(siguiente);
}

export function useMagShortcuts() {
  const [atajos, setAtajos] = React.useState<Record<string, string>>({});
  React.useEffect(() => {
    if (!magToken()) return;
    magLlamada("/api/prefs")
      .then((p) => {
        const s = (p as { shortcuts?: Record<string, string> }).shortcuts;
        if (s) setAtajos(s);
      })
      .catch(() => undefined);
  }, []);
  React.useEffect(() => {
    if (Object.keys(atajos).length === 0) return undefined;
    const alPulsar = (e: KeyboardEvent) => {
      if (atajos.command_menu && coincide(e, atajos.command_menu)) {
        e.preventDefault();
        useCommandMenuStore.getState().open();
      }
      if (atajos.toggle_theme && coincide(e, atajos.toggle_theme)) {
        e.preventDefault();
        alternarTema();
      }
    };
    window.addEventListener("keydown", alPulsar);
    return () => window.removeEventListener("keydown", alPulsar);
  }, [atajos]);
}
