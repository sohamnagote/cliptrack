export type NavTab = "dashboard" | "reels" | "clippers" | "campaigns" | "settings";

export type HealthColor = "green" | "yellow" | "red";

export interface ProviderHealth {
  name: string;
  color: HealthColor;
  consecutive_failures: number;
  degraded_until: string | null;
  throttled_until: string | null;
  session_dead: boolean;
  last_error: string | null;
  last_success_at: string | null;
  hour_requests: number;
  day_requests: number;
}

export interface HealthResponse {
  ok: boolean;
  sync: {
    is_running: boolean;
    paused: boolean;
    last_run_at: string | null;
    next_run_at: string | null;
    last_error: string | null;
  };
  needs_manual_count: number;
  active_reels: number;
  provider_health: Record<string, ProviderHealth>;
  session_status: {
    logged_in: boolean;
    validated?: boolean;
    cookie_count: number;
    ds_user_id: string | null;
    username?: string | null;
    validated_at?: string | null;
  };
  ytdlp_status: string;
  data_dir: string;
}

export interface TimeParseResponse {
  valid: boolean;
  label?: string;
  start_utc?: string;
  end_utc?: string;
  start_local?: string;
  end_local?: string;
  timezone?: string;
  error?: string | null;
}

export interface DailySeriesPoint {
  date: string;
  label: string;
  gained_views: number;
  cumulative_views: number;
}

export interface LeaderboardEntry {
  clipper_id: number;
  display_name: string;
  gained_views: number;
  current_views: number;
  payout: number;
  reel_count: number;
}

export interface DataTrust {
  verified_views: number;
  scraped_views: number;
  manual_views: number;
  verified_pct: number;
  scraped_pct: number;
  manual_pct: number;
}

export interface DashboardResponse {
  window: {
    label: string;
    start_utc: string;
    end_utc: string;
    start_local: string;
    end_local: string;
    timezone: string;
  };
  currency: string;
  kpis: {
    total_views_in_range: number;
    total_current_views: number;
    views_gained: number;
    active_reels: number;
    total_reels: number;
    payout_owed: number;
    avg_views_per_reel: number;
  };
  daily_series: DailySeriesPoint[];
  leaderboard: LeaderboardEntry[];
  insights: string[];
  needs_manual_count: number;
  data_trust: DataTrust;
  provider_health: Record<string, ProviderHealth>;
}

export interface ReelFlag {
  id: number;
  type: string;
  message: string;
  resolved: boolean;
  created_at: string | null;
}

export type PayoutMode = "PER_REEL" | "CAMPAIGN_TOTAL";
export type ViewCountingMode = "EXACT" | "STEP" | "TIERS";

export interface ViewTierRule {
  from_views: number;
  counted_views: number;
}

export interface CampaignSettingsHistoryItem {
  id: number;
  changed_at: string | null;
  old_values: Record<string, unknown>;
  new_values: Record<string, unknown>;
}

export interface CampaignClipperShare {
  clipper_id: number | null;
  clipper_name: string;
  cpm_rate: number;
  uses_custom_rate: boolean;
  reel_count: number;
  eligible_reels: number;
  excluded_reels: number;
  raw_views: number;
  counted_views: number;
  verified_views: number;
  scraped_views: number;
  manual_views: number;
  share_percent: number;
  payout: number;
  payout_cents: number;
}

export interface CampaignPayoutSummary {
  campaign_id: number;
  campaign_name: string;
  currency: string;
  payout_mode: PayoutMode;
  view_counting_mode: ViewCountingMode;
  window_label: string;
  cpm_rate: number;
  count_partial_thousands: boolean;
  min_views_per_reel: number;
  min_total_views: number | null;
  budget_cap: number | null;
  total_raw_views: number;
  total_counted_views: number;
  billable_views: number;
  raw_calculated_owed: number;
  total_owed: number;
  total_owed_cents: number;
  min_total_reached: boolean;
  views_left_to_unlock: number;
  budget_cap_reached: boolean;
  uses_custom_rates: boolean;
  formula_text: string;
  clipper_shares: CampaignClipperShare[];
}

export interface CampaignEditPreviewResponse {
  payout_fields_changed: boolean;
  currency: string;
  window_label: string;
  before_owed: number;
  after_owed: number;
  difference: number;
  before_counted_views: number;
  after_counted_views: number;
  clipper_diffs: Array<{
    clipper_id: number | null;
    clipper_name: string;
    before_payout: number;
    after_payout: number;
    difference: number;
    before_counted_views: number;
    after_counted_views: number;
  }>;
}

export interface ReelListItem {
  id: number;
  shortcode: string;
  url: string;
  campaign_id: number;
  campaign_name: string;
  payout_mode?: PayoutMode;
  view_counting_mode?: ViewCountingMode;
  view_step?: number | null;
  min_views_for_payout?: number;
  currency: string;
  clipper_id: number | null;
  clipper_name: string;
  owner_id: string | null;
  owner_username: string | null;
  caption: string | null;
  thumbnail_url: string | null;
  posted_at: string | null;
  submitted_at: string | null;
  status: string;
  fetch_state: "queued" | "fetching" | "done" | "failed";
  needs_manual_check: boolean;
  owner_approved: boolean;
  last_checked_at: string | null;
  last_error: string | null;
  last_error_code: string | null;
  current_views: number;
  gained_views: number;
  counted_views?: number;
  below_minimum?: boolean;
  views_needed_for_minimum?: number;
  velocity_24h: number;
  payout: number;
  payout_excluded_reason: string | null;
  source_provider: string | null;
  confidence: string | null;
  sparkline: number[];
  flags: ReelFlag[];
}

export interface SnapshotItem {
  id: number;
  captured_at: string;
  views: number;
  likes: number | null;
  comments: number | null;
  source_provider: string;
  confidence: string;
  extra_metrics: Record<string, number>;
}

export interface ReelDetailResponse {
  id: number;
  shortcode: string;
  url: string;
  campaign_id: number;
  campaign_name: string;
  currency: string;
  clipper_id: number;
  clipper_name: string;
  owner_username: string | null;
  caption: string | null;
  thumbnail_url: string | null;
  duration_sec: number | null;
  posted_at: string | null;
  submitted_at: string | null;
  status: string;
  needs_manual_check: boolean;
  owner_approved: boolean;
  last_error: string | null;
  last_error_code: string | null;
  metrics: {
    current_views: number;
    gained_views: number;
    counted_views?: number;
    below_minimum?: boolean;
    views_needed_for_minimum?: number;
    velocity_24h: number;
    payout: number;
    payout_excluded_reason: string | null;
    engagement_rate: number | null;
    projected_7d_views: number | null;
    projected_is_estimate: boolean;
    stalled_48h: boolean;
  };
  snapshots: SnapshotItem[];
  early_velocity: Array<{ hour: number; views: number }>;
  flags: ReelFlag[];
}

export interface ClipperAccount {
  id: number;
  instagram_username: string;
  owner_id?: string | null;
  graph_connected: boolean;
  full_name?: string | null;
  biography?: string | null;
  profile_pic_url?: string | null;
  followers_count?: number | null;
  following_count?: number | null;
  posts_count?: number | null;
  is_verified?: boolean;
  is_private?: boolean;
  profile_fetched_at?: string | null;
  source_provider?: string;
  confidence?: "verified" | "scraped" | "manual" | string;
  stale?: boolean;
  last_profile_error_code?: string | null;
  last_profile_error?: string | null;
}

export interface ClipperProfileSummary {
  primary_handle: string | null;
  full_name: string | null;
  biography: string | null;
  profile_pic_url: string | null;
  followers_count: number | null;
  following_count: number | null;
  posts_count: number | null;
  is_verified: boolean;
  is_private: boolean;
  view_to_follower_ratio?: number | null;
  profile_fetched_at: string | null;
}

export interface TrustBreakdownItem {
  label: string;
  score: number;
  max_score: number;
  status: "good" | "warn" | "risk" | "neutral";
  detail: string;
}

export interface ClipperTrustReport {
  score: number;
  grade: "High Trust" | "Moderate" | "Low Trust" | string;
  summary: string;
  engagement_rate: number | null;
  avg_views_per_reel: number;
  breakdown: TrustBreakdownItem[];
}

export interface ClipperReelRow {
  id: number;
  shortcode: string;
  url: string;
  campaign_id: number;
  campaign_name: string;
  owner_username: string | null;
  caption: string | null;
  thumbnail_url: string | null;
  posted_at: string | null;
  status: string;
  current_views: number;
  gained_views: number;
  velocity_24h: number;
  likes: number | null;
  comments: number | null;
  likes_hidden?: boolean;
  comments_off?: boolean;
  engagement_rate: number | null;
  trust_score: number;
  trust_grade: string;
  flags: ReelFlag[];
}

export interface GraphTokenStatus {
  connected: boolean;
  reconnect_needed: boolean;
  username: string | null;
  ig_user_id?: string | null;
  expires_at: string | null;
}

export interface ClipperItem {
  id: number;
  display_name: string;
  notes: string;
  custom_cpm_rate: number | null;
  auto_created?: boolean;
  created_at: string | null;
  accounts: ClipperAccount[];
  profile: ClipperProfileSummary;
  trust: ClipperTrustReport;
  graph_status: GraphTokenStatus;
  reel_count: number;
  gained_views: number;
  current_views: number;
  payout_owed: number;
  mini_series: Array<{ label: string; views: number }>;
}

export interface ClipperDetailResponse {
  id: number;
  display_name: string;
  notes: string;
  custom_cpm_rate: number | null;
  accounts: ClipperAccount[];
  profile: ClipperProfileSummary;
  trust: ClipperTrustReport;
  follower_growth?: {
    delta: number | null;
    series: Array<{ date: string; label: string; followers: number }>;
  };
  reels: ClipperReelRow[];
  profile_refresh_warnings?: string[];
  graph_status: GraphTokenStatus;
  dashboard: DashboardResponse;
}

export interface CampaignItem {
  id: number;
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
  reel_count: number;
  gained_views: number;
  counted_views?: number;
  current_views: number;
  total_payout: number;
}

export interface CampaignDetailResponse {
  campaign: Omit<CampaignItem, "reel_count" | "gained_views" | "counted_views" | "current_views" | "total_payout"> & {
    settings_history?: CampaignSettingsHistoryItem[];
  };
  payout_summary: CampaignPayoutSummary;
  dashboard: DashboardResponse;
}

export interface PayoutRow {
  campaign_id: number;
  campaign_name: string;
  payout_mode: PayoutMode;
  view_counting_mode: ViewCountingMode;
  window_label: string;
  currency: string;
  clipper_id: number | null;
  clipper_name: string;
  cpm_rate: number;
  uses_custom_rate: boolean;
  share_percent: number;
  reel_count: number;
  eligible_reels: number;
  excluded_reels: number;
  gained_views: number;
  counted_views: number;
  verified_views: number;
  scraped_views: number;
  manual_views: number;
  payout: number;
}

export interface PayoutReportResponse {
  window: { label: string };
  verified_only: boolean;
  rows: PayoutRow[];
  campaign_summaries?: Record<string, CampaignPayoutSummary>;
}

export type CopyFormat = "blank_line" | "no_gap" | "numbered";

export interface AppSettings {
  timezone: string;
  currency: string;
  theme: "dark" | "light";
  tracking_days: number;
  refresh_young_hours: number;
  refresh_mid_hours: number;
  refresh_old_hours: number;
  unavailable_days: number;
  min_delay_sec: number;
  max_delay_sec: number;
  max_per_hour: number;
  max_per_day: number;
  pause_on_block_minutes: number;
  provider_order: Array<"session" | "ytdlp" | "graph">;
  tracking_paused: boolean;
  auto_create_clippers: boolean;
  copy_format?: CopyFormat;
}

export type UpdatePolicyState =
  | "UP_TO_DATE"
  | "UPDATE_REQUIRED"
  | "OFFLINE_GRACE"
  | "OFFLINE_EXPIRED";

export interface UpdateStatusInfo {
  state: UpdatePolicyState;
  is_locked: boolean;
  current_version: string;
  latest_version?: string | null;
  min_supported_version?: string | null;
  mandatory?: boolean;
  revoked?: boolean;
  notes_markdown?: string;
  installer_filename?: string | null;
  installer_size_bytes?: number | null;
  installer_sha256?: string | null;
  published_at?: string | null;
  last_success_utc?: string | null;
  last_check_utc?: string | null;
  grace_days_left?: number | null;
  error?: string | null;
  technical_detail?: string | null;
  countdown_seconds?: number;
  discovered_while_running?: boolean;
  downloading?: boolean;
  downloaded_bytes?: number;
  total_bytes?: number;
  download_percent?: number;
  installing?: boolean;
  post_update_notes?: string | null;
  update_log_path?: string;
}

export interface TrashReelItem {
  id: number;
  shortcode: string;
  url: string;
  campaign_name: string;
  clipper_name: string;
  owner_username: string | null;
  current_views: number;
  snapshot_count: number;
  deleted_at: string | null;
}

export interface SettingsResponse {
  settings: AppSettings;
  cycle_estimate: {
    active_reels: number;
    estimated_minutes: number;
    exceeds_hourly_cap: boolean;
    exceeds_daily_cap: boolean;
    summary: string;
  };
  start_with_windows: boolean;
  session_status: {
    logged_in: boolean;
    validated?: boolean;
    cookie_count: number;
    ds_user_id: string | null;
    username?: string | null;
    validated_at?: string | null;
  };
  meta_configured: boolean;
  meta_app_id: string;
  provider_health: Record<string, ProviderHealth>;
  ytdlp_status: string;
  data_dir: string;
}

export interface ProviderTestResult {
  provider: string;
  ok: boolean;
  latency_ms: number;
  error_code: string | null;
  error_message: string | null;
  views: number | null;
  owner_username: string | null;
}

export interface CrossCheckResponse {
  shortcode: string;
  provider_a: string;
  provider_b: string;
  views_a: number;
  views_b: number;
  likes_a: number | null;
  likes_b: number | null;
  diff_percent: number;
  flagged: boolean;
}

export interface BackupEntry {
  filename: string;
  path: string;
  size_bytes: number;
  modified_at: string;
}

export interface PyWebViewBridge {
  get_launch_config: () => Promise<{ token: string; apiBase: string }>;
  minimize_window: () => Promise<void>;
  toggle_maximize: () => Promise<boolean>;
  hide_to_tray: () => Promise<void>;
  save_file_dialog: (defaultName?: string, fileTypes?: string[]) => Promise<string | null>;
  open_file_dialog: (fileTypes?: string[]) => Promise<string | null>;
  pick_folder_dialog: () => Promise<string | null>;
  set_titlebar_theme: (theme: "dark" | "light") => Promise<void>;
  open_external: (url: string) => Promise<boolean>;
  read_clipboard: () => Promise<string>;
  copy_to_clipboard?: (text: string) => Promise<boolean>;
  open_file: (path: string) => Promise<boolean>;
  show_in_folder: (path: string) => Promise<boolean>;
}

declare global {
  interface Window {
    pywebview?: {
      api?: PyWebViewBridge;
    };
  }
}
