import { m } from "framer-motion";
import {
  BarChart3,
  Film,
  FolderKanban,
  Pause,
  Play,
  RefreshCw,
  Settings,
  Users,
} from "lucide-react";
import type { HealthResponse, NavTab } from "../types";

interface TitleBarProps {
  activeTab: NavTab;
  onSelectTab: (tab: NavTab) => void;
  health: HealthResponse | null;
  onRefreshAll: () => void;
  onTogglePause: () => void;
  version?: string;
}

const NAV_ITEMS: Array<{ id: NavTab; label: string; icon: typeof BarChart3 }> = [
  { id: "dashboard", label: "Dashboard", icon: BarChart3 },
  { id: "reels", label: "Reels", icon: Film },
  { id: "clippers", label: "Clippers", icon: Users },
  { id: "campaigns", label: "Campaigns", icon: FolderKanban },
  { id: "settings", label: "Settings", icon: Settings },
];

function formatRelativeTime(iso: string | null): string {
  if (!iso) return "Never";
  const diffSec = Math.max(0, Math.floor((Date.now() - new Date(iso).getTime()) / 1000));
  if (diffSec < 60) return `${diffSec}s ago`;
  if (diffSec < 3600) return `${Math.floor(diffSec / 60)}m ago`;
  return `${Math.floor(diffSec / 3600)}h ago`;
}

export function TitleBar({
  activeTab,
  onSelectTab,
  health,
  onRefreshAll,
  onTogglePause,
  version,
}: TitleBarProps) {
  const sync = health?.sync;
  const paused = sync?.paused ?? false;
  const isRunning = sync?.is_running ?? false;

  return (
    <header className="shrink-0 py-2 overflow-y-auto ct-scroll-main border-b border-[#E0E0E0] dark:border-white/10 bg-white dark:bg-[#0B0B0D] select-none">
      <div className="ct-container flex items-center justify-between gap-3">
        {/* Left: Brand + Navigation */}
        <div className="flex items-center gap-4 min-w-0">
          <div className="flex items-center gap-2 shrink-0">
            <div className="w-7 h-7 rounded-xl bg-[#0066cc]/12 border border-[#0066cc]/30 flex items-center justify-center">
              <div className="w-2.5 h-2.5 rounded-[2px] bg-[#0066cc] dark:bg-[#2997ff] rotate-45" />
            </div>
            <span
              title={version ? `ClipTrack v${version}` : "ClipTrack"}
              className="font-semibold tracking-tight text-sm text-[#1D1D1F] dark:text-white"
            >
              ClipTrack
            </span>
          </div>

          {/* Navigation segmented bar: collapses to icons with tooltips below 1100px */}
          <nav
            aria-label="Primary navigation"
            className="flex items-center gap-0.5 p-1 rounded-xl bg-black/[0.04] dark:bg-white/[0.04] border border-black/[0.06] dark:border-white/[0.08]"
          >
            {NAV_ITEMS.map((item) => {
              const Icon = item.icon;
              const active = activeTab === item.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => onSelectTab(item.id)}
                  title={item.label}
                  aria-label={item.label}
                  className={`relative shrink-0 flex items-center gap-1.5 px-3 min-h-[32px] rounded-full text-xs font-medium transition-colors duration-150 ${
                    active
                      ? "text-white"
                      : "text-[#6E6E73] dark:text-[#98A2B3] hover:text-[#1D1D1F] dark:hover:text-white"
                  }`}
                >
                  {active && (
                    <m.span
                      layoutId="nav-active-pill"
                      transition={{ type: "spring", stiffness: 340, damping: 28, mass: 0.85 }}
                      className="absolute inset-0 rounded-full bg-[#0066cc] dark:bg-[#0071e3] z-0"
                    />
                  )}
                  <Icon className="w-3.5 h-3.5 shrink-0 relative z-10" />
                  <span className="hidden min-[1100px]:inline relative z-10">{item.label}</span>
                  {item.id === "reels" && (health?.needs_manual_count ?? 0) > 0 && (
                    <span className="relative z-10 ml-0.5 px-1.5 py-0.2 rounded-full text-[10px] font-semibold bg-amber-500/20 text-amber-700 dark:text-amber-300 tabular-nums">
                      {health?.needs_manual_count}
                    </span>
                  )}
                </button>
              );
            })}
          </nav>
        </div>

        {/* Right: Sync status + Pause Tracking + Refresh */}
        <div className="flex items-center gap-2 shrink-0">
          <div className="hidden lg:flex items-center gap-2 px-2.5 py-1 rounded-lg bg-black/[0.04] dark:bg-white/[0.04] border border-black/[0.05] dark:border-white/[0.06] text-[11px] text-[#475569] dark:text-[#98A2B3]">
            <span
              className={`w-2 h-2 rounded-full ${
                paused
                  ? "bg-amber-400"
                  : isRunning
                    ? "bg-teal-400 animate-pulse"
                    : sync?.last_error
                      ? "bg-rose-400"
                      : "bg-emerald-400"
              }`}
            />
            <span className="tabular-nums whitespace-nowrap">
              {paused
                ? "Tracking paused"
                : isRunning
                  ? "Syncing..."
                  : `Updated ${formatRelativeTime(sync?.last_run_at ?? null)}`}
            </span>
          </div>

          <button
            type="button"
            onClick={onTogglePause}
            title={paused ? "Resume automatic tracking" : "Pause automatic tracking"}
            aria-label={paused ? "Resume automatic tracking" : "Pause automatic tracking"}
            className="ct-press inline-flex items-center gap-1.5 px-2.5 min-h-[30px] rounded-lg text-xs font-medium text-[#475569] dark:text-[#98A2B3] hover:text-[#0F172A] dark:hover:text-[#F2F4F7] bg-black/[0.04] dark:bg-white/[0.05] border border-black/[0.06] dark:border-white/[0.08] transition-colors"
          >
            {paused ? <Play className="w-3.5 h-3.5 text-emerald-400" /> : <Pause className="w-3.5 h-3.5" />}
            <span className="hidden sm:inline">{paused ? "Resume" : "Pause"}</span>
          </button>

          <button
            type="button"
            onClick={onRefreshAll}
            title="Refresh all active reels now (Ctrl+R)"
            aria-label="Refresh all active reels now"
            className="ct-press inline-flex items-center gap-1.5 px-4 min-h-[32px] rounded-full text-xs font-medium text-white bg-[#0066cc] hover:bg-[#0071e3] transition-colors"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${isRunning ? "animate-spin" : ""}`} />
            <span className="hidden sm:inline">Refresh</span>
          </button>
        </div>
      </div>
    </header>
  );
}
