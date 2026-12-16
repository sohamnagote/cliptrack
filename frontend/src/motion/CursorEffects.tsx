import { useEffect, useState } from "react";
import { m, useMotionValue, useSpring } from "framer-motion";
import { useMotionPreferences, usePerfDegradation } from "./settings";

export function CursorEffects() {
  const [prefs] = useMotionPreferences();
  const perf = usePerfDegradation();
  const [visible, setVisible] = useState(false);
  const [hoverInteractive, setHoverInteractive] = useState(false);
  const [pressed, setPressed] = useState(false);

  const rawX = useMotionValue(-100);
  const rawY = useMotionValue(-100);
  const x = useSpring(rawX, { stiffness: 520, damping: 36, mass: 0.4 });
  const y = useSpring(rawY, { stiffness: 520, damping: 36, mass: 0.4 });

  const enabled =
    prefs.motion === "full" &&
    prefs.cursorEffects &&
    (prefs.performanceMode === "always" || perf.tier < 3);

  useEffect(() => {
    if (!enabled) {
      setVisible(false);
      return;
    }

    const onMove = (e: PointerEvent) => {
      const target = e.target as HTMLElement | null;
      if (
        target &&
        (target.tagName === "INPUT" ||
          target.tagName === "TEXTAREA" ||
          target.tagName === "SELECT" ||
          target.isContentEditable)
      ) {
        setVisible(false);
        return;
      }
      rawX.set(e.clientX);
      rawY.set(e.clientY);
      setVisible(true);
      setHoverInteractive(
        Boolean(target?.closest("button, a, [role='button'], tr[class*='cursor-pointer']"))
      );
    };

    const onDown = () => setPressed(true);
    const onUp = () => setPressed(false);
    const onLeave = () => setVisible(false);

    window.addEventListener("pointermove", onMove, { passive: true });
    window.addEventListener("pointerdown", onDown, { passive: true });
    window.addEventListener("pointerup", onUp, { passive: true });
    document.addEventListener("mouseleave", onLeave);

    return () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerdown", onDown);
      window.removeEventListener("pointerup", onUp);
      document.removeEventListener("mouseleave", onLeave);
    };
  }, [enabled, rawX, rawY]);

  if (!enabled || !visible) return null;

  const scale = pressed ? 0.72 : hoverInteractive ? 1.55 : 1;

  return (
    <m.div
      aria-hidden="true"
      className="pointer-events-none fixed top-0 left-0 z-[9998] rounded-full border border-teal-400/35 bg-teal-400/[0.04]"
      style={{
        width: 28,
        height: 28,
        x,
        y,
        translateX: "-50%",
        translateY: "-50%",
      }}
      animate={{ scale }}
      transition={{ type: "spring", stiffness: 500, damping: 32 }}
    />
  );
}
