import { describe, expect, it } from "vitest";
import { formatCompactNumber, formatExactNumber } from "./numberFormat";

describe("numberFormat", () => {
  it("formats exact and compact numbers consistently including 0 and null", () => {
    expect(formatExactNumber(null)).toBe("—");
    expect(formatCompactNumber(null)).toBe("—");

    expect(formatExactNumber(0)).toBe("0");
    expect(formatCompactNumber(0)).toBe("0");

    expect(formatExactNumber(999)).toBe("999");
    expect(formatCompactNumber(999)).toBe("999");

    expect(formatExactNumber(1000)).toBe("1,000");
    expect(formatCompactNumber(1000)).toBe("1K");

    expect(formatExactNumber(12345)).toBe("12,345");
    expect(formatCompactNumber(12345)).toBe("12.3K");

    expect(formatExactNumber(1234567)).toBe("1,234,567");
    expect(formatCompactNumber(1234567)).toBe("1.2M");
  });
});
