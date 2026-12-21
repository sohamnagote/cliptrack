import { useCallback, useEffect, useState } from "react";
import { AnimatePresence, LazyMotion, MotionConfig, domAnimation, m } from "framer-motion";
import { api } from "./api/client";
import { TitleBar } from "./components/TitleBar";
import { ToastHost, pushToast } from "./components/ToastHost";
import { UpdateLockOverlay } from "./components/UpdateLockOverlay";
import { DevFpsOverlay } from "./motion/DevFpsOverlay";
import { MotionLab } from "./motion/MotionLab";
import { useMotionPreferences } from "./motion/settings";
import { DURATIONS, EASINGS } from "./motion/tokens";
import { CampaignsScreen } from "./screens/CampaignsScreen";
import { ClippersScreen } from "./screens/ClippersScreen";
import { DashboardScreen } from "./screens/DashboardScreen";
import { ReelsScreen } from "./screens/ReelsScreen";
import { SettingsScreen } from "./screens/SettingsScreen";
import type { HealthResponse, NavTab, UpdateStatusInfo } from "./types";

export function App() {
  const [activeTab, setActiveTab] = useState<NavTab>("dashboard");
  const [rangeExpr, setRangeExpr] = useState<string>("7D");
  const [needsManualFilter, setNeedsManualFilter] = useState<boolean>(false);
  const [selectedClipperId, setSelectedClipperId] = useState<number | null>(null);
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [updateStatus, setUpdateStatus] = useState<UpdateStatusInfo | null>(null);
  const [postUpdateShown, setPostUpdateShown] = useState(false);
  const [theme, setTheme] = useState<"dark" | "light">(() => {
    try {
      return window.localStorage.getItem("ct_theme") === "light" ? "light" : "dark";
    } catch {
      return "dark";
    }
  });
  const [shortcutsOpen, setShortcutsOpen] = useState(false);
  const [motionLabOpen, setMotionLabOpen] = useState(
    () =>
      typeof window !== "undefined" &&
      (window.location.pathname === "/motion-lab" || window.location.hash === "#motion-lab")
  );
  const [motionPrefs] = useMotionPreferences();

  const pollHealth = useCallback(async () => {
    try {
      const [h, upd] = await Promise.all([
        api.health(),
        api.getUpdateStatus().catch(() => null),
      ]);
      setHealth(h);
      if (upd) {
        setUpdateStatus(upd);
        if (upd.post_update_notes && !postUpdateShown) {
          setPostUpdateShown(true);
          pushToast({
            tone: "success",
            title: `Updated to v${upd.current_version}`,
            detail: upd.post_update_notes.slice(0, 140),
          });
        }
      }
    } catch {
      // Ignore transient startup poll failure
    }
  }, [postUpdateShown]);

  useEffect(() => {
    void pollHealth();
    void api
      .getSettings()
      .then((s) => {
        setTheme(s.settings.theme);
      })
      .catch(() => {});
    const id = window.setInterval(() => {
      void pollHealth();
    }, 8000);
    return () => window.clearInterval(id);
  }, [pollHealth]);

  useEffect(() => {
    const root = document.documentElement;
    if (theme === "light") {
      root.classList.remove("dark");
      root.classList.add("light");
    } else {
      root.classList.remove("light");
      root.classList.add("dark");
    }
    try {
      window.localStorage.setItem("ct_theme", theme);
    } catch {
      // Ignore storage errors
    }
    void window.pywebview?.api?.set_titlebar_theme?.(theme);
  }, [theme]);

  const handleNavigate = (tab: NavTab, opts?: { needsManualOnly?: boolean }) => {
    setNeedsManualFilter(Boolean(opts?.needsManualOnly));
    if (tab !== "clippers") {
      setSelectedClipperId(null);
    }
    setActiveTab(tab);
  };

  const handleRefreshAll = async () => {
    await api.refreshAll();
    void pollHealth();
  };

  const handleTogglePause = async () => {
    const nextPaused = !(health?.sync.paused ?? false);
    await api.togglePause(nextPaused);
    await pollHealth();
  };

  const handleThemeChange = async (next: "dark" | "light") => {
    setTheme(next);
    await api.updateSettings({ theme: next });
  };

  // Global keyboard shortcuts (?, Ctrl+R, Ctrl+E, Ctrl+F, Esc)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      const inInput =
        target?.tagName === "INPUT" ||
        target?.tagName === "TEXTAREA" ||
        target?.tagName === "SELECT" ||
        target?.isContentEditable;

      if (e.key === "Escape" && shortcutsOpen) {
        setShortcutsOpen(false);
        return;
      }
      if (e.key === "?" && !inInput) {
        e.preventDefault();
        setShortcutsOpen((v) => !v);
        return;
      }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "r") {
        e.preventDefault();
        void handleRefreshAll();
        return;
      }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "f") {
        const searchInput = document.querySelector<HTMLInputElement>(
          'input[type="search"], input[placeholder*="Search"], input[placeholder*="filter"], input[placeholder*="last 10"]'
        );
        if (searchInput) {
          e.preventDefault();
          searchInput.focus();
        }
        return;
      }
      if ((e.ctrlKey || e.metaKey) && e.shiftKey && e.key.toLowerCase() === "l") {
        e.preventDefault();
        setMotionLabOpen((v) => !v);
        return;
      }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "e") {
        const exportBtn = document.querySelector<HTMLButtonElement>(
          'button[aria-label^="Export "]'
        );
        if (exportBtn) {
          e.preventDefault();
          exportBtn.click();
        }
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [shortcutsOpen]);

  const reducedSetting =
    motionPrefs.motion === "off" ? "always" : motionPrefs.motion === "reduced" ? "user" : "never";

  return (
    <LazyMotion features={domAnimation}>
      <MotionConfig reducedMotion={reducedSetting}>
        <div className="relative h-screen w-screen overflow-hidden flex flex-col bg-[#F5F5F7] dark:bg-black text-[#1D1D1F] dark:text-white font-sans">

          <TitleBar
            activeTab={activeTab}
            onSelectTab={(tab) => {
              setMotionLabOpen(false);
              handleNavigate(tab);
            }}
            health={health}
            onRefreshAll={() => void handleRefreshAll()}
            onTogglePause={() => void handleTogglePause()}
            version={updateStatus?.current_version}
          />

          {updateStatus?.state === "OFFLINE_GRACE" && (
            <div className="shrink-0 px-4 py-1.5 bg-amber-500/15 border-b border-amber-400/25 text-amber-200 text-xs text-center tabular-nums">
              Can&apos;t check for updates, {updateStatus.grace_days_left ?? 7} day(s) left.
            </div>
          )}

          {updateStatus && (
            <UpdateLockOverlay status={updateStatus} onStatusChange={setUpdateStatus} />
          )}

          <main className="flex-1 overflow-y-auto ct-scroll-main py-5">
            <div className="ct-container">
              {motionLabOpen ? (
                <MotionLab onClose={() => setMotionLabOpen(false)} />
              ) : (
                <AnimatePresence mode="wait">
                  <m.div
                    key={activeTab}
                    initial={motionPrefs.motion === "off" ? false : { opacity: 0, y: 12 }}
                    animate={{ opacity: 1, y: 0 }}
                    exit={motionPrefs.motion === "off" ? undefined : { opacity: 0, y: -12 }}
                    transition={{
                      duration: motionPrefs.motion === "off" ? 0 : DURATIONS.standard,
                      ease: EASINGS.enter,
                    }}
                  >
                    {activeTab === "dashboard" && (
                      <DashboardScreen
                        rangeExpr={rangeExpr}
                        onChangeRange={setRangeExpr}
                        onNavigate={handleNavigate}
                      />
                    )}
                    {activeTab === "reels" && (
                      <ReelsScreen
                        rangeExpr={rangeExpr}
                        onChangeRange={setRangeExpr}
                        initialNeedsManualOnly={needsManualFilter}
                        onOpenClipperProfile={(cid) => {
                          setSelectedClipperId(cid);
                          setActiveTab("clippers");
                        }}
                      />
                    )}
                    {activeTab === "clippers" && (
                      <ClippersScreen
                        rangeExpr={rangeExpr}
                        onChangeRange={setRangeExpr}
                        initialSelectedClipperId={selectedClipperId}
                        onClearInitialSelection={() => setSelectedClipperId(null)}
                      />
                    )}
                    {activeTab === "campaigns" && (
                      <CampaignsScreen rangeExpr={rangeExpr} onChangeRange={setRangeExpr} />
                    )}
                    {activeTab === "settings" && (
                      <SettingsScreen
                        theme={theme}
                        onChangeTheme={(t) => void handleThemeChange(t)}
                        onDataChanged={() => {
                          void pollHealth();
                        }}
                      />
                    )}
                  </m.div>
                </AnimatePresence>
              )}
            </div>
          </main>

          <DevFpsOverlay />
          <ToastHost />

          {shortcutsOpen && (
            <div
              className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm p-4"
              onClick={() => setShortcutsOpen(false)}
            >
              <div
                className="glass-panel w-full max-w-md p-6 space-y-4"
                onClick={(e) => e.stopPropagation()}
              >
                <div className="flex items-center justify-between">
                  <h3 className="text-sm font-semibold text-white">Keyboard Shortcuts</h3>
                  <button
                    type="button"
                    onClick={() => setShortcutsOpen(false)}
                    className="px-2.5 py-1 rounded-lg text-xs bg-white/10 text-slate-200"
                  >
                    Esc
                  </button>
                </div>
                <div className="space-y-2 text-xs text-slate-300">
                  {[
                    ["Ctrl + R", "Refresh all active reels"],
                    ["Ctrl + E", "Export current view (CSV)"],
                    ["Ctrl + F", "Focus search / range input"],
                    ["Ctrl + A", "Select all rows (Reels)"],
                    ["Delete", "Delete selected rows (Reels)"],
                    ["Ctrl + Z", "Undo recent delete"],
                    ["Ctrl + Shift + F", "Toggle Dev FPS / frame-time overlay"],
                    ["?", "Toggle this shortcut guide"],
                  ].map(([k, desc]) => (
                    <div key={k} className="flex items-center justify-between py-1 border-b border-white/5">
                      <span>{desc}</span>
                      <kbd className="px-2 py-0.5 rounded bg-white/10 text-[#0066cc] dark:text-[#2997ff] font-mono text-[11px]">{k}</kbd>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          )}
        </div>
      </MotionConfig>
    </LazyMotion>
  );
}

export default App;
