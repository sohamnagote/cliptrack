import { api, desktopBridge } from "../api/client";
import { pushToast } from "../components/ToastHost";

export type ExportScope =
  | "reels"
  | "clippers"
  | "campaigns"
  | "campaign_payouts"
  | "dashboard"
  | "trash"
  | "audit";

export interface ExportOptions {
  scope: ExportScope;
  format: "csv" | "xlsx";
  range_expr: string;
  campaign_id?: number | null;
  clipper_id?: number | null;
  needs_manual_only?: boolean;
  verified_only?: boolean;
  reel_ids?: number[];
  export_all?: boolean;
}

function suggestedFilename(opts: ExportOptions): string {
  const today = new Date().toISOString().slice(0, 10);
  const scopeLabel = opts.scope.replace(/_/g, "-");
  const rangeSlug =
    opts.range_expr
      .trim()
      .replace(/[^a-zA-Z0-9_-]+/g, "-")
      .replace(/^-+|-+$/g, "") || "Export";
  return `ClipTrack_${scopeLabel}_${today}_${rangeSlug}.${opts.format}`;
}

export async function runExportWithDialog(opts: ExportOptions): Promise<boolean> {
  const defaultName = suggestedFilename(opts);
  const filterDesc =
    opts.format === "xlsx"
      ? ["Excel Workbook (*.xlsx)", "All files (*.*)"]
      : ["CSV (UTF-8) (*.csv)", "All files (*.*)"];

  const chosenPath = await desktopBridge.saveFileDialog(defaultName, filterDesc);
  if (window.pywebview?.api && !chosenPath) {
    // User cancelled native Save dialog — no error shown
    return false;
  }

  try {
    if (chosenPath) {
      const res = await api.exportToFile({
        ...opts,
        dest_path: chosenPath,
      });
      pushToast({
        tone: "success",
        title: `Saved ${res.rows} row(s) to ${res.filename}`,
        detail: res.path,
        actionLabel: "Open file",
        onAction: () => {
          void desktopBridge.openFile(res.path);
        },
        secondaryLabel: "Show in folder",
        onSecondary: () => {
          void desktopBridge.showInFolder(res.path);
        },
      });
      return true;
    }

    // Headless / browser test fallback without pywebview Save dialog
    const res = await api.exportDirect({ ...opts });
    pushToast({
      tone: "success",
      title: `Exported ${res.rows} row(s) (${opts.format.toUpperCase()})`,
      detail: defaultName,
    });
    return true;
  } catch (err) {
    const message = err instanceof Error ? err.message : "Export failed.";
    pushToast({
      tone: "error",
      title: "Export failed",
      detail: message,
      actionLabel: "Retry",
      onAction: () => {
        void runExportWithDialog(opts);
      },
    });
    return false;
  }
}
