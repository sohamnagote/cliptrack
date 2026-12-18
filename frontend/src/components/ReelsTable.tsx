import { useEffect, useMemo, useRef, useState } from "react";
import { Line, LineChart, ResponsiveContainer } from "recharts";
import {
  AlertTriangle,
  Check,
  Clock,
  Columns3,
  Copy,
  ExternalLink,
  Film,
  Info,
  Loader2,
  RefreshCw,
  Trash2,
} from "lucide-react";
import { desktopBridge } from "../api/client";
import { UsdMoney } from "./ContainerTextFlip";
import { pushToast } from "./ToastHost";
import { canonicalReelUrl, copyTextReliably } from "../utils/clipboard";
import type { ReelListItem } from "../types";
import { applySelectionClick, toggleSelectAllInView, type SelectionState } from "../utils/selection";

export type OptionalReelColumn = "clipper" | "posted" | "counted" | "velocity" | "trend" | "source";

interface ReelsTableProps {
  reels: ReelListItem[];
  selection: SelectionState;
  onChangeSelection: (updater: (prev: SelectionState) => SelectionState) => void;
  highlightedId: number | null;
  refreshingId: number | null;
  onOpenReel: (id: number) => void;
  onRefreshRow: (e: React.MouseEvent, id: number) => void;
  onOpenClipperProfile?: (clipperId: number) => void;
  onCopySelected?: () => void;
  onDeleteRow?: (reel: ReelListItem) => void;
}

const COLUMNS_KEY = "cliptrack_reels_columns_v1";

const DEFAULT_COLUMNS: Record<OptionalReelColumn, boolean> = {
  clipper: true,
  posted: true,
  counted: true,
  velocity: true,
  trend: true,
  source: true,
};

function loadColumns(): Record<OptionalReelColumn, boolean> {
  try {
    const raw = localStorage.getItem(COLUMNS_KEY);
    if (!raw) return DEFAULT_COLUMNS;
    return { ...DEFAULT_COLUMNS, ...(JSON.parse(raw) as Partial<Record<OptionalReelColumn, boolean>>) };
  } catch {
    return DEFAULT_COLUMNS;
  }
}

function sourcePill(confidence: string | null, provider: string | null) {
  if (!confidence) {
    return (
      <span
        title="Pending initial snapshot"
        className="inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-medium whitespace-nowrap bg-white/5 text-slate-400 border border-white/10"
      >
        Pending
      </span>
    );
  }
  const label =
    confidence === "verified" ? "Verified" : confidence === "manual" ? "Manual" : "Scraped";
  const tone =
    confidence === "verified"
      ? "bg-emerald-500/15 text-emerald-300 border-emerald-400/35"
      : confidence === "manual"
        ? "bg-slate-500/20 text-slate-300 border-slate-400/30"
        : "bg-teal-500/15 text-teal-300 border-teal-400/35";
  return (
    <span
      title={`Source provider: ${provider ?? "unknown"} (${label})`}
      className={`inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-medium whitespace-nowrap border ${tone}`}
    >
      {label}
    </span>
  );
}

function mergedStatusCell(
  reel: ReelListItem,
  onRetry: (e: React.MouseEvent, id: number) => void,
  includeSourceInTooltip: boolean
) {
  const unresolvedFlags = reel.flags.filter((f) => !f.resolved);
  const sourceNote = includeSourceInTooltip && reel.confidence
    ? ` · Source: ${reel.source_provider ?? "unknown"} (${reel.confidence})`
    : "";

  let primaryBadge: React.ReactNode;
  if (reel.fetch_state === "queued") {
    primaryBadge = (
      <span
        title={`Queued for fetch${sourceNote}`}
        className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-medium whitespace-nowrap bg-slate-500/20 text-slate-200 border border-white/15"
      >
        <Clock className="w-3 h-3 shrink-0" />
        Queued
      </span>
    );
  } else if (reel.fetch_state === "fetching") {
    primaryBadge = (
      <span
        title={`Fetching latest views${sourceNote}`}
        className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-medium whitespace-nowrap bg-teal-500/20 text-teal-200 border border-teal-400/40"
      >
        <Loader2 className="w-3 h-3 animate-spin shrink-0" />
        Fetching
      </span>
    );
  } else if (reel.fetch_state === "failed") {
    primaryBadge = (
      <span className="inline-flex items-center gap-1 whitespace-nowrap">
        <span
          title={`${reel.last_error ?? "Fetch failed"}${sourceNote}`}
          className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-medium whitespace-nowrap bg-rose-500/20 text-rose-200 border border-rose-400/40"
        >
          <AlertTriangle className="w-3 h-3 shrink-0" />
          Failed
        </span>
        <button
          type="button"
          onClick={(e) => onRetry(e, reel.id)}
          aria-label={`Retry fetch for ${reel.shortcode}`}
          title={reel.last_error ?? "Retry fetch"}
          className="px-1.5 py-0.5 rounded-md text-[10px] font-medium bg-teal-500/20 hover:bg-teal-500/30 text-teal-200 border border-teal-400/35"
        >
          Retry
        </button>
      </span>
    );
  } else {
    const statusLabel =
      reel.status === "needs_owner"
        ? "Needs owner"
        : reel.status.charAt(0).toUpperCase() + reel.status.slice(1);
    const statusTone =
      reel.status === "active"
        ? "bg-emerald-500/15 text-emerald-300 border-emerald-400/30"
        : reel.status === "unavailable"
          ? "bg-rose-500/15 text-rose-300 border-rose-400/30"
          : reel.status === "final"
            ? "bg-slate-500/20 text-slate-300 border-slate-400/30"
            : "bg-amber-500/15 text-amber-200 border-amber-400/35";
    primaryBadge = (
      <span
        title={`Status: ${statusLabel}${sourceNote}`}
        className={`inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-medium whitespace-nowrap border ${statusTone}`}
      >
        {statusLabel}
      </span>
    );
  }

  return (
    <div className="flex items-center gap-1 overflow-hidden whitespace-nowrap">
      {primaryBadge}
      {unresolvedFlags.slice(0, 1).map((f) => (
        <span
          key={f.id}
          title={f.message}
          className="inline-flex items-center px-1.5 py-0.5 rounded-full text-[10px] font-medium whitespace-nowrap bg-amber-500/20 text-amber-200 border border-amber-400/35"
        >
          {f.type}
        </span>
      ))}
      {unresolvedFlags.length > 1 && (
        <span
          title={unresolvedFlags.map((f) => `${f.type}: ${f.message}`).join("\n")}
          className="px-1.5 py-0.5 rounded-full text-[10px] bg-amber-500/20 text-amber-200"
        >
          +{unresolvedFlags.length - 1}
        </span>
      )}
    </div>
  );
}

export function ReelsTable({
  reels,
  selection,
  onChangeSelection,
  highlightedId,
  refreshingId,
  onOpenReel,
  onRefreshRow,
  onOpenClipperProfile,
  onCopySelected,
  onDeleteRow,
}: ReelsTableProps) {
  const [columns, setColumns] = useState<Record<OptionalReelColumn, boolean>>(loadColumns);
  const [colMenuOpen, setColMenuOpen] = useState(false);
  const [copiedRowId, setCopiedRowId] = useState<number | null>(null);
  const [ctxMenu, setCtxMenu] = useState<{ reel: ReelListItem; x: number; y: number } | null>(null);

  useEffect(() => {
    if (!ctxMenu) return;
    const close = () => setCtxMenu(null);
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setCtxMenu(null);
    };
    window.addEventListener("click", close);
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("click", close);
      window.removeEventListener("keydown", onKey);
    };
  }, [ctxMenu]);

  const handleCopySingleRow = async (e: React.MouseEvent, reel: ReelListItem) => {
    e.stopPropagation();
    const url = canonicalReelUrl(reel.shortcode);
    const res = await copyTextReliably(url);
    if (res.ok) {
      setCopiedRowId(reel.id);
      pushToast({ tone: "success", title: "Link copied", detail: url, durationMs: 2500 });
      window.setTimeout(() => {
        setCopiedRowId((prev) => (prev === reel.id ? null : prev));
      }, 1500);
    }
  };

  const cardRef = useRef<HTMLDivElement | null>(null);
  const scrollRef = useRef<HTMLDivElement | null>(null);
  const [containerWidth, setContainerWidth] = useState<number>(1400);
  const [scrollTop, setScrollTop] = useState<number>(0);
  const [viewportH, setViewportH] = useState<number>(560);

  useEffect(() => {
    try {
      localStorage.setItem(COLUMNS_KEY, JSON.stringify(columns));
    } catch {
      // ignore storage errors
    }
  }, [columns]);

  useEffect(() => {
    const el = cardRef.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver((entries) => {
      const w = entries[0]?.contentRect.width;
      if (typeof w === "number" && w > 0) setContainerWidth(w);
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  useEffect(() => {
    const el = scrollRef.current;
    if (!el) return;
    const updateH = () => setViewportH(el.clientHeight || 560);
    updateH();
    if (typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(updateH);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  // Only show Counted Views column when any reel uses a counting rule or reel minimum
  const hasCountingRule = useMemo(
    () =>
      reels.some(
        (r) => r.view_counting_mode !== "EXACT" || (r.min_views_for_payout ?? 0) > 0
      ),
    [reels]
  );

  // Container-query responsive visibility
  const isCardLayout = containerWidth < 900;
  const showSource = columns.source && containerWidth >= 1500;
  const showVel = columns.velocity && containerWidth >= 1360;
  const showTrend = columns.trend && containerWidth >= 1200;
  const showClipperCol = columns.clipper && containerWidth >= 1080;
  const showPostedCol = columns.posted && containerWidth >= 1080;
  const showCountedCol = columns.counted && hasCountingRule;

  const rowHeight = 62;
  const visibleIds = useMemo(() => reels.map((r) => r.id), [reels]);
  const selectedSet = useMemo(() => new Set(selection.selectedIds), [selection.selectedIds]);
  const allVisibleSelected =
    visibleIds.length > 0 && visibleIds.every((id) => selectedSet.has(id));

  // Fixed-height virtualization (O(1) windowing, zero row height jitter)
  const overscan = 8;
  const totalHeight = reels.length * rowHeight;
  const startIndex = Math.max(0, Math.floor(scrollTop / rowHeight) - overscan);
  const endIndex = Math.min(
    reels.length,
    Math.ceil((scrollTop + viewportH) / rowHeight) + overscan
  );
  const windowedReels = reels.slice(startIndex, endIndex);
  const topSpacer = startIndex * rowHeight;
  const bottomSpacer = Math.max(0, totalHeight - endIndex * rowHeight);

  // Scroll highlighted row into view smoothly
  useEffect(() => {
    if (highlightedId === null || !scrollRef.current) return;
    const idx = reels.findIndex((r) => r.id === highlightedId);
    if (idx === -1) return;
    const targetTop = Math.max(0, idx * rowHeight - viewportH / 2 + rowHeight / 2);
    scrollRef.current.scrollTo({ top: targetTop, behavior: "smooth" });
  }, [highlightedId, reels, rowHeight, viewportH]);

  const toggleColumn = (col: OptionalReelColumn) => {
    setColumns((prev) => ({ ...prev, [col]: !prev[col] }));
  };

  return (
    <div ref={cardRef} className="glass-panel ct-reels-card overflow-hidden">
      {/* Compact Table Toolbar: Count + Column Picker */}
      <div className="px-4 py-2.5 border-b border-[#E0E0E0] dark:border-white/10 flex flex-wrap items-center justify-between gap-2 text-xs">
        <span className="text-[#6E6E73] dark:text-[#98A2B3] tabular-nums">
          {reels.length.toLocaleString()} {reels.length === 1 ? "reel" : "reels"}
        </span>

        <div className="flex items-center gap-2 relative">
          {/* Column Picker */}
          <button
            type="button"
            onClick={() => setColMenuOpen((v) => !v)}
            aria-label="Toggle columns"
            aria-expanded={colMenuOpen}
            className="ct-press inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full bg-black/[0.04] dark:bg-white/[0.06] hover:bg-black/[0.08] dark:hover:bg-white/[0.1] border border-[#E0E0E0] dark:border-white/10 text-[11px] font-medium text-[#1D1D1F] dark:text-[#F2F4F7]"
          >
            <Columns3 className="w-3.5 h-3.5" />
            <span>Columns</span>
          </button>

          {colMenuOpen && (
            <div className="absolute right-0 top-10 z-30 w-48 glass-panel p-2 space-y-1 shadow-2xl bg-[#0D1016]/95">
              {(
                [
                  ["clipper", "Clipper"],
                  ["posted", "Posted Date"],
                  ["counted", "Counted Views"],
                  ["velocity", "24h Velocity"],
                  ["trend", "Trend Sparkline"],
                  ["source", "Source"],
                ] as Array<[OptionalReelColumn, string]>
              ).map(([key, label]) => (
                <label
                  key={key}
                  className="flex items-center gap-2 px-2 py-1.5 rounded-lg hover:bg-white/5 text-xs text-slate-200 cursor-pointer"
                >
                  <input
                    type="checkbox"
                    checked={columns[key]}
                    onChange={() => toggleColumn(key)}
                    className="accent-teal-400"
                  />
                  <span>{label}</span>
                </label>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Responsive <900px Two-Line Card Layout */}
      {isCardLayout ? (
        <div
          ref={scrollRef}
          onScroll={(e) => setScrollTop(e.currentTarget.scrollTop)}
          className="max-h-[68vh] min-h-[280px] overflow-y-auto ct-scroll-main divide-y divide-white/5"
        >
          {reels.map((r) => {
            const isSelected = selectedSet.has(r.id);
            const isHighlighted = highlightedId === r.id;
            const ownerDiffers =
              r.owner_username &&
              r.owner_username.toLowerCase() !== r.clipper_name.trim().toLowerCase();

            return (
              <div
                key={r.id}
                onClick={(e) => {
                  if (e.shiftKey || e.ctrlKey || e.metaKey) {
                    e.preventDefault();
                    onChangeSelection((prev) =>
                      applySelectionClick(prev, visibleIds, r.id, {
                        shiftKey: e.shiftKey,
                        ctrlOrMetaKey: e.ctrlKey || e.metaKey,
                      })
                    );
                    return;
                  }
                  onOpenReel(r.id);
                }}
                className={`ct-row-press px-4 py-3 flex items-center justify-between gap-3 cursor-pointer transition-colors ${
                  isHighlighted
                    ? "bg-teal-500/20"
                    : isSelected
                      ? "bg-teal-500/10"
                      : "hover:bg-white/[0.04]"
                }`}
              >
                <div className="flex items-center gap-3 min-w-0 flex-1">
                  <input
                    type="checkbox"
                    checked={isSelected}
                    onChange={() => {}}
                    onClick={(e) => {
                      e.stopPropagation();
                      onChangeSelection((prev) =>
                        applySelectionClick(prev, visibleIds, r.id, {
                          shiftKey: e.shiftKey,
                          ctrlOrMetaKey: e.ctrlKey || e.metaKey,
                        })
                      );
                    }}
                    aria-label={`Select ${r.shortcode}`}
                    className="accent-teal-400 rounded cursor-pointer shrink-0"
                  />
                  {r.thumbnail_url ? (
                    <img
                      src={r.thumbnail_url}
                      alt={r.shortcode}
                      className="w-11 h-11 rounded-[10px] object-cover bg-white/10 shrink-0"
                    />
                  ) : (
                    <div className="w-11 h-11 rounded-[10px] bg-white/10 flex items-center justify-center shrink-0">
                      <Film className="w-4 h-4 text-slate-400" />
                    </div>
                  )}
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2 min-w-0">
                      <span className="font-medium text-white truncate">{r.shortcode}</span>
                      {mergedStatusCell(r, onRefreshRow, true)}
                    </div>
                    <div className="text-[11px] text-[#98A2B3] truncate mt-0.5">
                      {r.clipper_name}
                      {ownerDiffers ? ` · @${r.owner_username}` : ""}
                      {` · ${r.campaign_name}`}
                    </div>
                  </div>
                </div>

                <div className="flex items-center gap-3 shrink-0 tabular-nums">
                  <div className="text-right">
                    <div className="text-sm font-semibold text-white">
                      {r.current_views.toLocaleString()}
                    </div>
                    <div className="text-[11px] text-teal-300">
                      +{r.gained_views.toLocaleString()}
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={(e) => onRefreshRow(e, r.id)}
                    disabled={refreshingId === r.id}
                    aria-label={`Refresh ${r.shortcode}`}
                    title="Refresh this reel now"
                    className="ct-press min-w-[32px] min-h-[32px] rounded-lg bg-white/5 hover:bg-white/15 text-teal-300 flex items-center justify-center"
                  >
                    <RefreshCw className={`w-3.5 h-3.5 ${refreshingId === r.id ? "animate-spin" : ""}`} />
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      ) : (
        /* Fixed-Column Aligned Virtualized Table */
        <div
          ref={scrollRef}
          onScroll={(e) => setScrollTop(e.currentTarget.scrollTop)}
          className="max-h-[68vh] min-h-[320px] overflow-auto ct-scroll-main"
        >
          <table className="w-full min-w-full table-auto text-left text-xs border-collapse">
            <colgroup>
              <col style={{ width: "44px" }} />
              <col style={{ width: "auto" }} />
              {showClipperCol && <col style={{ width: "136px" }} />}
              {showPostedCol && <col style={{ width: "106px" }} />}
              <col style={{ width: "104px" }} />
              <col style={{ width: "112px" }} />
              {showCountedCol && <col style={{ width: "128px" }} />}
              <col style={{ width: "104px" }} />
              {showVel && <col style={{ width: "96px" }} />}
              {showTrend && <col style={{ width: "112px" }} />}
              <col style={{ width: "172px" }} />
              {showSource && <col style={{ width: "106px" }} />}
              <col style={{ width: "84px" }} />
            </colgroup>

            <thead className="sticky top-0 z-20 bg-[#F5F5F7] dark:bg-[#1C1C1E] border-b border-[#E0E0E0] dark:border-white/10 text-[11px] font-medium text-[#6E6E73] dark:text-[#98A2B3]">
              <tr>
                <th className="py-2.5 pl-4 pr-2">
                  <input
                    type="checkbox"
                    aria-label="Select all visible reels"
                    checked={allVisibleSelected}
                    onChange={() =>
                      onChangeSelection((prev) => ({
                        selectedIds: toggleSelectAllInView(prev.selectedIds, visibleIds),
                        anchorId: prev.anchorId,
                      }))
                    }
                    className="accent-teal-400 rounded cursor-pointer"
                  />
                </th>
                <th className="py-2.5 px-3">Reel</th>
                {showClipperCol && <th className="py-2.5 px-3">Clipper</th>}
                {showPostedCol && <th className="py-2.5 px-3">Posted</th>}
                <th className="py-2.5 px-3 text-right">Views</th>
                <th className="py-2.5 px-3 text-right">Gained</th>
                {showCountedCol && (
                  <th
                    className="py-2.5 px-3 text-right"
                    title="Views counted for this window after campaign minimum & counting rule"
                  >
                    Counted
                  </th>
                )}
                <th className="py-2.5 px-3 text-right">Payout</th>
                {showVel && <th className="py-2.5 px-3 text-right">24h Vel</th>}
                {showTrend && <th className="py-2.5 px-3 text-center">Trend</th>}
                <th className="py-2.5 px-3">Status</th>
                {showSource && <th className="py-2.5 px-3">Source</th>}
                <th className="py-2.5 px-4 text-right">Actions</th>
              </tr>
            </thead>

            <tbody className="divide-y divide-white/[0.06] tabular-nums">
              {topSpacer > 0 && (
                <tr aria-hidden="true">
                  <td colSpan={12} style={{ height: `${topSpacer}px`, padding: 0 }} />
                </tr>
              )}
              {windowedReels.map((r) => {
                const isSelected = selectedSet.has(r.id);
                const isHighlighted = highlightedId === r.id;
                const ownerDiffers =
                  Boolean(r.owner_username) &&
                  r.owner_username!.toLowerCase() !== r.clipper_name.trim().toLowerCase();
                const thumbDim = "w-10 h-10";

                return (
                  <tr
                    key={r.id}
                    style={{ height: `${rowHeight}px` }}
                    onContextMenu={(e) => {
                      e.preventDefault();
                      setCtxMenu({ reel: r, x: e.clientX, y: e.clientY });
                    }}
                    onClick={(e) => {
                      if (e.shiftKey || e.ctrlKey || e.metaKey) {
                        e.preventDefault();
                        onChangeSelection((prev) =>
                          applySelectionClick(prev, visibleIds, r.id, {
                            shiftKey: e.shiftKey,
                            ctrlOrMetaKey: e.ctrlKey || e.metaKey,
                          })
                        );
                        return;
                      }
                      onOpenReel(r.id);
                    }}
                    className={`ct-row-press cursor-pointer transition-colors ${
                      isHighlighted
                        ? "bg-teal-500/20"
                        : isSelected
                          ? "bg-teal-500/10"
                          : "hover:bg-white/[0.04]"
                    }`}
                  >
                    <td
                      className="pl-4 pr-2 align-middle"
                      onClick={(e) => {
                        e.stopPropagation();
                        onChangeSelection((prev) =>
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
                        className="accent-teal-400 rounded cursor-pointer"
                      />
                    </td>

                    <td className="px-3 align-middle">
                      <div className="flex items-center gap-3 min-w-0">
                        {r.thumbnail_url ? (
                          <img
                            src={r.thumbnail_url}
                            alt={r.shortcode}
                            className={`${thumbDim} rounded-[10px] object-cover bg-white/10 shrink-0`}
                          />
                        ) : (
                          <div
                            className={`${thumbDim} rounded-[10px] bg-white/10 flex items-center justify-center shrink-0`}
                          >
                            <Film className="w-4 h-4 text-slate-400" />
                          </div>
                        )}
                        <div className="min-w-0">
                          <div className="font-medium text-white truncate" title={r.shortcode}>
                            {r.shortcode}
                          </div>
                          <div className="text-[11px] text-[#98A2B3] truncate">
                            {!showClipperCol ? `${r.clipper_name} · ` : ""}
                            {ownerDiffers ? `@${r.owner_username}` : r.campaign_name}
                          </div>
                        </div>
                      </div>
                    </td>

                    {showClipperCol && (
                      <td className="px-3 align-middle">
                        {r.clipper_id === null ? (
                          <span className="px-2 py-0.5 rounded-full text-[11px] whitespace-nowrap bg-amber-500/15 text-amber-200 border border-amber-400/30">
                            Unassigned
                          </span>
                        ) : onOpenClipperProfile ? (
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              onOpenClipperProfile(r.clipper_id as number);
                            }}
                            title={`View ${r.clipper_name} profile`}
                            className="max-w-full truncate text-slate-200 hover:text-teal-300 hover:underline transition-colors text-left block"
                          >
                            {r.clipper_name}
                          </button>
                        ) : (
                          <span className="truncate block text-slate-200" title={r.clipper_name}>
                            {r.clipper_name}
                          </span>
                        )}
                      </td>
                    )}

                    {showPostedCol && (
                      <td className="px-3 align-middle text-[#98A2B3] whitespace-nowrap">
                        {r.posted_at ? new Date(r.posted_at).toLocaleDateString() : "Pending"}
                      </td>
                    )}

                    <td className="px-3 align-middle text-right font-medium text-white whitespace-nowrap">
                      {r.current_views > 0 ? r.current_views.toLocaleString() : "—"}
                    </td>

                    <td className="px-3 align-middle text-right font-medium text-teal-300 whitespace-nowrap">
                      {r.current_views > 0 ? `+${r.gained_views.toLocaleString()}` : "—"}
                    </td>

                    {showCountedCol && (
                      <td className="px-3 align-middle text-right whitespace-nowrap">
                        <div className="inline-flex items-center justify-end gap-1.5">
                          {r.below_minimum && (r.views_needed_for_minimum ?? 0) > 0 && (
                            <span
                              title={`Below minimum, needs ${(r.views_needed_for_minimum ?? 0).toLocaleString()} more views`}
                              className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded-full text-[10px] font-medium bg-amber-500/15 text-amber-300 border border-amber-400/30"
                            >
                              <Info className="w-2.5 h-2.5" />
                              Min
                            </span>
                          )}
                          <span className="font-medium text-emerald-300">
                            {(r.counted_views ?? r.gained_views).toLocaleString()}
                          </span>
                        </div>
                      </td>
                    )}

                    <td
                      className="px-3 align-middle text-right font-medium text-emerald-400 whitespace-nowrap"
                      title={r.payout_excluded_reason ? `Excluded: ${r.payout_excluded_reason}` : undefined}
                    >
                      {r.payout_excluded_reason ? (
                        <span className="text-slate-500">—</span>
                      ) : (
                        <UsdMoney amount={r.payout ?? 0} currency={r.currency || "USD"} />
                      )}
                    </td>

                    {showVel && (
                      <td className="px-3 align-middle text-right text-slate-300 whitespace-nowrap">
                        {r.current_views > 0 ? `+${r.velocity_24h.toLocaleString()}` : "—"}
                      </td>
                    )}

                    {showTrend && (
                      <td className="px-3 align-middle">
                        <div className="w-20 h-7 mx-auto flex items-center justify-center">
                          {r.sparkline.length > 1 ? (
                            <ResponsiveContainer width="100%" height="100%">
                              <LineChart data={r.sparkline.map((v, i) => ({ i, v }))}>
                                <Line
                                  type="monotone"
                                  dataKey="v"
                                  stroke="#14B8A6"
                                  strokeWidth={1.6}
                                  dot={false}
                                  isAnimationActive={false}
                                />
                              </LineChart>
                            </ResponsiveContainer>
                          ) : (
                            <span className="text-slate-500">—</span>
                          )}
                        </div>
                      </td>
                    )}

                    <td className="px-3 align-middle">
                      {mergedStatusCell(r, onRefreshRow, !showSource)}
                    </td>

                    {showSource && (
                      <td className="px-3 align-middle">{sourcePill(r.confidence, r.source_provider)}</td>
                    )}

                    <td className="px-4 align-middle text-right">
                      <div className="inline-flex items-center justify-end gap-1">
                        <button
                          type="button"
                          onClick={(e) => void handleCopySingleRow(e, r)}
                          aria-label={`Copy link for ${r.shortcode}`}
                          title="Copy link"
                          className="ct-press inline-flex items-center justify-center min-w-[30px] min-h-[30px] rounded-lg bg-white/5 hover:bg-white/15 text-[#6E6E73] dark:text-slate-300 hover:text-[#1D1D1F] dark:hover:text-white"
                        >
                          {copiedRowId === r.id ? (
                            <Check className="w-3.5 h-3.5 text-emerald-400" />
                          ) : (
                            <Copy className="w-3.5 h-3.5" />
                          )}
                        </button>
                        <button
                          type="button"
                          onClick={(e) => onRefreshRow(e, r.id)}
                          disabled={refreshingId === r.id}
                          aria-label={`Refresh ${r.shortcode}`}
                          title="Refresh this reel now"
                          className="ct-press inline-flex items-center justify-center min-w-[30px] min-h-[30px] rounded-lg bg-white/5 hover:bg-white/15 text-teal-300"
                        >
                          <RefreshCw className={`w-3.5 h-3.5 ${refreshingId === r.id ? "animate-spin" : ""}`} />
                        </button>
                      </div>
                    </td>
                  </tr>
                );
              })}
              {bottomSpacer > 0 && (
                <tr aria-hidden="true">
                  <td colSpan={12} style={{ height: `${bottomSpacer}px`, padding: 0 }} />
                </tr>
              )}
            </tbody>
          </table>
        </div>
      )}

      {ctxMenu && (
        <div
          role="menu"
          style={{
            left: Math.min(ctxMenu.x, (typeof window !== "undefined" ? window.innerWidth : 1200) - 210),
            top: Math.min(ctxMenu.y, (typeof window !== "undefined" ? window.innerHeight : 800) - 180),
          }}
          onClick={(e) => e.stopPropagation()}
          className="fixed z-50 w-48 glass-panel p-1.5 space-y-0.5 shadow-2xl bg-white dark:bg-[#1C1C1E] border border-[#E0E0E0] dark:border-white/15 text-xs"
        >
          {selectedSet.has(ctxMenu.reel.id) && selection.selectedIds.length > 1 && onCopySelected ? (
            <button
              type="button"
              role="menuitem"
              onClick={() => {
                setCtxMenu(null);
                onCopySelected();
              }}
              className="w-full flex items-center gap-2 px-2.5 py-1.5 rounded-lg text-left text-[#1D1D1F] dark:text-white hover:bg-black/5 dark:hover:bg-white/10"
            >
              <Copy className="w-3.5 h-3.5 text-[#0066cc] dark:text-[#2997ff]" />
              <span>Copy {selection.selectedIds.length} selected links</span>
            </button>
          ) : (
            <button
              type="button"
              role="menuitem"
              onClick={(e) => {
                const target = ctxMenu.reel;
                setCtxMenu(null);
                void handleCopySingleRow(e, target);
              }}
              className="w-full flex items-center gap-2 px-2.5 py-1.5 rounded-lg text-left text-[#1D1D1F] dark:text-white hover:bg-black/5 dark:hover:bg-white/10"
            >
              <Copy className="w-3.5 h-3.5 text-[#0066cc] dark:text-[#2997ff]" />
              <span>Copy link</span>
            </button>
          )}
          <button
            type="button"
            role="menuitem"
            onClick={() => {
              const target = ctxMenu.reel;
              setCtxMenu(null);
              void desktopBridge.openExternal(canonicalReelUrl(target.shortcode));
            }}
            className="w-full flex items-center gap-2 px-2.5 py-1.5 rounded-lg text-left text-[#1D1D1F] dark:text-white hover:bg-black/5 dark:hover:bg-white/10"
          >
            <ExternalLink className="w-3.5 h-3.5" />
            <span>Open on Instagram</span>
          </button>
          <button
            type="button"
            role="menuitem"
            onClick={(e) => {
              const target = ctxMenu.reel;
              setCtxMenu(null);
              onRefreshRow(e, target.id);
            }}
            className="w-full flex items-center gap-2 px-2.5 py-1.5 rounded-lg text-left text-[#1D1D1F] dark:text-white hover:bg-black/5 dark:hover:bg-white/10"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            <span>Refresh</span>
          </button>
          {onDeleteRow && (
            <button
              type="button"
              role="menuitem"
              onClick={() => {
                const target = ctxMenu.reel;
                setCtxMenu(null);
                onDeleteRow(target);
              }}
              className="w-full flex items-center gap-2 px-2.5 py-1.5 rounded-lg text-left text-rose-500 dark:text-rose-300 hover:bg-rose-500/10"
            >
              <Trash2 className="w-3.5 h-3.5" />
              <span>Delete</span>
            </button>
          )}
        </div>
      )}
    </div>
  );
}
