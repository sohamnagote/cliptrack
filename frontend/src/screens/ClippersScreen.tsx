import { useCallback, useEffect, useMemo, useState } from "react";
import { Area, AreaChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import {
  ArrowLeft,
  BadgeCheck,
  CheckCircle2,
  ExternalLink,
  Eye,
  Film,
  Link2,
  Lock,
  Pencil,
  Plus,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Trash2,
  Users,
} from "lucide-react";
import { api, desktopBridge } from "../api/client";
import { UsdMoney } from "../components/ContainerTextFlip";
import { ExportSplitButton } from "../components/ExportSplitButton";
import { TimeRangeBar } from "../components/TimeRangeBar";
import type { ClipperDetailResponse, ClipperItem } from "../types";
import {
  formatCompactNumber,
  formatExactNumber,
  formatRelativeAsOf,
} from "../utils/numberFormat";
import {
  applySelectionClick,
  type SelectionState,
  toggleSelectAllInView,
} from "../utils/selection";

interface ClippersScreenProps {
  rangeExpr: string;
  onChangeRange: (expr: string) => void;
  initialSelectedClipperId?: number | null;
  onClearInitialSelection?: () => void;
}

function sourceBadgeTone(confidence: string | undefined): string {
  if (confidence === "verified") return "bg-emerald-500/15 text-emerald-300 border-emerald-400/35";
  if (confidence === "manual") return "bg-slate-500/20 text-slate-300 border-slate-400/30";
  return "bg-[#0066cc]/12 text-[#0066cc] dark:text-[#2997ff] border-[#0066cc]/30";
}

function sourceBadgeLabel(confidence: string | undefined): string {
  if (confidence === "verified") return "Verified";
  if (confidence === "manual") return "Manual";
  return "Scraped";
}

function trustBadgeStyle(score: number): string {
  if (score >= 80) return "bg-emerald-500/15 text-emerald-300 border-emerald-400/35";
  if (score >= 55) return "bg-amber-500/15 text-amber-200 border-amber-400/35";
  return "bg-rose-500/15 text-rose-300 border-rose-400/35";
}

function trustBarColor(status: string): string {
  if (status === "good") return "bg-emerald-400";
  if (status === "warn") return "bg-amber-400";
  if (status === "risk") return "bg-rose-400";
  return "bg-slate-400";
}

export function ClippersScreen({
  rangeExpr,
  onChangeRange,
  initialSelectedClipperId = null,
  onClearInitialSelection,
}: ClippersScreenProps) {
  const [clippers, setClippers] = useState<ClipperItem[]>([]);
  const [selectedId, setSelectedId] = useState<number | null>(initialSelectedClipperId);
  const [sortBy, setSortBy] = useState<"recent" | "followers_desc" | "followers_asc" | "views_desc">("recent");
  const [refreshingCardId, setRefreshingCardId] = useState<number | null>(null);
  const [bulkRefreshing, setBulkRefreshing] = useState(false);
  const [detail, setDetail] = useState<ClipperDetailResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [refreshingProfile, setRefreshingProfile] = useState(false);
  const [profileNotice, setProfileNotice] = useState<string | null>(null);

  // Multi-select state
  const [selection, setSelection] = useState<SelectionState>({ selectedIds: [], anchorId: null });
  const [deleteTargets, setDeleteTargets] = useState<number[] | null>(null);
  const [deleteReelsToo, setDeleteReelsToo] = useState<boolean>(false);

  // Add/Edit modal state
  const [modalOpen, setModalOpen] = useState(false);
  const [editingId, setEditingId] = useState<number | null>(null);
  const [displayName, setDisplayName] = useState("");
  const [handlesText, setHandlesText] = useState("");
  const [customRate, setCustomRate] = useState("");
  const [notes, setNotes] = useState("");
  const [oauthWaiting, setOauthWaiting] = useState(false);
  const [oauthMsg, setOauthMsg] = useState<string | null>(null);

  const loadList = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const list = await api.listClippers({ range_expr: rangeExpr });
      setClippers(list);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load clippers.");
    } finally {
      setLoading(false);
    }
  }, [rangeExpr]);

  const loadDetail = useCallback(async () => {
    if (selectedId === null) {
      setDetail(null);
      return;
    }
    const res = await api.getClipper(selectedId, { range_expr: rangeExpr });
    setDetail(res);
  }, [selectedId, rangeExpr]);

  useEffect(() => {
    void loadList();
  }, [loadList]);

  useEffect(() => {
    if (selectedId !== null) {
      void loadDetail();
    }
  }, [selectedId, loadDetail]);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape" && selection.selectedIds.length > 0) {
        setSelection({ selectedIds: [], anchorId: null });
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [selection.selectedIds.length]);

  const sortedClippers = useMemo(() => {
    const arr = [...clippers];
    if (sortBy === "followers_desc") {
      arr.sort((a, b) => {
        const fa = a.profile?.followers_count;
        const fb = b.profile?.followers_count;
        if (fa === null || fa === undefined) return 1;
        if (fb === null || fb === undefined) return -1;
        return fb - fa;
      });
    } else if (sortBy === "followers_asc") {
      arr.sort((a, b) => {
        const fa = a.profile?.followers_count;
        const fb = b.profile?.followers_count;
        if (fa === null || fa === undefined) return 1;
        if (fb === null || fb === undefined) return -1;
        return fa - fb;
      });
    } else if (sortBy === "views_desc") {
      arr.sort((a, b) => b.gained_views - a.gained_views);
    }
    return arr;
  }, [clippers, sortBy]);

  const orderedIds = useMemo(() => sortedClippers.map((c) => c.id), [sortedClippers]);
  const selectedSet = useMemo(() => new Set(selection.selectedIds), [selection.selectedIds]);
  const allSelected = orderedIds.length > 0 && orderedIds.every((id) => selectedSet.has(id));

  const affectedReelsCount = useMemo(() => {
    if (!deleteTargets) return 0;
    const tset = new Set(deleteTargets);
    return clippers
      .filter((c) => tset.has(c.id))
      .reduce((sum, c) => sum + c.reel_count, 0);
  }, [deleteTargets, clippers]);

  const openCreate = () => {
    setEditingId(null);
    setDisplayName("");
    setHandlesText("");
    setCustomRate("");
    setNotes("");
    setModalOpen(true);
  };

  const openEdit = (cl: ClipperItem) => {
    setEditingId(cl.id);
    setDisplayName(cl.display_name);
    setHandlesText(cl.accounts.map((a) => `@${a.instagram_username}`).join(", "));
    setCustomRate(cl.custom_cpm_rate !== null ? String(cl.custom_cpm_rate) : "");
    setNotes(cl.notes);
    setModalOpen(true);
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    const usernames = handlesText
      .split(/[,\n]/)
      .map((s) => s.trim().replace(/^@/, ""))
      .filter(Boolean);
    const rateVal = customRate.trim() ? Number(customRate) : null;

    if (editingId === null) {
      await api.createClipper({
        display_name: displayName,
        notes,
        custom_cpm_rate: rateVal,
        instagram_usernames: usernames,
      });
    } else {
      await api.updateClipper(editingId, {
        display_name: displayName,
        notes,
        custom_cpm_rate: rateVal,
        clear_custom_cpm_rate: rateVal === null,
        instagram_usernames: usernames,
      });
    }
    setModalOpen(false);
    await loadList();
    if (selectedId === editingId) await loadDetail();
  };

  const handleConfirmDeleteClippers = async () => {
    if (!deleteTargets || deleteTargets.length === 0) return;
    await api.bulkDeleteClippers(deleteTargets, deleteReelsToo);
    setDeleteTargets(null);
    setSelection({ selectedIds: [], anchorId: null });
    await loadList();
  };

  const handleConnectInstagram = async (clipperId: number) => {
    setOauthMsg(null);
    setOauthWaiting(true);
    try {
      await api.connectClipperGraph(clipperId);
      setOauthMsg("Waiting for authorization in your browser...");
      let tries = 0;
      const poll = window.setInterval(async () => {
        tries += 1;
        const fresh = await api.getClipper(clipperId, { range_expr: rangeExpr });
        if (fresh.graph_status.connected && !fresh.graph_status.reconnect_needed) {
          window.clearInterval(poll);
          setOauthWaiting(false);
          setDetail(fresh);
          setOauthMsg(`Connected @${fresh.graph_status.username ?? "Instagram"}!`);
          void loadList();
        } else if (tries >= 45) {
          window.clearInterval(poll);
          setOauthWaiting(false);
        }
      }, 2000);
    } catch (err) {
      setOauthWaiting(false);
      setOauthMsg(err instanceof Error ? err.message : "Could not start Instagram OAuth.");
    }
  };

  const handleDisconnect = async (clipperId: number) => {
    await api.disconnectClipperGraph(clipperId);
    setOauthMsg("Disconnected Instagram Graph token.");
    await loadDetail();
    await loadList();
  };

  const handleRefreshProfile = async (clipperId: number) => {
    setRefreshingProfile(true);
    setRefreshingCardId(clipperId);
    setProfileNotice(null);
    try {
      const updated = await api.refreshClipperProfile(clipperId, rangeExpr);
      setDetail(updated);
      if (updated.profile_refresh_warnings && updated.profile_refresh_warnings.length > 0) {
        setProfileNotice(`Profile synced with notices: ${updated.profile_refresh_warnings.join("; ")}`);
      } else {
        setProfileNotice("Instagram profile followers, posts & trust score refreshed.");
      }
      await loadList();
    } catch (err) {
      setProfileNotice(err instanceof Error ? err.message : "Could not refresh Instagram profile.");
    } finally {
      setRefreshingProfile(false);
      setRefreshingCardId(null);
    }
  };

  const handleBulkRefreshFollowers = async () => {
    if (selection.selectedIds.length === 0) return;
    setBulkRefreshing(true);
    try {
      await api.bulkRefreshClipperProfiles(selection.selectedIds);
      await loadList();
    } finally {
      setBulkRefreshing(false);
    }
  };

  // Exports handled by ExportSplitButton (/api/export)

  if (selectedId !== null && detail) {
    const prof = detail.profile;
    const trust = detail.trust;
    const primaryHandle = prof.primary_handle ?? detail.accounts[0]?.instagram_username ?? null;
    const igUrl = primaryHandle ? `https://www.instagram.com/${primaryHandle}/` : null;

    return (
      <div className="space-y-5 pb-12">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <button
            type="button"
            onClick={() => {
              setSelectedId(null);
              onClearInitialSelection?.();
              setOauthMsg(null);
              setProfileNotice(null);
            }}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs bg-white/5 hover:bg-white/10 text-slate-200 border border-white/10"
          >
            <ArrowLeft className="w-3.5 h-3.5" />
            All Clippers
          </button>
          <TimeRangeBar value={rangeExpr} onChange={onChangeRange} />
        </div>

        {/* Profile Header Card */}
        <div className="glass-panel p-5 flex flex-wrap items-start justify-between gap-4">
          <div className="flex items-start gap-4 min-w-0">
            {prof.profile_pic_url ? (
              <img
                src={prof.profile_pic_url}
                alt={detail.display_name}
                className="w-16 h-16 rounded-2xl object-cover border border-white/15 bg-white/10 shrink-0"
              />
            ) : (
              <div className="w-16 h-16 rounded-2xl bg-cyan-400/15 border border-cyan-400/35 flex items-center justify-center text-xl font-bold text-cyan-200 shrink-0">
                {detail.display_name.slice(0, 2).toUpperCase()}
              </div>
            )}
            <div className="min-w-0 space-y-1">
              <div className="flex flex-wrap items-center gap-2">
                <h2 className="text-lg font-semibold text-white">{detail.display_name}</h2>
                {prof.is_verified && (
                  <span title="Verified on Instagram" className="text-cyan-400">
                    <BadgeCheck className="w-4 h-4" />
                  </span>
                )}
                {prof.is_private && (
                  <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] bg-white/10 text-slate-300 border border-white/15">
                    <Lock className="w-3 h-3" /> Private
                  </span>
                )}
                <span className={`inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-semibold border tabular-nums ${trustBadgeStyle(trust.score)}`}>
                  {trust.score >= 55 ? <ShieldCheck className="w-3.5 h-3.5" /> : <ShieldAlert className="w-3.5 h-3.5" />}
                  {trust.score}/100 · {trust.grade}
                </span>
              </div>
              <p className="text-xs text-slate-400">
                {prof.full_name && prof.full_name.toLowerCase() !== detail.display_name.toLowerCase()
                  ? `${prof.full_name} · `
                  : ""}
                {detail.accounts.length > 0
                  ? detail.accounts.map((a) => `@${a.instagram_username}`).join(", ")
                  : "No Instagram handles linked"}
                {detail.custom_cpm_rate !== null ? ` · Custom CPM: ${detail.custom_cpm_rate}` : ""}
              </p>
              {prof.biography && (
                <p className="text-xs text-slate-300 max-w-2xl leading-relaxed">{prof.biography}</p>
              )}
              <div className="text-[11px] text-slate-500">
                {prof.profile_fetched_at
                  ? `IG profile synced ${new Date(prof.profile_fetched_at).toLocaleString()}`
                  : "Instagram followers & posts not synced yet — click Refresh Profile."}
              </div>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2 shrink-0">
            <button
              type="button"
              disabled={refreshingProfile || detail.accounts.length === 0}
              onClick={() => void handleRefreshProfile(detail.id)}
              className="ct-press inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-full text-xs font-medium bg-[#0066cc] hover:bg-[#0071e3] disabled:opacity-50 text-white"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${refreshingProfile ? "animate-spin" : ""}`} />
              {refreshingProfile ? "Syncing Profile..." : "Refresh Profile"}
            </button>
            {igUrl && (
              <button
                type="button"
                onClick={() => void desktopBridge.openExternal(igUrl)}
                className="ct-press inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs bg-white/5 hover:bg-white/10 text-slate-200 border border-white/10"
              >
                <ExternalLink className="w-3.5 h-3.5" />
                Open Instagram
              </button>
            )}
            {detail.graph_status.connected && !detail.graph_status.reconnect_needed ? (
              <div className="flex items-center gap-2">
                <span className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs bg-emerald-500/15 text-emerald-300 border border-emerald-400/35">
                  <CheckCircle2 className="w-3.5 h-3.5" />
                  Graph (@{detail.graph_status.username ?? "verified"})
                </span>
                <button
                  type="button"
                  onClick={() => void handleDisconnect(detail.id)}
                  className="px-3 py-1.5 rounded-xl text-xs bg-white/5 text-slate-300 border border-white/10 hover:bg-white/10"
                >
                  Disconnect
                </button>
              </div>
            ) : (
              <button
                type="button"
                onClick={() => void handleConnectInstagram(detail.id)}
                disabled={oauthWaiting}
                className="inline-flex items-center gap-2 px-3 py-1.5 rounded-xl text-xs font-medium bg-white/5 hover:bg-white/10 text-slate-200 border border-white/10"
              >
                <Link2 className="w-3.5 h-3.5" />
                {detail.graph_status.reconnect_needed
                  ? "Reconnect Graph"
                  : oauthWaiting
                    ? "Authorizing..."
                    : "Connect Graph"}
              </button>
            )}
          </div>
        </div>

        {(oauthMsg || profileNotice) && (
          <div className="px-4 py-2.5 rounded-2xl bg-[#0066cc]/10 border border-[#0066cc]/30 text-xs font-medium text-[#0066cc] dark:text-[#2997ff]">
            {profileNotice ?? oauthMsg}
          </div>
        )}

        {/* Instagram Profile Stats & Trust KPIs */}
        <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-7 gap-3 tabular-nums">
          <div className="glass-panel p-4">
            <div className="text-[11px] text-slate-400">Followers</div>
            <div
              className="text-xl font-semibold text-white mt-1"
              title={
                detail.accounts.length > 0
                  ? detail.accounts
                      .map((a) => `@${a.instagram_username}: ${formatExactNumber(a.followers_count)}`)
                      .join(" · ")
                  : formatExactNumber(prof.followers_count)
              }
            >
              {formatExactNumber(prof.followers_count)}
            </div>
          </div>
          <div className="glass-panel p-4">
            <div className="text-[11px] text-slate-400">Following</div>
            <div className="text-xl font-semibold text-white mt-1">
              {formatExactNumber(prof.following_count)}
            </div>
          </div>
          <div className="glass-panel p-4">
            <div className="text-[11px] text-slate-400">IG Posts</div>
            <div className="text-xl font-semibold text-white mt-1">
              {formatExactNumber(prof.posts_count)}
            </div>
          </div>
          <div className="glass-panel p-4">
            <div className="text-[11px] text-slate-400">Trust Score</div>
            <div className={`text-xl font-semibold mt-1 ${trust.score >= 80 ? "text-emerald-300" : trust.score >= 55 ? "text-amber-300" : "text-rose-300"}`}>
              {trust.score}/100
            </div>
          </div>
          <div className="glass-panel p-4">
            <div className="text-[11px] text-slate-400">Engagement</div>
            <div className="text-xl font-semibold text-cyan-300 mt-1">
              {trust.engagement_rate !== null ? `${(trust.engagement_rate * 100).toFixed(2)}%` : "—"}
            </div>
          </div>
          <div className="glass-panel p-4">
            <div className="text-[11px] text-slate-400">Avg Views / Post</div>
            <div className="text-xl font-semibold text-white mt-1">
              {trust.avg_views_per_reel > 0 ? formatExactNumber(Math.round(trust.avg_views_per_reel)) : "—"}
            </div>
          </div>
          <div className="glass-panel p-4">
            <div className="text-[11px] text-slate-400">View / Follower</div>
            <div className="text-xl font-semibold text-white mt-1">
              {prof.view_to_follower_ratio !== null && prof.view_to_follower_ratio !== undefined
                ? `${prof.view_to_follower_ratio.toFixed(2)}x`
                : "—"}
            </div>
          </div>
        </div>

        {/* Per-Account Breakdown */}
        {detail.accounts.length > 0 && (
          <div className="glass-panel p-4 space-y-2">
            <div className="text-xs font-semibold text-white">Linked Accounts</div>
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-2.5 text-xs tabular-nums">
              {detail.accounts.map((acc) => (
                <div
                  key={acc.id}
                  className="flex items-center justify-between gap-2 px-3 py-2 rounded-xl bg-white/[0.03] border border-white/10"
                >
                  <div className="min-w-0">
                    <div className="font-medium text-white truncate">@{acc.instagram_username}</div>
                    <div
                      className="text-[11px] text-slate-400"
                      title={acc.profile_fetched_at ? new Date(acc.profile_fetched_at).toLocaleString() : undefined}
                    >
                      as of {formatRelativeAsOf(acc.profile_fetched_at)}
                    </div>
                  </div>
                  <div className="text-right shrink-0 space-y-1">
                    <div className="font-semibold text-white">{formatExactNumber(acc.followers_count)}</div>
                    <div className="flex items-center justify-end gap-1">
                      <span
                        className={`px-1.5 py-0.5 rounded-full text-[10px] border ${sourceBadgeTone(acc.confidence)}`}
                      >
                        {sourceBadgeLabel(acc.confidence)}
                      </span>
                      {acc.stale && (
                        <span
                          title={acc.last_profile_error ?? "Last follower fetch failed"}
                          className="px-1.5 py-0.5 rounded-full text-[10px] bg-amber-500/15 text-amber-300 border border-amber-400/35"
                        >
                          Stale
                        </span>
                      )}
                    </div>
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}

        {/* Follower Growth Chart */}
        {detail.follower_growth && detail.follower_growth.series.length > 0 && (
          <div className="glass-panel p-5 space-y-3">
            <div className="flex items-center justify-between">
              <div>
                <h3 className="text-sm font-semibold text-white">Follower Growth</h3>
                <p className="text-xs text-slate-400">Append-only account_stats history ({rangeExpr})</p>
              </div>
              {detail.follower_growth.delta !== null && (
                <span className="text-xs font-semibold text-emerald-300 tabular-nums">
                  {detail.follower_growth.delta >= 0 ? "+" : ""}
                  {formatExactNumber(detail.follower_growth.delta)} followers
                </span>
              )}
            </div>
            <div className="h-44">
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={detail.follower_growth.series}>
                  <XAxis dataKey="label" axisLine={false} tickLine={false} tick={{ fill: "#6E6E73", fontSize: 11 }} />
                  <YAxis axisLine={false} tickLine={false} tickFormatter={(v: number) => formatCompactNumber(v)} tick={{ fill: "#6E6E73", fontSize: 11 }} width={44} />
                  <Tooltip formatter={(val) => [formatExactNumber(Number(val ?? 0)), "Followers"]} />
                  <Area type="monotone" dataKey="followers" stroke="#0071e3" fill="rgba(0,113,227,0.16)" strokeWidth={2} />
                </AreaChart>
              </ResponsiveContainer>
            </div>
          </div>
        )}

        {/* Campaign Performance KPIs */}
        <div className="grid grid-cols-2 md:grid-cols-4 gap-4 tabular-nums">
          <div className="glass-panel p-4">
            <div className="text-[11px] text-slate-400">Gained Views ({rangeExpr})</div>
            <div className="text-2xl font-semibold text-cyan-300 mt-1">
              +{detail.dashboard.kpis.views_gained.toLocaleString()}
            </div>
          </div>
          <div className="glass-panel p-4">
            <div className="text-[11px] text-slate-400">Lifetime Views</div>
            <div className="text-2xl font-semibold text-white mt-1">
              {detail.dashboard.kpis.total_current_views.toLocaleString()}
            </div>
          </div>
          <div className="glass-panel p-4">
            <div className="text-[11px] text-slate-400">Tracked Posts</div>
            <div className="text-2xl font-semibold text-white mt-1">
              {detail.dashboard.kpis.total_reels}
            </div>
          </div>
          <div className="glass-panel p-4">
            <div className="text-[11px] text-slate-400">Paid / Owed Till Now</div>
            <div className="text-2xl font-semibold text-emerald-300 mt-1">
              <UsdMoney
                amount={detail.dashboard.kpis.payout_owed}
                currency={detail.dashboard.currency}
                usdText={`${detail.dashboard.currency} ${detail.dashboard.kpis.payout_owed.toLocaleString(undefined, {
                  minimumFractionDigits: 2,
                  maximumFractionDigits: 2,
                })}`}
              />
            </div>
          </div>
        </div>

        {/* Trust Breakdown + Daily Chart */}
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          <div className="glass-panel p-5 space-y-4">
            <div className="flex items-center justify-between gap-2">
              <div>
                <h3 className="text-sm font-semibold text-white">Trust Score Breakdown</h3>
                <p className="text-xs text-slate-400 mt-0.5">{trust.summary}</p>
              </div>
              <span className={`px-2.5 py-1 rounded-full text-xs font-semibold border tabular-nums ${trustBadgeStyle(trust.score)}`}>
                {trust.score}/100
              </span>
            </div>
            <div className="space-y-3">
              {trust.breakdown.map((b) => (
                <div key={b.label} className="space-y-1">
                  <div className="flex items-center justify-between text-xs">
                    <span className="font-medium text-slate-200">{b.label}</span>
                    <span className="tabular-nums text-slate-300">
                      {b.score}/{b.max_score}
                    </span>
                  </div>
                  <div className="h-1.5 rounded-full bg-white/10 overflow-hidden">
                    <div
                      className={`h-full rounded-full transition-all duration-300 ${trustBarColor(b.status)}`}
                      style={{ width: `${Math.round((b.score / Math.max(1, b.max_score)) * 100)}%` }}
                    />
                  </div>
                  <div className="text-[11px] text-slate-400">{b.detail}</div>
                </div>
              ))}
            </div>
          </div>

          <div className="glass-panel p-5">
            <h3 className="text-sm font-semibold text-white mb-3">Daily Gained Views</h3>
            <div className="h-56">
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={detail.dashboard.daily_series}>
                  <defs>
                    <linearGradient id="clipperGrad" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="5%" stopColor="#22D3EE" stopOpacity={0.45} />
                      <stop offset="95%" stopColor="#22D3EE" stopOpacity={0.02} />
                    </linearGradient>
                  </defs>
                  <Area type="monotone" dataKey="gained_views" stroke="#22D3EE" fill="url(#clipperGrad)" strokeWidth={2} />
                </AreaChart>
              </ResponsiveContainer>
            </div>
          </div>
        </div>

        {/* Tracked Posts / Reels List */}
        <div className="glass-panel overflow-hidden">
          <div className="px-5 py-3.5 border-b border-white/10 flex items-center justify-between">
            <h3 className="text-sm font-semibold text-white">Tracked Posts & Reels ({detail.reels.length})</h3>
            <span className="text-xs text-slate-400">Sorted by views gained</span>
          </div>
          {detail.reels.length === 0 ? (
            <div className="p-8 text-center text-xs text-slate-400">No tracked posts attributed to this clipper yet.</div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="text-slate-400 border-b border-white/10 bg-white/[0.02]">
                  <tr>
                    <th className="py-2.5 px-4">Post</th>
                    <th className="py-2.5 px-3">Campaign</th>
                    <th className="py-2.5 px-3 text-right">Views</th>
                    <th className="py-2.5 px-3 text-right">Gained</th>
                    <th className="py-2.5 px-3 text-right">Likes / Comments</th>
                    <th className="py-2.5 px-3 text-right">Eng %</th>
                    <th className="py-2.5 px-3">Trust</th>
                    <th className="py-2.5 px-4 text-right">Link</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-white/5 tabular-nums">
                  {detail.reels.map((r) => (
                    <tr key={r.id} className="hover:bg-white/[0.04]">
                      <td className="py-2.5 px-4">
                        <div className="flex items-center gap-2.5 min-w-[180px]">
                          {r.thumbnail_url ? (
                            <img src={r.thumbnail_url} alt={r.shortcode} className="w-8 h-10 rounded-lg object-cover bg-white/10 shrink-0" />
                          ) : (
                            <div className="w-8 h-10 rounded-lg bg-white/10 flex items-center justify-center shrink-0">
                              <Film className="w-3.5 h-3.5 text-slate-400" />
                            </div>
                          )}
                          <div className="min-w-0">
                            <div className="font-medium text-white truncate">{r.shortcode}</div>
                            <div className="text-[11px] text-slate-400 truncate max-w-[220px]">
                              {r.caption ?? (r.posted_at ? new Date(r.posted_at).toLocaleDateString() : "Tracked post")}
                            </div>
                          </div>
                        </div>
                      </td>
                      <td className="py-2.5 px-3 text-slate-300">{r.campaign_name}</td>
                      <td className="py-2.5 px-3 text-right font-medium text-white">{r.current_views.toLocaleString()}</td>
                      <td className="py-2.5 px-3 text-right font-medium text-cyan-300">+{r.gained_views.toLocaleString()}</td>
                      <td className="py-2.5 px-3 text-right text-slate-300">
                        <div>
                          {r.likes !== null ? r.likes.toLocaleString() : "—"} / {r.comments !== null ? r.comments.toLocaleString() : "—"}
                        </div>
                        {(r.likes_hidden || r.comments_off) && (
                          <div className="text-[10px] text-[#6E6E73] dark:text-slate-400">
                            {[
                              r.likes_hidden ? "Likes hidden" : null,
                              r.comments_off ? "Comments off" : null,
                            ]
                              .filter(Boolean)
                              .join(" · ")}
                          </div>
                        )}
                      </td>
                      <td className="py-2.5 px-3 text-right text-slate-300">
                        {r.engagement_rate !== null ? `${(r.engagement_rate * 100).toFixed(2)}%` : "—"}
                      </td>
                      <td className="py-2.5 px-3">
                        <span className={`inline-flex px-2 py-0.5 rounded-full text-[10px] font-semibold border ${trustBadgeStyle(r.trust_score)}`}>
                          {r.trust_score} · {r.trust_grade}
                        </span>
                      </td>
                      <td className="py-2.5 px-4 text-right">
                        <button
                          type="button"
                          onClick={() => void desktopBridge.openExternal(r.url)}
                          aria-label={`Open ${r.shortcode} on Instagram`}
                          title="Open on Instagram"
                          className="ct-press inline-flex p-1.5 rounded-lg bg-white/5 hover:bg-white/15 text-teal-300"
                        >
                          <ExternalLink className="w-3.5 h-3.5" />
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-5 pb-20">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <TimeRangeBar value={rangeExpr} onChange={onChangeRange} />
        <div className="flex items-center gap-2">
          {clippers.length > 0 && (
            <label className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs bg-white/5 text-slate-300 border border-white/10 cursor-pointer">
              <input
                type="checkbox"
                checked={allSelected}
                onChange={() =>
                  setSelection((prev) => ({
                    selectedIds: toggleSelectAllInView(prev.selectedIds, orderedIds),
                    anchorId: prev.anchorId,
                  }))
                }
                className="accent-cyan-400 rounded"
              />
              <span>Select all</span>
            </label>
          )}
          <select
            value={sortBy}
            onChange={(e) => setSortBy(e.target.value as typeof sortBy)}
            aria-label="Sort clippers"
            className="glass-input px-3 py-1.5 text-xs"
          >
            <option value="recent">Sort: Recent</option>
            <option value="followers_desc">Sort: Followers (High–Low)</option>
            <option value="followers_asc">Sort: Followers (Low–High)</option>
            <option value="views_desc">Sort: Views Gained</option>
          </select>
          <ExportSplitButton scope="clippers" rangeExpr={rangeExpr} />
          <button
            type="button"
            onClick={openCreate}
            className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl text-xs font-semibold bg-cyan-400/20 hover:bg-cyan-400/30 text-cyan-100 border border-cyan-400/40"
          >
            <Plus className="w-3.5 h-3.5" />
            Add Clipper
          </button>
        </div>
      </div>

      {error ? (
        <div className="glass-panel p-6 text-xs text-rose-300">{error}</div>
      ) : loading && clippers.length === 0 ? (
        <div className="grid grid-cols-[repeat(auto-fill,minmax(280px,1fr))] gap-4">
          {Array.from({ length: 3 }).map((_, i) => (
            <div key={i} className="h-48 glass-panel animate-pulse" />
          ))}
        </div>
      ) : clippers.length === 0 ? (
        <div className="glass-panel p-10 text-center space-y-3">
          <Users className="w-8 h-8 text-slate-500 mx-auto" />
          <h3 className="text-sm font-semibold text-white">No Clippers Yet</h3>
          <p className="text-xs text-slate-400">
            Paste Instagram Reel links in Reels (Auto mode creates profiles automatically) or add a clipper manually.
          </p>
          <button
            type="button"
            onClick={openCreate}
            className="px-4 py-2 rounded-xl text-xs font-medium bg-cyan-400/20 text-cyan-200 border border-cyan-400/40"
          >
            Add First Clipper
          </button>
        </div>
      ) : (
        <div className="grid grid-cols-[repeat(auto-fill,minmax(280px,1fr))] gap-4">
          {sortedClippers.map((cl) => {
            const isSelected = selectedSet.has(cl.id);
            const perAccTip =
              cl.accounts.length > 0
                ? cl.accounts
                    .map(
                      (a) =>
                        `@${a.instagram_username}: ${formatExactNumber(a.followers_count)} (${sourceBadgeLabel(a.confidence)}, ${formatRelativeAsOf(a.profile_fetched_at)})`
                    )
                    .join("\n")
                : formatExactNumber(cl.profile?.followers_count);
            const anyStale = cl.accounts.some((a) => a.stale);
            return (
              <div
                key={cl.id}
                onClick={(e) => {
                  if (e.shiftKey || e.ctrlKey || e.metaKey) {
                    e.preventDefault();
                    setSelection((prev) =>
                      applySelectionClick(prev, orderedIds, cl.id, {
                        shiftKey: e.shiftKey,
                        ctrlOrMetaKey: e.ctrlKey || e.metaKey,
                      })
                    );
                    return;
                  }
                  setSelectedId(cl.id);
                }}
                className={`glass-panel glass-panel-interactive p-5 cursor-pointer flex flex-col justify-between gap-4 ${
                  isSelected ? "ring-1 ring-cyan-400/70 bg-cyan-400/10" : ""
                }`}
              >
                <div className="space-y-2.5">
                  <div className="flex items-start justify-between gap-2">
                    <div className="flex items-start gap-2.5 min-w-0 flex-1">
                      <div
                        className="pt-0.5 shrink-0"
                        onClick={(e) => {
                          e.stopPropagation();
                          setSelection((prev) =>
                            applySelectionClick(prev, orderedIds, cl.id, {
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
                          aria-label={`Select ${cl.display_name}`}
                          className="accent-[#0066cc] rounded cursor-pointer"
                        />
                      </div>
                      {cl.profile?.profile_pic_url ? (
                        <img
                          src={cl.profile.profile_pic_url}
                          alt={cl.display_name}
                          className="w-9 h-9 rounded-xl object-cover border border-[#E0E0E0] dark:border-white/15 bg-black/5 dark:bg-white/10 shrink-0"
                        />
                      ) : (
                        <div className="w-9 h-9 rounded-xl bg-[#0066cc]/12 border border-[#0066cc]/30 flex items-center justify-center text-xs font-bold text-[#0066cc] dark:text-[#2997ff] shrink-0">
                          {cl.display_name.slice(0, 2).toUpperCase()}
                        </div>
                      )}
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-1.5 min-w-0">
                          <h3 className="text-sm font-semibold text-[#1D1D1F] dark:text-white truncate">{cl.display_name}</h3>
                          {cl.profile?.is_verified && <BadgeCheck className="w-3.5 h-3.5 text-[#0066cc] dark:text-[#2997ff] shrink-0" />}
                        </div>
                        <p className="text-xs text-[#6E6E73] dark:text-slate-400 mt-0.5 truncate">
                          {cl.accounts.length > 0
                            ? cl.accounts.map((a) => `@${a.instagram_username}`).join(", ")
                            : "No Instagram handles"}
                        </p>
                      </div>
                    </div>

                    <div className="flex items-center gap-0.5 shrink-0" onClick={(e) => e.stopPropagation()}>
                      <button
                        type="button"
                        onClick={() => setSelectedId(cl.id)}
                        title="View Profile & Trust Score"
                        aria-label={`View profile for ${cl.display_name}`}
                        className="p-1.5 rounded-lg hover:bg-black/5 dark:hover:bg-white/10 text-[#0066cc] dark:text-[#2997ff]"
                      >
                        <Eye className="w-3.5 h-3.5" />
                      </button>
                      <button
                        type="button"
                        onClick={() => openEdit(cl)}
                        aria-label={`Edit ${cl.display_name}`}
                        className="p-1.5 rounded-lg hover:bg-black/5 dark:hover:bg-white/10 text-[#6E6E73] dark:text-slate-400 hover:text-[#1D1D1F] dark:hover:text-white"
                      >
                        <Pencil className="w-3.5 h-3.5" />
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setDeleteReelsToo(false);
                          setDeleteTargets([cl.id]);
                        }}
                        aria-label={`Delete ${cl.display_name}`}
                        className="p-1.5 rounded-lg hover:bg-rose-500/15 text-[#6E6E73] dark:text-slate-400 hover:text-rose-500 dark:hover:text-rose-300"
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    </div>
                  </div>

                  <div className="flex items-center gap-2 flex-wrap">
                    <span
                      title={cl.trust?.summary}
                      className={`px-2.5 py-0.5 rounded-full text-[11px] font-semibold border tabular-nums ${trustBadgeStyle(cl.trust?.score ?? 0)}`}
                    >
                      {cl.trust?.score ?? "—"} Trust
                    </span>
                    {cl.auto_created && (
                      <span className="px-2 py-0.5 rounded-full text-[10px] font-medium bg-[#0066cc]/10 text-[#0066cc] dark:text-[#2997ff] border border-[#0066cc]/25 shrink-0">
                        Auto
                      </span>
                    )}
                    {anyStale && (
                      <span
                        title={cl.accounts.find((a) => a.stale)?.last_profile_error ?? "Last follower fetch failed"}
                        className="px-2 py-0.5 rounded-full text-[10px] font-medium bg-amber-500/15 text-amber-300 border border-amber-400/35 shrink-0"
                      >
                        Stale
                      </span>
                    )}
                    <button
                      type="button"
                      disabled={refreshingCardId === cl.id}
                      onClick={(e) => {
                        e.stopPropagation();
                        void handleRefreshProfile(cl.id);
                      }}
                      title="Refresh followers"
                      aria-label={`Refresh followers for ${cl.display_name}`}
                      className="ml-auto inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-medium bg-white/[0.05] hover:bg-white/[0.1] border border-white/10 text-slate-300"
                    >
                      <RefreshCw className={`w-3 h-3 ${refreshingCardId === cl.id ? "animate-spin" : ""}`} />
                      <span>{refreshingCardId === cl.id ? "Syncing" : "Refresh"}</span>
                    </button>
                  </div>
                </div>

                <div className="flex items-center gap-4 text-[11px] text-slate-300 tabular-nums">
                  <span title={perAccTip}>
                    <strong className="text-white">{formatCompactNumber(cl.profile?.followers_count)}</strong>{" "}
                    <span className="text-slate-400">followers</span>
                  </span>
                  <span title={formatExactNumber(cl.profile?.posts_count)}>
                    <strong className="text-white">{formatCompactNumber(cl.profile?.posts_count)}</strong>{" "}
                    <span className="text-slate-400">posts</span>
                  </span>
                  <span className="text-slate-400 ml-auto">
                    {cl.trust?.engagement_rate !== null && cl.trust?.engagement_rate !== undefined
                      ? `${(cl.trust.engagement_rate * 100).toFixed(1)}% eng`
                      : "—"}
                  </span>
                </div>

                <div className="h-14 w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <AreaChart data={cl.mini_series}>
                      <Area type="monotone" dataKey="views" stroke="#22D3EE" fill="rgba(34,211,238,0.18)" strokeWidth={1.8} />
                    </AreaChart>
                  </ResponsiveContainer>
                </div>

                <div className="grid grid-cols-3 gap-2 pt-3 border-t border-white/10 text-xs tabular-nums">
                  <div>
                    <div className="text-[10px] text-slate-400">Reels</div>
                    <div className="font-semibold text-white">{cl.reel_count}</div>
                  </div>
                  <div>
                    <div className="text-[10px] text-slate-400">Gained</div>
                    <div className="font-semibold text-cyan-300">+{cl.gained_views.toLocaleString()}</div>
                  </div>
                  <div>
                    <div className="text-[10px] text-slate-400">Payout</div>
                    <div className="font-semibold text-emerald-300">
                      <UsdMoney
                        amount={cl.payout_owed}
                        currency="USD"
                        usdText={`$${cl.payout_owed.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`}
                      />
                    </div>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* Floating Glass Action Bar */}
      {selection.selectedIds.length > 0 && (
        <div className="fixed bottom-5 left-1/2 -translate-x-1/2 z-30 glass-panel px-4 py-2.5 flex items-center gap-3 shadow-2xl border-cyan-400/35">
          <span className="text-xs font-semibold text-white tabular-nums">
            {selection.selectedIds.length} selected
          </span>
          <button
            type="button"
            disabled={bulkRefreshing}
            onClick={() => void handleBulkRefreshFollowers()}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full text-xs font-medium bg-[#0066cc] hover:bg-[#0071e3] text-white"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${bulkRefreshing ? "animate-spin" : ""}`} />
            {bulkRefreshing ? "Refreshing..." : "Refresh followers"}
          </button>
          <button
            type="button"
            onClick={() => {
              setDeleteReelsToo(false);
              setDeleteTargets(selection.selectedIds);
            }}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-medium bg-rose-500/20 hover:bg-rose-500/30 text-rose-200 border border-rose-400/40"
          >
            <Trash2 className="w-3.5 h-3.5" />
            Delete selected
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

      {/* Delete Clipper(s) Modal */}
      {deleteTargets && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm p-4">
          <div className="glass-panel w-full max-w-md p-6 space-y-4">
            <h3 className="text-base font-semibold text-white">
              Delete {deleteTargets.length} clipper(s)?
            </h3>
            <p className="text-xs text-slate-300">
              {affectedReelsCount} tracked reel(s) currently belong to the selected clipper(s). What should happen to their reels?
            </p>
            <div className="space-y-2 text-xs">
              <label className="flex items-start gap-2.5 p-3 rounded-2xl bg-white/[0.04] border border-white/10 cursor-pointer">
                <input
                  type="radio"
                  name="clipperDeleteMode"
                  checked={!deleteReelsToo}
                  onChange={() => setDeleteReelsToo(false)}
                  className="mt-0.5 accent-cyan-400"
                />
                <div>
                  <div className="font-medium text-white">Keep reels as Unassigned</div>
                  <div className="text-slate-400">
                    Moves {affectedReelsCount} reel(s) to Unassigned (preserving all views and snapshots).
                  </div>
                </div>
              </label>
              <label className="flex items-start gap-2.5 p-3 rounded-2xl bg-white/[0.04] border border-white/10 cursor-pointer">
                <input
                  type="radio"
                  name="clipperDeleteMode"
                  checked={deleteReelsToo}
                  onChange={() => setDeleteReelsToo(true)}
                  className="mt-0.5 accent-rose-400"
                />
                <div>
                  <div className="font-medium text-rose-200">Delete their reels too</div>
                  <div className="text-slate-400">
                    Moves {affectedReelsCount} reel(s) to Trash (can be restored from Settings → Trash).
                  </div>
                </div>
              </label>
            </div>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setDeleteTargets(null)}
                className="px-4 py-2 rounded-xl text-xs bg-white/5 text-slate-300"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={() => void handleConfirmDeleteClippers()}
                className="px-4 py-2 rounded-xl text-xs font-semibold bg-rose-600 hover:bg-rose-500 text-white"
              >
                Delete {deleteTargets.length} clipper(s)
              </button>
            </div>
          </div>
        </div>
      )}

      {modalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm p-4">
          <form onSubmit={(e) => void handleSave(e)} className="glass-panel w-full max-w-md p-6 space-y-4">
            <h3 className="text-base font-semibold text-white">
              {editingId === null ? "Add Clipper" : "Edit Clipper"}
            </h3>
            <div className="space-y-3">
              <div>
                <label className="text-xs text-slate-300">Display Name *</label>
                <input
                  required
                  value={displayName}
                  onChange={(e) => setDisplayName(e.target.value)}
                  className="glass-input w-full mt-1 px-3 py-2 text-xs text-white"
                />
              </div>
              <div>
                <label className="text-xs text-slate-300">Instagram Handles (comma-separated)</label>
                <input
                  value={handlesText}
                  onChange={(e) => setHandlesText(e.target.value)}
                  placeholder="@handle1, @handle2"
                  className="glass-input w-full mt-1 px-3 py-2 text-xs text-white"
                />
              </div>
              <div>
                <label className="text-xs text-slate-300">Custom CPM Rate (optional override)</label>
                <input
                  type="number"
                  step="0.01"
                  min={0}
                  value={customRate}
                  onChange={(e) => setCustomRate(e.target.value)}
                  placeholder="Leave empty to use campaign rate"
                  className="glass-input w-full mt-1 px-3 py-2 text-xs text-white"
                />
              </div>
              <div>
                <label className="text-xs text-slate-300">Notes</label>
                <textarea
                  rows={2}
                  value={notes}
                  onChange={(e) => setNotes(e.target.value)}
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
                Save Clipper
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}
