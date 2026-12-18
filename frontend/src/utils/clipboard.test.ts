import { describe, expect, it, vi } from "vitest";
import { canonicalReelUrl, copyTextReliably, formatReelLinks } from "./clipboard";

describe("clipboard & canonical URL", () => {
  it("builds canonical URLs and formats blank_line, no_gap, numbered", () => {
    const a = canonicalReelUrl("AAA");
    const b = canonicalReelUrl("BBB");
    expect(a).toBe("https://www.instagram.com/reel/AAA/");
    expect(formatReelLinks([a], "blank_line")).toBe(a);
    expect(formatReelLinks([a, b], "blank_line")).toBe(`${a}\n\n${b}`);
    expect(formatReelLinks([a, b], "no_gap")).toBe(`${a}\n${b}`);
    expect(formatReelLinks([a, b], "numbered")).toBe(`1. ${a}\n2. ${b}`);
  });

  it("uses Win32 bridge first and falls back on readback mismatch or failure", async () => {
    const r1 = await copyTextReliably("hello\nworld", {
      bridgeWrite: async () => true,
      bridgeRead: async () => "hello\r\nworld",
    });
    expect(r1).toEqual({ ok: true, method: "win32_bridge" });

    const navWrite = vi.fn(async () => {});
    const r2 = await copyTextReliably("hello", {
      bridgeWrite: async () => true,
      bridgeRead: async () => "WRONG",
      navigatorWrite: navWrite,
      navigatorRead: async () => "hello",
    });
    expect(r2).toEqual({ ok: true, method: "navigator" });
    expect(navWrite).toHaveBeenCalledWith("hello");

    const r3 = await copyTextReliably("hello", {
      bridgeWrite: async () => false,
      navigatorWrite: async () => {
        throw new Error("denied");
      },
      execCommandCopy: () => true,
    });
    expect(r3).toEqual({ ok: true, method: "exec_command" });

    const onManualFallback = vi.fn();
    const r4 = await copyTextReliably("hello", {
      bridgeWrite: async () => false,
      navigatorWrite: async () => {
        throw new Error("denied");
      },
      execCommandCopy: () => false,
      onManualFallback,
    });
    expect(r4).toEqual({ ok: false, method: "manual_dialog" });
    expect(onManualFallback).toHaveBeenCalledWith("hello");
  });
});
