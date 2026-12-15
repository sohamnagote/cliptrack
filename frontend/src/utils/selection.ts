export interface SelectionState {
  selectedIds: number[];
  anchorId: number | null;
}

export interface SelectionModifiers {
  shiftKey?: boolean;
  ctrlOrMetaKey?: boolean;
}

/**
 * Pure selection handler supporting plain toggle, Ctrl/Cmd toggle, and Shift range select.
 */
export function applySelectionClick(
  state: SelectionState,
  orderedIds: readonly number[],
  clickedId: number,
  mods: SelectionModifiers = {}
): SelectionState {
  const current = new Set(state.selectedIds);

  if (mods.shiftKey && state.anchorId !== null) {
    const startIdx = orderedIds.indexOf(state.anchorId);
    const endIdx = orderedIds.indexOf(clickedId);
    if (startIdx !== -1 && endIdx !== -1) {
      const [lo, hi] = startIdx <= endIdx ? [startIdx, endIdx] : [endIdx, startIdx];
      for (let i = lo; i <= hi; i += 1) {
        current.add(orderedIds[i]);
      }
      return { selectedIds: Array.from(current), anchorId: state.anchorId };
    }
  }

  if (current.has(clickedId)) {
    current.delete(clickedId);
  } else {
    current.add(clickedId);
  }

  return {
    selectedIds: Array.from(current),
    anchorId: clickedId,
  };
}

/**
 * Header checkbox toggle: selects all visibleIds if not all selected, otherwise clears visibleIds.
 */
export function toggleSelectAllInView(
  selectedIds: readonly number[],
  visibleIds: readonly number[]
): number[] {
  if (visibleIds.length === 0) return [...selectedIds];
  const current = new Set(selectedIds);
  const allVisibleSelected = visibleIds.every((id) => current.has(id));
  if (allVisibleSelected) {
    for (const id of visibleIds) {
      current.delete(id);
    }
  } else {
    for (const id of visibleIds) {
      current.add(id);
    }
  }
  return Array.from(current);
}
