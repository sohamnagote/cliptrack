import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Database,
  FlaskConical,
  KeyRound,
  LogIn,
  LogOut,
  RotateCcw,
  Save,
  ShieldAlert,
  Trash2,
} from "lucide-react";
import { api, desktopBridge } from "../api/client";
import type {
  AppSettings,
  BackupEntry,
  ProviderTestResult,
  SettingsResponse,
  TrashReelItem,
} from "../types";

interface SettingsScreenProps {
  theme: "dark" | "light";
  onChangeTheme: (theme: "dark" | "light") => void;
  onDataChanged: () => void;
}

const COMMON_TIMEZONES = [
  "Asia/Calcutta",
  "UTC",
  "America/New_York",
  "America/Los_Angeles",
  "Europe/London",
  "Europe/Berlin",
  "Asia/Dubai",
  "Asia/Singapore",
];

export function SettingsScreen({ theme, onChangeTheme, onDataChanged }: SettingsScreenProps) {
  const [data, setData] = useState<SettingsResponse | null>(null);
  const [form, setForm] = useState<AppSettings | null>(null);
  const [startWithWindows, setStartWithWindows] = useState(false);

  const [metaAppId, setMetaAppId] = useState("");
  const [metaAppSecret, setMetaAppSecret] = useState("");
  const [testUrl, setTestUrl] = useState("https://www.instagram.com/reel/Chunk8-jurw/");
  const [testResults, setTestResults] = useState<Record<string, ProviderTestResult>>({});
  const [backups, setBackups] = useState<BackupEntry[]>([]);
  const [trash, setTrash] = useState<TrashReelItem[]>([]);
  const [purgeConfirmIds, setPurgeConfirmIds] = useState<number[] | null>(null);
  const [statusMsg, setStatusMsg] = useState<{ text: string; tone: "info" | "success" | "error" } | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const load = useCallback(async () => {
    const [res, bkp, tr] = await Promise.all([api.getSettings(), api.listBackups(), api.listTrash()]);
    setData(res);
    setForm(res.settings);
    setStartWithWindows(res.start_with_windows);
    setMetaAppId(res.meta_app_id);
    setBackups(bkp.items);
    setTrash(tr);
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  if (!data || !form) {
    return <div className="h-64 glass-panel animate-pulse" />;
  }

  const handleSaveSettings = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy("save");
    setStatusMsg(null);
    try {
      const updated = await api.updateSettings({
        ...form,
        theme,
        start_with_windows: startWithWindows,
      });
      setData(updated);
      setForm(updated.settings);
      setStatusMsg({ text: "Settings saved.", tone: "success" });
      onDataChanged();
    } catch (err) {
      setStatusMsg({ text: err instanceof Error ? err.message : "Failed to save settings.", tone: "error" });
    } finally {
      setBusy(null);
    }
  };

  const handleBurnerLogin = async () => {
    setBusy("burner");
    setStatusMsg({
      text: "Opening Instagram login window. Sign in with your BURNER account — ClipTrack will capture and validate the session automatically...",
      tone: "info",
    });
    try {
      const res = await api.burnerLogin();
      await load();
      const uname = res.session_status.username ? `@${res.session_status.username}` : `user ${res.session_status.ds_user_id ?? ""}`;
      setStatusMsg({
        text: `Burner login validated (${uname}) and saved securely in Windows Credential Locker.`,
        tone: "success",
      });
      onDataChanged();
    } catch (err) {
      setStatusMsg({ text: err instanceof Error ? err.message : "Burner login failed.", tone: "error" });
    } finally {
      setBusy(null);
    }
  };

  const handleValidateSession = async () => {
    setBusy("validate");
    setStatusMsg({ text: "Validating burner session against Instagram...", tone: "info" });
    try {
      const res = await api.burnerValidate();
      await load();
      const uname = res.session_status.username ? `@${res.session_status.username}` : `user ${res.session_status.ds_user_id ?? ""}`;
      setStatusMsg({
        text: `Session validated live! Active burner account: ${uname}.`,
        tone: "success",
      });
      onDataChanged();
    } catch (err) {
      await load();
      setStatusMsg({ text: err instanceof Error ? err.message : "Session validation failed.", tone: "error" });
    } finally {
      setBusy(null);
    }
  };

  const handleBurnerLogout = async () => {
    await api.burnerLogout();
    await load();
    setStatusMsg({ text: "Burner session cleared.", tone: "info" });
    onDataChanged();
  };

  const handleSaveMeta = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!metaAppId.trim() || !metaAppSecret.trim()) return;
    await api.saveMetaCredentials(metaAppId, metaAppSecret);
    setMetaAppSecret("");
    await load();
    setStatusMsg({ text: "Meta App credentials saved to Windows Credential Locker.", tone: "success" });
  };

  const handleTestProvider = async (provider: "session" | "ytdlp" | "graph") => {
    setBusy(`test_${provider}`);
    try {
      const res = await api.testProvider(provider, testUrl);
      setTestResults((prev) => ({ ...prev, [provider]: res }));
    } finally {
      setBusy(null);
    }
  };

  const handleExportBackup = async () => {
    const dest = await desktopBridge.saveFileDialog("cliptrack-backup.db");
    if (!dest) return;
    await api.exportBackup(dest);
    setStatusMsg({ text: `Exported database backup to ${dest}`, tone: "success" });
  };

  const handleRestoreBackup = async () => {
    const src = await desktopBridge.openFileDialog();
    if (!src) return;
    await api.restoreBackup(src);
    setStatusMsg({ text: "Database restored (previous DB safety-backed up).", tone: "success" });
    onDataChanged();
    await load();
  };

  const handleLoadDemo = async () => {
    setBusy("demo");
    try {
      const res = await api.loadDemoData();
      setStatusMsg({
        text:
          res.reels > 0
            ? `Loaded ${res.campaigns} demo campaigns, ${res.clippers} clippers, ${res.reels} reels, and ${res.snapshots} snapshots.`
            : "Demo data already loaded.",
        tone: "success",
      });
      onDataChanged();
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="space-y-5 pb-8">
      {statusMsg && (
        <div
          className={`px-4 py-2.5 rounded-2xl border text-xs ${
            statusMsg.tone === "error"
              ? "bg-rose-500/15 border-rose-400/40 text-rose-100"
              : statusMsg.tone === "success"
                ? "bg-emerald-500/15 border-emerald-400/40 text-emerald-100"
                : "bg-cyan-400/10 border-cyan-400/35 text-cyan-100"
          }`}
        >
          {statusMsg.text}
        </div>
      )}

      {/* Burner Account Login + Prominent Warning */}
      <div className="glass-panel p-5 space-y-4">
        <div className="p-3.5 rounded-2xl bg-amber-500/15 border border-amber-400/40 flex items-center gap-3">
          <ShieldAlert className="w-5 h-5 text-amber-300 shrink-0" />
          <div className="text-xs text-amber-100">
            <span className="font-semibold">Use a burner account. Never your main account.</span>{" "}
            Cookies are stored encrypted in Windows Credential Locker (DPAPI). Passwords are never requested or stored.
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="text-sm font-semibold text-white">SessionProvider (Burner Instagram Cookies)</h3>
            <p className="text-xs text-slate-400 mt-0.5">
              Status:{" "}
              {data.session_status.logged_in ? (
                <span className="text-emerald-300 font-medium">
                  {data.session_status.validated ? "Validated" : "Connected"} (
                  {data.session_status.username ? `@${data.session_status.username}` : `user ${data.session_status.ds_user_id ?? "active"}`}
                  {" · "}
                  {data.session_status.cookie_count} cookies)
                </span>
              ) : (
                <span className="text-rose-300 font-medium">Not logged in</span>
              )}{" "}
              · {data.ytdlp_status}
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => void handleBurnerLogin()}
              disabled={busy === "burner" || busy === "validate"}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-xs font-semibold bg-cyan-400/20 hover:bg-cyan-400/30 text-cyan-100 border border-cyan-400/40"
            >
              <LogIn className="w-3.5 h-3.5" />
              {busy === "burner" ? "Waiting for login..." : "Log in with Burner Account"}
            </button>
            {data.session_status.logged_in && (
              <>
                <button
                  type="button"
                  onClick={() => void handleValidateSession()}
                  disabled={busy === "validate" || busy === "burner"}
                  className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl text-xs bg-emerald-500/15 hover:bg-emerald-500/25 text-emerald-200 border border-emerald-400/35"
                >
                  <CheckCircle2 className="w-3.5 h-3.5" />
                  {busy === "validate" ? "Validating..." : "Validate Session"}
                </button>
                <button
                  type="button"
                  onClick={() => void handleBurnerLogout()}
                  className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl text-xs bg-white/5 hover:bg-white/10 text-slate-300 border border-white/10"
                >
                  <LogOut className="w-3.5 h-3.5" />
                  Clear Session
                </button>
              </>
            )}
          </div>
        </div>
      </div>

      {/* Provider Diagnostics ("Provider test" button per provider) */}
      <div className="glass-panel p-5 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="text-sm font-semibold text-white">Provider Diagnostics & Test</h3>
            <p className="text-xs text-slate-400">
              Fetches one public reel directly and reports latency, view count, and exact typed errors.
            </p>
          </div>
          <input
            value={testUrl}
            onChange={(e) => setTestUrl(e.target.value)}
            className="glass-input px-3 py-1.5 text-xs text-white w-80"
            placeholder="https://www.instagram.com/reel/Chunk8-jurw/"
          />
        </div>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
          {(["session", "ytdlp", "graph"] as const).map((prov) => {
            const tr = testResults[prov];
            const health = data.provider_health[prov];
            return (
              <div key={prov} className="p-3.5 rounded-2xl bg-white/[0.04] border border-white/10 space-y-2">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-semibold text-white capitalize">
                    {prov === "ytdlp" ? "yt-dlp" : prov === "graph" ? "Graph API" : "Session HTTP"}
                  </span>
                  <button
                    type="button"
                    onClick={() => void handleTestProvider(prov)}
                    disabled={busy === `test_${prov}`}
                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded-xl text-[11px] bg-cyan-400/15 text-cyan-200 border border-cyan-400/30"
                  >
                    <FlaskConical className="w-3 h-3" />
                    {busy === `test_${prov}` ? "Testing..." : "Provider test"}
                  </button>
                </div>
                <div className="text-[11px] text-slate-400">
                  Health: <span className="text-slate-200 uppercase">{health?.color ?? "green"}</span>
                </div>
                {tr && (
                  <div
                    className={`p-2 rounded-xl text-[11px] ${
                      tr.ok
                        ? "bg-emerald-500/15 text-emerald-200"
                        : "bg-rose-500/15 text-rose-200"
                    }`}
                  >
                    {tr.ok ? (
                      <div className="flex items-center gap-1.5">
                        <CheckCircle2 className="w-3.5 h-3.5 shrink-0" />
                        <span>
                          OK ({tr.latency_ms}ms) · {tr.views?.toLocaleString() ?? 0} views
                        </span>
                      </div>
                    ) : (
                      <div className="flex items-start gap-1.5">
                        <AlertTriangle className="w-3.5 h-3.5 shrink-0 mt-0.5" />
                        <span>
                          {tr.error_code} ({tr.latency_ms}ms): {tr.error_message}
                        </span>
                      </div>
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </div>

      {/* Meta Graph API Credentials */}
      <form onSubmit={(e) => void handleSaveMeta(e)} className="glass-panel p-5 space-y-3">
        <div className="flex items-center gap-2">
          <KeyRound className="w-4 h-4 text-cyan-300" />
          <h3 className="text-sm font-semibold text-white">Meta Developer App (GraphApiProvider)</h3>
          <span className="text-[11px] text-slate-400">
            {data.meta_configured ? "Configured in Credential Locker" : "Not configured"}
          </span>
        </div>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
          <input
            value={metaAppId}
            onChange={(e) => setMetaAppId(e.target.value)}
            placeholder="Instagram App ID"
            className="glass-input px-3 py-2 text-xs text-white"
          />
          <input
            type="password"
            value={metaAppSecret}
            onChange={(e) => setMetaAppSecret(e.target.value)}
            placeholder="Instagram App Secret (leave blank to keep existing)"
            className="glass-input px-3 py-2 text-xs text-white"
          />
          <button
            type="submit"
            className="px-4 py-2 rounded-xl text-xs font-medium bg-white/10 hover:bg-white/15 text-white border border-white/15"
          >
            Save Meta Credentials
          </button>
        </div>
      </form>

      {/* General, Rate Limits, Schedule & Cycle Estimate */}
      <form onSubmit={(e) => void handleSaveSettings(e)} className="glass-panel p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="text-sm font-semibold text-white">Schedule, Safety Rate Limits & Preferences</h3>
            <p className="text-xs text-cyan-300 mt-0.5">
              Estimated full refresh cycle: {data.cycle_estimate.summary}
            </p>
          </div>
          <button
            type="submit"
            disabled={busy === "save"}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl text-xs font-semibold bg-cyan-400/20 hover:bg-cyan-400/30 text-cyan-100 border border-cyan-400/40"
          >
            <Save className="w-3.5 h-3.5" />
            Save Settings
          </button>
        </div>

        <div className="grid grid-cols-2 md:grid-cols-4 gap-3 text-xs">
          <div>
            <label className="text-slate-300">Timezone</label>
            <select
              value={form.timezone}
              onChange={(e) => setForm({ ...form, timezone: e.target.value })}
              className="glass-input w-full mt-1 px-3 py-2 text-white"
            >
              {COMMON_TIMEZONES.map((tz) => (
                <option key={tz} value={tz} className="bg-slate-900">
                  {tz}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="text-slate-300">Default Currency</label>
            <input
              value={form.currency}
              onChange={(e) => setForm({ ...form, currency: e.target.value.toUpperCase() })}
              className="glass-input w-full mt-1 px-3 py-2 text-white"
            />
          </div>
          <div>
            <label className="text-slate-300">Theme</label>
            <select
              value={theme}
              onChange={(e) => onChangeTheme(e.target.value as "dark" | "light")}
              className="glass-input w-full mt-1 px-3 py-2 text-white"
            >
              <option value="dark" className="bg-slate-900">Dark (Liquid Glass)</option>
              <option value="light" className="bg-slate-900">Light (Frosted)</option>
            </select>
          </div>
          <div>
            <label className="text-slate-300">Tracking Duration (days)</label>
            <input
              type="number"
              min={1}
              max={365}
              value={form.tracking_days}
              onChange={(e) => setForm({ ...form, tracking_days: Number(e.target.value) })}
              className="glass-input w-full mt-1 px-3 py-2 text-white"
            />
          </div>

          <div>
            <label className="text-slate-300">Min Delay (sec)</label>
            <input
              type="number"
              min={1}
              value={form.min_delay_sec}
              onChange={(e) => setForm({ ...form, min_delay_sec: Number(e.target.value) })}
              className="glass-input w-full mt-1 px-3 py-2 text-white"
            />
          </div>
          <div>
            <label className="text-slate-300">Max Delay (sec)</label>
            <input
              type="number"
              min={1}
              value={form.max_delay_sec}
              onChange={(e) => setForm({ ...form, max_delay_sec: Number(e.target.value) })}
              className="glass-input w-full mt-1 px-3 py-2 text-white"
            />
          </div>
          <div>
            <label className="text-slate-300">Max Requests / Hour</label>
            <input
              type="number"
              min={1}
              value={form.max_per_hour}
              onChange={(e) => setForm({ ...form, max_per_hour: Number(e.target.value) })}
              className="glass-input w-full mt-1 px-3 py-2 text-white"
            />
          </div>
          <div>
            <label className="text-slate-300">Max Requests / Day</label>
            <input
              type="number"
              min={1}
              value={form.max_per_day}
              onChange={(e) => setForm({ ...form, max_per_day: Number(e.target.value) })}
              className="glass-input w-full mt-1 px-3 py-2 text-white"
            />
          </div>

          <div>
            <label className="text-slate-300">Young (&lt;48h) Interval (h)</label>
            <input
              type="number"
              step="0.5"
              min={0.5}
              value={form.refresh_young_hours}
              onChange={(e) => setForm({ ...form, refresh_young_hours: Number(e.target.value) })}
              className="glass-input w-full mt-1 px-3 py-2 text-white"
            />
          </div>
          <div>
            <label className="text-slate-300">Mid (2-14d) Interval (h)</label>
            <input
              type="number"
              step="1"
              min={1}
              value={form.refresh_mid_hours}
              onChange={(e) => setForm({ ...form, refresh_mid_hours: Number(e.target.value) })}
              className="glass-input w-full mt-1 px-3 py-2 text-white"
            />
          </div>
          <div>
            <label className="text-slate-300">Old (14-30d) Interval (h)</label>
            <input
              type="number"
              step="1"
              min={1}
              value={form.refresh_old_hours}
              onChange={(e) => setForm({ ...form, refresh_old_hours: Number(e.target.value) })}
              className="glass-input w-full mt-1 px-3 py-2 text-white"
            />
          </div>
          <div>
            <label className="text-slate-300">Provider Fallback Order</label>
            <select
              value={form.provider_order.join(",")}
              onChange={(e) =>
                setForm({
                  ...form,
                  provider_order: e.target.value.split(",") as Array<"session" | "ytdlp" | "graph">,
                })
              }
              className="glass-input w-full mt-1 px-3 py-2 text-white"
            >
              <option value="session,ytdlp" className="bg-slate-900">Session → yt-dlp</option>
              <option value="ytdlp,session" className="bg-slate-900">yt-dlp → Session</option>
            </select>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-6 pt-1">
          <label className="inline-flex items-center gap-2 text-xs text-slate-200 cursor-pointer">
            <input
              type="checkbox"
              checked={form.auto_create_clippers}
              onChange={(e) => setForm({ ...form, auto_create_clippers: e.target.checked })}
              className="accent-cyan-400"
            />
            <span>Auto-create clipper profiles from pasted links</span>
          </label>
          <label className="inline-flex items-center gap-2 text-xs text-slate-200 cursor-pointer">
            <input
              type="checkbox"
              checked={startWithWindows}
              onChange={(e) => setStartWithWindows(e.target.checked)}
              className="accent-cyan-400"
            />
            <span>Start ClipTrack automatically with Windows</span>
          </label>
        </div>
      </form>

      {/* Trash (Soft-deleted reels) */}
      <div className="glass-panel p-5 space-y-3">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Trash2 className="w-4 h-4 text-rose-300" />
            <h3 className="text-sm font-semibold text-white">Trash ({trash.length})</h3>
          </div>
          {trash.length > 0 && (
            <button
              type="button"
              onClick={() => setPurgeConfirmIds(trash.map((t) => t.id))}
              className="px-3 py-1.5 rounded-xl text-xs bg-rose-500/15 hover:bg-rose-500/25 text-rose-200 border border-rose-400/35"
            >
              Empty Trash Permanently
            </button>
          )}
        </div>
        {trash.length === 0 ? (
          <p className="text-xs text-slate-400">No soft-deleted reels in Trash.</p>
        ) : (
          <div className="space-y-2 max-h-60 overflow-y-auto pr-1">
            {trash.map((item) => (
              <div
                key={item.id}
                className="p-3 rounded-2xl bg-white/[0.04] border border-white/10 flex flex-wrap items-center justify-between gap-3 text-xs"
              >
                <div className="min-w-0">
                  <div className="font-medium text-white">
                    {item.shortcode}{" "}
                    <span className="text-slate-400 font-normal">
                      · {item.clipper_name} · {item.campaign_name}
                    </span>
                  </div>
                  <div className="text-[11px] text-slate-400 tabular-nums">
                    {item.current_views.toLocaleString()} views · {item.snapshot_count} snapshot(s)
                  </div>
                </div>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() =>
                      void api.bulkRestoreReels([item.id]).then(() => {
                        void load();
                        onDataChanged();
                      })
                    }
                    className="px-3 py-1 rounded-xl bg-cyan-400/15 hover:bg-cyan-400/25 text-cyan-200 border border-cyan-400/35"
                  >
                    Restore
                  </button>
                  <button
                    type="button"
                    onClick={() => setPurgeConfirmIds([item.id])}
                    className="px-3 py-1 rounded-xl bg-rose-500/15 hover:bg-rose-500/25 text-rose-200 border border-rose-400/35"
                  >
                    Delete permanently
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {purgeConfirmIds && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm p-4">
          <div className="glass-panel w-full max-w-md p-6 space-y-4">
            <h3 className="text-base font-semibold text-white">Permanently delete {purgeConfirmIds.length} reel(s)?</h3>
            <p className="text-xs text-rose-200">
              This will permanently purge the selected reel(s) and all of their snapshots from SQLite. This cannot be undone.
            </p>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setPurgeConfirmIds(null)}
                className="px-4 py-2 rounded-xl text-xs bg-white/5 text-slate-300"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={() =>
                  void api.purgeTrash(purgeConfirmIds).then(() => {
                    setPurgeConfirmIds(null);
                    void load();
                  })
                }
                className="px-4 py-2 rounded-xl text-xs font-semibold bg-rose-600 hover:bg-rose-500 text-white"
              >
                Delete Permanently
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Backup, Restore & Explicit Demo Data */}
      <div className="glass-panel p-5 flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2">
            <Database className="w-4 h-4 text-cyan-300" />
            <h3 className="text-sm font-semibold text-white">Database Backup & Demo Data</h3>
          </div>
          <p className="text-xs text-slate-400 mt-0.5">
            Data folder: <span className="text-slate-300">{data.data_dir}</span> · {backups.length} backup(s) stored
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => void api.createBackup().then(load)}
            className="px-3 py-2 rounded-xl text-xs bg-white/5 hover:bg-white/10 text-slate-200 border border-white/10"
          >
            Backup Now
          </button>
          <button
            type="button"
            onClick={() => void handleExportBackup()}
            className="px-3 py-2 rounded-xl text-xs bg-white/5 hover:bg-white/10 text-slate-200 border border-white/10"
          >
            Export DB...
          </button>
          <button
            type="button"
            onClick={() => void handleRestoreBackup()}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl text-xs bg-white/5 hover:bg-white/10 text-slate-200 border border-white/10"
          >
            <RotateCcw className="w-3.5 h-3.5" />
            Restore DB...
          </button>
          <button
            type="button"
            onClick={() => void handleLoadDemo()}
            disabled={busy === "demo"}
            className="px-3.5 py-2 rounded-xl text-xs font-medium bg-indigo-500/20 hover:bg-indigo-500/30 text-indigo-200 border border-indigo-400/40"
          >
            {busy === "demo" ? "Loading..." : "Load demo data"}
          </button>
        </div>
      </div>
    </div>
  );
}
