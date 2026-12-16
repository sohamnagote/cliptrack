import { useEffect, useRef, useState } from "react";
import { reportPerfSample, useMotionPreferences, usePerfDegradation } from "./settings";

export function DevFpsOverlay() {
  const [open, setOpen] = useState(false);
  const [prefs] = useMotionPreferences();
  const perf = usePerfDegradation();
  const frameTimesRef = useRef<number[]>([]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.shiftKey && e.key.toLowerCase() === "f") {
        e.preventDefault();
        setOpen((v) => !v);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  // Lightweight 3s rolling frame-time monitor for PerformanceMode Auto + Dev Overlay
  useEffect(() => {
    let rafId = 0;
    let last = performance.now();
    let lastReport = last;
    let currentTier: 0 | 1 | 2 | 3 = 0;

    const loop = (now: number) => {
      const dt = now - last;
      last = now;
      if (dt > 0 && dt < 250 && !document.hidden) {
        frameTimesRef.current.push(dt);
        if (frameTimesRef.current.length > 180) {
          frameTimesRef.current.shift();
        }
      }

      if (now - lastReport >= 1500 && frameTimesRef.current.length >= 15) {
        lastReport = now;
        const sorted = [...frameTimesRef.current].sort((a, b) => a - b);
        const p95 = sorted[Math.min(sorted.length - 1, Math.floor(sorted.length * 0.95))];
        const avg = sorted.reduce((s, x) => s + x, 0) / sorted.length;
        const fps = Math.round(1000 / Math.max(1, avg));
        const refreshHz = fps > 90 ? 120 : 60;
        const budget = refreshHz >= 120 ? 8.3 : 16.6;
        const missed = sorted.filter((x) => x > budget).length / sorted.length;

        let reason: string | null = null;
        if (prefs.performanceMode === "auto") {
          if (missed > 0.1 && currentTier < 3) {
            currentTier = (currentTier + 1) as 0 | 1 | 2 | 3;
            reason = `>${Math.round(missed * 100)}% frames exceeded ${budget}ms (${refreshHz}Hz budget)`;
          } else if (missed < 0.03 && currentTier > 0) {
            currentTier = (currentTier - 1) as 0 | 1 | 2 | 3;
          }
        } else {
          currentTier = 0;
        }

        reportPerfSample({
          tier: currentTier,
          reason,
          fps,
          p95FrameMs: Number(p95.toFixed(1)),
          refreshHz,
        });
      }

      rafId = requestAnimationFrame(loop);
    };

    rafId = requestAnimationFrame(loop);
    return () => cancelAnimationFrame(rafId);
  }, [prefs.performanceMode]);

  if (!open) return null;

  const isLong = perf.p95FrameMs > (perf.refreshHz >= 120 ? 8.3 : 16.6);

  return (
    <div className="fixed top-14 right-4 z-[9999] glass-panel px-3.5 py-2.5 text-[11px] font-mono tabular-nums space-y-1 shadow-2xl border border-teal-400/35">
      <div className="flex items-center justify-between gap-4">
        <span className="text-teal-300 font-semibold">Perf Monitor (Ctrl+Shift+F)</span>
        <span className="text-slate-400">{perf.refreshHz} Hz</span>
      </div>
      <div className="flex items-center gap-3">
        <span>FPS: <strong className="text-white">{perf.fps}</strong></span>
        <span className={isLong ? "text-rose-300" : "text-emerald-300"}>
          p95: {perf.p95FrameMs} ms
        </span>
      </div>
      <div className="text-slate-400">
        Mode: {prefs.performanceMode} · Tier {perf.tier}
        {perf.reason ? ` (${perf.reason})` : ""}
      </div>
    </div>
  );
}
