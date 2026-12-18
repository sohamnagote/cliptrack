import type { CopyFormat } from "../types";

export const COPY_FORMAT_LABELS: Record<CopyFormat, string> = {
  blank_line: "Blank line between (default)",
  no_gap: "No gap (one per line)",
  numbered: "Numbered (1. link)",
};

export function canonicalReelUrl(shortcode: string): string {
  const clean = shortcode.trim().replace(/^\/+|\/+$/g, "");
  return `https://www.instagram.com/reel/${clean}/`;
}

export function formatReelLinks(urls: string[], format: CopyFormat = "blank_line"): string {
  const cleaned = urls.map((u) => u.trim()).filter(Boolean);
  if (cleaned.length === 0) return "";
  if (cleaned.length === 1 && format !== "numbered") return cleaned[0];
  if (format === "no_gap") return cleaned.join("\n");
  if (format === "numbered") return cleaned.map((u, idx) => `${idx + 1}. ${u}`).join("\n");
  return cleaned.join("\n\n");
}

function normalizeNewlines(s: string): string {
  return s.replace(/\r\n/g, "\n").replace(/\r/g, "\n");
}

type FallbackListener = (text: string | null) => void;
let fallbackText: string | null = null;
const fallbackListeners = new Set<FallbackListener>();

export function subscribeCopyFallback(fn: FallbackListener): () => void {
  fallbackListeners.add(fn);
  return () => {
    fallbackListeners.delete(fn);
  };
}

export function openCopyFallbackModal(text: string): void {
  fallbackText = text;
  for (const fn of fallbackListeners) fn(fallbackText);
}

export function closeCopyFallbackModal(): void {
  fallbackText = null;
  for (const fn of fallbackListeners) fn(null);
}

export interface CopyMethodHooks {
  bridgeWrite?: (text: string) => Promise<boolean>;
  bridgeRead?: () => Promise<string>;
  navigatorWrite?: (text: string) => Promise<void>;
  navigatorRead?: () => Promise<string>;
  execCommandCopy?: (text: string) => boolean;
  onManualFallback?: (text: string) => void;
}

/**
 * Reliable 4-step clipboard chain for PyWebView + WebView2:
 * 1) Win32 bridge copy_to_clipboard (CF_UNICODETEXT + CRLF) + readback check
 * 2) navigator.clipboard.writeText (LF) + readback check when available
 * 3) Hidden textarea + document.execCommand("copy")
 * 4) Manual "Copy didn't work" dialog with auto-selected read-only textarea
 */
export async function copyTextReliably(
  rawText: string,
  hooks: CopyMethodHooks = {}
): Promise<{ ok: boolean; method: "win32_bridge" | "navigator" | "exec_command" | "manual_dialog" }> {
  const lfText = normalizeNewlines(rawText);

  // 1. Native Python/Win32 bridge
  const hasBridge = typeof window !== "undefined" && Boolean(window.pywebview?.api?.copy_to_clipboard);
  const bridgeWrite =
    hooks.bridgeWrite ??
    (async (t: string) =>
      Boolean(typeof window !== "undefined" ? await window.pywebview?.api?.copy_to_clipboard?.(t) : false));
  const bridgeRead =
    hooks.bridgeRead ??
    (async () =>
      (typeof window !== "undefined" ? await window.pywebview?.api?.read_clipboard?.() : "") ?? "");

  if (hasBridge || hooks.bridgeWrite) {
    try {
      const wrote = await bridgeWrite(lfText);
      if (wrote) {
        const readBack = await bridgeRead();
        if (!readBack || normalizeNewlines(readBack) === lfText) {
          return { ok: true, method: "win32_bridge" };
        }
      }
    } catch {
      // fall through to next method
    }
  }

  // 2. Browser navigator.clipboard
  const hasNav = typeof navigator !== "undefined" && Boolean(navigator.clipboard?.writeText);
  const navWrite =
    hooks.navigatorWrite ??
    (hasNav ? (t: string) => navigator.clipboard.writeText(t) : undefined);
  const navRead =
    hooks.navigatorRead ??
    (typeof navigator !== "undefined" && navigator.clipboard?.readText
      ? () => navigator.clipboard.readText()
      : undefined);

  if (navWrite) {
    try {
      await navWrite(lfText);
      if (navRead) {
        try {
          const readBack = await navRead();
          if (readBack && normalizeNewlines(readBack) !== lfText) {
            throw new Error("Clipboard readback mismatch");
          }
        } catch (err) {
          if (err instanceof Error && err.message === "Clipboard readback mismatch") {
            throw err;
          }
          // readText permission denied while writeText succeeded — allow
        }
      }
      return { ok: true, method: "navigator" };
    } catch {
      // fall through to execCommand
    }
  }

  // 3. Hidden textarea + document.execCommand("copy")
  const execCopy =
    hooks.execCommandCopy ??
    ((t: string) => {
      if (typeof document === "undefined" || !document.body) return false;
      const ta = document.createElement("textarea");
      ta.value = t;
      ta.setAttribute("readonly", "");
      ta.style.position = "fixed";
      ta.style.left = "-9999px";
      ta.style.top = "0";
      document.body.appendChild(ta);
      ta.select();
      let copied = false;
      try {
        copied = document.execCommand("copy");
      } catch {
        copied = false;
      } finally {
        document.body.removeChild(ta);
      }
      return copied;
    });

  try {
    if (execCopy(lfText)) {
      return { ok: true, method: "exec_command" };
    }
  } catch {
    // fall through to manual dialog
  }

  // 4. All automated methods failed -> open manual fallback dialog
  if (hooks.onManualFallback) {
    hooks.onManualFallback(lfText);
  } else {
    openCopyFallbackModal(lfText);
  }
  return { ok: false, method: "manual_dialog" };
}
