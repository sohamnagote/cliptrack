import { RollingNumber } from "../motion/RollingNumber";

interface AnimatedNumberProps {
  value: number;
  formatter?: (n: number) => string;
  className?: string;
}

export function AnimatedNumber({ value, formatter, className = "" }: AnimatedNumberProps) {
  return <RollingNumber value={value} formatter={formatter} className={className} />;
}
