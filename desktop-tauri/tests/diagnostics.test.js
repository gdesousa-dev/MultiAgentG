import { readFileSync } from "node:fs";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { start, webviewMemory } from "../ui/diagnostics.js";

const page = readFileSync("ui/diagnostics.html", "utf8");
const performance = {
  memory: { usedJSHeapSize: 1, totalJSHeapSize: 2, jsHeapSizeLimit: 3 },
};
const text = (id) => document.getElementById(id).textContent;

async function press(invoke) {
  start(document, invoke, performance);
  document.getElementById("capture").click();
  await vi.waitFor(() =>
    expect(document.getElementById("capture").disabled).toBe(false),
  );
}

beforeEach(() => {
  document.documentElement.innerHTML = page;
});

describe("webviewMemory", () => {
  it("takes the three numbers and nothing else", () => {
    const memory = { ...performance.memory, url: "secret-sentinel" };
    expect(webviewMemory({ memory })).toEqual({
      used_js_heap_bytes: 1,
      total_js_heap_bytes: 2,
      js_heap_limit_bytes: 3,
    });
  });

  it.each([
    undefined,
    { usedJSHeapSize: 1 },
    { usedJSHeapSize: "1", totalJSHeapSize: 2, jsHeapSizeLimit: 3 },
    { usedJSHeapSize: NaN, totalJSHeapSize: 2, jsHeapSizeLimit: 3 },
    { usedJSHeapSize: 1, totalJSHeapSize: Infinity, jsHeapSizeLimit: 3 },
  ])("is nothing when a field is not a finite number: %o", (memory) => {
    expect(webviewMemory({ memory })).toBeNull();
  });
});

describe("the diagnostics page", () => {
  it("runs the command once and shows the path and each status", async () => {
    const invoke = vi.fn().mockResolvedValue({
      outcome: "partial",
      path: "/state/diagnostics/desktop-1-2.diagnostics.zip",
      processes: {
        server: { status: "error", reason: "refused" },
        rust: { status: "success", reason: "ok" },
      },
    });

    await press(invoke);

    expect(invoke.mock.calls).toEqual([
      [
        "capture_aggregate_diagnostics",
        { webview: webviewMemory(performance) },
      ],
    ]);
    expect(text("status")).toContain("Partial");
    expect(text("path")).toBe("/state/diagnostics/desktop-1-2.diagnostics.zip");
    expect(text("processes")).toBe("server: error (refused)rust: success (ok)");
  });

  it("says complete, and says an error without the failure's text", async () => {
    await press(
      vi.fn().mockResolvedValue({ outcome: "complete", path: "p" }),
    );
    expect(text("status")).toBe("Complete");

    document.documentElement.innerHTML = page;
    await press(vi.fn().mockRejectedValue("secret-sentinel"));

    expect(text("status")).toContain("Error");
    expect(document.body.textContent).not.toContain("secret-sentinel");
    expect(text("path")).toBe("");
  });
});
