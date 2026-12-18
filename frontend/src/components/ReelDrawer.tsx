import { useCallback, useEffect, useState } from "react";
import {
  Area,
  AreaChart,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  Copy,
  ExternalLink,
  GitCompare,
  PenLine,
  RefreshCw,
  Trash2,
  X,
} from "lucide-react";
import { api, desktopBridge } from "../api/client";
import { pushToast } from "./ToastHost";
import { canonicalReelUrl, copyTextReliably } from "../utils/clipboard";
import type { CrossCheckResponse, ReelDetailResponse } from "../types";

interface ReelDrawerProps {
  reelId: number | null;
  rangeExpr: string;
  onClose: () => void;
  onChanged: () => void;
}

export function ReelDrawer({ reelId, rangeExpr, onClose, onChanged }: ReelDrawerProps) {
  const [detail, setDetail] = useState<ReelDetailResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [busyAction, setBusyAction] = useState<string | null>(null);

  // Manual entry state
  const [manualViews, setManualViews] = useState("");
  const [manualLikes, setManualLikes] = useState("");
  const [manualComments, setManualComments] = useState("");
  const [manualTime, setManualTime] = useState(() => new Date().toISOString().slice(0, 16));

  // Cross-check state
  const [provA, setProvA] = useState<"session" | "ytdlp" | "graph">("session");
  const [provB, setProvB] = useState<"session" | "ytdlp" | "graph">("ytdlp");
  const [copiedLink, setCopiedLink] = useState(false);

  const handleCopyLink = async () => {
    if (!detail) return;
    const url = canonicalReelUrl(detail.shortcode);
    const res = await copyTextReliably(url);
    if (res.ok) {
      setCopiedLink(true);
      pushToast({ tone: "success", title: "Link copied", detail: url, durationMs: 2500 });
      window.setTimeout(() => setCopiedLink(false), 1500);
    }
  };

  useEffect(() => {
    if (reelId === null) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.stopPropagation();
        onClose();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [reelId, onClose]);
  const [crossResult, setCrossResult] = useState<CrossCheckResponse | null>(null);
  const [actionMsg, setActionMsg] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (reelId === null) return;
    setLoading(true);
    try {
      const res = await api.getReel(reelId, rangeExpr);
      setDetail(res);
    } catch (err) {
      setActionMsg(err instanceof Error ? err.message : "Failed to load reel.");
    } finally {
      setLoading(false);
    }
  }, [reelId, rangeExpr]);

  useEffect(() => {
    setCrossResult(null);
    setActionMsg(null);
    if (reelId !== null) {
      void load();
    } else {
      setDetail(null);
    }
  }, [reelId, load]);

  if (reelId === null) return null;

  const handleRefresh = async () => {
    setBusyAction("refresh");
    setActionMsg(null);
    try {
      const res = await api.refreshReel(reelId);
      setActionMsg(res.ok ? `Refreshed (${res.views?.toLocaleString() ?? 0} views).` : `${res.error_code}: ${res.error}`);
      await load();
      onChanged();
    } catch (err) {
      setActionMsg(err instanceof Error ? err.message : "Refresh failed.");
    } finally {
      setBusyAction(null);
    }
  };

  const handleManualSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const viewsNum = Number(manualViews);
    if (!Number.isFinite(viewsNum) || viewsNum < 0) {
      setActionMsg("Enter a valid non-negative view count.");
      return;
    }
    setBusyAction("manual");
    try {
      await api.addManualSnapshot(reelId, {
        views: Math.floor(viewsNum),
        likes: manualLikes ? Math.floor(Number(manualLikes)) : null,
        comments: manualComments ? Math.floor(Number(manualComments)) : null,
        captured_at: manualTime ? new Date(manualTime).toISOString() : null,
      });
      setManualViews("");
      setManualLikes("");
      setManualComments("");
      setActionMsg("Manual snapshot saved.");
      await load();
      onChanged();
    } catch (err) {
      setActionMsg(err instanceof Error ? err.message : "Manual save failed.");
    } finally {
      setBusyAction(null);
    }
  };

  const handleCrossCheck = async () => {
    setBusyAction("crosscheck");
    setActionMsg(null);
    try {
      const res = await api.crossCheckReel(reelId, provA, provB);
      setCrossResult(res);
      await load();
      onChanged();
    } catch (err) {
      setActionMsg(err instanceof Error ? err.message : "Cross-check failed.");
    } finally {
      setBusyAction(null);
    }
  };

  const handleApproveOwner = async () => {
    setBusyAction("approve");
    try {
      await api.approveReelOwner(reelId);
      await load();
      onChanged();
    } finally {
      setBusyAction(null);
    }
  };

  const handleResolveFlag = async (flagId: number) => {
    await api.resolveFlag(flagId);
    await load();
    onChanged();
  };

  const handleDelete = async () => {
    await api.deleteReel(reelId);
    onChanged();
    onClose();
  };

  return (
    <div className="fixed inset-0 z-40 flex justify-end bg-black/40">
      <div className="w-full min-[900px]:w-[clamp(420px,38vw,640px)] h-full overflow-y-auto ct-scroll-main bg-white dark:bg-[#1C1C1E] text-[#1D1D1F] dark:text-white border-l border-[#E0E0E0] dark:border-white/10 shadow-2xl p-6 space-y-5">
        <div className="flex items-start justify-between gap-4">
          <div>
            <div className="flex items-center gap-2">
              <h2 className="text-base font-semibold text-white">{detail?.shortcode ?? "Loading..."}</h2>
              {detail?.owner_username && (
                <span className="text-xs text-cyan-300">@{detail.owner_username}</span>
              )}
              {detail && (
                <span className="px-2 py-0.5 rounded-full text-[11px] bg-white/10 text-slate-200 capitalize">
                  {detail.status}
                </span>
              )}
            </div>
            {detail && (
              <p className="text-xs text-slate-400 mt-1">
                {detail.clipper_name} · {detail.campaign_name}
              </p>
            )}
            {detail && (
              <div className="flex items-center gap-1.5 mt-1.5 max-w-[260px]">
                <span
                  title={canonicalReelUrl(detail.shortcode)}
                  className="text-[11px] font-mono text-[#6E6E73] dark:text-slate-400 truncate"
                >
                  {canonicalReelUrl(detail.shortcode)}
                </span>
                <button
                  type="button"
                  onClick={() => void handleCopyLink()}
                  aria-label="Copy canonical reel URL"
                  title="Copy link"
                  className="p-1 rounded-md hover:bg-black/5 dark:hover:bg-white/10 text-[#6E6E73] dark:text-slate-400 hover:text-[#1D1D1F] dark:hover:text-white shrink-0"
                >
                  {copiedLink ? <Check className="w-3 h-3 text-emerald-400" /> : <Copy className="w-3 h-3" />}
                </button>
              </div>
            )}
          </div>

          <div className="flex items-center gap-2">
            {detail && (
              <>
                <button
                  type="button"
                  onClick={() => void handleCopyLink()}
                  aria-label="Copy link"
                  title="Copy clean canonical reel URL"
                  className="flex items-center justify-center gap-1.5 min-w-[92px] px-2.5 py-1.5 rounded-xl text-xs bg-black/5 dark:bg-white/10 text-[#1D1D1F] dark:text-slate-200 hover:bg-black/10 dark:hover:bg-white/15"
                >
                  {copiedLink ? <Check className="w-3.5 h-3.5 text-emerald-400 shrink-0" /> : <Copy className="w-3.5 h-3.5 shrink-0" />}
                  <span>{copiedLink ? "Copied" : "Copy link"}</span>
                </button>
                <button
                  type="button"
                  onClick={() => void desktopBridge.openExternal(canonicalReelUrl(detail.shortcode))}
                  aria-label="Open on Instagram"
                  className="flex items-center gap-1 px-2.5 py-1.5 rounded-xl text-xs bg-black/5 dark:bg-white/10 text-[#1D1D1F] dark:text-slate-200 hover:bg-black/10 dark:hover:bg-white/15"
                >
                  <ExternalLink className="w-3.5 h-3.5" />
                  Instagram
                </button>
              </>
            )}
            <button
              type="button"
              onClick={() => void handleRefresh()}
              disabled={busyAction === "refresh"}
              className="ct-press flex items-center gap-1 px-3 py-1.5 rounded-full text-xs font-medium bg-[#0066cc] hover:bg-[#0071e3] text-white"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${busyAction === "refresh" ? "animate-spin" : ""}`} />
              Refresh
            </button>
            <button
              type="button"
              onClick={onClose}
              className="p-1.5 rounded-xl text-slate-400 hover:text-white hover:bg-white/10"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>

        {actionMsg && (
          <div className="px-3 py-2 rounded-xl bg-cyan-400/10 border border-cyan-400/30 text-xs text-cyan-100">
            {actionMsg}
          </div>
        )}

        {loading && !detail ? (
          <div className="h-48 rounded-2xl bg-white/5 animate-pulse" />
        ) : detail ? (
          <>
            {/* Metrics Grid */}
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
              <div className="p-3 rounded-2xl bg-white/[0.04] border border-white/10">
                <div className="text-[11px] text-slate-400">Raw / Counted Views</div>
                <div className="text-lg font-semibold text-white tabular-nums mt-0.5">
                  {detail.metrics.gained_views.toLocaleString()} /{" "}
                  <span className="text-emerald-300">
                    {(detail.metrics.counted_views ?? detail.metrics.gained_views).toLocaleString()}
                  </span>
                </div>
                {detail.metrics.below_minimum && (detail.metrics.views_needed_for_minimum ?? 0) > 0 && (
                  <div className="text-[10px] text-amber-300 mt-0.5">
                    Below minimum, needs {(detail.metrics.views_needed_for_minimum ?? 0).toLocaleString()} more
                  </div>
                )}
              </div>
              <div className="p-3 rounded-2xl bg-white/[0.04] border border-white/10">
                <div className="text-[11px] text-slate-400">24h Velocity</div>
                <div className="text-lg font-semibold text-cyan-300 tabular-nums mt-0.5">
                  +{detail.metrics.velocity_24h.toLocaleString()}
                </div>
              </div>
              <div className="p-3 rounded-2xl bg-white/[0.04] border border-white/10">
                <div className="text-[11px] text-slate-400">Engagement Rate</div>
                <div className="text-lg font-semibold text-white tabular-nums mt-0.5">
                  {detail.metrics.engagement_rate !== null ? `${detail.metrics.engagement_rate}%` : "—"}
                </div>
              </div>
              <div className="p-3 rounded-2xl bg-white/[0.04] border border-white/10">
                <div className="text-[11px] text-slate-400">Projected 7d (Estimate)</div>
                <div className="text-lg font-semibold text-slate-200 tabular-nums mt-0.5">
                  {detail.metrics.projected_7d_views !== null
                    ? detail.metrics.projected_7d_views.toLocaleString()
                    : "—"}
                </div>
              </div>
            </div>

            {/* Flags */}
            {detail.flags.length > 0 && (
              <div className="space-y-2">
                <h4 className="text-xs font-semibold text-amber-200 uppercase tracking-wider">Flags</h4>
                {detail.flags.map((f) => (
                  <div
                    key={f.id}
                    className={`p-3 rounded-2xl border flex items-center justify-between gap-3 text-xs ${
                      f.resolved
                        ? "bg-white/[0.03] border-white/10 text-slate-400"
                        : "bg-amber-400/10 border-amber-400/35 text-amber-100"
                    }`}
                  >
                    <div className="flex items-start gap-2">
                      <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" />
                      <div>
                        <span className="font-semibold">{f.type}</span>: {f.message}
                      </div>
                    </div>
                    {!f.resolved && (
                      <div className="flex items-center gap-1.5 shrink-0">
                        {f.type === "OWNER_MISMATCH" && (
                          <button
                            type="button"
                            onClick={() => void handleApproveOwner()}
                            className="px-2.5 py-1 rounded-xl bg-emerald-500/20 text-emerald-200 border border-emerald-400/40"
                          >
                            Approve Payout
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={() => void handleResolveFlag(f.id)}
                          className="px-2.5 py-1 rounded-xl bg-white/10 text-slate-200"
                        >
                          Resolve
                        </button>
                      </div>
                    )}
                  </div>
                ))}
              </div>
            )}

            {/* Full View Curve */}
            <div className="p-4 rounded-2xl bg-white/[0.04] border border-white/10">
              <h4 className="text-xs font-semibold text-slate-200 mb-3">Full View Curve</h4>
              {detail.snapshots.length === 0 ? (
                <p className="text-xs text-slate-400 py-6 text-center">No snapshots recorded yet.</p>
              ) : (
                <div className="h-44">
                  <ResponsiveContainer width="100%" height="100%">
                    <AreaChart
                      data={detail.snapshots.map((s) => ({
                        time: new Date(s.captured_at).toLocaleDateString(undefined, {
                          month: "short",
                          day: "numeric",
                          hour: "2-digit",
                        }),
                        views: s.views,
                      }))}
                    >
                      <defs>
                        <linearGradient id="reelCurve" x1="0" y1="0" x2="0" y2="1">
                          <stop offset="5%" stopColor="#22D3EE" stopOpacity={0.45} />
                          <stop offset="95%" stopColor="#22D3EE" stopOpacity={0.02} />
                        </linearGradient>
                      </defs>
                      <XAxis dataKey="time" hide />
                      <YAxis
                        axisLine={false}
                        tickLine={false}
                        width={46}
                        tick={{ fill: "#94A3B8", fontSize: 11 }}
                      />
                      <Tooltip
                        contentStyle={{
                          background: "rgba(10,16,34,0.92)",
                          border: "1px solid rgba(255,255,255,0.16)",
                          borderRadius: "12px",
                          fontSize: "12px",
                        }}
                      />
                      <Area type="monotone" dataKey="views" stroke="#22D3EE" fill="url(#reelCurve)" strokeWidth={2} />
                    </AreaChart>
                  </ResponsiveContainer>
                </div>
              )}
            </div>

            {/* Early Velocity Chart (first 48h) */}
            {detail.early_velocity.length > 1 && (
              <div className="p-4 rounded-2xl bg-white/[0.04] border border-white/10">
                <h4 className="text-xs font-semibold text-slate-200 mb-3">Early Velocity (First 48h)</h4>
                <div className="h-32">
                  <ResponsiveContainer width="100%" height="100%">
                    <LineChart data={detail.early_velocity}>
                      <XAxis
                        dataKey="hour"
                        tickFormatter={(h: number) => `${h}h`}
                        axisLine={false}
                        tickLine={false}
                        tick={{ fill: "#94A3B8", fontSize: 10 }}
                      />
                      <YAxis
                        axisLine={false}
                        tickLine={false}
                        width={44}
                        tick={{ fill: "#94A3B8", fontSize: 10 }}
                      />
                      <Tooltip
                        contentStyle={{
                          background: "rgba(10,16,34,0.92)",
                          border: "1px solid rgba(255,255,255,0.16)",
                          borderRadius: "12px",
                          fontSize: "12px",
                        }}
                      />
                      <Line type="monotone" dataKey="views" stroke="#38BDF8" strokeWidth={2} dot={{ r: 3 }} />
                    </LineChart>
                  </ResponsiveContainer>
                </div>
              </div>
            )}

            {/* Cross-Check Tool */}
            <div className="p-4 rounded-2xl bg-white/[0.04] border border-white/10 space-y-3">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2">
                  <GitCompare className="w-4 h-4 text-cyan-300" />
                  <h4 className="text-xs font-semibold text-white">Cross-Check Two Providers</h4>
                </div>
                <div className="flex items-center gap-2">
                  <select
                    value={provA}
                    onChange={(e) => setProvA(e.target.value as "session" | "ytdlp" | "graph")}
                    className="glass-input px-2 py-1 text-xs text-slate-200"
                  >
                    <option value="session" className="bg-slate-900">Session</option>
                    <option value="ytdlp" className="bg-slate-900">yt-dlp</option>
                    <option value="graph" className="bg-slate-900">Graph API</option>
                  </select>
                  <span className="text-xs text-slate-400">vs</span>
                  <select
                    value={provB}
                    onChange={(e) => setProvB(e.target.value as "session" | "ytdlp" | "graph")}
                    className="glass-input px-2 py-1 text-xs text-slate-200"
                  >
                    <option value="ytdlp" className="bg-slate-900">yt-dlp</option>
                    <option value="session" className="bg-slate-900">Session</option>
                    <option value="graph" className="bg-slate-900">Graph API</option>
                  </select>
                  <button
                    type="button"
                    onClick={() => void handleCrossCheck()}
                    disabled={busyAction === "crosscheck"}
                    className="px-3 py-1 rounded-xl text-xs font-medium bg-cyan-400/20 text-cyan-200 border border-cyan-400/40"
                  >
                    {busyAction === "crosscheck" ? "Checking..." : "Compare"}
                  </button>
                </div>
              </div>
              {crossResult && (
                <div className="grid grid-cols-3 gap-2 text-xs p-3 rounded-xl bg-black/25 border border-white/10 tabular-nums">
                  <div>
                    <div className="text-slate-400">{crossResult.provider_a}</div>
                    <div className="font-semibold text-white">{crossResult.views_a.toLocaleString()}</div>
                  </div>
                  <div>
                    <div className="text-slate-400">{crossResult.provider_b}</div>
                    <div className="font-semibold text-white">{crossResult.views_b.toLocaleString()}</div>
                  </div>
                  <div>
                    <div className="text-slate-400">Difference</div>
                    <div className={`font-semibold ${crossResult.flagged ? "text-amber-300" : "text-emerald-300"}`}>
                      {crossResult.diff_percent}% {crossResult.flagged ? "(Flagged >5%)" : "(OK)"}
                    </div>
                  </div>
                </div>
              )}
            </div>

            {/* Manual View Entry */}
            <form
              onSubmit={(e) => void handleManualSubmit(e)}
              className="p-4 rounded-2xl bg-white/[0.04] border border-white/10 space-y-3"
            >
              <div className="flex items-center gap-2">
                <PenLine className="w-4 h-4 text-cyan-300" />
                <h4 className="text-xs font-semibold text-white">Enter Views Manually</h4>
              </div>
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                <input
                  type="number"
                  min={0}
                  required
                  placeholder="Views *"
                  value={manualViews}
                  onChange={(e) => setManualViews(e.target.value)}
                  className="glass-input px-3 py-1.5 text-xs text-white"
                />
                <input
                  type="number"
                  min={0}
                  placeholder="Likes"
                  value={manualLikes}
                  onChange={(e) => setManualLikes(e.target.value)}
                  className="glass-input px-3 py-1.5 text-xs text-white"
                />
                <input
                  type="number"
                  min={0}
                  placeholder="Comments"
                  value={manualComments}
                  onChange={(e) => setManualComments(e.target.value)}
                  className="glass-input px-3 py-1.5 text-xs text-white"
                />
                <input
                  type="datetime-local"
                  value={manualTime}
                  onChange={(e) => setManualTime(e.target.value)}
                  className="glass-input px-2 py-1.5 text-xs text-white"
                />
              </div>
              <button
                type="submit"
                disabled={busyAction === "manual"}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-medium bg-white/10 hover:bg-white/15 text-white border border-white/15"
              >
                <CheckCircle2 className="w-3.5 h-3.5 text-cyan-300" />
                Save Manual Snapshot
              </button>
            </form>

            {/* Snapshot History Table */}
            <div className="p-4 rounded-2xl bg-white/[0.04] border border-white/10">
              <div className="flex items-center justify-between mb-3">
                <h4 className="text-xs font-semibold text-white">Snapshot History ({detail.snapshots.length})</h4>
                <button
                  type="button"
                  onClick={() => void handleDelete()}
                  className="inline-flex items-center gap-1 text-xs text-rose-300 hover:text-rose-200"
                >
                  <Trash2 className="w-3.5 h-3.5" />
                  Delete Reel
                </button>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="text-slate-400 border-b border-white/10">
                    <tr>
                      <th className="py-2 pr-3">Captured (Local)</th>
                      <th className="py-2 pr-3">Views</th>
                      <th className="py-2 pr-3">Likes</th>
                      <th className="py-2 pr-3">Comments</th>
                      <th className="py-2 pr-3">Extra</th>
                      <th className="py-2">Source</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-white/5 tabular-nums">
                    {[...detail.snapshots].reverse().map((s) => (
                      <tr key={s.id}>
                        <td className="py-2 pr-3 text-slate-300">
                          {new Date(s.captured_at).toLocaleString()}
                        </td>
                        <td className="py-2 pr-3 font-medium text-white">{s.views.toLocaleString()}</td>
                        <td className="py-2 pr-3 text-slate-300">{s.likes?.toLocaleString() ?? "—"}</td>
                        <td className="py-2 pr-3 text-slate-300">{s.comments?.toLocaleString() ?? "—"}</td>
                        <td className="py-2 pr-3 text-slate-400">
                          {Object.keys(s.extra_metrics).length > 0
                            ? Object.entries(s.extra_metrics)
                                .map(([k, v]) => `${k}: ${Math.round(v).toLocaleString()}`)
                                .join(", ")
                            : "—"}
                        </td>
                        <td className="py-2">
                          <span className="px-2 py-0.5 rounded-full text-[10px] bg-white/10 text-slate-200">
                            {s.source_provider} · {s.confidence}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </>
        ) : null}
      </div>
    </div>
  );
}
