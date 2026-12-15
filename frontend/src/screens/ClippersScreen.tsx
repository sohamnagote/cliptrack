import { useCallback, useEffect, useMemo, useState } from "react";
import { Area, AreaChart, ResponsiveContainer } from "recharts";
import {
  ArrowLeft,
  CheckCircle2,
  Download,
  Link2,
  Pencil,
  Plus,
  Trash2,
  Users,
} from "lucide-react";
import { api, downloadTextAsCsv } from "../api/client";
import { TimeRangeBar } from "../components/TimeRangeBar";
import type { ClipperDetailResponse, ClipperItem } from "../types";
import {
  applySelectionClick,
  type SelectionState,
  toggleSelectAllInView,
} from "../utils/selection";

interface ClippersScreenProps {
  rangeExpr: string;
  onChangeRange: (expr: string) => void;
}

export function ClippersScreen({ rangeExpr, onChangeRange }: ClippersScreenProps) {
  const [clippers, setClippers] = useState<ClipperItem[]>([]);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [detail, setDetail] = useState<ClipperDetailResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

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

  const orderedIds = useMemo(() => clippers.map((c) => c.id), [clippers]);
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

  const exportCsv = () => {
    const header = ["Clipper", "Handles", "Custom CPM", "Reels", "Gained Views", "Current Views", "Payout Owed"];
    const rows = clippers.map((c) => [
      `"${c.display_name.replace(/"/g, '""')}"`,
      `"${c.accounts.map((a) => "@" + a.instagram_username).join(" ")}"`,
      c.custom_cpm_rate ?? "",
      c.reel_count,
      c.gained_views,
      c.current_views,
      c.payout_owed,
    ]);
    void downloadTextAsCsv(
      "cliptrack-clippers.csv",
      [header.join(","), ...rows.map((r) => r.join(","))].join("\n")
    );
  };

  if (selectedId !== null && detail) {
    return (
      <div className="space-y-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <button
            type="button"
            onClick={() => {
              setSelectedId(null);
              setOauthMsg(null);
            }}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs bg-white/5 hover:bg-white/10 text-slate-200 border border-white/10"
          >
            <ArrowLeft className="w-3.5 h-3.5" />
            All Clippers
          </button>
          <TimeRangeBar value={rangeExpr} onChange={onChangeRange} />
        </div>

        <div className="glass-panel p-5 flex flex-wrap items-center justify-between gap-4">
          <div>
            <h2 className="text-lg font-semibold text-white">{detail.display_name}</h2>
            <p className="text-xs text-slate-400 mt-0.5">
              Handles:{" "}
              {detail.accounts.length > 0
                ? detail.accounts.map((a) => `@${a.instagram_username}`).join(", ")
                : "None linked"}
              {detail.custom_cpm_rate !== null ? ` · Custom CPM: ${detail.custom_cpm_rate}` : ""}
            </p>
          </div>

          <div className="flex items-center gap-2">
            {detail.graph_status.connected && !detail.graph_status.reconnect_needed ? (
              <div className="flex items-center gap-2">
                <span className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs bg-emerald-500/15 text-emerald-300 border border-emerald-400/35">
                  <CheckCircle2 className="w-3.5 h-3.5" />
                  Graph Connected (@{detail.graph_status.username ?? "verified"})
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
                className="inline-flex items-center gap-2 px-4 py-2 rounded-xl text-xs font-medium bg-cyan-400/20 hover:bg-cyan-400/30 text-cyan-100 border border-cyan-400/40"
              >
                <Link2 className="w-4 h-4" />
                {detail.graph_status.reconnect_needed
                  ? "Reconnect Instagram"
                  : oauthWaiting
                    ? "Waiting for authorization..."
                    : "Connect Instagram (Graph API)"}
              </button>
            )}
          </div>
        </div>

        {oauthMsg && (
          <div className="px-4 py-2.5 rounded-2xl bg-cyan-400/10 border border-cyan-400/30 text-xs text-cyan-100">
            {oauthMsg}
          </div>
        )}

        <div className="grid grid-cols-2 md:grid-cols-4 gap-4 tabular-nums">
          <div className="glass-panel p-4">
            <div className="text-[11px] text-slate-400">Gained Views</div>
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
            <div className="text-[11px] text-slate-400">Tracked Reels</div>
            <div className="text-2xl font-semibold text-white mt-1">
              {detail.dashboard.kpis.total_reels}
            </div>
          </div>
          <div className="glass-panel p-4">
            <div className="text-[11px] text-slate-400">Payout Owed</div>
            <div className="text-2xl font-semibold text-emerald-300 mt-1">
              {detail.dashboard.currency} {detail.dashboard.kpis.payout_owed.toLocaleString()}
            </div>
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
          <button
            type="button"
            onClick={exportCsv}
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
            Add Clipper
          </button>
        </div>
      </div>

      {error ? (
        <div className="glass-panel p-6 text-xs text-rose-300">{error}</div>
      ) : loading && clippers.length === 0 ? (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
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
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          {clippers.map((cl) => {
            const isSelected = selectedSet.has(cl.id);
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
                <div className="flex items-start justify-between gap-2">
                  <div className="flex items-start gap-2.5 min-w-0">
                    <div
                      className="pt-0.5"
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
                        className="accent-cyan-400 rounded cursor-pointer"
                      />
                    </div>
                    <div className="min-w-0">
                      <div className="flex items-center gap-1.5">
                        <h3 className="text-sm font-semibold text-white truncate">{cl.display_name}</h3>
                        {cl.auto_created && (
                          <span className="px-1.5 py-0.2 rounded-full text-[9px] bg-cyan-400/15 text-cyan-200 border border-cyan-400/30">
                            Auto
                          </span>
                        )}
                      </div>
                      <p className="text-xs text-slate-400 mt-0.5 truncate">
                        {cl.accounts.length > 0
                          ? cl.accounts.map((a) => `@${a.instagram_username}`).join(", ")
                          : "No Instagram handles"}
                      </p>
                    </div>
                  </div>
                  <div className="flex items-center gap-1 shrink-0" onClick={(e) => e.stopPropagation()}>
                    <button
                      type="button"
                      onClick={() => openEdit(cl)}
                      className="p-1.5 rounded-lg hover:bg-white/10 text-slate-400 hover:text-white"
                    >
                      <Pencil className="w-3.5 h-3.5" />
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setDeleteReelsToo(false);
                        setDeleteTargets([cl.id]);
                      }}
                      className="p-1.5 rounded-lg hover:bg-rose-500/20 text-slate-400 hover:text-rose-300"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </div>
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
                    <div className="font-semibold text-emerald-300">${cl.payout_owed.toLocaleString()}</div>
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
