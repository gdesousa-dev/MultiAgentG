/**
 * Source of truth for "is a newer Agent Canvas published?". Isolated here so
 * the release channel can change without touching the query hook or the
 * settings update card.
 */
export const AGENT_CANVAS_RELEASE_NOTES_URL =
  "https://github.com/OpenHands/OpenHands/releases";

/** Literal shell commands — intentionally not localized. */
export const AGENT_CANVAS_UPDATE_COMMANDS = {
  npm: "npm install -g @openhands/agent-canvas@latest",
  docker: "docker pull ghcr.io/openhands/agent-canvas:latest",
} as const;

/**
 * MultiAgentG does not phone home: updates are managed by the product
 * installer, so the canvas never asks the npm registry which version of the
 * original package is the latest. Callers (the sidebar tile and the settings
 * update card) already render a rejected query quietly.
 */
export async function fetchLatestAgentCanvasVersion(
  _signal?: AbortSignal,
): Promise<string> {
  throw new Error("updates are managed by the MultiAgentG installer");
}
