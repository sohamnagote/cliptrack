import fs from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";

function collectTsxFiles(dir: string): string[] {
  const out: string[] = [];
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      out.push(...collectTsxFiles(full));
    } else if (entry.isFile() && entry.name.endsWith(".tsx")) {
      out.push(full);
    }
  }
  return out;
}

describe("Button & Export hygiene checks", () => {
  it("contains no empty onClick, TODO handlers, or blob download hacks", () => {
    const srcRoot = path.resolve(__dirname, "..");
    const files = collectTsxFiles(srcRoot);
    expect(files.length).toBeGreaterThan(5);

    for (const f of files) {
      const text = fs.readFileSync(f, "utf8");
      expect(text, `${f} has empty onClick`).not.toMatch(/onClick=\{\(\)\s*=>\s*\{\s*\}\}/);
      expect(text, `${f} has TODO onClick`).not.toMatch(/onClick=.*TODO/i);
      expect(text, `${f} uses blob URL download`).not.toMatch(/URL\.createObjectURL/);
      expect(text, `${f} uses raw _blank target`).not.toMatch(/target="_blank"/);
    }
  });
});
