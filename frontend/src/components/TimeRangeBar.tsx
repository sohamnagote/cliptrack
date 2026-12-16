import { useState } from "react";
import { Calendar, Check, Sparkles } from "lucide-react";
import { api } from "../api/client";
import type { TimeParseResponse } from "../types";

const PRESETS = [
  "Today",
  "Yesterday",
  "7D",
  "30D",
  "This month",
  "Last month",
  "Campaign lifetime",
] as const;

interface TimeRangeBarProps {
  value: string;
  onChange: (expr: string) => void;
  campaignId?: number | null;
}

export function TimeRangeBar({ value, onChange, campaignId }: TimeRangeBarProps) {
  const [customOpen, setCustomOpen] = useState(false);
  const [draft, setDraft] = useState("");
  const [preview, setPreview] = useState<TimeParseResponse | null>(null);
  const [checking, setChecking] = useState(false);

  const handlePreview = async (expr: string) => {
    setDraft(expr);
    if (!expr.trim()) {
      setPreview(null);
      return;
    }
    setChecking(true);
    try {
      const res = await api.parseTime(expr, campaignId);
      setPreview(res);
    } catch {
      setPreview({ valid: false, error: "Could not parse range." });
    } finally {
      setChecking(false);
    }
  };

  const applyCustom = () => {
    if (preview?.valid && draft.trim()) {
      onChange(draft.trim());
      setCustomOpen(false);
    }
  };

  return (
    <div className="flex flex-wrap items-center gap-2">
      <div className="flex flex-wrap items-center gap-1 p-1 rounded-2xl bg-white/[0.05] border border-white/10">
        {PRESETS.map((preset) => {
          const active = value.toLowerCase() === preset.toLowerCase();
          return (
            <button
              key={preset}
              type="button"
              onClick={() => {
                setCustomOpen(false);
                onChange(preset);
              }}
              className={`px-3 py-1 rounded-full text-xs font-medium transition-all duration-150 ${
                active
                  ? "bg-[#0066cc] text-white"
                  : "text-[#6E6E73] dark:text-slate-400 hover:text-[#1D1D1F] dark:hover:text-white hover:bg-black/5 dark:hover:bg-white/10"
              }`}
            >
              {preset}
            </button>
          );
        })}
        <button
          type="button"
          onClick={() => setCustomOpen((o) => !o)}
          className={`flex items-center gap-1 px-3 py-1 rounded-full text-xs font-medium transition-all duration-150 ${
            customOpen || !PRESETS.some((p) => p.toLowerCase() === value.toLowerCase())
              ? "bg-[#0066cc] text-white"
              : "text-[#6E6E73] dark:text-slate-400 hover:text-[#1D1D1F] dark:hover:text-white hover:bg-black/5 dark:hover:bg-white/10"
          }`}
        >
          <Calendar className="w-3 h-3" />
          <span>Custom</span>
        </button>
      </div>

      {customOpen && (
        <div className="flex flex-wrap items-center gap-2 px-3 py-1.5 rounded-2xl glass-panel">
          <Sparkles className="w-3.5 h-3.5 text-cyan-300" />
          <input
            type="text"
            value={draft}
            onChange={(e) => void handlePreview(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") applyCustom();
            }}
            placeholder='Try "last 10 days", "this week", "dec 1 to dec 10"'
            className="bg-transparent text-xs text-slate-100 placeholder-slate-400 focus:outline-none w-64"
          />
          {checking && <span className="text-[11px] text-slate-400">Parsing...</span>}
          {!checking && preview && (
            <span
              className={`text-[11px] px-2 py-0.5 rounded-full ${
                preview.valid
                  ? "bg-emerald-500/15 text-emerald-300 border border-emerald-400/30"
                  : "bg-rose-500/15 text-rose-300 border border-rose-400/30"
              }`}
            >
              {preview.valid
                ? `${preview.label} (${preview.start_local?.slice(0, 10)} → ${preview.end_local?.slice(0, 10)})`
                : preview.error}
            </span>
          )}
          <button
            type="button"
            disabled={!preview?.valid}
            onClick={applyCustom}
            className="flex items-center gap-1 px-2.5 py-1 rounded-xl text-xs font-medium bg-cyan-400/20 text-cyan-200 border border-cyan-400/40 disabled:opacity-40"
          >
            <Check className="w-3 h-3" />
            Apply
          </button>
        </div>
      )}
    </div>
  );
}
