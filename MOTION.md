# ClipTrack Motion System (`MOTION.md`)

All interactive transitions and feedback in ClipTrack are driven by `src/motion/tokens.ts` and `src/motion/settings.ts`.

## Springs
- **`SPRINGS.ui`**: `{ stiffness: 600, damping: 40, mass: 1 }` — buttons, chips, nav pill `layoutId`, toggles.
- **`SPRINGS.smooth`**: `{ stiffness: 300, damping: 34, mass: 1 }` — panels, drawers, dialogs.
- **`SPRINGS.gentle`**: `{ stiffness: 180, damping: 26, mass: 1 }` — screen switches and large surfaces.
- **`SPRINGS.playful`**: `{ stiffness: 400, damping: 20, mass: 1 }` — signature completion pops.

## Easings & Durations
- `enter`: `cubic-bezier(0.22, 1, 0.36, 1)` (`200ms` standard, `120ms` micro, `320ms` large).
- `sheet`: `cubic-bezier(0.32, 0.72, 0, 1)`.
- `exit`: `cubic-bezier(0.4, 0, 1, 1)` (~65% of enter duration).
- Stagger: `35ms` per item, capped at `400ms` total.

## Performance Mode (`Auto | Always on | Off`)
- `Auto` measures frame times in a rolling window (`DevFpsOverlay.tsx` / `settings.ts`).
- If `>10%` of frames exceed budget (`16.6ms` at 60Hz, `8.3ms` at 120Hz+), it steps down:
  1. Tier 1: reduces backdrop blur (`--blur-panel: 8px`).
  2. Tier 2: pauses animated mesh blobs.
  3. Tier 3: disables cursor halo (`CursorEffects`).
- Press `Ctrl+Shift+F` anytime to inspect live FPS, p95 frame time, and refresh rate.
- Press `Ctrl+Shift+L` (or navigate to `#motion-lab`) to open the Motion Lab sandbox.
