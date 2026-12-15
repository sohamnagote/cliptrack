import { describe, expect, it } from "vitest";
import { applySelectionClick, toggleSelectAllInView } from "./selection";

describe("multi-select selection logic", () => {
  const ordered = [10, 20, 30, 40, 50];

  it("toggles individual items and sets anchor", () => {
    const s1 = applySelectionClick({ selectedIds: [], anchorId: null }, ordered, 20);
    expect(s1.selectedIds).toEqual([20]);
    expect(s1.anchorId).toBe(20);

    const s2 = applySelectionClick(s1, ordered, 40, { ctrlOrMetaKey: true });
    expect(s2.selectedIds).toEqual([20, 40]);

    const s3 = applySelectionClick(s2, ordered, 20);
    expect(s3.selectedIds).toEqual([40]);
  });

  it("selects contiguous range on Shift-click", () => {
    const s1 = applySelectionClick({ selectedIds: [], anchorId: null }, ordered, 20);
    const s2 = applySelectionClick(s1, ordered, 40, { shiftKey: true });
    expect(s2.selectedIds).toEqual([20, 30, 40]);

    // Reverse range shift-click
    const s3 = applySelectionClick({ selectedIds: [40], anchorId: 40 }, ordered, 10, { shiftKey: true });
    expect(new Set(s3.selectedIds)).toEqual(new Set([10, 20, 30, 40]));
  });

  it("toggles select all in current view", () => {
    const all = toggleSelectAllInView([], ordered);
    expect(all).toEqual([10, 20, 30, 40, 50]);

    const cleared = toggleSelectAllInView(all, ordered);
    expect(cleared).toEqual([]);
  });
});
