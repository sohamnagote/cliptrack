// @vitest-environment jsdom
import { render, screen, cleanup } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { RollingNumber } from "./RollingNumber";
import { updateMotionPreferences } from "./settings";
import { CursorEffects } from "./CursorEffects";

afterEach(() => {
  cleanup();
  updateMotionPreferences({ motion: "full", cursorEffects: true, performanceMode: "auto" });
});

describe("Motion system", () => {
  it("persists Full, Reduced, and Off motion modes to DOM dataset", () => {
    updateMotionPreferences({ motion: "reduced" });
    expect(document.documentElement.dataset.motion).toBe("reduced");
    updateMotionPreferences({ motion: "off" });
    expect(document.documentElement.dataset.motion).toBe("off");
    updateMotionPreferences({ motion: "full" });
    expect(document.documentElement.dataset.motion).toBe("full");
  });

  it("RollingNumber displays exact target value when motion is Off", () => {
    updateMotionPreferences({ motion: "off" });
    render(<RollingNumber value={15432} />);
    expect(screen.getByText("15,432")).toBeTruthy();
  });

  it("CursorEffects cleans up pointer listeners on unmount", () => {
    const addSpy = vi.spyOn(window, "addEventListener");
    const remSpy = vi.spyOn(window, "removeEventListener");
    updateMotionPreferences({ motion: "full", cursorEffects: true });

    const { unmount } = render(<CursorEffects />);
    expect(addSpy).toHaveBeenCalledWith("pointermove", expect.any(Function), { passive: true });
    unmount();
    expect(remSpy).toHaveBeenCalledWith("pointermove", expect.any(Function));

    addSpy.mockRestore();
    remSpy.mockRestore();
  });
});
