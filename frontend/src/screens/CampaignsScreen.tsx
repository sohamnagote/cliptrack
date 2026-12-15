import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Area,
  AreaChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  AlertTriangle,
  ArrowLeft,
  Download,
  FolderKanban,
  History,
  Info,
  Pencil,
  Plus,
  Trash2,
} from "lucide-react";
import { api, downloadTextAsCsv } from "../api/client";
import { TimeRangeBar } from "../components/TimeRangeBar";
import type {
  CampaignDetailResponse,
  CampaignEditPreviewResponse,
  CampaignItem,
  PayoutMode,
  PayoutRow,
  ViewCountingMode,
  ViewTierRule,
} from "../types";

interface CampaignsScreenProps {
  rangeExpr: string;
  onChangeRange: (expr: string) => void;
}

const DEFAULT_SAMPLE_TIERS: ViewTierRule[] = [
  { from_views: 500, counted_views: 500 },
  { from_views: 1000, counted_views: 1000 },
  { from_views: 5000, counted_views: 5000 },
  { from_views: 10000, counted_views: 10000 },
];

function formatMoney2(val: number, currency: string): string {
  return `${currency} ${val.toLocaleString(undefined, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

function previewCountedViews(
  raw: number,
  minPerReel: number,
  countingMode: ViewCountingMode,
  step: number,
  tiers: ViewTierRule[]
): number {
  const cleanRaw = Math.max(0, Math.floor(raw));
  if (cleanRaw < Math.max(0, Math.floor(minPerReel))) return 0;
  if (countingMode === "EXACT") return cleanRaw;
  if (countingMode === "STEP") {
    const s = Math.max(1, Math.floor(step));
    return Math.floor(cleanRaw / s) * s;
  }
  const sorted = [...tiers].sort((a, b) => a.from_views - b.from_views);
  let matched = 0;
  for (const t of sorted) {
    if (t.from_views <= cleanRaw) {
      matched = Math.max(0, Math.floor(t.counted_views));
    } else {
      break;
    }
  }
  return matched;
}

function computePreviewOwedCents(
  counted: number,
  cpmRate: number,
  payoutMode: PayoutMode,
  partialThousands: boolean,
  minTotalViews: number | null,
  budgetCap: number | null,
  maxPerReel: number | null
): number {
  const rateCents = Math.round(Math.max(0, cpmRate) * 100);
  if (counted <= 0 || rateCents <= 0) return 0;
  if (payoutMode === "PER_REEL") {
    let cents = Math.floor((counted * rateCents) / 100_000) * 100;
    if (maxPerReel !== null && maxPerReel > 0) {
      cents = Math.min(cents, Math.round(maxPerReel * 100));
    }
    return cents;
  }
  if (minTotalViews !== null && counted < minTotalViews) return 0;
  const billable = partialThousands ? counted : Math.floor(counted / 1000) * 1000;
  let cents = Math.floor((billable * rateCents) / 1000);
  if (budgetCap !== null && budgetCap > 0) {
    cents = Math.min(cents, Math.round(budgetCap * 100));
  }
  return cents;
}

function validateTiersClient(tiers: ViewTierRule[]): string | null {
  if (tiers.length === 0) return "Custom tiers mode requires at least one row.";
  let prevFrom = -1;
  let prevCounted = -1;
  for (let i = 0; i < tiers.length; i += 1) {
    const t = tiers[i];
    if (!Number.isFinite(t.from_views) || !Number.isFinite(t.counted_views) || t.from_views < 0 || t.counted_views < 0) {
      return `Row ${i + 1}: values must be non-negative integers.`;
    }
    if (t.counted_views > t.from_views) {
      return `Row ${i + 1}: counted views (${t.counted_views.toLocaleString()}) cannot exceed from views (${t.from_views.toLocaleString()}).`;
    }
    if (t.from_views <= prevFrom) {
      return `Row ${i + 1}: "From views" (${t.from_views.toLocaleString()}) must be strictly ascending.`;
    }
    if (t.counted_views < prevCounted) {
      return `Row ${i + 1}: "Counted views" (${t.counted_views.toLocaleString()}) cannot decrease.`;
    }
    prevFrom = t.from_views;
    prevCounted = t.counted_views;
  }
  return null;
}

function countingBadgeText(mode: ViewCountingMode, step: number | null): string {
  if (mode === "STEP") return `Step · ${step ?? "?"}`;
  if (mode === "TIERS") return "Custom tiers";
  return "Exact";
}

export function CampaignsScreen({ rangeExpr, onChangeRange }: CampaignsScreenProps) {
  const [campaigns, setCampaigns] = useState<CampaignItem[]>([]);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [detailRangeExpr, setDetailRangeExpr] = useState<string>("Campaign lifetime");
  const [detail, setDetail] = useState<CampaignDetailResponse | null>(null);
  const [payoutRows, setPayoutRows] = useState<PayoutRow[]>([]);
  const [verifiedOnly, setVerifiedOnly] = useState(false);
  const [loading, setLoading] = useState(true);
  const [showHistory, setShowHistory] = useState(false);

  // Create / Edit modal state
  const [modalOpen, setModalOpen] = useState(false);
  const [editingId, setEditingId] = useState<number | null>(null);
  const [editingSource, setEditingSource] = useState<CampaignItem | null>(null);
  const [name, setName] = useState("");
  const [cpmRate, setCpmRate] = useState("1.00");
  const [currency, setCurrency] = useState("USD");
  const [payoutMode, setPayoutMode] = useState<PayoutMode>("PER_REEL");
  const [countPartialThousands, setCountPartialThousands] = useState(true);
  const [minTotalViews, setMinTotalViews] = useState("");
  const [budgetCap, setBudgetCap] = useState("");
  const [minViewsPerReel, setMinViewsPerReel] = useState("0");
  const [maxPayoutPerReel, setMaxPayoutPerReel] = useState("");
  const [countMode, setCountMode] = useState<"POSTED" | "SINCE_SUBMISSION">("POSTED");
  const [viewCountingMode, setViewCountingMode] = useState<ViewCountingMode>("EXACT");
  const [viewStep, setViewStep] = useState("500");
  const [viewTiers, setViewTiers] = useState<ViewTierRule[]>(DEFAULT_SAMPLE_TIERS);
  const [startDate, setStartDate] = useState(() => new Date().toISOString().slice(0, 10));
  const [endDate, setEndDate] = useState("");
  const [status, setStatus] = useState<"active" | "paused" | "completed">("active");
  const [formError, setFormError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  // Edit confirm dialog state
  const [confirmPreview, setConfirmPreview] = useState<CampaignEditPreviewResponse | null>(null);

  const loadList = useCallback(async () => {
    setLoading(true);
    try {
      const list = await api.listCampaigns({ range_expr: rangeExpr, verified_only: verifiedOnly });
      setCampaigns(list);
    } finally {
      setLoading(false);
    }
  }, [rangeExpr, verifiedOnly]);

  const loadDetail = useCallback(async () => {
    if (selectedId === null) return;
    const [d, p] = await Promise.all([
      api.getCampaign(selectedId, { range_expr: detailRangeExpr, verified_only: verifiedOnly }),
      api.payoutReport({
        range_expr: detailRangeExpr,
        campaign_id: selectedId,
        verified_only: verifiedOnly,
      }),
    ]);
    setDetail(d);
    setPayoutRows(p.rows);
  }, [selectedId, detailRangeExpr, verifiedOnly]);

  useEffect(() => {
    void loadList();
  }, [loadList]);

  useEffect(() => {
    if (selectedId !== null) void loadDetail();
  }, [selectedId, loadDetail]);

  const openCampaignDetail = (camp: CampaignItem) => {
    setDetailRangeExpr(camp.payout_mode === "CAMPAIGN_TOTAL" ? "Campaign lifetime" : rangeExpr);
    setShowHistory(false);
    setSelectedId(camp.id);
  };

  const openCreate = () => {
    setEditingId(null);
    setEditingSource(null);
    setName("");
    setCpmRate("1.00");
    setCurrency("USD");
    setPayoutMode("PER_REEL");
    setCountPartialThousands(true);
    setMinTotalViews("");
    setBudgetCap("");
    setMinViewsPerReel("0");
    setMaxPayoutPerReel("");
    setCountMode("POSTED");
    setViewCountingMode("EXACT");
    setViewStep("500");
    setViewTiers(DEFAULT_SAMPLE_TIERS);
    setStartDate(new Date().toISOString().slice(0, 10));
    setEndDate("");
    setStatus("active");
    setFormError(null);
    setConfirmPreview(null);
    setModalOpen(true);
  };

  const openEdit = (c: CampaignItem) => {
    setEditingId(c.id);
    setEditingSource(c);
    setName(c.name);
    setCpmRate(String(c.cpm_rate));
    setCurrency(c.currency);
    setPayoutMode(c.payout_mode ?? "PER_REEL");
    setCountPartialThousands(c.count_partial_thousands ?? true);
    setMinTotalViews(c.min_total_views !== null && c.min_total_views !== undefined ? String(c.min_total_views) : "");
    setBudgetCap(c.budget_cap !== null && c.budget_cap !== undefined ? String(c.budget_cap) : "");
    setMinViewsPerReel(String(c.min_views_for_payout ?? 0));
    setMaxPayoutPerReel(c.max_payout_per_reel !== null ? String(c.max_payout_per_reel) : "");
    setCountMode(c.count_mode);
    setViewCountingMode(c.view_counting_mode ?? "EXACT");
    setViewStep(c.view_step !== null && c.view_step !== undefined ? String(c.view_step) : "500");
    setViewTiers(c.view_tiers && c.view_tiers.length > 0 ? c.view_tiers : DEFAULT_SAMPLE_TIERS);
    setStartDate(c.start_date.slice(0, 10));
    setEndDate(c.end_date ? c.end_date.slice(0, 10) : "");
    setStatus(c.status);
    setFormError(null);
    setConfirmPreview(null);
    setModalOpen(true);
  };

  const validateAndBuildPayload = () => {
    const trimmedName = name.trim();
    if (!trimmedName) return { error: "Campaign name is required." };

    const rate = Number(cpmRate);
    if (!Number.isFinite(rate) || rate <= 0) {
      return { error: "CPM rate must be greater than 0." };
    }

    const minReel = minViewsPerReel.trim() ? Math.floor(Number(minViewsPerReel)) : 0;
    if (!Number.isFinite(minReel) || minReel < 0) {
      return { error: "Minimum views per reel must be 0 or greater." };
    }

    let maxReelVal: number | null = null;
    if (maxPayoutPerReel.trim()) {
      maxReelVal = Number(maxPayoutPerReel);
      if (!Number.isFinite(maxReelVal) || maxReelVal <= 0) {
        return { error: "Max payout per reel must be greater than 0 (or empty)." };
      }
    }

    let minTotVal: number | null = null;
    if (minTotalViews.trim()) {
      minTotVal = Math.floor(Number(minTotalViews));
      if (!Number.isFinite(minTotVal) || minTotVal <= 0) {
        return { error: "Minimum total views must be a positive integer (or empty)." };
      }
    }

    let capVal: number | null = null;
    if (budgetCap.trim()) {
      capVal = Number(budgetCap);
      if (!Number.isFinite(capVal) || capVal <= 0) {
        return { error: "Budget cap must be greater than 0 (or empty)." };
      }
    }

    let stepVal: number | null = viewStep.trim() ? Math.floor(Number(viewStep)) : null;
    if (viewCountingMode === "STEP") {
      if (stepVal === null || !Number.isFinite(stepVal) || stepVal <= 0) {
        return { error: "Step size must be a positive integer." };
      }
    }

    if (viewCountingMode === "TIERS") {
      const tierErr = validateTiersClient(viewTiers);
      if (tierErr) return { error: tierErr };
    }

    const startIso = new Date(`${startDate}T00:00:00Z`).toISOString();
    const endIso = endDate.trim() ? new Date(`${endDate}T23:59:59Z`).toISOString() : null;

    return {
      error: null,
      rate,
      minReel,
      maxReelVal,
      minTotVal,
      capVal,
      stepVal,
      startIso,
      endIso,
    };
  };

  const commitSave = async () => {
    const parsed = validateAndBuildPayload();
    if (parsed.error) {
      setFormError(parsed.error);
      return;
    }
    setSubmitting(true);
    try {
      if (editingId === null) {
        await api.createCampaign({
          name: name.trim(),
          cpm_rate: parsed.rate!,
          min_views_for_payout: parsed.minReel!,
          max_payout_per_reel: parsed.maxReelVal ?? null,
          count_mode: countMode,
          payout_mode: payoutMode,
          count_partial_thousands: countPartialThousands,
          min_total_views: parsed.minTotVal ?? null,
          budget_cap: parsed.capVal ?? null,
          view_counting_mode: viewCountingMode,
          view_step: parsed.stepVal ?? null,
          view_tiers: viewTiers,
          start_date: parsed.startIso!,
          end_date: parsed.endIso ?? null,
          status,
          currency: currency.trim().toUpperCase(),
        });
      } else {
        await api.updateCampaign(editingId, {
          name: name.trim(),
          cpm_rate: parsed.rate!,
          min_views_for_payout: parsed.minReel!,
          max_payout_per_reel: parsed.maxReelVal ?? undefined,
          clear_max_payout: parsed.maxReelVal === null && payoutMode === "PER_REEL",
          count_mode: countMode,
          payout_mode: payoutMode,
          count_partial_thousands: countPartialThousands,
          min_total_views: parsed.minTotVal ?? undefined,
          clear_min_total_views: parsed.minTotVal === null && payoutMode === "CAMPAIGN_TOTAL",
          budget_cap: parsed.capVal ?? undefined,
          clear_budget_cap: parsed.capVal === null && payoutMode === "CAMPAIGN_TOTAL",
          view_counting_mode: viewCountingMode,
          view_step: parsed.stepVal ?? undefined,
          clear_view_step: parsed.stepVal === null && viewCountingMode === "STEP",
          view_tiers: viewTiers,
          start_date: parsed.startIso!,
          end_date: parsed.endIso ?? undefined,
          clear_end_date: parsed.endIso === null,
          status,
          currency: currency.trim().toUpperCase(),
        });
      }
      setConfirmPreview(null);
      setModalOpen(false);
      await loadList();
      if (selectedId === editingId) await loadDetail();
    } catch (err) {
      setFormError(err instanceof Error ? err.message : "Failed to save campaign.");
    } finally {
      setSubmitting(false);
    }
  };

  const handleSubmitForm = async (e: React.FormEvent) => {
    e.preventDefault();
    const parsed = validateAndBuildPayload();
    if (parsed.error) {
      setFormError(parsed.error);
      return;
    }
    setFormError(null);

    if (editingId === null) {
      await commitSave();
      return;
    }

    // Edit safety: ask backend for authoritative before/after diff before applying
    setSubmitting(true);
    try {
      const preview = await api.previewCampaignEdit(
        editingId,
        {
          name: name.trim(),
          cpm_rate: parsed.rate!,
          min_views_for_payout: parsed.minReel!,
          max_payout_per_reel: parsed.maxReelVal ?? undefined,
          clear_max_payout: parsed.maxReelVal === null && payoutMode === "PER_REEL",
          count_mode: countMode,
          payout_mode: payoutMode,
          count_partial_thousands: countPartialThousands,
          min_total_views: parsed.minTotVal ?? undefined,
          clear_min_total_views: parsed.minTotVal === null && payoutMode === "CAMPAIGN_TOTAL",
          budget_cap: parsed.capVal ?? undefined,
          clear_budget_cap: parsed.capVal === null && payoutMode === "CAMPAIGN_TOTAL",
          view_counting_mode: viewCountingMode,
          view_step: parsed.stepVal ?? undefined,
          clear_view_step: parsed.stepVal === null && viewCountingMode === "STEP",
          view_tiers: viewTiers,
          currency: currency.trim().toUpperCase(),
        },
        { range_expr: "Campaign lifetime", verified_only: verifiedOnly }
      );
      if (preview.payout_fields_changed) {
        setConfirmPreview(preview);
      } else {
        await commitSave();
      }
    } catch (err) {
      setFormError(err instanceof Error ? err.message : "Could not preview campaign changes.");
    } finally {
      setSubmitting(false);
    }
  };

  // Live preview model inside form
  const livePreview = useMemo(() => {
    const rate = Math.max(0, Number(cpmRate) || 0);
    const minReel = Math.max(0, Math.floor(Number(minViewsPerReel) || 0));
    const stepNum = Math.max(1, Math.floor(Number(viewStep) || 500));
    const minTot = minTotalViews.trim() ? Math.max(1, Math.floor(Number(minTotalViews))) : null;
    const capNum = budgetCap.trim() ? Math.max(0.01, Number(budgetCap)) : null;
    const maxReelNum = maxPayoutPerReel.trim() ? Math.max(0.01, Number(maxPayoutPerReel)) : null;

    const sampleRaws = [499, 500, 999, 1000, 1499, 7300];
    const sampleRows = sampleRaws.map((r) => ({
      raw: r,
      counted: previewCountedViews(r, minReel, viewCountingMode, stepNum, viewTiers),
    }));

    const hasRealData = Boolean(editingSource && editingSource.gained_views > 0);
    const basisRaw = hasRealData ? editingSource!.gained_views : 15000;
    const basisCounted =
      hasRealData && editingSource!.counted_views !== undefined
        ? previewCountedViews(basisRaw, minReel, viewCountingMode, stepNum, viewTiers)
        : previewCountedViews(basisRaw, minReel, viewCountingMode, stepNum, viewTiers);

    const owedCents = computePreviewOwedCents(
      basisCounted,
      rate,
      payoutMode,
      countPartialThousands,
      minTot,
      capNum,
      maxReelNum
    );
    const exactOwedCents = computePreviewOwedCents(
      basisRaw,
      rate,
      payoutMode,
      countPartialThousands,
      minTot,
      capNum,
      maxReelNum
    );

    return {
      rate,
      hasRealData,
      basisRaw,
      basisCounted,
      owed: owedCents / 100,
      exactOwed: exactOwedCents / 100,
      sampleRows,
    };
  }, [
    cpmRate,
    minViewsPerReel,
    viewStep,
    viewCountingMode,
    viewTiers,
    minTotalViews,
    budgetCap,
    maxPayoutPerReel,
    payoutMode,
    countPartialThousands,
    editingSource,
  ]);

  const exportCampaignsCsv = () => {
    const header = [
      "Name",
      "Status",
      "Payout Mode",
      "Counting Mode",
      "Currency",
      "CPM",
      "Min Views/Reel",
      "Reels",
      "Raw Views",
      "Counted Views",
      "Total Payout",
    ];
    const rows = campaigns.map((c) => [
      `"${c.name.replace(/"/g, '""')}"`,
      c.status,
      c.payout_mode,
      c.view_counting_mode,
      c.currency,
      c.cpm_rate,
      c.min_views_for_payout,
      c.reel_count,
      c.gained_views,
      c.counted_views ?? c.gained_views,
      c.total_payout.toFixed(2),
    ]);
    void downloadTextAsCsv(
      "cliptrack-campaigns.csv",
      [header.join(","), ...rows.map((r) => r.join(","))].join("\n")
    );
  };

  const exportPayoutsCsv = () => {
    const summary = detail?.payout_summary;
    const header = [
      "Campaign",
      "Payout Mode",
      "Counting Mode",
      "Window",
      "Clipper",
      "Currency",
      "Rate",
      "Share %",
      "Reels",
      "Excluded",
      "Raw Views",
      "Counted Views",
      "Verified Views",
      "Payout Owed",
    ];
    const rows = payoutRows.map((r) => [
      `"${r.campaign_name.replace(/"/g, '""')}"`,
      r.payout_mode,
      r.view_counting_mode,
      `"${r.window_label.replace(/"/g, '""')}"`,
      `"${r.clipper_name.replace(/"/g, '""')}"`,
      r.currency,
      r.cpm_rate,
      `${r.share_percent}%`,
      r.reel_count,
      r.excluded_reels,
      r.gained_views,
      r.counted_views,
      r.verified_views,
      r.payout.toFixed(2),
    ]);
    if (summary) {
      rows.push([
        `"${summary.campaign_name.replace(/"/g, '""')}"`,
        summary.payout_mode,
        summary.view_counting_mode,
        `"${summary.window_label.replace(/"/g, '""')}"`,
        "TOTAL",
        summary.currency,
        summary.cpm_rate,
        "100%",
        payoutRows.reduce((s, r) => s + r.reel_count, 0),
        payoutRows.reduce((s, r) => s + r.excluded_reels, 0),
        summary.total_raw_views,
        summary.total_counted_views,
        payoutRows.reduce((s, r) => s + r.verified_views, 0),
        summary.total_owed.toFixed(2),
      ]);
    }
    void downloadTextAsCsv(
      "cliptrack-campaign-payouts.csv",
      [header.join(","), ...rows.map((r) => r.join(","))].join("\n")
    );
  };

  const renderModal = () => {
    if (!modalOpen) return null;
    return (
      <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/65 backdrop-blur-sm p-4 overflow-y-auto">
        <div className="glass-panel w-full max-w-2xl max-h-[92vh] overflow-y-auto p-6 space-y-5 my-auto">
          <div className="flex items-center justify-between">
            <h3 className="text-base font-semibold text-white">
              {editingId === null ? "Create Campaign" : "Edit Campaign"}
            </h3>
            <span className="text-[11px] text-slate-400">
              {editingId !== null ? "Edits recalculate snapshot payouts safely" : "Configured in integer minor units"}
            </span>
          </div>

          <form onSubmit={(e) => void handleSubmitForm(e)} className="space-y-5">
            {/* Core details */}
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
              <div className="sm:col-span-2">
                <label className="text-xs text-slate-300">Campaign Name *</label>
                <input
                  required
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="e.g., Holiday Launch"
                  className="glass-input w-full mt-1 px-3 py-2 text-xs text-white"
                />
              </div>
              <div>
                <label className="text-xs text-slate-300">Currency</label>
                <input
                  required
                  value={currency}
                  onChange={(e) => setCurrency(e.target.value.toUpperCase())}
                  className="glass-input w-full mt-1 px-3 py-2 text-xs text-white"
                />
              </div>
            </div>

            {/* 1. Payout Mode Segmented Control */}
            <div className="space-y-2">
              <label className="text-xs font-medium text-slate-200">Payout mode</label>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                <button
                  type="button"
                  onClick={() => setPayoutMode("PER_REEL")}
                  className={`p-3 rounded-2xl text-left border transition-all ${
                    payoutMode === "PER_REEL"
                      ? "bg-cyan-400/15 border-cyan-400/50 text-white"
                      : "bg-white/[0.03] border-white/10 text-slate-300 hover:bg-white/[0.06]"
                  }`}
                >
                  <div className="text-xs font-semibold">Per reel</div>
                  <div className="text-[11px] text-slate-400 mt-0.5">
                    Calculates floor(counted views / 1,000 × rate) separately per reel.
                  </div>
                </button>
                <button
                  type="button"
                  onClick={() => setPayoutMode("CAMPAIGN_TOTAL")}
                  className={`p-3 rounded-2xl text-left border transition-all ${
                    payoutMode === "CAMPAIGN_TOTAL"
                      ? "bg-cyan-400/15 border-cyan-400/50 text-white"
                      : "bg-white/[0.03] border-white/10 text-slate-300 hover:bg-white/[0.06]"
                  }`}
                >
                  <div className="text-xs font-semibold">Total campaign views</div>
                  <div className="text-[11px] text-slate-400 mt-0.5">
                    Sums all qualifying views across the campaign, then splits shares fairly.
                  </div>
                </button>
              </div>
            </div>

            {/* Rate & Mode-Specific Controls */}
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label className="text-xs text-slate-300">CPM Rate (per 1,000 views) *</label>
                <input
                  type="number"
                  step="0.01"
                  min="0.01"
                  required
                  value={cpmRate}
                  onChange={(e) => setCpmRate(e.target.value)}
                  className="glass-input w-full mt-1 px-3 py-2 text-xs text-white tabular-nums"
                />
              </div>

              <div>
                <label className="text-xs text-slate-300">Minimum views per reel to count</label>
                <input
                  type="number"
                  min={0}
                  value={minViewsPerReel}
                  onChange={(e) => setMinViewsPerReel(e.target.value)}
                  className="glass-input w-full mt-1 px-3 py-2 text-xs text-white tabular-nums"
                />
              </div>

              {payoutMode === "PER_REEL" ? (
                <div>
                  <label className="text-xs text-slate-300">Max Payout / Reel (optional)</label>
                  <input
                    type="number"
                    step="0.01"
                    min="0.01"
                    value={maxPayoutPerReel}
                    onChange={(e) => setMaxPayoutPerReel(e.target.value)}
                    placeholder="No cap"
                    className="glass-input w-full mt-1 px-3 py-2 text-xs text-white tabular-nums"
                  />
                </div>
              ) : (
                <>
                  <div>
                    <label className="text-xs text-slate-300">Minimum total views (optional)</label>
                    <input
                      type="number"
                      min={1}
                      value={minTotalViews}
                      onChange={(e) => setMinTotalViews(e.target.value)}
                      placeholder="Unlock immediately"
                      className="glass-input w-full mt-1 px-3 py-2 text-xs text-white tabular-nums"
                    />
                  </div>
                  <div>
                    <label className="text-xs text-slate-300">Budget cap ({currency}, optional)</label>
                    <input
                      type="number"
                      step="0.01"
                      min="0.01"
                      value={budgetCap}
                      onChange={(e) => setBudgetCap(e.target.value)}
                      placeholder="No campaign cap"
                      className="glass-input w-full mt-1 px-3 py-2 text-xs text-white tabular-nums"
                    />
                  </div>
                  <div className="sm:col-span-2 flex items-center justify-between p-3 rounded-2xl bg-white/[0.03] border border-white/10">
                    <div>
                      <div className="text-xs font-medium text-white">Count partial thousands</div>
                      <div className="text-[11px] text-slate-400">
                        When ON, 15,500 views at 1.00 CPM pays 15.50. When OFF, rounds total down to 15,000 (15.00).
                      </div>
                    </div>
                    <input
                      type="checkbox"
                      aria-label="Count partial thousands"
                      checked={countPartialThousands}
                      onChange={(e) => setCountPartialThousands(e.target.checked)}
                      className="accent-cyan-400 w-4 h-4 cursor-pointer"
                    />
                  </div>
                </>
              )}
            </div>

            {/* 2. How views are counted */}
            <div className="space-y-2.5 pt-2 border-t border-white/10">
              <label className="text-xs font-medium text-slate-200">How views are counted</label>
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
                {(
                  [
                    {
                      id: "EXACT" as const,
                      title: "Exact",
                      desc: "Every view at or above reel minimum counts 1:1.",
                    },
                    {
                      id: "STEP" as const,
                      title: "Step",
                      desc: "Round each reel down to whole multiples of step size.",
                    },
                    {
                      id: "TIERS" as const,
                      title: "Custom tiers",
                      desc: "Map view thresholds to fixed counted amounts.",
                    },
                  ] as const
                ).map((opt) => (
                  <button
                    key={opt.id}
                    type="button"
                    onClick={() => setViewCountingMode(opt.id)}
                    className={`p-2.5 rounded-2xl text-left border transition-all ${
                      viewCountingMode === opt.id
                        ? "bg-cyan-400/15 border-cyan-400/50 text-white"
                        : "bg-white/[0.03] border-white/10 text-slate-300 hover:bg-white/[0.06]"
                    }`}
                  >
                    <div className="text-xs font-semibold">{opt.title}</div>
                    <div className="text-[11px] text-slate-400 mt-0.5 leading-snug">{opt.desc}</div>
                  </button>
                ))}
              </div>

              {viewCountingMode === "STEP" && (
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 pt-1">
                  <div>
                    <label className="text-xs text-slate-300">Step size (views) *</label>
                    <input
                      type="number"
                      min={1}
                      required
                      value={viewStep}
                      onChange={(e) => setViewStep(e.target.value)}
                      className="glass-input w-full mt-1 px-3 py-2 text-xs text-white tabular-nums"
                    />
                  </div>
                  <div className="text-[11px] text-slate-400 flex items-center">
                    Example: min {Number(minViewsPerReel) || 0}, step {Number(viewStep) || 500} → 750 views counts{" "}
                    {previewCountedViews(750, Number(minViewsPerReel) || 0, "STEP", Number(viewStep) || 500, viewTiers).toLocaleString()}.
                  </div>
                </div>
              )}

              {viewCountingMode === "TIERS" && (
                <div className="space-y-2 p-3 rounded-2xl bg-white/[0.03] border border-white/10">
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-medium text-slate-200">Threshold tiers</span>
                    <button
                      type="button"
                      onClick={() => {
                        const last = viewTiers[viewTiers.length - 1] ?? { from_views: 0, counted_views: 0 };
                        const nextFrom = last.from_views > 0 ? last.from_views * 2 : 500;
                        setViewTiers([...viewTiers, { from_views: nextFrom, counted_views: nextFrom }]);
                      }}
                      className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-[11px] bg-cyan-400/15 text-cyan-200 border border-cyan-400/35 hover:bg-cyan-400/25"
                    >
                      <Plus className="w-3 h-3" /> Add row
                    </button>
                  </div>
                  <div className="space-y-1.5">
                    <div className="grid grid-cols-12 gap-2 text-[10px] text-slate-400 px-1">
                      <div className="col-span-5">From views (≥)</div>
                      <div className="col-span-5">Counted views</div>
                      <div className="col-span-2 text-right">Remove</div>
                    </div>
                    {viewTiers.map((row, idx) => (
                      <div key={idx} className="grid grid-cols-12 gap-2 items-center">
                        <input
                          type="number"
                          min={0}
                          value={row.from_views}
                          onChange={(e) => {
                            const next = [...viewTiers];
                            next[idx] = { ...row, from_views: Math.max(0, Math.floor(Number(e.target.value) || 0)) };
                            setViewTiers(next);
                          }}
                          className="col-span-5 glass-input px-2.5 py-1.5 text-xs text-white tabular-nums"
                        />
                        <input
                          type="number"
                          min={0}
                          value={row.counted_views}
                          onChange={(e) => {
                            const next = [...viewTiers];
                            next[idx] = { ...row, counted_views: Math.max(0, Math.floor(Number(e.target.value) || 0)) };
                            setViewTiers(next);
                          }}
                          className="col-span-5 glass-input px-2.5 py-1.5 text-xs text-white tabular-nums"
                        />
                        <div className="col-span-2 text-right">
                          <button
                            type="button"
                            disabled={viewTiers.length <= 1}
                            onClick={() => setViewTiers(viewTiers.filter((_, i) => i !== idx))}
                            className="p-1.5 rounded-lg text-slate-400 hover:text-rose-300 hover:bg-rose-500/15 disabled:opacity-30"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </button>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>

            {/* Live Preview Card */}
            <div className="p-4 rounded-2xl bg-cyan-400/[0.06] border border-cyan-400/25 space-y-2.5">
              <div className="flex items-center justify-between text-xs">
                <span className="font-semibold text-cyan-200">Live Payout Preview</span>
                <span className="text-[11px] text-slate-400 tabular-nums">
                  {livePreview.hasRealData
                    ? `Current views: ${livePreview.basisRaw.toLocaleString()} · Owed now: ${formatMoney2(livePreview.owed, currency)}`
                    : `Sample 15,000 views @ ${livePreview.rate.toFixed(2)} CPM = ${formatMoney2(livePreview.owed, currency)}`}
                </span>
              </div>
              <p className="text-xs text-slate-200 tabular-nums">
                {livePreview.hasRealData
                  ? `Raw views ${livePreview.basisRaw.toLocaleString()}, counted views ${livePreview.basisCounted.toLocaleString()}, owed ${formatMoney2(livePreview.owed, currency)} (vs ${formatMoney2(livePreview.exactOwed, currency)} exact).`
                  : `At ${livePreview.basisCounted.toLocaleString()} counted views and a ${livePreview.rate.toFixed(2)} CPM, you would owe ${formatMoney2(livePreview.owed, currency)}.`}
              </p>
              <div className="grid grid-cols-3 sm:grid-cols-6 gap-1.5 pt-1 text-[11px] tabular-nums">
                {livePreview.sampleRows.map((s) => (
                  <div key={s.raw} className="px-2 py-1 rounded-lg bg-white/[0.04] border border-white/10 text-center">
                    <div className="text-slate-400">{s.raw.toLocaleString()}</div>
                    <div className="font-semibold text-cyan-300">→ {s.counted.toLocaleString()}</div>
                  </div>
                ))}
              </div>
            </div>

            {/* Schedule & Count Mode */}
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
              <div>
                <label className="text-xs text-slate-300">Count Mode</label>
                <select
                  value={countMode}
                  onChange={(e) => setCountMode(e.target.value as "POSTED" | "SINCE_SUBMISSION")}
                  className="glass-input w-full mt-1 px-2.5 py-2 text-xs text-white"
                >
                  <option value="POSTED" className="bg-slate-900">POSTED</option>
                  <option value="SINCE_SUBMISSION" className="bg-slate-900">SINCE_SUBMISSION</option>
                </select>
              </div>
              <div>
                <label className="text-xs text-slate-300">Status</label>
                <select
                  value={status}
                  onChange={(e) => setStatus(e.target.value as "active" | "paused" | "completed")}
                  className="glass-input w-full mt-1 px-2.5 py-2 text-xs text-white"
                >
                  <option value="active" className="bg-slate-900">Active</option>
                  <option value="paused" className="bg-slate-900">Paused</option>
                  <option value="completed" className="bg-slate-900">Completed</option>
                </select>
              </div>
              <div>
                <label className="text-xs text-slate-300">Start Date</label>
                <input
                  type="date"
                  required
                  value={startDate}
                  onChange={(e) => setStartDate(e.target.value)}
                  className="glass-input w-full mt-1 px-2.5 py-2 text-xs text-white"
                />
              </div>
              <div>
                <label className="text-xs text-slate-300">End Date (opt.)</label>
                <input
                  type="date"
                  value={endDate}
                  onChange={(e) => setEndDate(e.target.value)}
                  className="glass-input w-full mt-1 px-2.5 py-2 text-xs text-white"
                />
              </div>
            </div>

            {formError && (
              <div className="px-3 py-2 rounded-xl bg-rose-500/15 border border-rose-400/35 text-xs text-rose-200 flex items-center gap-2">
                <AlertTriangle className="w-4 h-4 shrink-0" />
                <span>{formError}</span>
              </div>
            )}

            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setModalOpen(false)}
                className="px-4 py-2 rounded-xl text-xs bg-white/5 text-slate-300"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={submitting}
                className="px-4 py-2 rounded-xl text-xs font-semibold bg-cyan-400/20 hover:bg-cyan-400/30 disabled:opacity-50 text-cyan-100 border border-cyan-400/40"
              >
                {submitting ? "Checking..." : editingId === null ? "Create Campaign" : "Review & Save Changes"}
              </button>
            </div>
          </form>
        </div>
      </div>
    );
  };

  const renderConfirmDialog = () => {
    if (!confirmPreview) return null;
    const diffPrefix = confirmPreview.difference > 0 ? "+" : "";
    return (
      <div className="fixed inset-0 z-[60] flex items-center justify-center bg-black/75 backdrop-blur-sm p-4">
        <div className="glass-panel w-full max-w-lg p-6 space-y-4 border-amber-400/35">
          <div className="flex items-start gap-3">
            <AlertTriangle className="w-5 h-5 text-amber-300 shrink-0 mt-0.5" />
            <div>
              <h3 className="text-base font-semibold text-white">Confirm Payout Recalculation</h3>
              <p className="text-xs text-slate-300 mt-1 tabular-nums">
                Window: {confirmPreview.window_label}. Changing these settings recalculates payouts from snapshots:
              </p>
            </div>
          </div>

          <div className="p-3.5 rounded-2xl bg-white/[0.04] border border-white/10 text-xs space-y-1 tabular-nums">
            <div className="flex justify-between">
              <span className="text-slate-400">Owed now:</span>
              <span className="text-slate-200 font-medium">{formatMoney2(confirmPreview.before_owed, confirmPreview.currency)}</span>
            </div>
            <div className="flex justify-between">
              <span className="text-slate-400">After this change:</span>
              <span className="text-white font-semibold">{formatMoney2(confirmPreview.after_owed, confirmPreview.currency)}</span>
            </div>
            <div className="flex justify-between pt-1 border-t border-white/10">
              <span className="text-slate-400">Difference:</span>
              <span
                className={`font-semibold ${
                  confirmPreview.difference > 0
                    ? "text-emerald-300"
                    : confirmPreview.difference < 0
                      ? "text-amber-300"
                      : "text-slate-300"
                }`}
              >
                {diffPrefix}
                {formatMoney2(confirmPreview.difference, confirmPreview.currency)}
              </span>
            </div>
          </div>

          {confirmPreview.clipper_diffs.length > 0 && (
            <div className="max-h-48 overflow-y-auto rounded-2xl border border-white/10">
              <table className="w-full text-left text-xs tabular-nums">
                <thead className="bg-white/[0.04] text-slate-400 border-b border-white/10">
                  <tr>
                    <th className="py-2 px-3">Clipper</th>
                    <th className="py-2 px-3 text-right">Now</th>
                    <th className="py-2 px-3 text-right">After</th>
                    <th className="py-2 px-3 text-right">Diff</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-white/5">
                  {confirmPreview.clipper_diffs.map((d) => (
                    <tr key={d.clipper_name}>
                      <td className="py-1.5 px-3 text-white">{d.clipper_name}</td>
                      <td className="py-1.5 px-3 text-right text-slate-300">{d.before_payout.toFixed(2)}</td>
                      <td className="py-1.5 px-3 text-right text-white font-medium">{d.after_payout.toFixed(2)}</td>
                      <td className={`py-1.5 px-3 text-right ${d.difference > 0 ? "text-emerald-300" : d.difference < 0 ? "text-amber-300" : "text-slate-400"}`}>
                        {d.difference > 0 ? "+" : ""}
                        {d.difference.toFixed(2)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          <div className="flex justify-end gap-2 pt-1">
            <button
              type="button"
              onClick={() => setConfirmPreview(null)}
              className="px-4 py-2 rounded-xl text-xs bg-white/5 text-slate-300 hover:bg-white/10"
            >
              Cancel
            </button>
            <button
              type="button"
              disabled={submitting}
              onClick={() => void commitSave()}
              className="px-4 py-2 rounded-xl text-xs font-semibold bg-amber-500/25 hover:bg-amber-500/35 text-amber-100 border border-amber-400/45"
            >
              {submitting ? "Saving..." : "Save and recalculate"}
            </button>
          </div>
        </div>
      </div>
    );
  };

  if (selectedId !== null && detail) {
    const camp = detail.campaign;
    const summary = detail.payout_summary;
    const minTot = summary.min_total_views;
    const minProgressPct =
      minTot && minTot > 0 ? Math.min(100, Math.round((summary.total_counted_views / minTot) * 100)) : 100;
    const budgetCapVal = summary.budget_cap;
    const budgetUsedPct =
      budgetCapVal && budgetCapVal > 0 ? Math.min(100, Math.round((summary.total_owed / budgetCapVal) * 100)) : 0;

    return (
      <div className="space-y-5 pb-12">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-3">
            <button
              type="button"
              onClick={() => setSelectedId(null)}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs bg-white/5 hover:bg-white/10 text-slate-200 border border-white/10"
            >
              <ArrowLeft className="w-3.5 h-3.5" />
              All Campaigns
            </button>
            <TimeRangeBar value={detailRangeExpr} onChange={setDetailRangeExpr} campaignId={selectedId} />
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => {
                const match = campaigns.find((c) => c.id === camp.id);
                if (match) openEdit(match);
              }}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs bg-white/5 hover:bg-white/10 text-slate-200 border border-white/10"
            >
              <Pencil className="w-3.5 h-3.5" />
              Edit Rules
            </button>
            <label className="flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-white/[0.05] border border-white/10 text-xs text-slate-300 cursor-pointer">
              <input
                type="checkbox"
                checked={verifiedOnly}
                onChange={(e) => setVerifiedOnly(e.target.checked)}
                className="accent-cyan-400"
              />
              <span>Verified only payouts</span>
            </label>
          </div>
        </div>

        {/* Top Campaign Payout & Formula Card */}
        <div className="glass-panel p-5 space-y-4">
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div className="space-y-1.5">
              <div className="flex flex-wrap items-center gap-2">
                <h2 className="text-lg font-semibold text-white">{camp.name}</h2>
                <span className="px-2 py-0.5 rounded-full text-[10px] font-medium bg-cyan-400/15 text-cyan-200 border border-cyan-400/35">
                  {camp.payout_mode === "CAMPAIGN_TOTAL" ? "Total views" : "Per reel"}
                </span>
                <span className="px-2 py-0.5 rounded-full text-[10px] bg-white/10 text-slate-200">
                  {countingBadgeText(camp.view_counting_mode, camp.view_step)}
                </span>
                {summary.budget_cap_reached && (
                  <span className="px-2 py-0.5 rounded-full text-[10px] font-semibold bg-amber-500/20 text-amber-200 border border-amber-400/40">
                    Budget cap reached
                  </span>
                )}
              </div>
              <p className="text-xs text-slate-300 tabular-nums">{summary.formula_text}</p>
              <p className="text-[11px] text-slate-400 tabular-nums">
                {camp.currency} {camp.cpm_rate}/1K · Min {camp.min_views_for_payout.toLocaleString()} views/reel · Window:{" "}
                {summary.window_label}
                {summary.uses_custom_rates ? " · Custom clipper rates active (campaign total = sum of clipper shares)" : ""}
              </p>
            </div>
            <div className="text-right tabular-nums">
              <div className="text-xs text-slate-400">Campaign Payout Owed</div>
              <div className="text-2xl font-semibold text-emerald-300">
                {formatMoney2(summary.total_owed, camp.currency)}
              </div>
              <div className="text-[11px] text-slate-400">
                Raw {summary.total_raw_views.toLocaleString()} · Counted {summary.total_counted_views.toLocaleString()}
              </div>
            </div>
          </div>

          {/* Progress bars for min_total_views and budget_cap in CAMPAIGN_TOTAL mode */}
          {camp.payout_mode === "CAMPAIGN_TOTAL" && (minTot !== null || budgetCapVal !== null) && (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4 pt-3 border-t border-white/10">
              {minTot !== null && (
                <div className="space-y-1.5 text-xs tabular-nums">
                  <div className="flex justify-between">
                    <span className="text-slate-400">Minimum total views unlock</span>
                    <span className={summary.min_total_reached ? "text-emerald-300 font-medium" : "text-amber-300 font-medium"}>
                      {summary.min_total_reached
                        ? `${summary.total_counted_views.toLocaleString()} / ${minTot.toLocaleString()} unlocked`
                        : `${summary.views_left_to_unlock.toLocaleString()} views left to unlock`}
                    </span>
                  </div>
                  <div className="h-2 rounded-full bg-white/10 overflow-hidden">
                    <div
                      className={`h-full rounded-full ${summary.min_total_reached ? "bg-emerald-400" : "bg-amber-400"}`}
                      style={{ width: `${minProgressPct}%` }}
                    />
                  </div>
                </div>
              )}

              {budgetCapVal !== null && (
                <div className="space-y-1.5 text-xs tabular-nums">
                  <div className="flex justify-between">
                    <span className="text-slate-400">Budget used vs cap</span>
                    <span className={summary.budget_cap_reached ? "text-amber-300 font-medium" : "text-cyan-300 font-medium"}>
                      {formatMoney2(summary.total_owed, camp.currency)} / {formatMoney2(budgetCapVal, camp.currency)}
                    </span>
                  </div>
                  <div className="h-2 rounded-full bg-white/10 overflow-hidden">
                    <div
                      className={`h-full rounded-full ${summary.budget_cap_reached ? "bg-amber-400" : "bg-cyan-400"}`}
                      style={{ width: `${budgetUsedPct}%` }}
                    />
                  </div>
                </div>
              )}
            </div>
          )}
        </div>

        {/* Scoped Chart */}
        <div className="glass-panel p-5">
          <h3 className="text-sm font-semibold text-white mb-3">Daily Raw Views Gained</h3>
          <div className="h-52">
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={detail.dashboard.daily_series}>
                <defs>
                  <linearGradient id="campGrad" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="5%" stopColor="#22D3EE" stopOpacity={0.45} />
                    <stop offset="95%" stopColor="#22D3EE" stopOpacity={0.02} />
                  </linearGradient>
                </defs>
                <XAxis dataKey="label" axisLine={false} tickLine={false} tick={{ fill: "#94A3B8", fontSize: 11 }} />
                <YAxis axisLine={false} tickLine={false} width={48} tick={{ fill: "#94A3B8", fontSize: 11 }} />
                <Tooltip
                  contentStyle={{
                    background: "rgba(10,16,34,0.92)",
                    border: "1px solid rgba(255,255,255,0.16)",
                    borderRadius: "12px",
                    fontSize: "12px",
                  }}
                />
                <Area type="monotone" dataKey="gained_views" stroke="#22D3EE" fill="url(#campGrad)" strokeWidth={2} />
              </AreaChart>
            </ResponsiveContainer>
          </div>
        </div>

        {/* Payout Table */}
        <div className="glass-panel p-5 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-sm font-semibold text-white">Payout Report by Clipper</h3>
              <p className="text-xs text-slate-400">{summary.formula_text}</p>
            </div>
            <div className="flex items-center gap-2">
              {camp.settings_history && camp.settings_history.length > 0 && (
                <button
                  type="button"
                  onClick={() => setShowHistory((s) => !s)}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs bg-white/5 hover:bg-white/10 text-slate-300 border border-white/10"
                >
                  <History className="w-3.5 h-3.5" />
                  Audit Log ({camp.settings_history.length})
                </button>
              )}
              <button
                type="button"
                onClick={exportPayoutsCsv}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs bg-white/5 hover:bg-white/10 text-slate-200 border border-white/10"
              >
                <Download className="w-3.5 h-3.5" />
                Export Payout CSV
              </button>
            </div>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="text-slate-400 border-b border-white/10">
                <tr>
                  <th className="py-2 pr-3">Clipper</th>
                  <th className="py-2 pr-3 text-right">Rate</th>
                  <th className="py-2 pr-3 text-right">Reels</th>
                  <th className="py-2 pr-3 text-right">Excluded</th>
                  <th className="py-2 pr-3 text-right">Raw Views</th>
                  <th
                    className="py-2 pr-3 text-right"
                    title={`Counted using ${countingBadgeText(camp.view_counting_mode, camp.view_step)} (min ${camp.min_views_for_payout})`}
                  >
                    <span className="inline-flex items-center gap-1 justify-end">
                      Counted Views
                      <Info className="w-3 h-3 text-slate-500" />
                    </span>
                  </th>
                  <th className="py-2 pr-3 text-right">Share %</th>
                  <th className="py-2 text-right">Payout Owed</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-white/5 tabular-nums">
                {payoutRows.map((row) => (
                  <tr key={`${row.campaign_id}-${row.clipper_id ?? "unassigned"}`}>
                    <td className="py-2.5 pr-3 font-medium text-white">
                      {row.clipper_name}
                      {row.uses_custom_rate && (
                        <span className="ml-1.5 px-1.5 py-0.2 rounded-full text-[9px] bg-cyan-400/15 text-cyan-200 border border-cyan-400/30">
                          Custom
                        </span>
                      )}
                    </td>
                    <td className="py-2.5 pr-3 text-right text-slate-300">{row.cpm_rate.toFixed(2)}</td>
                    <td className="py-2.5 pr-3 text-right text-slate-300">{row.reel_count}</td>
                    <td className="py-2.5 pr-3 text-right text-amber-300">{row.excluded_reels}</td>
                    <td className="py-2.5 pr-3 text-right text-cyan-300">+{row.gained_views.toLocaleString()}</td>
                    <td className="py-2.5 pr-3 text-right text-white font-medium">{row.counted_views.toLocaleString()}</td>
                    <td className="py-2.5 pr-3 text-right text-slate-300">{row.share_percent.toFixed(1)}%</td>
                    <td className="py-2.5 text-right font-semibold text-emerald-300">
                      {formatMoney2(row.payout, row.currency)}
                    </td>
                  </tr>
                ))}
              </tbody>
              <tfoot className="border-t border-white/15 bg-white/[0.03] font-semibold tabular-nums">
                <tr>
                  <td className="py-2.5 pr-3 text-white">Total</td>
                  <td className="py-2.5 pr-3 text-right text-slate-400">—</td>
                  <td className="py-2.5 pr-3 text-right text-white">{payoutRows.reduce((s, r) => s + r.reel_count, 0)}</td>
                  <td className="py-2.5 pr-3 text-right text-amber-300">{payoutRows.reduce((s, r) => s + r.excluded_reels, 0)}</td>
                  <td className="py-2.5 pr-3 text-right text-cyan-300">+{summary.total_raw_views.toLocaleString()}</td>
                  <td className="py-2.5 pr-3 text-right text-white">{summary.total_counted_views.toLocaleString()}</td>
                  <td className="py-2.5 pr-3 text-right text-slate-300">{summary.total_counted_views > 0 ? "100.0%" : "0.0%"}</td>
                  <td className="py-2.5 text-right text-emerald-300">{formatMoney2(summary.total_owed, camp.currency)}</td>
                </tr>
              </tfoot>
            </table>
          </div>

          {showHistory && camp.settings_history && camp.settings_history.length > 0 && (
            <div className="pt-3 border-t border-white/10 space-y-2">
              <h4 className="text-xs font-semibold text-slate-200">Settings Audit History</h4>
              <div className="space-y-1.5 max-h-48 overflow-y-auto text-[11px] tabular-nums">
                {camp.settings_history.map((h) => (
                  <div key={h.id} className="p-2.5 rounded-xl bg-white/[0.03] border border-white/10 flex flex-wrap justify-between gap-2">
                    <span className="text-slate-400">
                      {h.changed_at ? new Date(h.changed_at).toLocaleString() : ""}
                    </span>
                    <span className="text-slate-200">
                      CPM {String(h.old_values.cpm_rate)} → {String(h.new_values.cpm_rate)} · Mode{" "}
                      {String(h.old_values.payout_mode)} → {String(h.new_values.payout_mode)} · Counting{" "}
                      {String(h.old_values.view_counting_mode)} → {String(h.new_values.view_counting_mode)}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>

        {renderModal()}
        {renderConfirmDialog()}
      </div>
    );
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <TimeRangeBar value={rangeExpr} onChange={onChangeRange} />
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={exportCampaignsCsv}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs bg-white/5 hover:bg-white/10 text-slate-200 border border-white/10"
          >
            <Download className="w-3.5 h-3.5" />
            Export CSV
          </button>
          <button
            type="button"
            onClick={openCreate}
            className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl text-xs font-semibold bg-cyan-400/20 hover:bg-cyan-400/30 text-cyan-100 border border-cyan-400/40"
          >
            <Plus className="w-3.5 h-3.5" />
            New Campaign
          </button>
        </div>
      </div>

      {loading && campaigns.length === 0 ? (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div className="h-40 glass-panel animate-pulse" />
          <div className="h-40 glass-panel animate-pulse" />
        </div>
      ) : campaigns.length === 0 ? (
        <div className="glass-panel p-10 text-center space-y-3">
          <FolderKanban className="w-8 h-8 text-slate-500 mx-auto" />
          <h3 className="text-sm font-semibold text-white">No Campaigns Yet</h3>
          <p className="text-xs text-slate-400">
            Create a campaign with your CPM rate, payout mode, and view counting rule to start tracking Reels.
          </p>
          <button
            type="button"
            onClick={openCreate}
            className="px-4 py-2 rounded-xl text-xs font-medium bg-cyan-400/20 text-cyan-200 border border-cyan-400/40"
          >
            Create First Campaign
          </button>
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {campaigns.map((c) => (
            <div
              key={c.id}
              onClick={() => openCampaignDetail(c)}
              className="glass-panel glass-panel-interactive p-5 cursor-pointer space-y-4"
            >
              <div className="flex items-start justify-between gap-2">
                <div className="space-y-1">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <h3 className="text-sm font-semibold text-white">{c.name}</h3>
                    <span className="px-2 py-0.5 rounded-full text-[10px] bg-white/10 text-slate-200 capitalize">
                      {c.status}
                    </span>
                    <span className="px-2 py-0.5 rounded-full text-[10px] font-medium bg-cyan-400/15 text-cyan-200 border border-cyan-400/30">
                      {c.payout_mode === "CAMPAIGN_TOTAL" ? "Total views" : "Per reel"}
                    </span>
                    <span className="px-2 py-0.5 rounded-full text-[10px] bg-white/[0.07] text-slate-300 border border-white/10">
                      {countingBadgeText(c.view_counting_mode, c.view_step)}
                    </span>
                  </div>
                  <p className="text-xs text-slate-400 tabular-nums">
                    {c.currency} {c.cpm_rate.toFixed(2)}/1K · Min {c.min_views_for_payout.toLocaleString()}/reel · {c.count_mode}
                  </p>
                </div>
                <div className="flex items-center gap-1" onClick={(e) => e.stopPropagation()}>
                  <button
                    type="button"
                    onClick={() => openEdit(c)}
                    className="p-1.5 rounded-lg hover:bg-white/10 text-slate-400 hover:text-white"
                  >
                    <Pencil className="w-3.5 h-3.5" />
                  </button>
                  <button
                    type="button"
                    onClick={() => void api.deleteCampaign(c.id).then(loadList)}
                    className="p-1.5 rounded-lg hover:bg-rose-500/20 text-slate-400 hover:text-rose-300"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>

              <div className="grid grid-cols-3 gap-2 pt-3 border-t border-white/10 text-xs tabular-nums">
                <div>
                  <div className="text-[10px] text-slate-400">Reels</div>
                  <div className="font-semibold text-white">{c.reel_count}</div>
                </div>
                <div>
                  <div className="text-[10px] text-slate-400">Raw / Counted</div>
                  <div className="font-semibold text-cyan-300">
                    +{c.gained_views.toLocaleString()} / {(c.counted_views ?? c.gained_views).toLocaleString()}
                  </div>
                </div>
                <div>
                  <div className="text-[10px] text-slate-400">Total Payout</div>
                  <div className="font-semibold text-emerald-300">
                    {formatMoney2(c.total_payout, c.currency)}
                  </div>
                </div>
              </div>
            </div>
          ))}
        </div>
      )}

      {renderModal()}
      {renderConfirmDialog()}
    </div>
  );
}
