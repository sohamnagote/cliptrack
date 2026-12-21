import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Database,
  FlaskConical,
  KeyRound,
  LogIn,
  LogOut,
  Moon,
  RefreshCw,
  RotateCcw,
  Save,
  Sun,
  Trash2,
} from "lucide-react";
import { api, desktopBridge } from "../api/client";
import { pushToast } from "../components/ToastHost";
import { useMotionPreferences, usePerfDegradation } from "../motion/settings";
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
  const [showAdvanced, setShowAdvanced] = useState(false);
  const [motionPrefs, setMotionPrefs] = useMotionPreferences();
  const perfState = usePerfDegradation();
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

  const handleSaveSettings = async (e?: React.FormEvent) => {
    if (e) e.preventDefault();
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
      text: "Opening Instagram login window. Sign in with your burner account...",
      tone: "info",
    });
    try {
      const res = await api.burnerLogin();
      await load();
      const uname = res.session_status.username ? `@${res.session_status.username}` : `user ${res.session_status.ds_user_id ?? ""}`;
      setStatusMsg({
        text: `Burner login validated (${uname}) and saved in Windows Credential Locker.`,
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
    setStatusMsg({ text: "Validating burner session...", tone: "info" });
    try {
      const res = await api.burnerValidate();
      await load();
      const uname = res.session_status.username ? `@${res.session_status.username}` : `user ${res.session_status.ds_user_id ?? ""}`;
      setStatusMsg({ text: `Session active: ${uname}.`, tone: "success" });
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
    setStatusMsg({ text: "Meta credentials saved.", tone: "success" });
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
    pushToast({
      tone: "success",
      title: "Database backup saved",
      detail: dest,
      actionLabel: "Open file",
      onAction: () => void desktopBridge.openFile(dest),
      secondaryLabel: "Show in folder",
      onSecondary: () => void desktopBridge.showInFolder(dest),
    });
  };

  const handleRestoreBackup = async () => {
    const src = await desktopBridge.openFileDialog();
    if (!src) return;
    await api.restoreBackup(src);
    setStatusMsg({ text: "Database restored.", tone: "success" });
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
            ? `Loaded ${res.campaigns} campaigns, ${res.clippers} clippers, and ${res.reels} reels.`
            : "Demo data already loaded.",
        tone: "success",
      });
      onDataChanged();
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="max-w-[960px] mx-auto space-y-4 pb-10">
      {statusMsg && (
        <div
          className={`px-4 py-2.5 rounded-xl border text-xs ${
            statusMsg.tone === "error"
              ? "bg-rose-500/10 border-rose-500/30 text-rose-500 dark:text-rose-300"
              : statusMsg.tone === "success"
                ? "bg-emerald-500/10 border-emerald-500/30 text-emerald-600 dark:text-emerald-300"
                : "bg-[#0A84FF]/10 border-[#0A84FF]/30 text-[#0071E3] dark:text-[#64B5FF]"
          }`}
        >
          {statusMsg.text}
        </div>
      )}

      {/* Appearance & Motion */}
      <div className="glass-panel p-5 space-y-4">
        <div className="flex items-center justify-between gap-4">
          <div>
            <h3 className="text-sm font-semibold text-[#1D1D1F] dark:text-[#F5F5F7]">Appearance</h3>
            <p className="text-xs text-[#6E6E73] dark:text-[#8E8E93] mt-0.5">
              Dark smoked glass (#07080B) by default, or Light mode.
            </p>
          </div>
          <div className="flex items-center gap-1 p-1 rounded-xl bg-black/[0.05] dark:bg-white/[0.06] border border-black/[0.06] dark:border-white/[0.08]">
            <button
              type="button"
              onClick={() => onChangeTheme("dark")}
              className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium transition-colors ${
                theme === "dark"
                  ? "bg-white dark:bg-white/[0.15] text-[#1D1D1F] dark:text-white shadow-sm"
                  : "text-[#6E6E73] dark:text-[#8E8E93] hover:text-[#1D1D1F] dark:hover:text-white"
              }`}
            >
              <Moon className="w-3.5 h-3.5" />
              Dark
            </button>
            <button
              type="button"
              onClick={() => onChangeTheme("light")}
              className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium transition-colors ${
                theme === "light"
                  ? "bg-white text-[#1D1D1F] shadow-sm"
                  : "text-[#6E6E73] dark:text-[#8E8E93] hover:text-[#1D1D1F] dark:hover:text-white"
              }`}
            >
              <Sun className="w-3.5 h-3.5" />
              Light
            </button>
          </div>
        </div>

        <div className="pt-3 border-t border-black/[0.06] dark:border-white/[0.08] flex flex-wrap items-center justify-between gap-4 text-xs">
          <div className="flex items-center gap-2">
            <span className="text-[#6E6E73] dark:text-[#8E8E93]">Motion:</span>
            <div className="flex items-center gap-1 p-0.5 rounded-lg bg-black/[0.05] dark:bg-white/[0.06]">
              {(["full", "reduced", "off"] as const).map((mode) => (
                <button
                  key={mode}
                  type="button"
                  onClick={() => setMotionPrefs({ motion: mode })}
                  className={`px-2.5 py-1 rounded-full capitalize ${
                    motionPrefs.motion === mode
                      ? "bg-[#0066cc] text-white font-medium"
                      : "text-[#6E6E73] dark:text-[#8E8E93]"
                  }`}
                >
                  {mode}
                </button>
              ))}
            </div>
          </div>

          <div className="flex items-center gap-2">
            <span className="text-[#6E6E73] dark:text-[#8E8E93]">Performance:</span>
            <select
              value={motionPrefs.performanceMode}
              onChange={(e) =>
                setMotionPrefs({ performanceMode: e.target.value as "auto" | "always" | "off" })
              }
              aria-label="Performance mode"
              className="glass-input px-2.5 py-1 text-xs"
            >
              <option value="auto" className="bg-slate-900">Auto (Tier {perfState.tier})</option>
              <option value="always" className="bg-slate-900">Always on</option>
              <option value="off" className="bg-slate-900">Off</option>
            </select>
          </div>
        </div>
        {perfState.reason && motionPrefs.performanceMode === "auto" && (
          <p className="text-[11px] text-amber-300">
            Performance auto-stepped down: {perfState.reason}
          </p>
        )}
      </div>

      {/* Instagram Burner Session */}
      <div className="glass-panel p-5 flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2">
            <span
              className={`w-2 h-2 rounded-full ${
                data.session_status.logged_in ? "bg-emerald-500" : "bg-rose-500"
              }`}
            />
            <h3 className="text-sm font-semibold text-[#1D1D1F] dark:text-[#F5F5F7]">Instagram Session</h3>
          </div>
          <p className="text-xs text-[#6E6E73] dark:text-[#8E8E93] mt-0.5">
            {data.session_status.logged_in
              ? `Connected as ${
                  data.session_status.username
                    ? `@${data.session_status.username}`
                    : `user ${data.session_status.ds_user_id ?? "active"}`
                } (${data.session_status.cookie_count} cookies)`
              : "Not connected"}{" "}
            · Use a burner account (stored encrypted in Windows Credential Locker).
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => void handleBurnerLogin()}
            disabled={busy === "burner" || busy === "validate"}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-full text-xs font-medium bg-[#0066cc] hover:bg-[#0071e3] text-white transition-colors"
          >
            <LogIn className="w-3.5 h-3.5" />
            {busy === "burner" ? "Waiting..." : "Log in with Burner"}
          </button>
          {data.session_status.logged_in && (
            <>
              <button
                type="button"
                onClick={() => void handleValidateSession()}
                disabled={busy === "validate" || busy === "burner"}
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl text-xs font-medium bg-black/[0.05] dark:bg-white/[0.08] hover:bg-black/[0.09] dark:hover:bg-white/[0.12] text-[#1D1D1F] dark:text-[#F5F5F7]"
              >
                <CheckCircle2 className="w-3.5 h-3.5 text-emerald-500" />
                {busy === "validate" ? "Validating..." : "Validate"}
              </button>
              <button
                type="button"
                onClick={() => void handleBurnerLogout()}
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl text-xs bg-black/[0.04] dark:bg-white/[0.05] hover:bg-black/[0.08] dark:hover:bg-white/[0.1] text-[#6E6E73] dark:text-[#8E8E93]"
              >
                <LogOut className="w-3.5 h-3.5" />
                Clear
              </button>
            </>
          )}
        </div>
      </div>

      {/* Preferences */}
      <form onSubmit={(e) => void handleSaveSettings(e)} className="glass-panel p-5 space-y-4">
        <div className="flex items-center justify-between gap-2">
          <div>
            <h3 className="text-sm font-semibold text-[#1D1D1F] dark:text-[#F5F5F7]">Preferences</h3>
            <p className="text-xs text-[#6E6E73] dark:text-[#8E8E93] mt-0.5">
              Refresh cycle: {data.cycle_estimate.summary}
            </p>
          </div>
          <button
            type="submit"
            disabled={busy === "save"}
            className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-full text-xs font-medium bg-[#0066cc] hover:bg-[#0071e3] text-white transition-colors"
          >
            <Save className="w-3.5 h-3.5" />
            Save
          </button>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-xs">
          <div>
            <label className="text-[#6E6E73] dark:text-[#8E8E93]">Timezone</label>
            <select
              value={form.timezone}
              onChange={(e) => setForm({ ...form, timezone: e.target.value })}
              className="glass-input w-full mt-1 px-3 py-2"
            >
              {COMMON_TIMEZONES.map((tz) => (
                <option key={tz} value={tz} className="bg-white dark:bg-[#161619] text-[#1D1D1F] dark:text-[#F5F5F7]">
                  {tz}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="text-[#6E6E73] dark:text-[#8E8E93]">Currency</label>
            <input
              value={form.currency}
              onChange={(e) => setForm({ ...form, currency: e.target.value.toUpperCase() })}
              className="glass-input w-full mt-1 px-3 py-2"
            />
          </div>
          <div>
            <label className="text-[#6E6E73] dark:text-[#8E8E93]">Provider Order</label>
            <select
              value={form.provider_order.join(",")}
              onChange={(e) =>
                setForm({
                  ...form,
                  provider_order: e.target.value.split(",") as Array<"session" | "ytdlp" | "graph">,
                })
              }
              className="glass-input w-full mt-1 px-3 py-2"
            >
              <option value="session,ytdlp" className="bg-white dark:bg-[#161619] text-[#1D1D1F] dark:text-[#F5F5F7]">
                Session → yt-dlp
              </option>
              <option value="ytdlp,session" className="bg-white dark:bg-[#161619] text-[#1D1D1F] dark:text-[#F5F5F7]">
                yt-dlp → Session
              </option>
            </select>
          </div>
          <div>
            <label className="text-[#6E6E73] dark:text-[#8E8E93]">Copy format</label>
            <select
              value={form.copy_format ?? "blank_line"}
              onChange={(e) =>
                setForm({
                  ...form,
                  copy_format: e.target.value as "blank_line" | "no_gap" | "numbered",
                })
              }
              aria-label="Copy format"
              className="glass-input w-full mt-1 px-3 py-2"
            >
              <option value="blank_line" className="bg-white dark:bg-[#161619] text-[#1D1D1F] dark:text-[#F5F5F7]">
                Blank line between (default)
              </option>
              <option value="no_gap" className="bg-white dark:bg-[#161619] text-[#1D1D1F] dark:text-[#F5F5F7]">
                No gap (one per line)
              </option>
              <option value="numbered" className="bg-white dark:bg-[#161619] text-[#1D1D1F] dark:text-[#F5F5F7]">
                Numbered (1. link)
              </option>
            </select>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-6 pt-1">
          <label className="inline-flex items-center gap-2 text-xs text-[#1D1D1F] dark:text-[#F5F5F7] cursor-pointer">
            <input
              type="checkbox"
              checked={form.auto_create_clippers}
              onChange={(e) => setForm({ ...form, auto_create_clippers: e.target.checked })}
              className="accent-[#0A84FF]"
            />
            <span>Auto-create clipper profiles from pasted links</span>
          </label>
          <label className="inline-flex items-center gap-2 text-xs text-[#1D1D1F] dark:text-[#F5F5F7] cursor-pointer">
            <input
              type="checkbox"
              checked={startWithWindows}
              onChange={(e) => setStartWithWindows(e.target.checked)}
              className="accent-[#0A84FF]"
            />
            <span>Start ClipTrack with Windows</span>
          </label>
        </div>
      </form>

      {/* Data & Backup */}
      <div className="glass-panel p-5 flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2">
            <Database className="w-4 h-4 text-[#0A84FF]" />
            <h3 className="text-sm font-semibold text-[#1D1D1F] dark:text-[#F5F5F7]">Data & Backup</h3>
          </div>
          <p className="text-xs text-[#6E6E73] dark:text-[#8E8E93] mt-0.5 tabular-nums">
            {backups.length} local backup(s) stored
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => void api.createBackup().then(load)}
            className="px-3 py-1.5 rounded-xl text-xs font-medium bg-black/[0.05] dark:bg-white/[0.07] hover:bg-black/[0.09] dark:hover:bg-white/[0.12] text-[#1D1D1F] dark:text-[#F5F5F7]"
          >
            Backup Now
          </button>
          <button
            type="button"
            onClick={() => void handleExportBackup()}
            className="px-3 py-1.5 rounded-xl text-xs font-medium bg-black/[0.05] dark:bg-white/[0.07] hover:bg-black/[0.09] dark:hover:bg-white/[0.12] text-[#1D1D1F] dark:text-[#F5F5F7]"
          >
            Export DB
          </button>
          <button
            type="button"
            onClick={() => void handleRestoreBackup()}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-medium bg-black/[0.05] dark:bg-white/[0.07] hover:bg-black/[0.09] dark:hover:bg-white/[0.12] text-[#1D1D1F] dark:text-[#F5F5F7]"
          >
            <RotateCcw className="w-3.5 h-3.5" />
            Restore
          </button>
          <button
            type="button"
            onClick={() => void handleLoadDemo()}
            disabled={busy === "demo"}
            className="px-3 py-1.5 rounded-xl text-xs font-medium bg-black/[0.05] dark:bg-white/[0.07] hover:bg-black/[0.09] dark:hover:bg-white/[0.12] text-[#0071E3] dark:text-[#0A84FF]"
          >
            {busy === "demo" ? "Loading..." : "Load demo data"}
          </button>
        </div>
      </div>

      {/* Trash (only visible when non-empty) */}
      {trash.length > 0 && (
        <div className="glass-panel p-5 space-y-3">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <Trash2 className="w-4 h-4 text-rose-500" />
              <h3 className="text-sm font-semibold text-[#1D1D1F] dark:text-[#F5F5F7]">Trash ({trash.length})</h3>
            </div>
            <button
              type="button"
              onClick={() => setPurgeConfirmIds(trash.map((t) => t.id))}
              className="px-3 py-1.5 rounded-xl text-xs bg-rose-500/10 hover:bg-rose-500/20 text-rose-500 border border-rose-500/25"
            >
              Empty Trash
            </button>
          </div>
          <div className="space-y-2 max-h-52 overflow-y-auto pr-1">
            {trash.map((item) => (
              <div
                key={item.id}
                className="p-3 rounded-xl bg-black/[0.03] dark:bg-white/[0.04] border border-black/[0.06] dark:border-white/[0.08] flex flex-wrap items-center justify-between gap-3 text-xs"
              >
                <div className="min-w-0">
                  <div className="font-medium text-[#1D1D1F] dark:text-[#F5F5F7]">
                    {item.shortcode}{" "}
                    <span className="text-[#6E6E73] dark:text-[#8E8E93] font-normal">
                      · {item.clipper_name} · {item.campaign_name}
                    </span>
                  </div>
                  <div className="text-[11px] text-[#6E6E73] dark:text-[#8E8E93] tabular-nums">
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
                    className="px-3 py-1 rounded-lg bg-[#0A84FF]/15 text-[#0071E3] dark:text-[#0A84FF]"
                  >
                    Restore
                  </button>
                  <button
                    type="button"
                    onClick={() => setPurgeConfirmIds([item.id])}
                    className="px-3 py-1 rounded-lg bg-rose-500/10 text-rose-500"
                  >
                    Delete
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Advanced (collapsible so Settings stays minimal) */}
      <div className="glass-panel overflow-hidden">
        <button
          type="button"
          onClick={() => setShowAdvanced((v) => !v)}
          className="w-full px-5 py-3.5 flex items-center justify-between text-xs font-medium text-[#6E6E73] dark:text-[#8E8E93] hover:text-[#1D1D1F] dark:hover:text-[#F5F5F7] transition-colors"
        >
          <span>Advanced (Rate Limits, Provider Diagnostics & Meta Graph API)</span>
          {showAdvanced ? <ChevronDown className="w-4 h-4" /> : <ChevronRight className="w-4 h-4" />}
        </button>

        {showAdvanced && (
          <div className="px-5 pb-5 pt-2 space-y-5 border-t border-black/[0.06] dark:border-white/[0.08]">
            {/* Tracking Intervals & Safety Rate Limits */}
            <div className="space-y-3">
              <div className="flex items-center justify-between">
                <h4 className="text-xs font-semibold text-[#1D1D1F] dark:text-[#F5F5F7]">
                  Tracking Intervals & Rate Limits
                </h4>
                <button
                  type="button"
                  onClick={() => void handleSaveSettings()}
                  disabled={busy === "save"}
                  className="px-3 py-1 rounded-lg text-xs font-medium bg-[#0A84FF] text-white"
                >
                  Apply
                </button>
              </div>
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs">
                <div>
                  <label className="text-[#6E6E73] dark:text-[#8E8E93]">Tracking (days)</label>
                  <input
                    type="number"
                    min={1}
                    max={365}
                    value={form.tracking_days}
                    onChange={(e) => setForm({ ...form, tracking_days: Number(e.target.value) })}
                    className="glass-input w-full mt-1 px-2.5 py-1.5"
                  />
                </div>
                <div>
                  <label className="text-[#6E6E73] dark:text-[#8E8E93]">Min Delay (s)</label>
                  <input
                    type="number"
                    min={0.5}
                    step={0.1}
                    value={form.min_delay_sec}
                    onChange={(e) => setForm({ ...form, min_delay_sec: Number(e.target.value) })}
                    className="glass-input w-full mt-1 px-2.5 py-1.5"
                  />
                </div>
                <div>
                  <label className="text-[#6E6E73] dark:text-[#8E8E93]">Max Delay (s)</label>
                  <input
                    type="number"
                    min={1}
                    step={0.5}
                    value={form.max_delay_sec}
                    onChange={(e) => setForm({ ...form, max_delay_sec: Number(e.target.value) })}
                    className="glass-input w-full mt-1 px-2.5 py-1.5"
                  />
                </div>
                <div>
                  <label className="text-[#6E6E73] dark:text-[#8E8E93]">Max Req / Hour</label>
                  <input
                    type="number"
                    min={1}
                    value={form.max_per_hour}
                    onChange={(e) => setForm({ ...form, max_per_hour: Number(e.target.value) })}
                    className="glass-input w-full mt-1 px-2.5 py-1.5"
                  />
                </div>
                <div>
                  <label className="text-[#6E6E73] dark:text-[#8E8E93]">Max Req / Day</label>
                  <input
                    type="number"
                    min={1}
                    value={form.max_per_day}
                    onChange={(e) => setForm({ ...form, max_per_day: Number(e.target.value) })}
                    className="glass-input w-full mt-1 px-2.5 py-1.5"
                  />
                </div>
                <div>
                  <label className="text-[#6E6E73] dark:text-[#8E8E93]">&lt;48h Interval (h)</label>
                  <input
                    type="number"
                    step="0.5"
                    min={0.5}
                    value={form.refresh_young_hours}
                    onChange={(e) => setForm({ ...form, refresh_young_hours: Number(e.target.value) })}
                    className="glass-input w-full mt-1 px-2.5 py-1.5"
                  />
                </div>
                <div>
                  <label className="text-[#6E6E73] dark:text-[#8E8E93]">2-14d Interval (h)</label>
                  <input
                    type="number"
                    step="1"
                    min={1}
                    value={form.refresh_mid_hours}
                    onChange={(e) => setForm({ ...form, refresh_mid_hours: Number(e.target.value) })}
                    className="glass-input w-full mt-1 px-2.5 py-1.5"
                  />
                </div>
                <div>
                  <label className="text-[#6E6E73] dark:text-[#8E8E93]">14-30d Interval (h)</label>
                  <input
                    type="number"
                    step="1"
                    min={1}
                    value={form.refresh_old_hours}
                    onChange={(e) => setForm({ ...form, refresh_old_hours: Number(e.target.value) })}
                    className="glass-input w-full mt-1 px-2.5 py-1.5"
                  />
                </div>
              </div>
            </div>

            {/* Provider Diagnostics */}
            <div className="space-y-2.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h4 className="text-xs font-semibold text-[#1D1D1F] dark:text-[#F5F5F7]">Provider Diagnostics</h4>
                <input
                  value={testUrl}
                  onChange={(e) => setTestUrl(e.target.value)}
                  className="glass-input px-3 py-1.5 text-xs w-72"
                  placeholder="https://www.instagram.com/reel/Chunk8-jurw/"
                />
              </div>
              <div className="grid grid-cols-1 md:grid-cols-3 gap-2.5">
                {(["session", "ytdlp", "graph"] as const).map((prov) => {
                  const tr = testResults[prov];
                  const health = data.provider_health[prov];
                  return (
                    <div
                      key={prov}
                      className="p-3 rounded-xl bg-black/[0.03] dark:bg-white/[0.04] border border-black/[0.06] dark:border-white/[0.08] space-y-2"
                    >
                      <div className="flex items-center justify-between">
                        <span className="text-xs font-medium text-[#1D1D1F] dark:text-[#F5F5F7]">
                          {prov === "ytdlp" ? "yt-dlp" : prov === "graph" ? "Graph API" : "Session HTTP"}
                        </span>
                        <button
                          type="button"
                          onClick={() => void handleTestProvider(prov)}
                          disabled={busy === `test_${prov}`}
                          className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-[11px] bg-[#0A84FF]/15 text-[#0071E3] dark:text-[#0A84FF]"
                        >
                          <FlaskConical className="w-3 h-3" />
                          {busy === `test_${prov}` ? "Testing..." : "Test"}
                        </button>
                      </div>
                      <div className="text-[11px] text-[#6E6E73] dark:text-[#8E8E93]">
                        Health: <span className="uppercase">{health?.color ?? "green"}</span>
                      </div>
                      {tr && (
                        <div
                          className={`p-2 rounded-lg text-[11px] ${
                            tr.ok ? "bg-emerald-500/10 text-emerald-600 dark:text-emerald-300" : "bg-rose-500/10 text-rose-500 dark:text-rose-300"
                          }`}
                        >
                          {tr.ok ? (
                            <span>OK ({tr.latency_ms}ms) · {tr.views?.toLocaleString() ?? 0} views</span>
                          ) : (
                            <span className="flex items-start gap-1">
                              <AlertTriangle className="w-3.5 h-3.5 shrink-0 mt-0.5" />
                              {tr.error_code} ({tr.latency_ms}ms): {tr.error_message}
                            </span>
                          )}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>

            {/* Meta Graph API */}
            <form onSubmit={(e) => void handleSaveMeta(e)} className="space-y-2">
              <div className="flex items-center gap-2 text-xs">
                <KeyRound className="w-3.5 h-3.5 text-[#0A84FF]" />
                <span className="font-semibold text-[#1D1D1F] dark:text-[#F5F5F7]">Meta Developer App</span>
                <span className="text-[#6E6E73] dark:text-[#8E8E93]">
                  {data.meta_configured ? "Configured" : "Not configured"}
                </span>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
                <input
                  value={metaAppId}
                  onChange={(e) => setMetaAppId(e.target.value)}
                  placeholder="Instagram App ID"
                  className="glass-input px-3 py-1.5 text-xs"
                />
                <input
                  type="password"
                  value={metaAppSecret}
                  onChange={(e) => setMetaAppSecret(e.target.value)}
                  placeholder="App Secret (blank to keep)"
                  className="glass-input px-3 py-1.5 text-xs"
                />
                <button
                  type="submit"
                  className="px-3 py-1.5 rounded-xl text-xs font-medium bg-black/[0.06] dark:bg-white/[0.08] text-[#1D1D1F] dark:text-[#F5F5F7]"
                >
                  Save Meta Credentials
                </button>
              </div>
            </form>

            <p className="text-[11px] text-[#6E6E73] dark:text-[#8E8E93]">
              Data folder: {data.data_dir} · {data.ytdlp_status}
            </p>
          </div>
        )}
      </div>

      {/* About (version & mandatory update check, no disable/skip toggle) */}
      <AboutSection />

      {purgeConfirmIds && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-sm p-4">
          <div className="glass-panel w-full max-w-md p-6 space-y-4">
            <h3 className="text-base font-semibold text-[#1D1D1F] dark:text-[#F5F5F7]">
              Permanently delete {purgeConfirmIds.length} reel(s)?
            </h3>
            <p className="text-xs text-rose-500 dark:text-rose-300">
              This will permanently purge the selected reel(s) and all of their snapshots from SQLite.
            </p>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setPurgeConfirmIds(null)}
                className="px-4 py-2 rounded-xl text-xs bg-black/[0.05] dark:bg-white/[0.07] text-[#1D1D1F] dark:text-[#F5F5F7]"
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
    </div>
  );
}

function AboutSection() {
  const [info, setInfo] = useState<import("../types").UpdateStatusInfo | null>(null);
  const [checking, setChecking] = useState(false);

  useEffect(() => {
    void api
      .getUpdateStatus()
      .then(setInfo)
      .catch(() => {});
  }, []);

  const handleCheck = async () => {
    setChecking(true);
    try {
      const next = await api.checkForUpdate();
      setInfo(next);
      if (next.state === "UP_TO_DATE") {
        pushToast({ tone: "success", title: `ClipTrack v${next.current_version} is up to date` });
      }
    } catch (err) {
      pushToast({
        tone: "error",
        title: "Update check failed",
        detail: err instanceof Error ? err.message : "Could not reach update server.",
      });
    } finally {
      setChecking(false);
    }
  };

  return (
    <div className="glass-panel p-5 flex flex-wrap items-center justify-between gap-4">
      <div>
        <h3 className="text-sm font-semibold text-[#1D1D1F] dark:text-[#F5F5F7]">About</h3>
        <p className="text-xs text-[#6E6E73] dark:text-[#8E8E93] mt-0.5 tabular-nums">
          Version {info ? `v${info.current_version}` : "—"} · Last checked:{" "}
          {info?.last_success_utc ? new Date(info.last_success_utc).toLocaleString() : "Never"}
        </p>
      </div>
      <button
        type="button"
        onClick={() => void handleCheck()}
        disabled={checking}
        className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-xs font-medium bg-black/[0.06] dark:bg-white/[0.08] hover:bg-black/[0.1] dark:hover:bg-white/[0.14] text-[#1D1D1F] dark:text-[#F5F5F7] disabled:opacity-60"
      >
        <RefreshCw className={`w-3.5 h-3.5 ${checking ? "animate-spin" : ""}`} />
        {checking ? "Checking..." : "Check now"}
      </button>
    </div>
  );
}
