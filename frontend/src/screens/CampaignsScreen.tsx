import { useCallback, useEffect, useState } from "react";
import {
  Area,
  AreaChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  ArrowLeft,
  Download,
  FolderKanban,
  Pencil,
  Plus,
  Trash2,
} from "lucide-react";
import { api, downloadTextAsCsv } from "../api/client";
import { TimeRangeBar } from "../components/TimeRangeBar";
import type {
  CampaignDetailResponse,
  CampaignItem,
  PayoutRow,
} from "../types";

interface CampaignsScreenProps {
  rangeExpr: string;
  onChangeRange: (expr: string) => void;
}

export function CampaignsScreen({ rangeExpr, onChangeRange }: CampaignsScreenProps) {
  const [campaigns, setCampaigns] = useState<CampaignItem[]>([]);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [detail, setDetail] = useState<CampaignDetailResponse | null>(null);
  const [payoutRows, setPayoutRows] = useState<PayoutRow[]>([]);
  const [verifiedOnly, setVerifiedOnly] = useState(false);
  const [loading, setLoading] = useState(true);

  // Modal state
  const [modalOpen, setModalOpen] = useState(false);
  const [editingId, setEditingId] = useState<number | null>(null);
  const [name, setName] = useState("");
  const [cpmRate, setCpmRate] = useState("2.0");
  const [minViews, setMinViews] = useState("1000");
  const [maxPayout, setMaxPayout] = useState("");
  const [countMode, setCountMode] = useState<"POSTED" | "SINCE_SUBMISSION">("POSTED");
  const [startDate, setStartDate] = useState(() => new Date().toISOString().slice(0, 10));
  const [endDate, setEndDate] = useState("");
  const [status, setStatus] = useState<"active" | "paused" | "completed">("active");
  const [currency, setCurrency] = useState("USD");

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
      api.getCampaign(selectedId, { range_expr: rangeExpr, verified_only: verifiedOnly }),
      api.payoutReport({ range_expr: rangeExpr, campaign_id: selectedId, verified_only: verifiedOnly }),
    ]);
    setDetail(d);
    setPayoutRows(p.rows);
  }, [selectedId, rangeExpr, verifiedOnly]);

  useEffect(() => {
    void loadList();
  }, [loadList]);

  useEffect(() => {
    if (selectedId !== null) void loadDetail();
  }, [selectedId, loadDetail]);

  const openCreate = () => {
    setEditingId(null);
    setName("");
    setCpmRate("2.0");
    setMinViews("1000");
    setMaxPayout("");
    setCountMode("POSTED");
    setStartDate(new Date().toISOString().slice(0, 10));
    setEndDate("");
    setStatus("active");
    setCurrency("USD");
    setModalOpen(true);
  };

  const openEdit = (c: CampaignItem) => {
    setEditingId(c.id);
    setName(c.name);
    setCpmRate(String(c.cpm_rate));
    setMinViews(String(c.min_views_for_payout));
    setMaxPayout(c.max_payout_per_reel !== null ? String(c.max_payout_per_reel) : "");
    setCountMode(c.count_mode);
    setStartDate(c.start_date.slice(0, 10));
    setEndDate(c.end_date ? c.end_date.slice(0, 10) : "");
    setStatus(c.status);
    setCurrency(c.currency);
    setModalOpen(true);
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    const maxVal = maxPayout.trim() ? Number(maxPayout) : null;
    const startIso = new Date(`${startDate}T00:00:00Z`).toISOString();
    const endIso = endDate.trim() ? new Date(`${endDate}T23:59:59Z`).toISOString() : null;

    if (editingId === null) {
      await api.createCampaign({
        name,
        cpm_rate: Number(cpmRate),
        min_views_for_payout: Math.floor(Number(minViews)),
        max_payout_per_reel: maxVal,
        count_mode: countMode,
        start_date: startIso,
        end_date: endIso,
        status,
        currency,
      });
    } else {
      await api.updateCampaign(editingId, {
        name,
        cpm_rate: Number(cpmRate),
        min_views_for_payout: Math.floor(Number(minViews)),
        max_payout_per_reel: maxVal,
        clear_max_payout: maxVal === null,
        count_mode: countMode,
        start_date: startIso,
        end_date: endIso,
        clear_end_date: endIso === null,
        status,
        currency,
      });
    }
    setModalOpen(false);
    await loadList();
    if (selectedId === editingId) await loadDetail();
  };

  const exportCampaignsCsv = () => {
    const header = ["Name", "Status", "Currency", "CPM", "Min Views", "Mode", "Reels", "Gained Views", "Payout"];
    const rows = campaigns.map((c) => [
      `"${c.name.replace(/"/g, '""')}"`,
      c.status,
      c.currency,
      c.cpm_rate,
      c.min_views_for_payout,
      c.count_mode,
      c.reel_count,
      c.gained_views,
      c.total_payout,
    ]);
    void downloadTextAsCsv(
      "cliptrack-campaigns.csv",
      [header.join(","), ...rows.map((r) => r.join(","))].join("\n")
    );
  };

  const exportPayoutsCsv = () => {
    const header = ["Campaign", "Clipper", "Currency", "CPM", "Reels", "Eligible", "Excluded", "Gained Views", "Verified Views", "Payout"];
    const rows = payoutRows.map((r) => [
      `"${r.campaign_name.replace(/"/g, '""')}"`,
      `"${r.clipper_name.replace(/"/g, '""')}"`,
      r.currency,
      r.cpm_rate,
      r.reel_count,
      r.eligible_reels,
      r.excluded_reels,
      r.gained_views,
      r.verified_views,
      r.payout,
    ]);
    void downloadTextAsCsv(
      "cliptrack-campaign-payouts.csv",
      [header.join(","), ...rows.map((r) => r.join(","))].join("\n")
    );
  };

  if (selectedId !== null && detail) {
    return (
      <div className="space-y-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={() => setSelectedId(null)}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs bg-white/5 hover:bg-white/10 text-slate-200 border border-white/10"
            >
              <ArrowLeft className="w-3.5 h-3.5" />
              All Campaigns
            </button>
            <TimeRangeBar value={rangeExpr} onChange={onChangeRange} campaignId={selectedId} />
          </div>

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

        <div className="glass-panel p-5 flex flex-wrap items-center justify-between gap-4">
          <div>
            <h2 className="text-lg font-semibold text-white">{detail.campaign.name}</h2>
            <p className="text-xs text-slate-400 mt-0.5 tabular-nums">
              {detail.campaign.currency} {detail.campaign.cpm_rate}/1K · Min{" "}
              {detail.campaign.min_views_for_payout.toLocaleString()} views · Mode:{" "}
              {detail.campaign.count_mode}
              {detail.campaign.max_payout_per_reel !== null
                ? ` · Cap ${detail.campaign.currency} ${detail.campaign.max_payout_per_reel}/reel`
                : ""}
            </p>
          </div>
          <div className="text-right tabular-nums">
            <div className="text-xs text-slate-400">Campaign Payout in Window</div>
            <div className="text-2xl font-semibold text-emerald-300">
              {detail.campaign.currency} {detail.dashboard.kpis.payout_owed.toLocaleString()}
            </div>
          </div>
        </div>

        {/* Scoped Chart */}
        <div className="glass-panel p-5">
          <h3 className="text-sm font-semibold text-white mb-3">Daily Views Gained</h3>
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
          <div className="flex items-center justify-between">
            <div>
              <h3 className="text-sm font-semibold text-white">Payout Report by Clipper</h3>
              <p className="text-xs text-slate-400">
                Formula: floor(gained_views / 1,000 × rate) with min threshold, reel cap, and ownership check
              </p>
            </div>
            <button
              type="button"
              onClick={exportPayoutsCsv}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs bg-white/5 hover:bg-white/10 text-slate-200 border border-white/10"
            >
              <Download className="w-3.5 h-3.5" />
              Export Payout CSV
            </button>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="text-slate-400 border-b border-white/10">
                <tr>
                  <th className="py-2 pr-3">Clipper</th>
                  <th className="py-2 pr-3 text-right">CPM</th>
                  <th className="py-2 pr-3 text-right">Reels</th>
                  <th className="py-2 pr-3 text-right">Excluded</th>
                  <th className="py-2 pr-3 text-right">Gained Views</th>
                  <th className="py-2 pr-3 text-right">Verified Views</th>
                  <th className="py-2 text-right">Payout Owed</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-white/5 tabular-nums">
                {payoutRows.map((row) => (
                  <tr key={`${row.campaign_id}-${row.clipper_id}`}>
                    <td className="py-2.5 pr-3 font-medium text-white">{row.clipper_name}</td>
                    <td className="py-2.5 pr-3 text-right text-slate-300">{row.cpm_rate}</td>
                    <td className="py-2.5 pr-3 text-right text-slate-300">{row.reel_count}</td>
                    <td className="py-2.5 pr-3 text-right text-amber-300">{row.excluded_reels}</td>
                    <td className="py-2.5 pr-3 text-right text-cyan-300">
                      +{row.gained_views.toLocaleString()}
                    </td>
                    <td className="py-2.5 pr-3 text-right text-emerald-300">
                      {row.verified_views.toLocaleString()}
                    </td>
                    <td className="py-2.5 text-right font-semibold text-emerald-300">
                      {row.currency} {row.payout.toLocaleString()}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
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
            Create a campaign with your CPM rate, payout thresholds, and counting mode to start tracking Reels.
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
              onClick={() => setSelectedId(c.id)}
              className="glass-panel glass-panel-interactive p-5 cursor-pointer space-y-4"
            >
              <div className="flex items-start justify-between gap-2">
                <div>
                  <div className="flex items-center gap-2">
                    <h3 className="text-sm font-semibold text-white">{c.name}</h3>
                    <span className="px-2 py-0.5 rounded-full text-[10px] bg-white/10 text-slate-200 capitalize">
                      {c.status}
                    </span>
                  </div>
                  <p className="text-xs text-slate-400 mt-0.5 tabular-nums">
                    {c.currency} {c.cpm_rate}/1K · Min {c.min_views_for_payout.toLocaleString()} · {c.count_mode}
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
                  <div className="text-[10px] text-slate-400">Gained Views</div>
                  <div className="font-semibold text-cyan-300">+{c.gained_views.toLocaleString()}</div>
                </div>
                <div>
                  <div className="text-[10px] text-slate-400">Total Payout</div>
                  <div className="font-semibold text-emerald-300">
                    {c.currency} {c.total_payout.toLocaleString()}
                  </div>
                </div>
              </div>
            </div>
          ))}
        </div>
      )}

      {modalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm p-4">
          <form onSubmit={(e) => void handleSave(e)} className="glass-panel w-full max-w-lg p-6 space-y-4">
            <h3 className="text-base font-semibold text-white">
              {editingId === null ? "Create Campaign" : "Edit Campaign"}
            </h3>
            <div className="grid grid-cols-2 gap-3">
              <div className="col-span-2">
                <label className="text-xs text-slate-300">Campaign Name *</label>
                <input
                  required
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  className="glass-input w-full mt-1 px-3 py-2 text-xs text-white"
                />
              </div>
              <div>
                <label className="text-xs text-slate-300">CPM Rate (per 1K views)</label>
                <input
                  type="number"
                  step="0.01"
                  min={0}
                  required
                  value={cpmRate}
                  onChange={(e) => setCpmRate(e.target.value)}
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
              <div>
                <label className="text-xs text-slate-300">Min Views for Payout</label>
                <input
                  type="number"
                  min={0}
                  required
                  value={minViews}
                  onChange={(e) => setMinViews(e.target.value)}
                  className="glass-input w-full mt-1 px-3 py-2 text-xs text-white"
                />
              </div>
              <div>
                <label className="text-xs text-slate-300">Max Payout / Reel (optional)</label>
                <input
                  type="number"
                  step="0.01"
                  min={0}
                  value={maxPayout}
                  onChange={(e) => setMaxPayout(e.target.value)}
                  className="glass-input w-full mt-1 px-3 py-2 text-xs text-white"
                />
              </div>
              <div>
                <label className="text-xs text-slate-300">Count Mode</label>
                <select
                  value={countMode}
                  onChange={(e) => setCountMode(e.target.value as "POSTED" | "SINCE_SUBMISSION")}
                  className="glass-input w-full mt-1 px-3 py-2 text-xs text-white"
                >
                  <option value="POSTED" className="bg-slate-900">POSTED (all views since post)</option>
                  <option value="SINCE_SUBMISSION" className="bg-slate-900">SINCE_SUBMISSION</option>
                </select>
              </div>
              <div>
                <label className="text-xs text-slate-300">Status</label>
                <select
                  value={status}
                  onChange={(e) => setStatus(e.target.value as "active" | "paused" | "completed")}
                  className="glass-input w-full mt-1 px-3 py-2 text-xs text-white"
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
                  className="glass-input w-full mt-1 px-3 py-2 text-xs text-white"
                />
              </div>
              <div>
                <label className="text-xs text-slate-300">End Date (optional)</label>
                <input
                  type="date"
                  value={endDate}
                  onChange={(e) => setEndDate(e.target.value)}
                  className="glass-input w-full mt-1 px-3 py-2 text-xs text-white"
                />
              </div>
            </div>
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
                className="px-4 py-2 rounded-xl text-xs font-semibold bg-cyan-400/20 text-cyan-100 border border-cyan-400/40"
              >
                Save Campaign
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}
