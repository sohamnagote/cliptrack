import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Line, LineChart, ResponsiveContainer } from "recharts";
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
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
import { api, downloadTextAsCsv } from "../api/client";
import { ReelDrawer } from "../components/ReelDrawer";
import { TimeRangeBar } from "../components/TimeRangeBar";
import type { CampaignItem, ClipperItem, ReelListItem } from "../types";
import {
  applySelectionClick,
  type SelectionState,
  toggleSelectAllInView,
} from "../utils/selection";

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

function confidenceBadge(confidence: string | null, provider: string | null) {
  if (!confidence) {
    return <span className="px-2 py-0.5 rounded-full text-[10px] bg-white/5 text-slate-400">Pending</span>;
  }
  const styles =
    confidence === "verified"
      ? "bg-emerald-500/15 text-emerald-300 border-emerald-400/35"
      : confidence === "manual"
        ? "bg-amber-500/15 text-amber-200 border-amber-400/35"
        : "bg-cyan-500/15 text-cyan-200 border-cyan-400/35";
  return (
    <span className={`px-2 py-0.5 rounded-full text-[10px] border ${styles}`}>
      {provider} · {confidence}
    </span>
  );
}

function fetchStateBadge(
  reel: ReelListItem,
  onRetry: (e: React.MouseEvent, id: number) => void
) {
  if (reel.fetch_state === "queued") {
    return (
      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] bg-slate-500/20 text-slate-200 border border-white/15">
        <Clock className="w-2.5 h-2.5" />
        Queued
      </span>
    );
  }
  if (reel.fetch_state === "fetching") {
    return (
      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] bg-cyan-500/20 text-cyan-200 border border-cyan-400/40">
        <Loader2 className="w-2.5 h-2.5 animate-spin" />
        Fetching
      </span>
    );
  }
  if (reel.fetch_state === "failed") {
    return (
      <span className="inline-flex items-center gap-1.5">
        <span
          title={reel.last_error ?? "Fetch failed"}
          className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] bg-rose-500/20 text-rose-200 border border-rose-400/40"
        >
          <AlertTriangle className="w-2.5 h-2.5" />
          Failed ({reel.last_error_code ?? "ERR"})
        </span>
        <button
          type="button"
          onClick={(e) => onRetry(e, reel.id)}
          className="px-2 py-0.5 rounded-full text-[10px] bg-cyan-400/20 hover:bg-cyan-400/30 text-cyan-100 border border-cyan-400/40"
        >
          Retry
        </button>
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] bg-emerald-500/15 text-emerald-300 border border-emerald-400/30">
      <CheckCircle2 className="w-2.5 h-2.5" />
      Done
    </span>
  );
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

  // Multi-select & pagination
  const [selection, setSelection] = useState<SelectionState>({ selectedIds: [], anchorId: null });
  const [pageSize, setPageSize] = useState<number>(50);
  const [page, setPage] = useState<number>(1);
  const [highlightedId, setHighlightedId] = useState<number | null>(null);
  const rowRefs = useRef<Record<number, HTMLTableRowElement | null>>({});

  // Bulk modals & undo toast
  const [deleteConfirmOpen, setDeleteConfirmOpen] = useState(false);
  const [reassignOpen, setReassignOpen] = useState(false);
  const [reassignClipperId, setReassignClipperId] = useState<string>("");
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

  // Escape clears selection
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape" && selection.selectedIds.length > 0) {
        setSelection({ selectedIds: [], anchorId: null });
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [selection.selectedIds.length]);

  // Undo toast timer
  useEffect(() => {
    if (!undoState) return;
    const ms = Math.max(0, undoState.expiresAt - Date.now());
    const id = window.setTimeout(() => setUndoState(null), ms);
    return () => window.clearTimeout(id);
  }, [undoState]);

  const totalPages = Math.max(1, Math.ceil(reels.length / pageSize));
  const safePage = Math.min(page, totalPages);
  const visibleReels = useMemo(
    () => reels.slice((safePage - 1) * pageSize, safePage * pageSize),
    [reels, safePage, pageSize]
  );
  const visibleIds = useMemo(() => visibleReels.map((r) => r.id), [visibleReels]);
  const allMatchingIds = useMemo(() => reels.map((r) => r.id), [reels]);
  const selectedSet = useMemo(() => new Set(selection.selectedIds), [selection.selectedIds]);

  const allVisibleSelected =
    visibleIds.length > 0 && visibleIds.every((id) => selectedSet.has(id));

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
    const idx = reels.findIndex((r) => r.id === id);
    if (idx !== -1) {
      const targetPage = Math.floor(idx / pageSize) + 1;
      setPage(targetPage);
    }
    window.setTimeout(() => {
      const el = rowRefs.current[id];
      if (el) {
        el.scrollIntoView({ behavior: "smooth", block: "center" });
      }
      setHighlightedId(id);
      window.setTimeout(() => setHighlightedId((cur) => (cur === id ? null : cur)), 2500);
    }, 60);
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
    const rowsSource = subset ?? reels;
    const header = [
      "Shortcode",
      "URL",
      "Campaign",
      "Clipper",
      "Owner",
      "Posted",
      "Current Views",
      "Raw Views",
      "Counted Views",
      "24h Velocity",
      "Status",
      "Fetch State",
      "Source",
      "Confidence",
      "Payout",
      "Last Error",
    ];
    const rows = rowsSource.map((r) => [
      r.shortcode,
      r.url,
      `"${r.campaign_name.replace(/"/g, '""')}"`,
      `"${r.clipper_name.replace(/"/g, '""')}"`,
      r.owner_username ?? "",
      r.posted_at ?? "",
      String(r.current_views),
      String(r.gained_views),
      String(r.counted_views ?? r.gained_views),
      String(r.velocity_24h),
      r.status,
      r.fetch_state,
      r.source_provider ?? "",
      r.confidence ?? "",
      String(r.payout),
      `"${(r.last_error ?? "").replace(/"/g, '""')}"`,
    ]);
    void downloadTextAsCsv(
      subset ? "cliptrack-selected-reels.csv" : "cliptrack-reels.csv",
      [header.join(","), ...rows.map((r) => r.join(","))].join("\n")
    );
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
          <button
            type="button"
            onClick={() => exportCsv()}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs bg-white/5 hover:bg-white/10 text-slate-200 border border-white/10"
          >
            <Download className="w-3.5 h-3.5" />
            Export CSV
          </button>
        </div>
      </div>

      {/* Select-all across pages banner */}
      {allVisibleSelected && reels.length > visibleReels.length && selectedSet.size < reels.length && (
        <div className="px-4 py-2 rounded-2xl bg-cyan-400/10 border border-cyan-400/30 text-xs text-cyan-100 flex items-center justify-between">
          <span>All {visibleReels.length} reels on this page are selected.</span>
          <button
            type="button"
            onClick={() => setSelection({ selectedIds: allMatchingIds, anchorId: null })}
            className="font-semibold text-cyan-300 hover:underline"
          >
            Select all {reels.length} matching reels
          </button>
        </div>
      )}

      {/* Reels Table */}
      <div className="glass-panel overflow-hidden">
        {error ? (
          <div className="p-8 text-center text-xs text-rose-300">{error}</div>
        ) : loading && reels.length === 0 ? (
          <div className="p-8 text-center text-xs text-slate-400">Loading reels...</div>
        ) : reels.length === 0 ? (
          <div className="p-10 text-center space-y-2">
            <Film className="w-8 h-8 text-slate-500 mx-auto" />
            <h4 className="text-sm font-medium text-white">No reels match this filter</h4>
            <p className="text-xs text-slate-400">
              Paste one or more Instagram Reel links above and click Add & Track Reels.
            </p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="text-slate-400 border-b border-white/10 bg-white/[0.02]">
                <tr>
                  <th className="py-3 pl-4 pr-2 w-8">
                    <input
                      type="checkbox"
                      aria-label="Select all visible reels"
                      checked={allVisibleSelected}
                      onChange={() =>
                        setSelection((prev) => ({
                          selectedIds: toggleSelectAllInView(prev.selectedIds, visibleIds),
                          anchorId: prev.anchorId,
                        }))
                      }
                      className="accent-cyan-400 rounded cursor-pointer"
                    />
                  </th>
                  <th className="py-3 px-3">Reel</th>
                  <th className="py-3 px-3">Clipper</th>
                  <th className="py-3 px-3">Posted</th>
                  <th className="py-3 px-3 text-right">Current</th>
                  <th className="py-3 px-3 text-right">Raw Views</th>
                  <th
                    className="py-3 px-3 text-right"
                    title="Views counted for this window after campaign minimum & counting rule (Exact / Step / Tiers)"
                  >
                    Counted Views
                  </th>
                  <th className="py-3 px-3 text-right">24h Vel</th>
                  <th className="py-3 px-3 w-20">Trend</th>
                  <th className="py-3 px-3">Progress & Status</th>
                  <th className="py-3 px-3">Source</th>
                  <th className="py-3 px-4 text-right">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-white/5 tabular-nums">
                {visibleReels.map((r) => {
                  const unresolvedFlags = r.flags.filter((f) => !f.resolved);
                  const isSelected = selectedSet.has(r.id);
                  const isHighlighted = highlightedId === r.id;
                  return (
                    <tr
                      key={r.id}
                      ref={(el) => {
                        rowRefs.current[r.id] = el;
                      }}
                      onClick={(e) => {
                        if (e.shiftKey || e.ctrlKey || e.metaKey) {
                          e.preventDefault();
                          setSelection((prev) =>
                            applySelectionClick(prev, visibleIds, r.id, {
                              shiftKey: e.shiftKey,
                              ctrlOrMetaKey: e.ctrlKey || e.metaKey,
                            })
                          );
                          return;
                        }
                        setSelectedReelId(r.id);
                      }}
                      className={`cursor-pointer transition-colors ${
                        isHighlighted
                          ? "bg-cyan-400/25 ring-1 ring-inset ring-cyan-300"
                          : isSelected
                            ? "bg-cyan-400/10"
                            : "hover:bg-white/[0.05]"
                      }`}
                    >
                      <td
                        className="py-3 pl-4 pr-2"
                        onClick={(e) => {
                          e.stopPropagation();
                          setSelection((prev) =>
                            applySelectionClick(prev, visibleIds, r.id, {
                              shiftKey: e.shiftKey,
                              ctrlOrMetaKey: e.ctrlKey || e.metaKey,
                            })
                          );
                        }}
                      >
                        <input
                          type="checkbox"
                          checked={isSelected}
                          onChange={() => {}}
                          aria-label={`Select ${r.shortcode}`}
                          className="accent-cyan-400 rounded cursor-pointer"
                        />
                      </td>
                      <td className="py-3 px-3">
                        <div className="flex items-center gap-3 min-w-[180px]">
                          {r.thumbnail_url ? (
                            <img
                              src={r.thumbnail_url}
                              alt={r.shortcode}
                              className="w-9 h-12 rounded-lg object-cover bg-white/10 shrink-0"
                            />
                          ) : (
                            <div className="w-9 h-12 rounded-lg bg-white/10 flex items-center justify-center shrink-0">
                              <Film className="w-4 h-4 text-slate-400" />
                            </div>
                          )}
                          <div className="min-w-0">
                            <div className="font-medium text-white truncate">{r.shortcode}</div>
                            <div className="text-[11px] text-slate-400 truncate max-w-[160px]">
                              {r.owner_username ? `@${r.owner_username}` : r.campaign_name}
                            </div>
                          </div>
                        </div>
                      </td>
                      <td className="py-3 px-3">
                        {r.clipper_id === null ? (
                          <span className="px-2 py-0.5 rounded-full text-[10px] bg-amber-500/15 text-amber-200 border border-amber-400/30">
                            Unassigned
                          </span>
                        ) : onOpenClipperProfile ? (
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              onOpenClipperProfile(r.clipper_id as number);
                            }}
                            title="View clipper profile, followers & trust score"
                            className="text-slate-200 hover:text-cyan-300 hover:underline transition-colors text-left"
                          >
                            {r.clipper_name}
                          </button>
                        ) : (
                          <span className="text-slate-200">{r.clipper_name}</span>
                        )}
                      </td>
                      <td className="py-3 px-3 text-slate-400">
                        {r.posted_at ? new Date(r.posted_at).toLocaleDateString() : "Pending"}
                      </td>
                      <td className="py-3 px-3 text-right font-medium text-white">
                        {r.current_views.toLocaleString()}
                      </td>
                      <td className="py-3 px-3 text-right font-medium text-cyan-300">
                        +{r.gained_views.toLocaleString()}
                      </td>
                      <td
                        className="py-3 px-3 text-right"
                        title={
                          r.view_counting_mode === "STEP"
                            ? `Step ${r.view_step ?? ""} (min ${r.min_views_for_payout ?? 0}) — counted for this window`
                            : r.view_counting_mode === "TIERS"
                              ? `Custom tiers (min ${r.min_views_for_payout ?? 0}) — counted for this window`
                              : `Exact (min ${r.min_views_for_payout ?? 0}) — counted for this window`
                        }
                      >
                        <div className="font-medium text-emerald-300">
                          {(r.counted_views ?? r.gained_views).toLocaleString()}
                        </div>
                        {r.below_minimum && (r.views_needed_for_minimum ?? 0) > 0 && (
                          <div className="text-[10px] text-amber-300 mt-0.5">
                            Below minimum, needs {(r.views_needed_for_minimum ?? 0).toLocaleString()} more
                          </div>
                        )}
                      </td>
                      <td className="py-3 px-3 text-right text-slate-300">
                        +{r.velocity_24h.toLocaleString()}
                      </td>
                      <td className="py-3 px-3">
                        <div className="w-16 h-7">
                          {r.sparkline.length > 1 ? (
                            <ResponsiveContainer width="100%" height="100%">
                              <LineChart data={r.sparkline.map((v, i) => ({ i, v }))}>
                                <Line type="monotone" dataKey="v" stroke="#22D3EE" strokeWidth={1.6} dot={false} />
                              </LineChart>
                            </ResponsiveContainer>
                          ) : (
                            <span className="text-slate-500">—</span>
                          )}
                        </div>
                      </td>
                      <td className="py-3 px-3">
                        <div className="flex flex-wrap items-center gap-1">
                          {fetchStateBadge(r, (e, id) => void handleRefreshRow(e, id))}
                          <span className="px-2 py-0.5 rounded-full text-[10px] bg-white/10 text-slate-200 capitalize">
                            {r.status === "needs_owner" ? "Needs owner" : r.status}
                          </span>
                          {unresolvedFlags.map((f) => (
                            <span
                              key={f.id}
                              title={f.message}
                              className="px-2 py-0.5 rounded-full text-[10px] bg-amber-500/20 text-amber-200 border border-amber-400/40"
                            >
                              {f.type}
                            </span>
                          ))}
                        </div>
                      </td>
                      <td className="py-3 px-3">{confidenceBadge(r.confidence, r.source_provider)}</td>
                      <td className="py-3 px-4 text-right">
                        <button
                          type="button"
                          onClick={(e) => void handleRefreshRow(e, r.id)}
                          disabled={refreshingId === r.id}
                          title="Refresh this reel now"
                          className="p-1.5 rounded-xl bg-white/5 hover:bg-white/15 text-cyan-300"
                        >
                          <RefreshCw className={`w-3.5 h-3.5 ${refreshingId === r.id ? "animate-spin" : ""}`} />
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}

        {reels.length > pageSize && (
          <div className="px-4 py-3 border-t border-white/10 flex items-center justify-between text-xs text-slate-400">
            <span>
              Page {safePage} of {totalPages} ({reels.length} reels)
            </span>
            <div className="flex items-center gap-2">
              <select
                value={pageSize}
                onChange={(e) => {
                  setPageSize(Number(e.target.value));
                  setPage(1);
                }}
                className="glass-input px-2 py-1 text-xs text-slate-200"
              >
                <option value={25} className="bg-slate-900">25 / page</option>
                <option value={50} className="bg-slate-900">50 / page</option>
                <option value={100} className="bg-slate-900">100 / page</option>
              </select>
              <button
                type="button"
                disabled={safePage <= 1}
                onClick={() => setPage((p) => Math.max(1, p - 1))}
                className="px-2.5 py-1 rounded-lg bg-white/5 disabled:opacity-40"
              >
                Prev
              </button>
              <button
                type="button"
                disabled={safePage >= totalPages}
                onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                className="px-2.5 py-1 rounded-lg bg-white/5 disabled:opacity-40"
              >
                Next
              </button>
            </div>
          </div>
        )}
      </div>

      {/* Floating Glass Action Bar */}
      {selection.selectedIds.length > 0 && (
        <div className="fixed bottom-5 left-1/2 -translate-x-1/2 z-30 glass-panel px-4 py-2.5 flex flex-wrap items-center gap-2 shadow-2xl border-cyan-400/35">
          <span className="text-xs font-semibold text-white px-2 tabular-nums">
            {selection.selectedIds.length} selected
          </span>
          <div className="w-px h-4 bg-white/15" />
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
