import { useCallback, useEffect, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { api } from "./api/client";
import { TitleBar } from "./components/TitleBar";
import { CampaignsScreen } from "./screens/CampaignsScreen";
import { ClippersScreen } from "./screens/ClippersScreen";
import { DashboardScreen } from "./screens/DashboardScreen";
import { ReelsScreen } from "./screens/ReelsScreen";
import { SettingsScreen } from "./screens/SettingsScreen";
import type { HealthResponse, NavTab } from "./types";

export function App() {
  const [activeTab, setActiveTab] = useState<NavTab>("dashboard");
  const [rangeExpr, setRangeExpr] = useState<string>("7D");
  const [needsManualFilter, setNeedsManualFilter] = useState<boolean>(false);
  const [selectedClipperId, setSelectedClipperId] = useState<number | null>(null);
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [theme, setTheme] = useState<"dark" | "light">("dark");
  const [refreshKey, setRefreshKey] = useState(0);

  const pollHealth = useCallback(async () => {
    try {
      const h = await api.health();
      setHealth(h);
    } catch {
      // Ignore transient startup poll failure
    }
  }, []);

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
    window.setTimeout(() => setRefreshKey((k) => k + 1), 1500);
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

  return (
    <div className="relative h-screen w-screen overflow-hidden flex flex-col text-slate-900 dark:text-slate-100 font-sans">
      {/* Animated liquid mesh gradient background */}
      <div className="pointer-events-none fixed inset-0 overflow-hidden -z-10">
        <div
          className="mesh-blob-a absolute -top-36 -left-24 w-[620px] h-[620px] rounded-full blur-3xl"
          style={{
            background:
              theme === "dark"
                ? "radial-gradient(circle, rgba(67, 56, 202, 0.34), transparent 70%)"
                : "radial-gradient(circle, rgba(99, 102, 241, 0.22), transparent 70%)",
          }}
        />
        <div
          className="mesh-blob-b absolute top-1/4 -right-24 w-[580px] h-[580px] rounded-full blur-3xl"
          style={{
            background:
              theme === "dark"
                ? "radial-gradient(circle, rgba(13, 148, 136, 0.28), transparent 70%)"
                : "radial-gradient(circle, rgba(20, 184, 166, 0.2), transparent 70%)",
          }}
        />
        <div
          className="mesh-blob-c absolute -bottom-36 left-1/3 w-[560px] h-[560px] rounded-full blur-3xl"
          style={{
            background:
              theme === "dark"
                ? "radial-gradient(circle, rgba(190, 24, 93, 0.22), transparent 70%)"
                : "radial-gradient(circle, rgba(236, 72, 153, 0.16), transparent 70%)",
          }}
        />
      </div>

      <TitleBar
        activeTab={activeTab}
        onSelectTab={(tab) => handleNavigate(tab)}
        health={health}
        onRefreshAll={() => void handleRefreshAll()}
        onTogglePause={() => void handleTogglePause()}
      />

      <main className="flex-1 overflow-y-auto px-5 py-5">
        <div className="max-w-7xl mx-auto">
          <AnimatePresence mode="wait">
            <motion.div
              key={`${activeTab}-${refreshKey}`}
              initial={{ opacity: 0, y: 6 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -4 }}
              transition={{ duration: 0.18, ease: "easeOut" }}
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
            </motion.div>
          </AnimatePresence>
        </div>
      </main>
    </div>
  );
}

export default App;
