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
}: TitleBarProps) {
  const sync = health?.sync;
  const paused = sync?.paused ?? false;
  const isRunning = sync?.is_running ?? false;

  return (
    <header className="min-h-14 shrink-0 px-3 sm:px-4 py-1.5 flex items-center justify-between gap-2 border-b border-white/10 bg-white/[0.04] backdrop-blur-2xl select-none">
      {/* Left: Brand + Navigation */}
      <div className="flex items-center gap-3 sm:gap-5 flex-1 min-w-0">
        <div className="hidden sm:flex items-center gap-2 shrink-0">
          <div className="w-7 h-7 rounded-xl bg-cyan-400/20 border border-cyan-300/40 flex items-center justify-center shadow-[0_0_16px_rgba(34,211,238,0.25)]">
            <div className="w-2.5 h-2.5 rounded-sm bg-cyan-300 rotate-45" />
          </div>
          <span className="font-semibold tracking-tight text-sm text-slate-900 dark:text-white">
            ClipTrack
          </span>
        </div>

        {/* Navigation pills */}
        <nav className="flex items-center gap-1 p-1 rounded-2xl bg-black/10 dark:bg-white/[0.05] border border-white/10 overflow-x-auto max-w-full">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const active = activeTab === item.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => onSelectTab(item.id)}
                className={`relative shrink-0 flex items-center gap-1.5 px-2.5 sm:px-3 py-1.5 rounded-xl text-xs font-medium transition-all duration-150 ${
                  active
                    ? "bg-cyan-400/20 text-cyan-700 dark:text-cyan-200 border border-cyan-400/40 shadow-[0_0_18px_rgba(34,211,238,0.16)]"
                    : "text-slate-600 dark:text-slate-300 hover:text-slate-900 dark:hover:text-white hover:bg-white/10 border border-transparent"
                }`}
              >
                <Icon className="w-3.5 h-3.5" />
                <span className="hidden md:inline">{item.label}</span>
                {item.id === "reels" && (health?.needs_manual_count ?? 0) > 0 && (
                  <span className="ml-0.5 px-1.5 py-0.2 rounded-full text-[10px] font-semibold bg-amber-400/25 text-amber-300 border border-amber-400/40 tabular-nums">
                    {health?.needs_manual_count}
                  </span>
                )}
              </button>
            );
          })}
        </nav>
      </div>

      {/* Right: Sync status + Controls */}
      <div className="flex items-center gap-2 shrink-0">
        <div className="hidden lg:flex items-center gap-2 px-3 py-1 rounded-full bg-white/[0.05] border border-white/10 text-[11px] text-slate-400">
          <span
            className={`w-2 h-2 rounded-full ${
              paused
                ? "bg-amber-400"
                : isRunning
                  ? "bg-cyan-400 animate-pulse"
                  : sync?.last_error
                    ? "bg-rose-400"
                    : "bg-emerald-400"
            }`}
          />
          <span className="tabular-nums">
            {paused
              ? "Paused"
              : isRunning
                ? "Syncing..."
                : `Updated ${formatRelativeTime(sync?.last_run_at ?? null)}`}
          </span>
        </div>

        <button
          type="button"
          onClick={onTogglePause}
          title={paused ? "Resume background tracking" : "Pause background tracking"}
          className="p-1.5 rounded-xl text-slate-400 hover:text-white hover:bg-white/10 transition-colors"
        >
          {paused ? <Play className="w-3.5 h-3.5 text-emerald-400" /> : <Pause className="w-3.5 h-3.5" />}
        </button>

        <button
          type="button"
          onClick={onRefreshAll}
          title="Refresh all active reels now"
          className="flex items-center gap-1.5 px-2.5 py-1.5 rounded-xl text-xs font-medium text-cyan-300 bg-cyan-400/10 hover:bg-cyan-400/20 border border-cyan-400/30 transition-colors"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${isRunning ? "animate-spin" : ""}`} />
          <span className="hidden sm:inline">Refresh</span>
        </button>
      </div>
    </header>
  );
}
