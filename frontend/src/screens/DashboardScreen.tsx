import { useCallback, useEffect, useState } from "react";
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  Cell,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  AlertTriangle,
  ArrowUpRight,
  Download,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import { api, downloadTextAsCsv } from "../api/client";
import { AnimatedNumber } from "../components/AnimatedNumber";
import { TimeRangeBar } from "../components/TimeRangeBar";
import type {
  CampaignItem,
  ClipperItem,
  DashboardResponse,
  HealthColor,
  NavTab,
} from "../types";

interface DashboardScreenProps {
  rangeExpr: string;
  onChangeRange: (expr: string) => void;
  onNavigate: (tab: NavTab, opts?: { needsManualOnly?: boolean }) => void;
}

const DONUT_COLORS = ["#22D3EE", "#38BDF8", "#818CF8", "#A78BFA", "#2DD4BF", "#F472B6"];

function healthDotClass(color: HealthColor | undefined): string {
  if (color === "green") return "bg-emerald-400 shadow-[0_0_8px_rgba(52,211,153,0.7)]";
  if (color === "yellow") return "bg-amber-400 shadow-[0_0_8px_rgba(251,191,36,0.7)]";
  return "bg-rose-400 shadow-[0_0_8px_rgba(251,113,133,0.7)]";
}

function formatCompact(n: number): string {
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(2)}M`;
  if (n >= 1_000) return `${(n / 1_000).toFixed(1)}K`;
  return Math.round(n).toLocaleString();
}

function formatMoney(n: number, currency: string): string {
  try {
    return new Intl.NumberFormat("en-US", {
      style: "currency",
      currency,
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    }).format(n);
  } catch {
    return `${currency} ${n.toFixed(2)}`;
  }
}

export function DashboardScreen({
  rangeExpr,
  onChangeRange,
  onNavigate,
}: DashboardScreenProps) {
  const [campaignId, setCampaignId] = useState<number | null>(null);
  const [clipperId, setClipperId] = useState<number | null>(null);
  const [verifiedOnly, setVerifiedOnly] = useState(false);
  const [cumulative, setCumulative] = useState(false);

  const [data, setData] = useState<DashboardResponse | null>(null);
  const [campaigns, setCampaigns] = useState<CampaignItem[]>([]);
  const [clippers, setClippers] = useState<ClipperItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [dash, campList, clipList] = await Promise.all([
        api.dashboard({
          range_expr: rangeExpr,
          campaign_id: campaignId,
          clipper_id: clipperId,
          verified_only: verifiedOnly,
        }),
        api.listCampaigns({ range_expr: rangeExpr }),
        api.listClippers({ range_expr: rangeExpr }),
      ]);
      setData(dash);
      setCampaigns(campList);
      setClippers(clipList);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load dashboard.");
    } finally {
      setLoading(false);
    }
  }, [rangeExpr, campaignId, clipperId, verifiedOnly]);

  useEffect(() => {
    void load();
  }, [load]);

  const exportSeriesCsv = () => {
    if (!data) return;
    const rows = [
      ["Date", "Gained Views", "Cumulative Views"],
      ...data.daily_series.map((d) => [d.date, String(d.gained_views), String(d.cumulative_views)]),
    ];
    void downloadTextAsCsv(
      `cliptrack-dashboard-${rangeExpr.replace(/\s+/g, "_")}.csv`,
      rows.map((r) => r.join(",")).join("\n")
    );
  };

  if (loading && !data) {
    return (
      <div className="space-y-5 animate-pulse">
        <div className="h-12 rounded-2xl bg-white/5" />
        <div className="grid grid-cols-2 lg:grid-cols-5 gap-4">
          {Array.from({ length: 5 }).map((_, i) => (
            <div key={i} className="h-28 glass-panel" />
          ))}
        </div>
        <div className="h-72 glass-panel" />
      </div>
    );
  }

  if (error) {
    return (
      <div className="glass-panel p-8 text-center space-y-3">
        <AlertTriangle className="w-8 h-8 text-rose-400 mx-auto" />
        <h3 className="text-base font-semibold">Could not load dashboard</h3>
        <p className="text-sm text-slate-400">{error}</p>
        <button
          type="button"
          onClick={() => void load()}
          className="px-4 py-2 rounded-xl text-xs font-medium bg-cyan-400/20 text-cyan-200 border border-cyan-400/40"
        >
          Retry
        </button>
      </div>
    );
  }

  if (!data) return null;

  const isEmpty = data.kpis.total_reels === 0;

  return (
    <div className="space-y-5">
      {/* Global Filter Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <TimeRangeBar value={rangeExpr} onChange={onChangeRange} campaignId={campaignId} />

        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label="Filter by campaign"
            value={campaignId ?? ""}
            onChange={(e) => setCampaignId(e.target.value ? Number(e.target.value) : null)}
            className="glass-input px-3 py-1.5 text-xs text-slate-200"
          >
            <option value="" className="bg-slate-900">All Campaigns</option>
            {campaigns.map((c) => (
              <option key={c.id} value={c.id} className="bg-slate-900">
                {c.name}
              </option>
            ))}
          </select>

          <select
            aria-label="Filter by clipper"
            value={clipperId ?? ""}
            onChange={(e) => setClipperId(e.target.value ? Number(e.target.value) : null)}
            className="glass-input px-3 py-1.5 text-xs text-slate-200"
          >
            <option value="" className="bg-slate-900">All Clippers</option>
            {clippers.map((cl) => (
              <option key={cl.id} value={cl.id} className="bg-slate-900">
                {cl.display_name}
              </option>
            ))}
          </select>

          <label className="flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-white/[0.05] border border-white/10 text-xs text-slate-300 cursor-pointer">
            <input
              type="checkbox"
              checked={verifiedOnly}
              onChange={(e) => setVerifiedOnly(e.target.checked)}
              className="accent-cyan-400 rounded"
            />
            <span>Verified only</span>
          </label>
        </div>
      </div>

      {/* Status & Trust Strip */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-xs text-slate-400">
            Window: <span className="text-slate-200 font-medium">{data.window.label}</span>{" "}
            <span className="text-slate-500">({data.window.timezone})</span>
          </span>

          {/* Data Trust Badge */}
          <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[11px] bg-white/[0.06] border border-white/10 text-slate-300 tabular-nums">
            <ShieldCheck className="w-3.5 h-3.5 text-cyan-300" />
            Trust: {data.data_trust.verified_pct}% Verified · {data.data_trust.scraped_pct}% Scraped ·{" "}
            {data.data_trust.manual_pct}% Manual
          </span>

          {data.needs_manual_count > 0 && (
            <button
              type="button"
              onClick={() => onNavigate("reels", { needsManualOnly: true })}
              className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[11px] font-medium bg-amber-400/15 text-amber-200 border border-amber-400/35 hover:bg-amber-400/25 transition-colors tabular-nums"
            >
              <AlertTriangle className="w-3 h-3" />
              Needs manual check ({data.needs_manual_count})
              <ArrowUpRight className="w-3 h-3" />
            </button>
          )}
        </div>

        {/* Provider Health Lights */}
        <div className="flex items-center gap-3 px-3 py-1 rounded-full bg-white/[0.05] border border-white/10 text-[11px] text-slate-300">
          {(["session", "ytdlp", "graph"] as const).map((key) => {
            const p = data.provider_health[key];
            return (
              <div
                key={key}
                title={p?.last_error ?? `${key}: ${p?.color ?? "green"}`}
                className="flex items-center gap-1.5"
              >
                <span className={`w-2 h-2 rounded-full ${healthDotClass(p?.color)}`} />
                <span className="capitalize">{key === "ytdlp" ? "yt-dlp" : key}</span>
              </div>
            );
          })}
        </div>
      </div>

      {isEmpty ? (
        <div className="glass-panel p-10 text-center space-y-4">
          <h3 className="text-lg font-semibold text-white">No Reels Tracked Yet</h3>
          <p className="text-sm text-slate-400 max-w-lg mx-auto">
            Start by creating a campaign and a clipper profile, or load sample data from Settings to explore all charts and payouts.
          </p>
          <div className="flex items-center justify-center gap-3 pt-2">
            <button
              type="button"
              onClick={() => onNavigate("campaigns")}
              className="px-4 py-2 rounded-xl text-xs font-medium bg-cyan-400/20 text-cyan-200 border border-cyan-400/40 hover:bg-cyan-400/30 transition-colors"
            >
              1. Create Campaign
            </button>
            <button
              type="button"
              onClick={() => onNavigate("reels")}
              className="px-4 py-2 rounded-xl text-xs font-medium bg-white/10 text-slate-200 border border-white/15 hover:bg-white/15 transition-colors"
            >
              2. Paste Reel Links
            </button>
            <button
              type="button"
              onClick={() => onNavigate("settings")}
              className="px-4 py-2 rounded-xl text-xs font-medium bg-white/5 text-slate-300 border border-white/10 hover:bg-white/10 transition-colors"
            >
              Open Settings
            </button>
          </div>
        </div>
      ) : (
        <>
          {/* 5 KPI Cards */}
          <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-5 gap-4">
            <div className="glass-panel glass-panel-interactive p-4">
              <div className="text-[11px] uppercase tracking-wider text-slate-400">Views in Range</div>
              <div className="mt-2 text-2xl font-semibold text-white">
                <AnimatedNumber value={data.kpis.total_views_in_range} formatter={formatCompact} />
              </div>
              <div className="mt-1 text-[11px] text-slate-400 tabular-nums">
                {data.kpis.total_current_views.toLocaleString()} lifetime total
              </div>
            </div>

            <div className="glass-panel glass-panel-interactive p-4">
              <div className="text-[11px] uppercase tracking-wider text-slate-400">Views Gained</div>
              <div className="mt-2 text-2xl font-semibold text-cyan-300">
                +<AnimatedNumber value={data.kpis.views_gained} formatter={formatCompact} />
              </div>
              <div className="mt-1 text-[11px] text-slate-400 tabular-nums">
                {data.kpis.views_gained.toLocaleString()} exact
              </div>
            </div>

            <div className="glass-panel glass-panel-interactive p-4">
              <div className="text-[11px] uppercase tracking-wider text-slate-400">Active Reels</div>
              <div className="mt-2 text-2xl font-semibold text-white">
                <AnimatedNumber value={data.kpis.active_reels} />
              </div>
              <div className="mt-1 text-[11px] text-slate-400 tabular-nums">
                of {data.kpis.total_reels} tracked reels
              </div>
            </div>

            <div className="glass-panel glass-panel-interactive p-4">
              <div className="text-[11px] uppercase tracking-wider text-slate-400">Payout Owed</div>
              <div className="mt-2 text-2xl font-semibold text-emerald-300">
                <AnimatedNumber
                  value={data.kpis.payout_owed}
                  formatter={(n) => formatMoney(n, data.currency)}
                />
              </div>
              <div className="mt-1 text-[11px] text-slate-400">
                {verifiedOnly ? "Verified snapshots only" : "Includes all active sources"}
              </div>
            </div>

            <div className="glass-panel glass-panel-interactive p-4">
              <div className="text-[11px] uppercase tracking-wider text-slate-400">Avg Views / Reel</div>
              <div className="mt-2 text-2xl font-semibold text-white">
                <AnimatedNumber value={data.kpis.avg_views_per_reel} formatter={formatCompact} />
              </div>
              <div className="mt-1 text-[11px] text-slate-400">In selected range</div>
            </div>
          </div>

          {/* Primary Area Chart + Auto Insights */}
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
            <div className="glass-panel p-5 lg:col-span-2 flex flex-col">
              <div className="flex items-center justify-between mb-4">
                <div>
                  <h3 className="text-sm font-semibold text-white">
                    {cumulative ? "Cumulative Views Over Range" : "Daily Gained Views"}
                  </h3>
                  <p className="text-xs text-slate-400">Snapshot-based monotonic growth curve</p>
                </div>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => setCumulative((c) => !c)}
                    className={`px-3 py-1 rounded-xl text-xs font-medium border transition-colors ${
                      cumulative
                        ? "bg-cyan-400/20 text-cyan-200 border-cyan-400/40"
                        : "bg-white/5 text-slate-300 border-white/10 hover:bg-white/10"
                    }`}
                  >
                    {cumulative ? "Cumulative" : "Daily"}
                  </button>
                  <button
                    type="button"
                    onClick={exportSeriesCsv}
                    title="Export chart data CSV"
                    className="p-1.5 rounded-xl bg-white/5 text-slate-300 border border-white/10 hover:bg-white/10"
                  >
                    <Download className="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>

              <div className="h-64 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <AreaChart data={data.daily_series} margin={{ top: 8, right: 12, left: 0, bottom: 0 }}>
                    <defs>
                      <linearGradient id="viewsAreaGrad" x1="0" y1="0" x2="0" y2="1">
                        <stop offset="5%" stopColor="#22D3EE" stopOpacity={0.45} />
                        <stop offset="95%" stopColor="#22D3EE" stopOpacity={0.02} />
                      </linearGradient>
                    </defs>
                    <XAxis
                      dataKey="label"
                      axisLine={false}
                      tickLine={false}
                      tick={{ fill: "#94A3B8", fontSize: 11 }}
                    />
                    <YAxis
                      axisLine={false}
                      tickLine={false}
                      tickFormatter={(v: number) => formatCompact(v)}
                      tick={{ fill: "#94A3B8", fontSize: 11 }}
                      width={48}
                    />
                    <Tooltip
                      contentStyle={{
                        background: "rgba(10, 16, 34, 0.88)",
                        backdropFilter: "blur(16px)",
                        border: "1px solid rgba(255,255,255,0.16)",
                        borderRadius: "14px",
                        fontSize: "12px",
                        color: "#F8FAFC",
                      }}
                      formatter={(val) => [Number(val ?? 0).toLocaleString(), cumulative ? "Cumulative" : "Gained"]}
                    />
                    <Area
                      type="monotone"
                      dataKey={cumulative ? "cumulative_views" : "gained_views"}
                      stroke="#22D3EE"
                      strokeWidth={2.2}
                      fillOpacity={1}
                      fill="url(#viewsAreaGrad)"
                      animationDuration={220}
                    />
                  </AreaChart>
                </ResponsiveContainer>
              </div>
            </div>

            {/* Auto Insights Panel */}
            <div className="glass-panel p-5 flex flex-col justify-between">
              <div>
                <div className="flex items-center gap-2 mb-3">
                  <Sparkles className="w-4 h-4 text-cyan-300" />
                  <h3 className="text-sm font-semibold text-white">Auto Insights</h3>
                </div>
                <ul className="space-y-3">
                  {data.insights.map((line, idx) => (
                    <li
                      key={idx}
                      className="p-3 rounded-2xl bg-white/[0.04] border border-white/10 text-xs text-slate-200 leading-relaxed"
                    >
                      {line}
                    </li>
                  ))}
                </ul>
              </div>
              <div className="pt-4 mt-4 border-t border-white/10 flex items-center justify-between text-[11px] text-slate-400">
                <span>All math uses local snapshots</span>
                <button
                  type="button"
                  onClick={() => onNavigate("campaigns")}
                  className="text-cyan-300 hover:underline"
                >
                  View Payouts →
                </button>
              </div>
            </div>
          </div>

          {/* Leaderboard Bar Chart + Donut View Share */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <div className="glass-panel p-5">
              <div className="flex items-center justify-between mb-3">
                <div>
                  <h3 className="text-sm font-semibold text-white">Clipper Leaderboard</h3>
                  <p className="text-xs text-slate-400">Views gained per clipper in window</p>
                </div>
              </div>
              <div className="h-56 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart
                    data={data.leaderboard.slice(0, 8)}
                    layout="vertical"
                    margin={{ top: 4, right: 16, left: 8, bottom: 0 }}
                  >
                    <XAxis
                      type="number"
                      axisLine={false}
                      tickLine={false}
                      tickFormatter={(v: number) => formatCompact(v)}
                      tick={{ fill: "#94A3B8", fontSize: 11 }}
                    />
                    <YAxis
                      type="category"
                      dataKey="display_name"
                      axisLine={false}
                      tickLine={false}
                      tick={{ fill: "#E2E8F0", fontSize: 11 }}
                      width={105}
                    />
                    <Tooltip
                      contentStyle={{
                        background: "rgba(10, 16, 34, 0.88)",
                        border: "1px solid rgba(255,255,255,0.16)",
                        borderRadius: "14px",
                        fontSize: "12px",
                        color: "#F8FAFC",
                      }}
                      formatter={(val) => [Number(val ?? 0).toLocaleString(), "Views Gained"]}
                    />
                    <Bar dataKey="gained_views" fill="#22D3EE" radius={[0, 8, 8, 0]} barSize={16} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>

            <div className="glass-panel p-5">
              <div className="flex items-center justify-between mb-3">
                <div>
                  <h3 className="text-sm font-semibold text-white">View Share by Clipper</h3>
                  <p className="text-xs text-slate-400">Distribution across active clippers</p>
                </div>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 items-center gap-4 h-56">
                <div className="h-52 w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <PieChart>
                      <Pie
                        data={data.leaderboard}
                        dataKey="gained_views"
                        nameKey="display_name"
                        innerRadius={50}
                        outerRadius={78}
                        paddingAngle={3}
                        stroke="none"
                      >
                        {data.leaderboard.map((entry, idx) => (
                          <Cell
                            key={entry.clipper_id}
                            fill={DONUT_COLORS[idx % DONUT_COLORS.length]}
                          />
                        ))}
                      </Pie>
                      <Tooltip
                        contentStyle={{
                          background: "rgba(10, 16, 34, 0.88)",
                          border: "1px solid rgba(255,255,255,0.16)",
                          borderRadius: "14px",
                          fontSize: "12px",
                          color: "#F8FAFC",
                        }}
                        formatter={(val) => [Number(val ?? 0).toLocaleString(), "Views"]}
                      />
                    </PieChart>
                  </ResponsiveContainer>
                </div>

                <div className="space-y-2 max-h-48 overflow-y-auto pr-1">
                  {data.leaderboard.map((entry, idx) => (
                    <div key={entry.clipper_id} className="flex items-center justify-between text-xs">
                      <div className="flex items-center gap-2 min-w-0">
                        <span
                          className="w-2.5 h-2.5 rounded-full shrink-0"
                          style={{ backgroundColor: DONUT_COLORS[idx % DONUT_COLORS.length] }}
                        />
                        <span className="truncate text-slate-200">{entry.display_name}</span>
                      </div>
                      <span className="tabular-nums text-slate-400 ml-2">
                        {formatCompact(entry.gained_views)}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
