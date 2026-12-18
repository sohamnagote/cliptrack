import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Check,
  ChevronDown,
  Copy,
  Download,
  Film,
  Loader2,
  Plus,
  RefreshCw,
  RotateCcw,
  Trash2,
  Upload,
  UserCheck,
  X,
} from "lucide-react";
import { api } from "../api/client";
import { ExportSplitButton } from "../components/ExportSplitButton";
import { ReelDrawer } from "../components/ReelDrawer";
import { ReelsTable } from "../components/ReelsTable";
import { TimeRangeBar } from "../components/TimeRangeBar";
import { pushToast } from "../components/ToastHost";
import type { CampaignItem, ClipperItem, CopyFormat, ReelListItem } from "../types";
import { COPY_FORMAT_LABELS, copyTextReliably } from "../utils/clipboard";
import { runExportWithDialog } from "../utils/exportRunner";
import { type SelectionState } from "../utils/selection";

interface ReelsScreenProps {
  rangeExpr: string;
  onChangeRange: (expr: string) => void;
  initialNeedsManualOnly?: boolean;
  onOpenClipperProfile?: (clipperId: number) => void;
}

interface PasteSummary {
  summary: string;
  alreadyTracked: Array<{ id: number; shortcode: string; url: string }>;
  invalidLines: string[];
}

interface UndoState {
  reelIds: number[];
  count: number;
  expiresAt: number;
}

export function ReelsScreen({
  rangeExpr,
  onChangeRange,
  initialNeedsManualOnly = false,
  onOpenClipperProfile,
}: ReelsScreenProps) {
  const [reels, setReels] = useState<ReelListItem[]>([]);
  const [campaigns, setCampaigns] = useState<CampaignItem[]>([]);
  const [clippers, setClippers] = useState<ClipperItem[]>([]);

  const [campaignFilter, setCampaignFilter] = useState<number | null>(null);
  const [clipperFilter, setClipperFilter] = useState<number | null>(null);
  const [needsManualOnly, setNeedsManualOnly] = useState(initialNeedsManualOnly);

  // Paste box: clipper defaults to "" -> Auto (from username)
  const [linksText, setLinksText] = useState("");
  const [submitCampaignId, setSubmitCampaignId] = useState<number | "">("");
  const [submitClipperId, setSubmitClipperId] = useState<number | "">("");
  const [pasteResult, setPasteResult] = useState<PasteSummary | null>(null);
  const [submitting, setSubmitting] = useState(false);

  // Bulk manual import toggle
  const [bulkOpen, setBulkOpen] = useState(false);
  const [bulkText, setBulkText] = useState("");

  // Multi-select
  const [selection, setSelection] = useState<SelectionState>({ selectedIds: [], anchorId: null });
  const [highlightedId, setHighlightedId] = useState<number | null>(null);

  // Bulk modals & undo toast
  const [deleteConfirmOpen, setDeleteConfirmOpen] = useState(false);
  const [reassignOpen, setReassignOpen] = useState(false);
  const [reassignClipperId, setReassignClipperId] = useState<string>("");
  const [copyFormat, setCopyFormat] = useState<CopyFormat>("blank_line");
  const [copyMenuOpen, setCopyMenuOpen] = useState(false);
  const [copiedBulk, setCopiedBulk] = useState(false);
  const [undoState, setUndoState] = useState<UndoState | null>(null);

  const [selectedReelId, setSelectedReelId] = useState<number | null>(null);
  const [refreshingId, setRefreshingId] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setNeedsManualOnly(initialNeedsManualOnly);
  }, [initialNeedsManualOnly]);

  const load = useCallback(async (silent = false) => {
    if (!silent) {
      setLoading(true);
      setError(null);
    }
    try {
      const [reelsRes, campList, clipList] = await Promise.all([
        api.listReels({
          range_expr: rangeExpr,
          campaign_id: campaignFilter,
          clipper_id: clipperFilter,
          needs_manual_only: needsManualOnly,
        }),
        api.listCampaigns({ range_expr: rangeExpr }),
        api.listClippers({ range_expr: rangeExpr }),
      ]);
      setReels(reelsRes.items);
      setCampaigns(campList);
      setClippers(clipList);
      if (submitCampaignId === "" && campList.length > 0) {
        setSubmitCampaignId(campList[0].id);
      }
    } catch (err) {
      if (!silent) {
        setError(err instanceof Error ? err.message : "Failed to load reels.");
      }
    } finally {
      if (!silent) {
        setLoading(false);
      }
    }
  }, [rangeExpr, campaignFilter, clipperFilter, needsManualOnly, submitCampaignId]);

  useEffect(() => {
    void load(false);
  }, [load]);

  useEffect(() => {
    void api
      .getSettings()
      .then((res) => {
        if (res.settings.copy_format) {
          setCopyFormat(res.settings.copy_format);
        }
      })
      .catch(() => {});
  }, []);

  // Poll automatically while any reel is queued or fetching (silent so table doesn't flicker)
  const activeFetchCount = useMemo(
    () => reels.filter((r) => r.fetch_state === "queued" || r.fetch_state === "fetching").length,
    [reels]
  );

  useEffect(() => {
    if (activeFetchCount === 0) return;
    const id = window.setInterval(() => {
      void load(true);
    }, 1200);
    return () => window.clearInterval(id);
  }, [activeFetchCount, load]);

  const handleCopySelectedLinks = useCallback(
    async (overrideFormat?: CopyFormat) => {
      if (selection.selectedIds.length === 0) return;
      const fmt = overrideFormat ?? copyFormat;
      try {
        const res = await api.copyReelLinks({
          reel_ids: selection.selectedIds,
          select_all_matching:
            reels.length > 0 && selection.selectedIds.length === reels.length,
          range_expr: rangeExpr,
          campaign_id: campaignFilter,
          clipper_id: clipperFilter,
          needs_manual_only: needsManualOnly,
          format: fmt,
        });
        if (res.count === 0) {
          pushToast({ tone: "info", title: "No valid reel links to copy" });
          return;
        }
        const cp = await copyTextReliably(res.text);
        if (cp.ok) {
          setCopiedBulk(true);
          window.setTimeout(() => setCopiedBulk(false), 1500);
          const skippedNote = res.skipped > 0 ? ` · ${res.skipped} skipped` : "";
          pushToast({
            tone: "success",
            title: `Copied ${res.count} ${res.count === 1 ? "link" : "links"}`,
            detail: `${COPY_FORMAT_LABELS[res.format]}${skippedNote}`,
            durationMs: 3200,
          });
        }
      } catch (err) {
        pushToast({
          tone: "error",
          title: "Could not copy links",
          detail: err instanceof Error ? err.message : "Copy failed",
        });
      }
    },
    [
      selection.selectedIds,
      copyFormat,
      reels.length,
      rangeExpr,
      campaignFilter,
      clipperFilter,
      needsManualOnly,
    ]
  );

  // Escape clears selection; Ctrl+C copies selected links when not typing or highlighting text
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape" && selection.selectedIds.length > 0) {
        setSelection({ selectedIds: [], anchorId: null });
        return;
      }
      if ((e.ctrlKey || e.metaKey) && !e.shiftKey && e.key.toLowerCase() === "c") {
        if (selection.selectedIds.length === 0) return;
        const active = document.activeElement as HTMLElement | null;
        const tag = active?.tagName?.toLowerCase();
        if (tag === "input" || tag === "textarea" || tag === "select" || active?.isContentEditable) {
          return;
        }
        const selText = window.getSelection()?.toString() ?? "";
        if (selText.length > 0) return;
        e.preventDefault();
        void handleCopySelectedLinks();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [selection.selectedIds.length, handleCopySelectedLinks]);

  // Undo toast timer
  useEffect(() => {
    if (!undoState) return;
    const ms = Math.max(0, undoState.expiresAt - Date.now());
    const id = window.setTimeout(() => setUndoState(null), ms);
    return () => window.clearTimeout(id);
  }, [undoState]);

  const selectedSet = useMemo(() => new Set(selection.selectedIds), [selection.selectedIds]);

  const selectedReels = useMemo(
    () => reels.filter((r) => selectedSet.has(r.id)),
    [reels, selectedSet]
  );

  const selectedViewsTotal = useMemo(
    () => selectedReels.reduce((sum, r) => sum + r.current_views, 0),
    [selectedReels]
  );

  const selectedClippersCount = useMemo(
    () => new Set(selectedReels.map((r) => r.clipper_name)).size,
    [selectedReels]
  );

  const scrollToAndHighlight = (id: number) => {
    setHighlightedId(id);
    window.setTimeout(() => setHighlightedId((cur) => (cur === id ? null : cur)), 2500);
  };

  const handleSubmitLinks = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!linksText.trim() || submitCampaignId === "") return;
    setSubmitting(true);
    setPasteResult(null);
    try {
      const res = await api.submitReels({
        links_text: linksText,
        campaign_id: Number(submitCampaignId),
        clipper_id: submitClipperId === "" ? null : Number(submitClipperId),
        fetch_immediately: true,
      });
      setPasteResult({
        summary: res.summary,
        alreadyTracked: res.already_tracked,
        invalidLines: res.invalid_lines,
      });
      if (res.created_ids.length > 0 || res.restored_ids.length > 0) {
        setLinksText("");
      }
      await load();
    } catch (err) {
      setPasteResult({
        summary: err instanceof Error ? err.message : "Submit failed.",
        alreadyTracked: [],
        invalidLines: [],
      });
    } finally {
      setSubmitting(false);
    }
  };

  const handleBulkImport = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!bulkText.trim()) return;
    setSubmitting(true);
    try {
      const res = await api.importManualBulk({
        raw_text: bulkText,
        campaign_id: submitCampaignId === "" ? null : Number(submitCampaignId),
        clipper_id: submitClipperId === "" ? null : Number(submitClipperId),
      });
      setPasteResult({
        summary: `Imported ${res.imported} manual snapshot(s) (${res.created_reels} new reel(s)).`,
        alreadyTracked: [],
        invalidLines: res.errors,
      });
      if (res.imported > 0) {
        setBulkText("");
        setBulkOpen(false);
      }
      await load();
    } finally {
      setSubmitting(false);
    }
  };

  const handleRefreshRow = async (e: React.MouseEvent, id: number) => {
    e.stopPropagation();
    setRefreshingId(id);
    try {
      await api.refreshReel(id);
      await load();
    } finally {
      setRefreshingId(null);
    }
  };

  const handleConfirmDelete = async () => {
    const ids = selection.selectedIds;
    if (ids.length === 0) return;
    const res = await api.bulkDeleteReels(ids);
    setDeleteConfirmOpen(false);
    setSelection({ selectedIds: [], anchorId: null });
    setUndoState({
      reelIds: res.reel_ids,
      count: res.deleted_count,
      expiresAt: Date.now() + 10_000,
    });
    await load();
  };

  const handleUndoDelete = async () => {
    if (!undoState) return;
    const ids = undoState.reelIds;
    setUndoState(null);
    await api.bulkRestoreReels(ids);
    await load();
  };

  const handleBulkRefresh = async () => {
    if (selection.selectedIds.length === 0) return;
    await api.bulkRefreshReels(selection.selectedIds);
    await load();
  };

  const handleBulkReassign = async () => {
    if (selection.selectedIds.length === 0) return;
    await api.bulkReassignReels(
      selection.selectedIds,
      reassignClipperId === "" ? null : Number(reassignClipperId)
    );
    setReassignOpen(false);
    setSelection({ selectedIds: [], anchorId: null });
    await load();
  };

  const exportCsv = (subset?: ReelListItem[]) => {
    void runExportWithDialog({
      scope: "reels",
      format: "csv",
      range_expr: rangeExpr,
      campaign_id: campaignFilter,
      clipper_id: clipperFilter,
      needs_manual_only: needsManualOnly,
      reel_ids: subset?.map((r) => r.id),
    });
  };

  return (
    <div className="space-y-5 pb-20">
      {/* Paste Box */}
      <form onSubmit={(e) => void handleSubmitLinks(e)} className="glass-panel p-5 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-sm font-semibold text-white">Submit Instagram Reel Links</h2>
            <p className="text-xs text-slate-400">
              Paste one or many links. Auto-resolves clipper profiles from reel owners and dedupes before fetching.
            </p>
          </div>
          <button
            type="button"
            onClick={() => setBulkOpen((b) => !b)}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs bg-white/5 hover:bg-white/10 text-slate-200 border border-white/10"
          >
            <Upload className="w-3.5 h-3.5 text-cyan-300" />
            {bulkOpen ? "Close Bulk Manual CSV" : "Bulk Manual / CSV Import"}
          </button>
        </div>

        <div className="grid grid-cols-1 lg:grid-cols-4 gap-3">
          <textarea
            rows={3}
            value={linksText}
            onChange={(e) => setLinksText(e.target.value)}
            placeholder={"https://www.instagram.com/reel/ABC123/?igsh=...\nhttps://instagram.com/reels/XYZ789/"}
            className="glass-input lg:col-span-2 p-3 text-xs text-white placeholder-slate-500 resize-none"
          />

          <div className="space-y-2">
            <select
              aria-label="Select campaign"
              value={submitCampaignId}
              onChange={(e) => setSubmitCampaignId(Number(e.target.value))}
              className="glass-input w-full px-3 py-2 text-xs text-slate-200"
            >
              {campaigns.length === 0 && <option value="">Create a campaign first</option>}
              {campaigns.map((c) => (
                <option key={c.id} value={c.id} className="bg-slate-900">
                  Campaign: {c.name}
                </option>
              ))}
            </select>

            <select
              aria-label="Select clipper"
              value={submitClipperId}
              onChange={(e) => setSubmitClipperId(e.target.value ? Number(e.target.value) : "")}
              className="glass-input w-full px-3 py-2 text-xs text-slate-200"
            >
              <option value="" className="bg-slate-900">
                Clipper: Auto (from username)
              </option>
              {clippers.map((cl) => (
                <option key={cl.id} value={cl.id} className="bg-slate-900">
                  Manual: {cl.display_name}
                </option>
              ))}
            </select>
          </div>

          <div className="flex flex-col justify-between gap-2">
            <button
              type="submit"
              disabled={submitting || !linksText.trim() || campaigns.length === 0}
              className="w-full h-full min-h-[44px] inline-flex items-center justify-center gap-2 rounded-2xl text-xs font-semibold bg-cyan-400/20 hover:bg-cyan-400/30 text-cyan-100 border border-cyan-400/40 disabled:opacity-40 transition-colors"
            >
              <Plus className="w-4 h-4" />
              {submitting ? "Queueing..." : "Add & Track Reels"}
            </button>
          </div>
        </div>

        {/* Paste Summary Toast */}
        {pasteResult && (
          <div className="p-3 rounded-2xl bg-cyan-400/10 border border-cyan-400/30 text-xs text-cyan-100 space-y-2">
            <div className="flex items-center justify-between gap-2">
              <span className="font-medium">{pasteResult.summary}</span>
              <button
                type="button"
                onClick={() => setPasteResult(null)}
                className="text-slate-400 hover:text-white"
              >
                <X className="w-3.5 h-3.5" />
              </button>
            </div>
            {pasteResult.alreadyTracked.length > 0 && (
              <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
                <span className="text-slate-300">Already tracked:</span>
                {pasteResult.alreadyTracked.map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => scrollToAndHighlight(item.id)}
                    className="px-2 py-0.5 rounded-full bg-white/10 hover:bg-cyan-400/25 text-cyan-200 border border-white/15 underline decoration-dotted"
                  >
                    {item.shortcode}
                  </button>
                ))}
              </div>
            )}
            {pasteResult.invalidLines.length > 0 && (
              <ul className="list-disc list-inside text-[11px] text-amber-200 space-y-0.5">
                {pasteResult.invalidLines.map((err, i) => (
                  <li key={i}>{err}</li>
                ))}
              </ul>
            )}
          </div>
        )}

        {/* Background queue progress bar */}
        {activeFetchCount > 0 && (
          <div className="space-y-1.5 pt-1">
            <div className="flex items-center justify-between text-[11px] text-cyan-200">
              <span className="inline-flex items-center gap-1.5">
                <Loader2 className="w-3 h-3 animate-spin" />
                Background fetch queue active ({activeFetchCount} remaining)...
              </span>
              <span className="tabular-nums">
                {reels.length - activeFetchCount}/{reels.length} ready
              </span>
            </div>
            <div className="h-1.5 rounded-full bg-white/10 overflow-hidden">
              <div
                className="h-full bg-cyan-400 transition-all duration-300"
                style={{
                  width: `${Math.max(8, Math.round(((reels.length - activeFetchCount) / Math.max(1, reels.length)) * 100))}%`,
                }}
              />
            </div>
          </div>
        )}
      </form>

      {/* Bulk Manual / CSV panel */}
      {bulkOpen && (
        <form onSubmit={(e) => void handleBulkImport(e)} className="glass-panel p-5 space-y-3">
          <h3 className="text-xs font-semibold text-white">Bulk Manual Import (link, views[, likes, comments, ISO time])</h3>
          <textarea
            rows={4}
            value={bulkText}
            onChange={(e) => setBulkText(e.target.value)}
            placeholder={"https://www.instagram.com/reel/ABC123/, 45200\nhttps://www.instagram.com/reel/XYZ789/, 12800, 520, 18"}
            className="glass-input w-full p-3 text-xs text-white placeholder-slate-500"
          />
          <div className="flex items-center justify-between">
            <span className="text-[11px] text-slate-400">
              Uses selected Campaign & Clipper above if a reel is not yet in the database.
            </span>
            <button
              type="submit"
              disabled={submitting || !bulkText.trim()}
              className="px-4 py-2 rounded-xl text-xs font-medium bg-amber-400/20 text-amber-200 border border-amber-400/40"
            >
              Import Manual Snapshots
            </button>
          </div>
        </form>
      )}

      {/* Filter & Export Strip */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <TimeRangeBar value={rangeExpr} onChange={onChangeRange} campaignId={campaignFilter} />
        <div className="flex flex-wrap items-center gap-2">
          <select
            value={campaignFilter ?? ""}
            onChange={(e) => setCampaignFilter(e.target.value ? Number(e.target.value) : null)}
            className="glass-input px-3 py-1.5 text-xs text-slate-200"
          >
            <option value="" className="bg-slate-900">All Campaigns</option>
            {campaigns.map((c) => (
              <option key={c.id} value={c.id} className="bg-slate-900">{c.name}</option>
            ))}
          </select>
          <select
            value={clipperFilter ?? ""}
            onChange={(e) => setClipperFilter(e.target.value ? Number(e.target.value) : null)}
            className="glass-input px-3 py-1.5 text-xs text-slate-200"
          >
            <option value="" className="bg-slate-900">All Clippers</option>
            {clippers.map((cl) => (
              <option key={cl.id} value={cl.id} className="bg-slate-900">{cl.display_name}</option>
            ))}
          </select>
          <label className="flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-white/[0.05] border border-white/10 text-xs text-slate-300 cursor-pointer">
            <input
              type="checkbox"
              checked={needsManualOnly}
              onChange={(e) => setNeedsManualOnly(e.target.checked)}
              className="accent-amber-400"
            />
            <span>Needs manual check</span>
          </label>
          <ExportSplitButton
            scope="reels"
            rangeExpr={rangeExpr}
            campaignId={campaignFilter}
            clipperId={clipperFilter}
            needsManualOnly={needsManualOnly}
            selectedReelIds={selection.selectedIds}
          />
        </div>
      </div>

      {/* Reels Table (Virtualized, Container-Responsive) */}
      {error ? (
        <div className="glass-panel p-8 text-center text-xs text-rose-300">{error}</div>
      ) : loading && reels.length === 0 ? (
        <div className="glass-panel p-8 text-center text-xs text-slate-400">Loading reels...</div>
      ) : reels.length === 0 ? (
        <div className="glass-panel p-10 text-center space-y-2">
          <Film className="w-8 h-8 text-slate-500 mx-auto" />
          <h4 className="text-sm font-medium text-white">No reels match this filter</h4>
          <p className="text-xs text-slate-400">
            Paste one or more Instagram Reel links above and click Add &amp; Track Reels.
          </p>
        </div>
      ) : (
        <ReelsTable
          reels={reels}
          selection={selection}
          onChangeSelection={setSelection}
          highlightedId={highlightedId}
          refreshingId={refreshingId}
          onOpenReel={setSelectedReelId}
          onRefreshRow={(e, id) => void handleRefreshRow(e, id)}
          onOpenClipperProfile={onOpenClipperProfile}
          onCopySelected={() => void handleCopySelectedLinks()}
          onDeleteRow={(reel) => {
            setSelection({ selectedIds: [reel.id], anchorId: reel.id });
            setDeleteConfirmOpen(true);
          }}
        />
      )}

      {/* Floating Glass Action Bar */}
      {selection.selectedIds.length > 0 && (
        <div
          style={{ contain: "none" }}
          className="fixed bottom-5 left-1/2 -translate-x-1/2 z-30 glass-panel !overflow-visible px-4 py-2.5 flex flex-wrap items-center gap-2 shadow-2xl border-cyan-400/35"
        >
          <span className="text-xs font-semibold text-white px-2 tabular-nums">
            {selection.selectedIds.length} selected
          </span>
          <div className="w-px h-4 bg-white/15" />

          {/* Split Copy Links Button */}
          <div className="relative inline-flex items-center">
            <button
              type="button"
              onClick={() => void handleCopySelectedLinks()}
              aria-label={`Copy links (${selection.selectedIds.length})`}
              title={`Copy ${selection.selectedIds.length} links (${COPY_FORMAT_LABELS[copyFormat]})`}
              className="inline-flex items-center gap-1.5 pl-3 pr-2.5 py-1.5 rounded-l-xl text-xs font-medium bg-[#0066cc] hover:bg-[#0071e3] text-white"
            >
              {copiedBulk ? <Check className="w-3.5 h-3.5" /> : <Copy className="w-3.5 h-3.5" />}
              <span>
                {copiedBulk ? `Copied (${selection.selectedIds.length})` : `Copy links (${selection.selectedIds.length})`}
              </span>
            </button>
            <button
              type="button"
              onClick={() => setCopyMenuOpen((v) => !v)}
              aria-label="Choose copy format"
              aria-expanded={copyMenuOpen}
              className="inline-flex items-center justify-center px-2 py-1.5 rounded-r-xl text-xs bg-[#0066cc] hover:bg-[#0071e3] text-white border-l border-white/20"
            >
              <ChevronDown className="w-3.5 h-3.5" />
            </button>
            {copyMenuOpen && (
              <div className="absolute left-0 bottom-10 z-40 w-60 glass-panel p-1.5 space-y-0.5 shadow-2xl bg-white dark:bg-[#1C1C1E] border border-[#E0E0E0] dark:border-white/15 text-xs">
                {(["blank_line", "no_gap", "numbered"] as const).map((fmt) => (
                  <button
                    key={fmt}
                    type="button"
                    onClick={() => {
                      setCopyFormat(fmt);
                      setCopyMenuOpen(false);
                      void api.updateSettings({ copy_format: fmt }).catch(() => {});
                      void handleCopySelectedLinks(fmt);
                    }}
                    className={`w-full flex items-center justify-between px-2.5 py-1.5 rounded-lg text-left ${
                      copyFormat === fmt
                        ? "bg-[#0066cc]/15 text-[#0066cc] dark:text-[#2997ff] font-medium"
                        : "text-[#1D1D1F] dark:text-white hover:bg-black/5 dark:hover:bg-white/10"
                    }`}
                  >
                    <span>{COPY_FORMAT_LABELS[fmt]}</span>
                    {copyFormat === fmt && <Check className="w-3.5 h-3.5 shrink-0" />}
                  </button>
                ))}
              </div>
            )}
          </div>

          <button
            type="button"
            onClick={() => setDeleteConfirmOpen(true)}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-medium bg-rose-500/20 hover:bg-rose-500/30 text-rose-200 border border-rose-400/40"
          >
            <Trash2 className="w-3.5 h-3.5" />
            Delete
          </button>
          <button
            type="button"
            onClick={() => void handleBulkRefresh()}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs bg-white/10 hover:bg-white/15 text-slate-100"
          >
            <RefreshCw className="w-3.5 h-3.5 text-cyan-300" />
            Refresh selected
          </button>
          <button
            type="button"
            onClick={() => {
              setReassignClipperId("");
              setReassignOpen(true);
            }}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs bg-white/10 hover:bg-white/15 text-slate-100"
          >
            <UserCheck className="w-3.5 h-3.5 text-cyan-300" />
            Reassign clipper
          </button>
          <button
            type="button"
            onClick={() => exportCsv(selectedReels)}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs bg-white/10 hover:bg-white/15 text-slate-100"
          >
            <Download className="w-3.5 h-3.5" />
            Export selected
          </button>
          <button
            type="button"
            onClick={() => setSelection({ selectedIds: [], anchorId: null })}
            className="px-2.5 py-1.5 rounded-xl text-xs text-slate-400 hover:text-white"
          >
            Clear
          </button>
        </div>
      )}

      {/* 10s Undo Toast */}
      {undoState && (
        <div className="fixed bottom-5 right-5 z-40 glass-panel px-4 py-3 flex items-center gap-3 border-amber-400/40 shadow-2xl">
          <span className="text-xs text-slate-100">
            Moved {undoState.count} reel(s) to Trash.
          </span>
          <button
            type="button"
            onClick={() => void handleUndoDelete()}
            className="inline-flex items-center gap-1 px-3 py-1 rounded-xl text-xs font-semibold bg-cyan-400/20 hover:bg-cyan-400/30 text-cyan-100 border border-cyan-400/40"
          >
            <RotateCcw className="w-3.5 h-3.5" />
            Undo
          </button>
        </div>
      )}

      {/* Delete Confirm Modal */}
      {deleteConfirmOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm p-4">
          <div className="glass-panel w-full max-w-md p-6 space-y-4">
            <h3 className="text-base font-semibold text-white">
              Move {selection.selectedIds.length} reel(s) to Trash?
            </h3>
            <div className="p-3.5 rounded-2xl bg-white/[0.04] border border-white/10 text-xs text-slate-300 space-y-1 tabular-nums">
              <div>Reels affected: <span className="font-semibold text-white">{selection.selectedIds.length}</span></div>
              <div>Total views affected: <span className="font-semibold text-cyan-300">{selectedViewsTotal.toLocaleString()}</span></div>
              <div>Clippers affected: <span className="font-semibold text-white">{selectedClippersCount}</span></div>
              <p className="text-[11px] text-slate-400 pt-1">
                Snapshots are preserved. You can undo immediately or restore anytime from Settings → Trash.
              </p>
            </div>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setDeleteConfirmOpen(false)}
                className="px-4 py-2 rounded-xl text-xs bg-white/5 text-slate-300"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={() => void handleConfirmDelete()}
                className="px-4 py-2 rounded-xl text-xs font-semibold bg-rose-600 hover:bg-rose-500 text-white"
              >
                Delete {selection.selectedIds.length} reels
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Reassign Clipper Modal */}
      {reassignOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm p-4">
          <div className="glass-panel w-full max-w-sm p-6 space-y-4">
            <h3 className="text-sm font-semibold text-white">
              Reassign {selection.selectedIds.length} reel(s)
            </h3>
            <select
              value={reassignClipperId}
              onChange={(e) => setReassignClipperId(e.target.value)}
              className="glass-input w-full px-3 py-2 text-xs text-white"
            >
              <option value="" className="bg-slate-900">Unassigned</option>
              {clippers.map((cl) => (
                <option key={cl.id} value={cl.id} className="bg-slate-900">
                  {cl.display_name}
                </option>
              ))}
            </select>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setReassignOpen(false)}
                className="px-4 py-2 rounded-xl text-xs bg-white/5 text-slate-300"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={() => void handleBulkReassign()}
                className="px-4 py-2 rounded-xl text-xs font-semibold bg-cyan-400/20 text-cyan-100 border border-cyan-400/40"
              >
                Apply
              </button>
            </div>
          </div>
        </div>
      )}

      <ReelDrawer
        reelId={selectedReelId}
        rangeExpr={rangeExpr}
        onClose={() => setSelectedReelId(null)}
        onChanged={() => void load()}
      />
    </div>
  );
}
