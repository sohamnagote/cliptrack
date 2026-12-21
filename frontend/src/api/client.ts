import type {
  AppSettings,
  BackupEntry,
  CampaignDetailResponse,
  CampaignEditPreviewResponse,
  CampaignItem,
  ClipperDetailResponse,
  ClipperItem,
  CopyFormat,
  CrossCheckResponse,
  DashboardResponse,
  HealthResponse,
  PayoutMode,
  PayoutReportResponse,
  ProviderTestResult,
  ReelDetailResponse,
  ReelListItem,
  SettingsResponse,
  TimeParseResponse,
  TrashReelItem,
  ViewCountingMode,
  ViewTierRule,
} from "../types";

interface LaunchConfig {
  token: string;
  apiBase: string;
}

let cachedConfig: LaunchConfig | null = null;

async function resolveLaunchConfig(): Promise<LaunchConfig> {
  if (cachedConfig) return cachedConfig;

  const waitBridge = async (): Promise<LaunchConfig | null> => {
    const api = window.pywebview?.api;
    if (api) {
      return await api.get_launch_config();
    }
    return null;
  };

  const immediate = await waitBridge();
  if (immediate) {
    cachedConfig = immediate;
    return cachedConfig;
  }

  // Wait up to 3s for pywebviewready if running inside WebView2
  const fromEvent = await new Promise<LaunchConfig | null>((resolve) => {
    const timer = window.setTimeout(() => resolve(null), 2500);
    const handler = async () => {
      window.clearTimeout(timer);
      window.removeEventListener("pywebviewready", handler);
      const res = await waitBridge();
      resolve(res);
    };
    window.addEventListener("pywebviewready", handler);
  });

  if (fromEvent) {
    cachedConfig = fromEvent;
    return cachedConfig;
  }

  // Fallback for Vite browser dev preview if query params are supplied
  const params = new URLSearchParams(window.location.search);
  const devPort = params.get("api_port");
  const devToken = params.get("token") ?? "";
  cachedConfig = {
    token: devToken,
    apiBase: devPort ? `http://127.0.0.1:${devPort}` : window.location.origin,
  };
  return cachedConfig;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const cfg = await resolveLaunchConfig();
  const headers = new Headers(init?.headers);
  headers.set("X-ClipTrack-Token", cfg.token);
  if (init?.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const resp = await fetch(`${cfg.apiBase}${path}`, {
    ...init,
    headers,
  });

  if (!resp.ok) {
    let msg = `HTTP ${resp.status}`;
    const raw = await resp.text();
    if (raw) {
      try {
        const errJson = JSON.parse(raw) as { detail?: string };
        msg = errJson.detail || raw;
      } catch {
        msg = raw;
      }
    }
    throw new Error(msg);
  }
  return (await resp.json()) as T;
}

export const desktopBridge = {
  minimize: async (): Promise<void> => {
    await window.pywebview?.api?.minimize_window();
  },
  toggleMaximize: async (): Promise<boolean> => {
    return (await window.pywebview?.api?.toggle_maximize()) ?? false;
  },
  hideToTray: async (): Promise<void> => {
    await window.pywebview?.api?.hide_to_tray();
  },
  saveFileDialog: async (defaultName: string, fileTypes?: string[]): Promise<string | null> => {
    return (await window.pywebview?.api?.save_file_dialog(defaultName, fileTypes)) ?? null;
  },
  openFileDialog: async (fileTypes?: string[]): Promise<string | null> => {
    return (await window.pywebview?.api?.open_file_dialog(fileTypes)) ?? null;
  },
  openExternal: async (url: string): Promise<void> => {
    const handled = await window.pywebview?.api?.open_external?.(url);
    if (!handled) {
      window.open(url, "_blank", "noopener,noreferrer");
    }
  },
  readClipboard: async (): Promise<string> => {
    try {
      const bridgeTxt = await window.pywebview?.api?.read_clipboard?.();
      if (typeof bridgeTxt === "string" && bridgeTxt.length > 0) return bridgeTxt;
    } catch {
      // fallback to browser clipboard
    }
    try {
      if (navigator.clipboard?.readText) {
        const txt = await navigator.clipboard.readText();
        if (txt) return txt;
      }
    } catch {
      // ignore
    }
    return "";
  },
  copyToClipboard: async (text: string): Promise<boolean> => {
    return Boolean(await window.pywebview?.api?.copy_to_clipboard?.(text));
  },
  openFile: async (path: string): Promise<void> => {
    await window.pywebview?.api?.open_file?.(path);
  },
  showInFolder: async (path: string): Promise<void> => {
    await window.pywebview?.api?.show_in_folder?.(path);
  },
};

function buildQuery(params: Record<string, string | number | boolean | null | undefined>): string {
  const qs = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== null && v !== "") {
      qs.set(k, String(v));
    }
  }
  const s = qs.toString();
  return s ? `?${s}` : "";
}

export const api = {
  health: () => request<HealthResponse>("/api/health"),

  getUsdInrRate: (forceRefresh = false) =>
    request<{ base: string; target: string; rate: number; updated_at: string | null; source: string }>(
      `/api/fx/usd-inr${forceRefresh ? "?force_refresh=true" : ""}`
    ),

  parseTime: (expr: string, campaignId?: number | null) =>
    request<TimeParseResponse>("/api/time-parse", {
      method: "POST",
      body: JSON.stringify({ expr, campaign_id: campaignId ?? null }),
    }),

  dashboard: (params: {
    range_expr: string;
    campaign_id?: number | null;
    clipper_id?: number | null;
    verified_only?: boolean;
  }) => request<DashboardResponse>(`/api/dashboard${buildQuery(params)}`),

  listReels: (params: {
    range_expr: string;
    campaign_id?: number | null;
    clipper_id?: number | null;
    status?: string | null;
    needs_manual_only?: boolean;
    verified_only?: boolean;
  }) => request<{ window: { label: string }; items: ReelListItem[] }>(`/api/reels${buildQuery(params)}`),

  getReel: (id: number, rangeExpr: string) =>
    request<ReelDetailResponse>(`/api/reels/${id}${buildQuery({ range_expr: rangeExpr })}`),

  submitReels: (payload: {
    links_text: string;
    campaign_id: number;
    clipper_id: number | null;
    fetch_immediately?: boolean;
  }) =>
    request<{
      created_ids: number[];
      restored_ids: number[];
      already_tracked: Array<{ id: number; shortcode: string; url: string }>;
      invalid_lines: string[];
      summary: string;
    }>("/api/reels/submit", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  bulkDeleteReels: (reelIds: number[]) =>
    request<{
      deleted_count: number;
      reel_ids: number[];
      total_views: number;
      clippers_affected: number;
    }>("/api/reels/bulk-delete", {
      method: "POST",
      body: JSON.stringify({ reel_ids: reelIds }),
    }),

  copyReelLinks: (payload: {
    reel_ids: number[];
    select_all_matching?: boolean;
    range_expr: string;
    campaign_id?: number | null;
    clipper_id?: number | null;
    status?: string | null;
    needs_manual_only?: boolean;
    verified_only?: boolean;
    format: CopyFormat;
  }) =>
    request<{ text: string; count: number; skipped: number; format: CopyFormat; urls: string[] }>(
      "/api/reels/copy-links",
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    ),

  bulkRestoreReels: (reelIds: number[]) =>
    request<{ restored_count: number; reel_ids: number[] }>("/api/reels/bulk-restore", {
      method: "POST",
      body: JSON.stringify({ reel_ids: reelIds }),
    }),

  bulkRefreshReels: (reelIds: number[]) =>
    request<{ queued_count: number; reel_ids: number[] }>("/api/reels/bulk-refresh", {
      method: "POST",
      body: JSON.stringify({ reel_ids: reelIds }),
    }),

  bulkReassignReels: (reelIds: number[], clipperId: number | null) =>
    request<{ updated_count: number }>("/api/reels/bulk-reassign", {
      method: "POST",
      body: JSON.stringify({ reel_ids: reelIds, clipper_id: clipperId }),
    }),

  listTrash: () => request<TrashReelItem[]>("/api/trash"),

  purgeTrash: (reelIds: number[]) =>
    request<{ purged_count: number }>("/api/trash/purge", {
      method: "POST",
      body: JSON.stringify({ reel_ids: reelIds }),
    }),

  refreshReel: (id: number) =>
    request<{ ok: boolean; error?: string; error_code?: string; views?: number }>(`/api/reels/${id}/refresh`, {
      method: "POST",
    }),

  addManualSnapshot: (
    id: number,
    payload: { views: number; likes?: number | null; comments?: number | null; captured_at?: string | null }
  ) =>
    request<{ ok: boolean; snapshot_id: number; views: number }>(`/api/reels/${id}/manual`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  importManualBulk: (payload: {
    raw_text: string;
    campaign_id?: number | null;
    clipper_id?: number | null;
  }) =>
    request<{ imported: number; created_reels: number; errors: string[] }>("/api/reels/manual-bulk", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  crossCheckReel: (id: number, providerA: string, providerB: string) =>
    request<CrossCheckResponse>(`/api/reels/${id}/cross-check`, {
      method: "POST",
      body: JSON.stringify({ provider_a: providerA, provider_b: providerB }),
    }),

  approveReelOwner: (id: number) =>
    request<{ ok: boolean }>(`/api/reels/${id}/approve-owner`, { method: "POST" }),

  resolveFlag: (flagId: number) =>
    request<{ ok: boolean }>(`/api/flags/${flagId}/resolve`, { method: "POST" }),

  deleteReel: (id: number) =>
    request<{ ok: boolean }>(`/api/reels/${id}`, { method: "DELETE" }),

  listClippers: (params: { range_expr: string; verified_only?: boolean }) =>
    request<ClipperItem[]>(`/api/clippers${buildQuery(params)}`),

  getClipper: (id: number, params: { range_expr: string; verified_only?: boolean }) =>
    request<ClipperDetailResponse>(`/api/clippers/${id}${buildQuery(params)}`),

  refreshClipperProfile: (id: number, rangeExpr: string) =>
    request<ClipperDetailResponse>(
      `/api/clippers/${id}/refresh-profile${buildQuery({ range_expr: rangeExpr })}`,
      { method: "POST" }
    ),

  createClipper: (payload: {
    display_name: string;
    notes: string;
    custom_cpm_rate: number | null;
    instagram_usernames: string[];
  }) =>
    request<{ id: number; display_name: string }>("/api/clippers", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  updateClipper: (
    id: number,
    payload: {
      display_name?: string;
      notes?: string;
      custom_cpm_rate?: number | null;
      clear_custom_cpm_rate?: boolean;
      instagram_usernames?: string[];
    }
  ) =>
    request<{ ok: boolean }>(`/api/clippers/${id}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),

  deleteClipper: (id: number, deleteReels = false) =>
    request<{ ok: boolean }>(`/api/clippers/${id}?delete_reels=${deleteReels}`, { method: "DELETE" }),

  bulkDeleteClippers: (clipperIds: number[], deleteReels: boolean) =>
    request<{ deleted_clippers: number; affected_reels: number }>("/api/clippers/bulk-delete", {
      method: "POST",
      body: JSON.stringify({ clipper_ids: clipperIds, delete_reels: deleteReels }),
    }),

  bulkRefreshClipperProfiles: (clipperIds: number[]) =>
    request<{ ok: boolean; refreshed: number; failed: number }>("/api/clippers/bulk-refresh-profile", {
      method: "POST",
      body: JSON.stringify({ clipper_ids: clipperIds, delete_reels: false }),
    }),

  connectClipperGraph: (id: number) =>
    request<{ auth_url: string; state: string; redirect_uri: string }>(`/api/clippers/${id}/graph/connect`, {
      method: "POST",
    }),

  disconnectClipperGraph: (id: number) =>
    request<{ ok: boolean }>(`/api/clippers/${id}/graph/disconnect`, { method: "POST" }),

  listCampaigns: (params?: { range_expr?: string; verified_only?: boolean }) =>
    request<CampaignItem[]>(`/api/campaigns${buildQuery(params ?? {})}`),

  getCampaign: (id: number, params: { range_expr: string; verified_only?: boolean }) =>
    request<CampaignDetailResponse>(`/api/campaigns/${id}${buildQuery(params)}`),

  createCampaign: (payload: {
    name: string;
    cpm_rate: number;
    min_views_for_payout: number;
    max_payout_per_reel: number | null;
    count_mode: "POSTED" | "SINCE_SUBMISSION";
    payout_mode: PayoutMode;
    count_partial_thousands: boolean;
    min_total_views: number | null;
    budget_cap: number | null;
    view_counting_mode: ViewCountingMode;
    view_step: number | null;
    view_tiers: ViewTierRule[];
    start_date: string;
    end_date: string | null;
    status: "active" | "paused" | "completed";
    currency: string;
  }) =>
    request<{ id: number; name: string }>("/api/campaigns", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  previewCampaignEdit: (
    id: number,
    payload: Partial<{
      name: string;
      cpm_rate: number;
      min_views_for_payout: number;
      max_payout_per_reel: number | null;
      clear_max_payout: boolean;
      count_mode: "POSTED" | "SINCE_SUBMISSION";
      payout_mode: PayoutMode;
      count_partial_thousands: boolean;
      min_total_views: number | null;
      clear_min_total_views: boolean;
      budget_cap: number | null;
      clear_budget_cap: boolean;
      view_counting_mode: ViewCountingMode;
      view_step: number | null;
      clear_view_step: boolean;
      view_tiers: ViewTierRule[];
      start_date: string;
      end_date: string | null;
      clear_end_date: boolean;
      status: "active" | "paused" | "completed";
      currency: string;
    }>,
    params?: { range_expr?: string; verified_only?: boolean }
  ) =>
    request<CampaignEditPreviewResponse>(
      `/api/campaigns/${id}/preview-payout${buildQuery(params ?? { range_expr: "Campaign lifetime" })}`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    ),

  updateCampaign: (
    id: number,
    payload: Partial<{
      name: string;
      cpm_rate: number;
      min_views_for_payout: number;
      max_payout_per_reel: number | null;
      clear_max_payout: boolean;
      count_mode: "POSTED" | "SINCE_SUBMISSION";
      payout_mode: PayoutMode;
      count_partial_thousands: boolean;
      min_total_views: number | null;
      clear_min_total_views: boolean;
      budget_cap: number | null;
      clear_budget_cap: boolean;
      view_counting_mode: ViewCountingMode;
      view_step: number | null;
      clear_view_step: boolean;
      view_tiers: ViewTierRule[];
      start_date: string;
      end_date: string | null;
      clear_end_date: boolean;
      status: "active" | "paused" | "completed";
      currency: string;
    }>
  ) =>
    request<{ ok: boolean }>(`/api/campaigns/${id}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),

  deleteCampaign: (id: number) =>
    request<{ ok: boolean }>(`/api/campaigns/${id}`, { method: "DELETE" }),

  payoutReport: (params: {
    range_expr: string;
    campaign_id?: number | null;
    clipper_id?: number | null;
    verified_only?: boolean;
  }) => request<PayoutReportResponse>(`/api/reports/payouts${buildQuery(params)}`),

  getSettings: () => request<SettingsResponse>("/api/settings"),

  updateSettings: (payload: Partial<AppSettings> & { start_with_windows?: boolean }) =>
    request<SettingsResponse>("/api/settings", {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),

  burnerLogin: () =>
    request<{ ok: boolean; session_status: SettingsResponse["session_status"] }>("/api/settings/burner-login", {
      method: "POST",
    }),

  burnerValidate: () =>
    request<{ ok: boolean; session_status: SettingsResponse["session_status"] }>("/api/settings/burner-validate", {
      method: "POST",
    }),

  burnerLogout: () =>
    request<{ ok: boolean }>("/api/settings/burner-logout", { method: "POST" }),

  saveMetaCredentials: (appId: string, appSecret: string) =>
    request<{ ok: boolean }>("/api/settings/meta-credentials", {
      method: "POST",
      body: JSON.stringify({ app_id: appId, app_secret: appSecret }),
    }),

  testProvider: (provider: "session" | "ytdlp" | "graph", testUrl: string, clipperId?: number | null) =>
    request<ProviderTestResult>("/api/providers/test", {
      method: "POST",
      body: JSON.stringify({ provider, test_url: testUrl, clipper_id: clipperId ?? null }),
    }),

  refreshAll: () => request<{ started: boolean }>("/api/sync/refresh-all", { method: "POST" }),

  togglePause: (paused: boolean) =>
    request<{ paused: boolean }>(`/api/sync/pause?paused=${paused}`, { method: "POST" }),

  loadDemoData: () =>
    request<{ campaigns: number; clippers: number; reels: number; snapshots: number }>("/api/settings/demo-data", {
      method: "POST",
    }),

  listBackups: () => request<{ backups_dir: string; items: BackupEntry[] }>("/api/backups"),

  createBackup: () => request<{ path: string; filename: string }>("/api/backups/create", { method: "POST" }),

  exportBackup: (destPath: string) =>
    request<{ exported_to: string }>(`/api/backups/export${buildQuery({ dest_path: destPath })}`, {
      method: "POST",
    }),

  restoreBackup: (sourcePath: string) =>
    request<{ restored: string; safety_backup: string }>(
      `/api/backups/restore${buildQuery({ source_path: sourcePath })}`,
      { method: "POST" }
    ),

  exportToFile: (payload: Record<string, unknown> & { dest_path: string }) =>
    request<{ ok: boolean; path: string; filename: string; rows: number; bytes: number }>(
      "/api/export",
      { method: "POST", body: JSON.stringify(payload) }
    ),

  exportDirect: async (payload: Record<string, unknown>): Promise<{ rows: number }> => {
    const cfg = await resolveLaunchConfig();
    const resp = await fetch(`${cfg.apiBase}/api/export`, {
      method: "POST",
      headers: {
        "X-ClipTrack-Token": cfg.token,
        "Content-Type": "application/json",
      },
      body: JSON.stringify(payload),
    });
    if (!resp.ok) {
      throw new Error(`Export failed (HTTP ${resp.status})`);
    }
    const rowsHdr = resp.headers.get("X-Export-Rows");
    return { rows: rowsHdr ? Number(rowsHdr) : 0 };
  },

  getVersion: () =>
    request<{ version: string; dev_mode: boolean; safe_mode_reason: string | null }>("/api/version"),

  getUpdateStatus: () => request<import("../types").UpdateStatusInfo>("/api/update/status"),

  checkForUpdate: () =>
    request<import("../types").UpdateStatusInfo>("/api/update/check", { method: "POST" }),

  startUpdate: () =>
    request<{ ok: boolean; version?: string; installer_path?: string }>("/api/update/start", {
      method: "POST",
    }),
};
