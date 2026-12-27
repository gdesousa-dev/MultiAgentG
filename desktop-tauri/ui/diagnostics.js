// The diagnostics page: one button, one command, and what came of it.
// Of the page itself only the three numbers of `performance.memory` are read.

const MEMORY = {
  used_js_heap_bytes: "usedJSHeapSize",
  total_js_heap_bytes: "totalJSHeapSize",
  js_heap_limit_bytes: "jsHeapSizeLimit",
};

const OUTCOMES = {
  complete: "Complete",
  partial: "Partial: some processes gave nothing",
  error: "Error: no bundle was written",
};

/** The three numbers, or null when this WebView does not give all of them. */
export function webviewMemory(performance) {
  const values = {};
  for (const [name, source] of Object.entries(MEMORY)) {
    const value = performance?.memory?.[source];
    if (typeof value !== "number" || !Number.isFinite(value) || value < 0) {
      return null;
    }
    values[name] = value;
  }
  return values;
}

function render(document, report) {
  document.getElementById("status").textContent =
    OUTCOMES[report.outcome] ?? OUTCOMES.error;
  document.getElementById("path").textContent = report.path ?? "";
  const list = document.getElementById("processes");
  list.replaceChildren(
    ...Object.entries(report.processes ?? {}).map(([name, process]) => {
      const item = document.createElement("li");
      item.textContent = `${name}: ${process.status} (${process.reason})`;
      return item;
    }),
  );
}

export function start(document, invoke, performance) {
  const button = /** @type {HTMLButtonElement} */ (
    document.getElementById("capture")
  );
  button.addEventListener("click", async () => {
    button.disabled = true;
    render(document, { outcome: "", path: "", processes: {} });
    document.getElementById("status").textContent = "Capturing…";
    try {
      render(
        document,
        await invoke("capture_aggregate_diagnostics", {
          webview: webviewMemory(performance),
        }),
      );
    } catch {
      render(document, { outcome: "error", path: "", processes: {} });
    } finally {
      button.disabled = false;
    }
  });
}

const tauri = /** @type {any} */ (globalThis).__TAURI__;
if (tauri) start(document, tauri.core.invoke, performance);
