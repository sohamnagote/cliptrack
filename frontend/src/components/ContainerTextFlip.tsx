import { useLayoutEffect, useRef, useState } from "react";
import { AnimatePresence, m } from "framer-motion";
import { formatInrAmount, useUsdToInrRate } from "../utils/fxRate";

export interface ContainerTextFlipProps {
  /** Array of words/strings to cycle or flip between */
  words?: string[];
  /** Controlled index when driven externally (e.g. hover/proximity) */
  activeIndex?: number;
  /** Interval in ms when auto-cycling (ignored if activeIndex is provided) */
  interval?: number;
  className?: string;
  textClassName?: string;
  animationDuration?: number;
}

export function ContainerTextFlip({
  words = ["better", "modern", "awesome"],
  activeIndex,
  interval = 3000,
  className = "",
  textClassName = "",
  animationDuration = 280,
}: ContainerTextFlipProps) {
  const [internalIndex, setInternalIndex] = useState(0);
  const currentIndex = activeIndex !== undefined ? activeIndex % words.length : internalIndex;

  // Only auto-advance when uncontrolled
  useLayoutEffect(() => {
    if (activeIndex !== undefined || words.length <= 1) return;
    const timer = window.setInterval(() => {
      setInternalIndex((prev) => (prev + 1) % words.length);
    }, interval);
    return () => window.clearInterval(timer);
  }, [activeIndex, interval, words.length]);

  const currentWord = words[currentIndex] ?? "";

  return (
    <span className={`relative inline-flex items-center align-baseline whitespace-nowrap ${className}`}>
      <AnimatePresence mode="wait" initial={false}>
        <m.span
          key={`${currentWord}-${currentIndex}`}
          initial={{ opacity: 0, y: 6, filter: "blur(4px)" }}
          animate={{ opacity: 1, y: 0, filter: "blur(0px)" }}
          exit={{ opacity: 0, y: -6, filter: "blur(4px)" }}
          transition={{ duration: animationDuration / 1000, ease: [0.22, 1, 0.36, 1] }}
          className={`inline-block whitespace-nowrap tabular-nums ${textClassName}`}
        >
          {currentWord}
        </m.span>
      </AnimatePresence>
    </span>
  );
}

interface UsdMoneyProps {
  amount: number;
  currency?: string;
  /** Optional custom USD formatter (e.g. "$34.00" or "USD 34.00") */
  usdText?: string;
  className?: string;
}

/**
 * Displays a USD amount that smoothly flips to live INR (via ContainerTextFlip)
 * whenever the cursor hovers or moves near the amount.
 */
export function UsdMoney({ amount, currency = "USD", usdText, className = "" }: UsdMoneyProps) {
  const rate = useUsdToInrRate();
  const [hovered, setHovered] = useState(false);
  const timerRef = useRef<number | null>(null);

  const isUsd = currency.toUpperCase() === "USD" || currency === "$";
  const formattedUsd =
    usdText ??
    `${currency === "USD" ? "$" : `${currency} `}${amount.toLocaleString(undefined, {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    })}`;

  if (!isUsd) {
    return <span className={`tabular-nums ${className}`}>{formattedUsd}</span>;
  }

  const formattedInr = formatInrAmount(amount, rate);

  const handleEnter = () => {
    if (timerRef.current !== null) window.clearTimeout(timerRef.current);
    timerRef.current = window.setTimeout(() => setHovered(true), 180);
  };

  const handleLeave = () => {
    if (timerRef.current !== null) {
      window.clearTimeout(timerRef.current);
      timerRef.current = null;
    }
    setHovered(false);
  };

  return (
    <span
      onMouseEnter={handleEnter}
      onMouseLeave={handleLeave}
      title={`1 USD = ₹${rate.toFixed(2)} (auto-updated daily)`}
      className={`inline-flex items-center cursor-default ${className}`}
    >
      <ContainerTextFlip
        words={[formattedUsd, formattedInr]}
        activeIndex={hovered ? 1 : 0}
        animationDuration={320}
      />
    </span>
  );
}
