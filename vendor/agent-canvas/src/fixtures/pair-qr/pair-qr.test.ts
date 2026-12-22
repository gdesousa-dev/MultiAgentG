import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import jsQR from "jsqr";

interface PairMatrix {
  url: string;
  matrix: boolean[][];
}

// The one matrix artifact is the production one at the repository root: this
// test reads it through its repository path instead of keeping a second copy
// under the Canvas tree.
const FIXTURE = resolve(
  process.cwd(),
  "../../tests/fixtures/pair-qr/matrix.json",
);

const SCALE = 8;

// The fixture's URL is pinned here as well: the decode is only sound when it
// is compared with the literal, not with whatever the artifact happens to say.
const FIXED_URL = "http://127.0.0.1:8137/pair/0123456789abcdef0123456789abcdef";

function readPairMatrix(): PairMatrix {
  return JSON.parse(readFileSync(FIXTURE, "utf8")) as PairMatrix;
}

function toRgba(matrix: boolean[][]): {
  pixels: Uint8ClampedArray;
  size: number;
} {
  const size = matrix.length * SCALE;
  const pixels = new Uint8ClampedArray(size * size * 4);
  matrix.forEach((row, y) => {
    row.forEach((dark, x) => {
      for (let dy = 0; dy < SCALE; dy += 1) {
        for (let dx = 0; dx < SCALE; dx += 1) {
          const offset = ((y * SCALE + dy) * size + (x * SCALE + dx)) * 4;
          const value = dark ? 0 : 255;
          pixels[offset] = value;
          pixels[offset + 1] = value;
          pixels[offset + 2] = value;
          pixels[offset + 3] = 255;
        }
      }
    });
  });
  return { pixels, size };
}

describe("pair QR matrix", () => {
  it("decodes the production matrix to the exact pairing URL", () => {
    const { url, matrix } = readPairMatrix();
    expect(url).toBe(FIXED_URL);
    const { pixels, size } = toRgba(matrix);
    const decoded = jsQR(pixels, size, size);
    expect(decoded).not.toBeNull();
    expect(decoded?.data).toBe(FIXED_URL);
  });

  it("is square and keeps the four-module quiet zone", () => {
    const { matrix } = readPairMatrix();
    expect(matrix.length).toBeGreaterThan(0);
    for (const row of matrix) {
      expect(row).toHaveLength(matrix.length);
    }
    const quietRows = [...matrix.slice(0, 4), ...matrix.slice(-4)];
    for (const row of quietRows) {
      expect(row.some(Boolean)).toBe(false);
    }
    for (const row of matrix) {
      expect(row.slice(0, 4).some(Boolean)).toBe(false);
      expect(row.slice(-4).some(Boolean)).toBe(false);
    }
  });
});
