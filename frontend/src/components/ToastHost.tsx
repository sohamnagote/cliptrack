import { useEffect, useState } from "react";
import { AlertTriangle, CheckCircle2, ExternalLink, FolderOpen, RotateCcw, X } from "lucide-react";

export interface AppToast {
  id: string;
  tone: "success" | "error" | "info";
  title: string;
  detail?: string;
  actionLabel?: string;
  onAction?: () => void;
  secondaryLabel?: string;
  onSecondary?: () => void;
  durationMs?: number;
}

type Listener = (items: AppToast[]) => void;
let toasts: AppToast[] = [];
const listeners = new Set<Listener>();

function emit() {
  for (const l of listeners) l([...toasts]);
}

export function pushToast(toast: Omit<AppToast, "id">): string {
  const id = `t-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
  const item: AppToast = { id, ...toast };
  toasts = [...toasts, item];
  emit();
  const ms = toast.durationMs ?? (toast.tone === "error" ? 9000 : 6000);
  if (ms > 0) {
    window.setTimeout(() => dismissToast(id), ms);
  }
  return id;
}

export function dismissToast(id: string): void {
  toasts = toasts.filter((t) => t.id !== id);
  emit();
}

export function ToastHost() {
  const [items, setItems] = useState<AppToast[]>(toasts);

  useEffect(() => {
    listeners.add(setItems);
    return () => {
      listeners.delete(setItems);
    };
  }, []);

  if (items.length === 0) return null;

  return (
    <div
      aria-live="polite"
      className="fixed bottom-5 right-5 z-50 flex flex-col gap-2 max-w-md pointer-events-none"
    >
      {items.map((t) => (
        <div
          key={t.id}
          className={`pointer-events-auto glass-panel px-4 py-3 flex items-start gap-3 shadow-2xl border ${
            t.tone === "error"
              ? "border-rose-400/40"
              : t.tone === "success"
                ? "border-emerald-400/35"
                : "border-teal-400/35"
          }`}
        >
          {t.tone === "error" ? (
            <AlertTriangle className="w-4 h-4 text-rose-400 shrink-0 mt-0.5" />
          ) : (
            <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0 mt-0.5" />
          )}
          <div className="min-w-0 flex-1 space-y-1">
            <div className="text-xs font-semibold text-white">{t.title}</div>
            {t.detail && <div className="text-[11px] text-[#98A2B3] break-all">{t.detail}</div>}
            {(t.actionLabel || t.secondaryLabel) && (
              <div className="flex flex-wrap items-center gap-2 pt-1">
                {t.actionLabel && t.onAction && (
                  <button
                    type="button"
                    onClick={t.onAction}
                    className="ct-press inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-[11px] font-medium bg-teal-500/20 hover:bg-teal-500/30 text-teal-200 border border-teal-400/35"
                  >
                    {t.tone === "error" ? (
                      <RotateCcw className="w-3 h-3" />
                    ) : (
                      <ExternalLink className="w-3 h-3" />
                    )}
                    {t.actionLabel}
                  </button>
                )}
                {t.secondaryLabel && t.onSecondary && (
                  <button
                    type="button"
                    onClick={t.onSecondary}
                    className="ct-press inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-[11px] font-medium bg-white/10 hover:bg-white/15 text-slate-200"
                  >
                    <FolderOpen className="w-3 h-3" />
                    {t.secondaryLabel}
                  </button>
                )}
              </div>
            )}
          </div>
          <button
            type="button"
            onClick={() => dismissToast(t.id)}
            aria-label="Dismiss notification"
            className="p-1 rounded-lg text-[#98A2B3] hover:text-white"
          >
            <X className="w-3.5 h-3.5" />
          </button>
        </div>
      ))}
    </div>
  );
}
