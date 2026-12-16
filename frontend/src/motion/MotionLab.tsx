import { useState } from "react";
import { m } from "framer-motion";
import { CheckCircle2, Clock, Loader2, AlertTriangle } from "lucide-react";
import { RollingNumber } from "./RollingNumber";
import { SPRINGS } from "./tokens";

export function MotionLab({ onClose }: { onClose: () => void }) {
  const [counter, setCounter] = useState(12450);
  const [status, setStatus] = useState<"queued" | "fetching" | "done" | "failed">("queued");

  return (
    <div className="space-y-5 pb-12">
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-lg font-semibold text-white">Motion Lab (Dev)</h2>
          <p className="text-xs text-[#98A2B3]">Interactive sandbox for springs, rolling numbers, and status morphs.</p>
        </div>
        <button
          type="button"
          onClick={onClose}
          className="ct-press px-3 py-1.5 rounded-xl text-xs bg-white/10 text-white"
        >
          Back to App
        </button>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <div className="glass-panel p-5 space-y-3">
          <h3 className="text-sm font-semibold text-white">RollingNumber Odometer</h3>
          <div className="text-3xl font-semibold text-teal-300">
            <RollingNumber value={counter} />
          </div>
          <div className="flex gap-2">
            <button
              type="button"
              onClick={() => setCounter((c) => c + 1250)}
              className="ct-press px-3 py-1.5 rounded-xl text-xs bg-teal-600 text-white"
            >
              +1,250
            </button>
            <button
              type="button"
              onClick={() => setCounter((c) => Math.max(0, c - 900))}
              className="ct-press px-3 py-1.5 rounded-xl text-xs bg-white/10 text-slate-200"
            >
              -900
            </button>
          </div>
        </div>

        <div className="glass-panel p-5 space-y-3">
          <h3 className="text-sm font-semibold text-white">Status Chip Morph</h3>
          <div className="flex items-center gap-2">
            {(["queued", "fetching", "done", "failed"] as const).map((s) => (
              <button
                key={s}
                type="button"
                onClick={() => setStatus(s)}
                className={`ct-press px-2.5 py-1 rounded-lg text-xs capitalize ${
                  status === s ? "bg-teal-500/25 text-teal-200 border border-teal-400/40" : "bg-white/5 text-slate-300"
                }`}
              >
                {s}
              </button>
            ))}
          </div>
          <m.div
            key={status}
            initial={{ opacity: 0.6, scale: 0.94 }}
            animate={{ opacity: 1, scale: 1 }}
            transition={SPRINGS.playful}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full text-xs border border-white/15 bg-white/10"
          >
            {status === "queued" && <Clock className="w-3.5 h-3.5 text-slate-300" />}
            {status === "fetching" && <Loader2 className="w-3.5 h-3.5 text-teal-300 animate-spin" />}
            {status === "done" && <CheckCircle2 className="w-3.5 h-3.5 text-emerald-300" />}
            {status === "failed" && <AlertTriangle className="w-3.5 h-3.5 text-rose-300" />}
            <span className="capitalize text-white">{status}</span>
          </m.div>
        </div>
      </div>
    </div>
  );
}
