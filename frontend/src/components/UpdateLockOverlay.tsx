import { useEffect, useState } from "react";
import { AlertTriangle, Download, HardDriveDownload, RefreshCw, ShieldAlert, WifiOff } from "lucide-react";
import { api, desktopBridge } from "../api/client";
import type { UpdateStatusInfo } from "../types";
import { pushToast } from "./ToastHost";

interface UpdateLockOverlayProps {
  status: UpdateStatusInfo;
  onStatusChange: (next: UpdateStatusInfo) => void;
}

function formatBytes(bytes?: number | null): string {
  if (!bytes || bytes <= 0) return "—";
  const mb = bytes / (1024 * 1024);
  return `${mb.toFixed(1)} MB`;
}

export function UpdateLockOverlay({ status, onStatusChange }: UpdateLockOverlayProps) {
  const [countdown, setCountdown] = useState<number>(status.countdown_seconds ?? 15);
  const [busy, setBusy] = useState(false);

  const isUpdateRequired = status.state === "UPDATE_REQUIRED";
  const isOfflineExpired = status.state === "OFFLINE_EXPIRED";
  const showCountdown =
    isUpdateRequired &&
    Boolean(status.discovered_while_running) &&
    !status.downloading &&
    !status.installing &&
    !status.error;

  const handleStartUpdate = async () => {
    if (busy || status.downloading || status.installing) return;
    setBusy(true);
    try {
      await api.startUpdate();
      const next = await api.getUpdateStatus();
      onStatusChange(next);
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Failed to start update.";
      pushToast({ tone: "error", title: "Update failed", detail: msg });
      const next = await api.getUpdateStatus().catch(() => null);
      if (next) onStatusChange(next);
    } finally {
      setBusy(false);
    }
  };

  const handleRetryCheck = async () => {
    setBusy(true);
    try {
      const next = await api.checkForUpdate();
      onStatusChange(next);
    } catch (err) {
      pushToast({
        tone: "error",
        title: "Update check failed",
        detail: err instanceof Error ? err.message : "Could not reach update server.",
      });
    } finally {
      setBusy(false);
    }
  };

  const handleExportBackup = async () => {
    const dest = await desktopBridge.saveFileDialog("cliptrack-pre-update-backup.db");
    if (!dest) return;
    try {
      await api.exportBackup(dest);
      pushToast({ tone: "success", title: "Backup saved", detail: dest });
    } catch (err) {
      pushToast({
        tone: "error",
        title: "Backup failed",
        detail: err instanceof Error ? err.message : "Could not export backup.",
      });
    }
  };

  // Auto-install countdown when discovered while running (skippable, not cancellable).
  useEffect(() => {
    if (!showCountdown) return;
    setCountdown(status.countdown_seconds ?? 15);
    const id = window.setInterval(() => {
      setCountdown((prev) => {
        if (prev <= 1) {
          window.clearInterval(id);
          void handleStartUpdate();
          return 0;
        }
        return prev - 1;
      });
    }, 1000);
    return () => window.clearInterval(id);
  }, [showCountdown, status.latest_version]);

  if (!isUpdateRequired && !isOfflineExpired) {
    return null;
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label={isUpdateRequired ? "ClipTrack update required" : "Internet connection required"}
      className="fixed inset-0 z-[100] flex items-center justify-center bg-black/90 backdrop-blur-xl p-6"
    >
      <div className="glass-panel w-full max-w-lg p-6 space-y-5 border border-white/15 bg-[#111216] text-white shadow-2xl">
        <div className="flex items-start gap-3">
          <div
            className={`w-10 h-10 rounded-2xl flex items-center justify-center shrink-0 ${
              isUpdateRequired
                ? "bg-[#0071e3]/20 text-[#2997ff] border border-[#2997ff]/30"
                : "bg-amber-500/20 text-amber-300 border border-amber-400/30"
            }`}
          >
            {isUpdateRequired ? (
              <ShieldAlert className="w-5 h-5" />
            ) : (
              <WifiOff className="w-5 h-5" />
            )}
          </div>
          <div className="min-w-0">
            <h2 className="text-lg font-semibold tracking-tight">
              {isUpdateRequired ? "Update Required" : "Connect to Verify Updates"}
            </h2>
            <p className="text-xs text-[#98a2b3] mt-0.5">
              {isUpdateRequired
                ? "This version of ClipTrack must be updated before you can continue."
                : "Connect to the internet to verify updates. ClipTrack has been offline for 7 or more days."}
            </p>
          </div>
        </div>

        {isUpdateRequired && (
          <>
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <span className="px-2.5 py-1 rounded-full bg-white/10 text-[#d0d5dd] tabular-nums">
                v{status.current_version}
              </span>
              <span className="text-[#98a2b3]">→</span>
              <span className="px-2.5 py-1 rounded-full bg-[#0071e3]/20 text-[#64b5ff] border border-[#2997ff]/30 font-semibold tabular-nums">
                v{status.latest_version || "latest"}
              </span>
              {status.installer_size_bytes ? (
                <span className="text-[#98a2b3] ml-auto tabular-nums">
                  {formatBytes(status.installer_size_bytes)}
                </span>
              ) : null}
            </div>

            {status.notes_markdown && (
              <div className="rounded-xl bg-white/[0.04] border border-white/10 p-3 max-h-40 overflow-y-auto ct-scroll-main">
                <div className="text-[11px] font-medium text-[#98a2b3] mb-1">Release notes</div>
                <pre className="text-xs text-[#e4e7ec] whitespace-pre-wrap font-sans leading-relaxed">
                  {status.notes_markdown}
                </pre>
              </div>
            )}

            {(status.downloading || status.installing) && (
              <div className="space-y-1.5">
                <div className="flex items-center justify-between text-xs text-[#d0d5dd] tabular-nums">
                  <span>
                    {status.installing ? "Installing update & restarting..." : "Downloading verified installer..."}
                  </span>
                  <span>{Math.round(status.download_percent ?? 0)}%</span>
                </div>
                <div className="h-2 rounded-full bg-white/10 overflow-hidden">
                  <div
                    className="h-full bg-[#0071e3] transition-[width] duration-150"
                    style={{ width: `${Math.min(100, Math.max(0, status.download_percent ?? 0))}%` }}
                  />
                </div>
              </div>
            )}

            {showCountdown && (
              <div className="text-xs text-amber-300 flex items-center gap-2 tabular-nums">
                <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
                <span>Installing automatically in {countdown}s...</span>
              </div>
            )}
          </>
        )}

        {(status.error || status.technical_detail) && (
          <div className="rounded-xl bg-rose-500/10 border border-rose-500/30 p-3 text-xs space-y-1">
            {status.error && <div className="text-rose-200 font-medium">{status.error}</div>}
            {status.technical_detail && (
              <div className="text-rose-300/80 text-[11px] break-all font-mono">
                {status.technical_detail}
              </div>
            )}
          </div>
        )}

        <div className="flex flex-wrap items-center justify-end gap-2 pt-1">
          <button
            type="button"
            onClick={() => void handleExportBackup()}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-xs font-medium bg-white/10 hover:bg-white/15 text-white"
          >
            <HardDriveDownload className="w-3.5 h-3.5" />
            Export backup
          </button>

          {isOfflineExpired ? (
            <button
              type="button"
              onClick={() => void handleRetryCheck()}
              disabled={busy}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl text-xs font-semibold bg-[#0071e3] hover:bg-[#0077ed] text-white disabled:opacity-60"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${busy ? "animate-spin" : ""}`} />
              Retry
            </button>
          ) : (
            <button
              type="button"
              onClick={() => void handleStartUpdate()}
              disabled={busy || status.downloading || status.installing}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl text-xs font-semibold bg-[#0071e3] hover:bg-[#0077ed] text-white disabled:opacity-60"
            >
              <Download className="w-3.5 h-3.5" />
              {status.downloading || status.installing ? "Updating..." : "Update now"}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
