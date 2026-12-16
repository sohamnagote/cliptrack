import { useEffect, useState } from "react";

export type MotionMode = "full" | "reduced" | "off";
export type PerformanceMode = "auto" | "always" | "off";

export interface MotionPreferences {
  motion: MotionMode;
  cursorEffects: boolean;
  performanceMode: PerformanceMode;
}

export interface PerfDegradationState {
  tier: 0 | 1 | 2 | 3; // 0=full, 1=reduced blur, 2=static mesh, 3=no cursor effects
  reason: string | null;
  fps: number;
  p95FrameMs: number;
  refreshHz: number;
}

const PREFS_KEY = "cliptrack_motion_prefs_v1";

function defaultMotionMode(): MotionMode {
  if (typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) {
    return "reduced";
  }
  return "full";
}

function loadPrefs(): MotionPreferences {
  try {
    const raw = localStorage.getItem(PREFS_KEY);
    if (!raw) {
      return { motion: defaultMotionMode(), cursorEffects: true, performanceMode: "auto" };
    }
    const parsed = JSON.parse(raw) as Partial<MotionPreferences>;
    return {
      motion: parsed.motion === "reduced" || parsed.motion === "off" ? parsed.motion : "full",
      cursorEffects: parsed.cursorEffects !== false,
      performanceMode:
        parsed.performanceMode === "always" || parsed.performanceMode === "off"
          ? parsed.performanceMode
          : "auto",
    };
  } catch {
    return { motion: defaultMotionMode(), cursorEffects: true, performanceMode: "auto" };
  }
}

let currentPrefs: MotionPreferences = loadPrefs();
let currentPerf: PerfDegradationState = {
  tier: 0,
  reason: null,
  fps: 60,
  p95FrameMs: 8.0,
  refreshHz: 60,
};

const prefListeners = new Set<(p: MotionPreferences) => void>();
const perfListeners = new Set<(s: PerfDegradationState) => void>();

function applyDomMotionClasses(prefs: MotionPreferences, perf: PerfDegradationState) {
  if (typeof document === "undefined") return;
  const root = document.documentElement;
  root.dataset.motion = prefs.motion;
  const effectiveTier =
    prefs.performanceMode === "off" ? 0 : prefs.performanceMode === "always" ? 2 : perf.tier;
  root.dataset.perfTier = String(effectiveTier);
}

applyDomMotionClasses(currentPrefs, currentPerf);

export function getMotionPreferences(): MotionPreferences {
  return currentPrefs;
}

export function updateMotionPreferences(patch: Partial<MotionPreferences>): void {
  currentPrefs = { ...currentPrefs, ...patch };
  try {
    localStorage.setItem(PREFS_KEY, JSON.stringify(currentPrefs));
  } catch {
    // ignore storage errors
  }
  applyDomMotionClasses(currentPrefs, currentPerf);
  for (const fn of prefListeners) fn(currentPrefs);
}

export function useMotionPreferences(): [MotionPreferences, (patch: Partial<MotionPreferences>) => void] {
  const [prefs, setPrefs] = useState<MotionPreferences>(currentPrefs);
  useEffect(() => {
    prefListeners.add(setPrefs);
    return () => {
      prefListeners.delete(setPrefs);
    };
  }, []);
  return [prefs, updateMotionPreferences];
}

export function reportPerfSample(next: PerfDegradationState): void {
  currentPerf = next;
  applyDomMotionClasses(currentPrefs, currentPerf);
  for (const fn of perfListeners) fn(currentPerf);
}

export function usePerfDegradation(): PerfDegradationState {
  const [state, setState] = useState<PerfDegradationState>(currentPerf);
  useEffect(() => {
    perfListeners.add(setState);
    return () => {
      perfListeners.delete(setState);
    };
  }, []);
  return state;
}
