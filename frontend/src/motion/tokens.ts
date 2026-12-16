export const SPRINGS = {
  ui: { type: "spring" as const, stiffness: 600, damping: 40, mass: 1 },
  smooth: { type: "spring" as const, stiffness: 300, damping: 34, mass: 1 },
  gentle: { type: "spring" as const, stiffness: 180, damping: 26, mass: 1 },
  playful: { type: "spring" as const, stiffness: 400, damping: 20, mass: 1 },
};

export const EASINGS = {
  enter: [0.22, 1, 0.36, 1] as const,
  sheet: [0.32, 0.72, 0, 1] as const,
  exit: [0.4, 0, 1, 1] as const,
};

export const DURATIONS = {
  micro: 0.12,
  standard: 0.2,
  large: 0.32,
  exitScale: 0.65,
  stagger: 0.035,
  staggerCap: 0.4,
};

export const VARIANTS = {
  screenSwitch: {
    initial: { opacity: 0, y: 12 },
    animate: { opacity: 1, y: 0 },
    exit: { opacity: 0, y: -12 },
  },
  dialog: {
    initial: { opacity: 0, scale: 0.96 },
    animate: { opacity: 1, scale: 1 },
    exit: { opacity: 0, scale: 0.96 },
  },
  drawer: {
    initial: { x: "100%" },
    animate: { x: 0 },
    exit: { x: "100%" },
  },
};
