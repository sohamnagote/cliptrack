import { useState } from "react";
import { ChevronDown, Download, Loader2 } from "lucide-react";
import { runExportWithDialog, type ExportScope } from "../utils/exportRunner";

interface ExportSplitButtonProps {
  scope: ExportScope;
  rangeExpr: string;
  campaignId?: number | null;
  clipperId?: number | null;
  needsManualOnly?: boolean;
  verifiedOnly?: boolean;
  selectedReelIds?: number[];
  label?: string;
}

export function ExportSplitButton({
  scope,
  rangeExpr,
  campaignId,
  clipperId,
  needsManualOnly,
  verifiedOnly,
  selectedReelIds,
  label = "Export",
}: ExportSplitButtonProps) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);

  const trigger = async (format: "csv" | "xlsx", mode: "filtered" | "selected" | "all" = "filtered") => {
    setOpen(false);
    if (busy) return;
    setBusy(true);
    try {
      await runExportWithDialog({
        scope,
        format,
        range_expr: rangeExpr,
        campaign_id: campaignId,
        clipper_id: clipperId,
        needs_manual_only: needsManualOnly,
        verified_only: verifiedOnly,
        reel_ids: mode === "selected" ? selectedReelIds : undefined,
        export_all: mode === "all",
      });
    } finally {
      setBusy(false);
    }
  };

  const hasSelected = Boolean(selectedReelIds && selectedReelIds.length > 0);

  return (
    <div className="relative inline-flex">
      <button
        type="button"
        disabled={busy}
        onClick={() => void trigger("csv", hasSelected ? "selected" : "filtered")}
        title={`Export ${scope} as CSV (Ctrl+E)`}
        aria-label={`Export ${scope} as CSV`}
        className="ct-press inline-flex items-center gap-1.5 px-3 py-1.5 rounded-l-xl text-xs font-medium bg-white/5 hover:bg-white/10 text-slate-200 border border-white/10 disabled:opacity-50"
      >
        {busy ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Download className="w-3.5 h-3.5" />}
        <span>{hasSelected ? `Export (${selectedReelIds!.length})` : label}</span>
      </button>
      <button
        type="button"
        disabled={busy}
        onClick={() => setOpen((v) => !v)}
        aria-label="Export format options"
        aria-expanded={open}
        className="ct-press px-1.5 py-1.5 rounded-r-xl text-xs bg-white/5 hover:bg-white/10 text-slate-300 border border-l-0 border-white/10 disabled:opacity-50"
      >
        <ChevronDown className="w-3.5 h-3.5" />
      </button>

      {open && (
        <div className="absolute right-0 top-9 z-40 w-48 glass-panel p-1.5 space-y-1 shadow-2xl bg-[#0D1016]/95 text-xs">
          <button
            type="button"
            onClick={() => void trigger("csv", "filtered")}
            className="w-full text-left px-2.5 py-1.5 rounded-lg hover:bg-white/10 text-slate-200"
          >
            Export CSV (current view)
          </button>
          <button
            type="button"
            onClick={() => void trigger("xlsx", "filtered")}
            className="w-full text-left px-2.5 py-1.5 rounded-lg hover:bg-white/10 text-slate-200"
          >
            Export XLSX (Excel)
          </button>
          {hasSelected && (
            <>
              <button
                type="button"
                onClick={() => void trigger("csv", "selected")}
                className="w-full text-left px-2.5 py-1.5 rounded-lg hover:bg-white/10 text-teal-200"
              >
                Export Selected CSV ({selectedReelIds!.length})
              </button>
              <button
                type="button"
                onClick={() => void trigger("xlsx", "selected")}
                className="w-full text-left px-2.5 py-1.5 rounded-lg hover:bg-white/10 text-teal-200"
              >
                Export Selected XLSX ({selectedReelIds!.length})
              </button>
            </>
          )}
          {scope === "reels" && (
            <button
              type="button"
              onClick={() => void trigger("csv", "all")}
              className="w-full text-left px-2.5 py-1.5 rounded-lg hover:bg-white/10 text-[#98A2B3]"
            >
              Export All Reels (CSV)
            </button>
          )}
        </div>
      )}
    </div>
  );
}
