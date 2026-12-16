import { useId, useLayoutEffect, useRef, useState } from "react";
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
  animationDuration = 420,
}: ContainerTextFlipProps) {
  const id = useId();
  const [internalIndex, setInternalIndex] = useState(0);
  const currentIndex = activeIndex !== undefined ? activeIndex % words.length : internalIndex;
  const [width, setWidth] = useState<number | "auto">("auto");
  const textRef = useRef<HTMLSpanElement | null>(null);

  useLayoutEffect(() => {
    if (textRef.current) {
      setWidth(textRef.current.scrollWidth + 2);
    }
  }, [currentIndex, words]);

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
    <m.span
      layoutId={`container-flip-${id}`}
      animate={{ width }}
      transition={{ duration: animationDuration / 1000, ease: [0.22, 1, 0.36, 1] }}
      className={`relative inline-flex items-center overflow-hidden align-baseline whitespace-nowrap ${className}`}
    >
      <AnimatePresence mode="popLayout" initial={false}>
        <m.span
          key={`${currentWord}-${currentIndex}`}
          ref={textRef}
          initial={{ opacity: 0, y: 10, filter: "blur(6px)" }}
          animate={{ opacity: 1, y: 0, filter: "blur(0px)" }}
          exit={{ opacity: 0, y: -10, filter: "blur(6px)" }}
          transition={{ duration: animationDuration / 1000, ease: [0.22, 1, 0.36, 1] }}
          className={`inline-block whitespace-nowrap tabular-nums ${textClassName}`}
        >
          {currentWord}
        </m.span>
      </AnimatePresence>
    </m.span>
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
