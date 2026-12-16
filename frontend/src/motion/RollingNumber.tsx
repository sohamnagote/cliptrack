import { useEffect, useRef, useState } from "react";
import { useMotionPreferences } from "./settings";

interface RollingNumberProps {
  value: number;
  formatter?: (n: number) => string;
  durationMs?: number;
  className?: string;
}

export function RollingNumber({
  value,
  formatter = (n) => Math.round(n).toLocaleString(),
  durationMs = 420,
  className = "",
}: RollingNumberProps) {
  const [prefs] = useMotionPreferences();
  const [display, setDisplay] = useState<number>(value);
  const currentRef = useRef<number>(value);

  useEffect(() => {
    if (prefs.motion === "off" || durationMs <= 0) {
      currentRef.current = value;
      setDisplay(value);
      return;
    }

    const startVal = currentRef.current;
    const targetVal = value;
    if (startVal === targetVal) return;

    const effectiveMs = prefs.motion === "reduced" ? Math.min(180, durationMs) : durationMs;
    const startTime = performance.now();
    let rafId = 0;

    const tick = (now: number) => {
      const elapsed = now - startTime;
      const t = Math.min(1, elapsed / effectiveMs);
      // Cubic ease-out matching EASINGS.enter
      const eased = 1 - Math.pow(1 - t, 3);
      const next = startVal + (targetVal - startVal) * eased;
      currentRef.current = next;
      setDisplay(next);
      if (t < 1) {
        rafId = requestAnimationFrame(tick);
      } else {
        // Exact final value — zero rounding drift
        currentRef.current = targetVal;
        setDisplay(targetVal);
      }
    };

    rafId = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(rafId);
  }, [value, durationMs, prefs.motion]);

  return <span className={`tabular-nums ${className}`}>{formatter(display)}</span>;
}
