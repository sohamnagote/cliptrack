import { useEffect, useState } from "react";
import { api } from "../api/client";

const STORAGE_KEY = "cliptrack_fx_usd_inr_v1";
const DEFAULT_RATE = 84.5;

let cachedRate: number = (() => {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (raw) {
      const parsed = JSON.parse(raw) as { rate?: number };
      if (typeof parsed.rate === "number" && parsed.rate >= 40 && parsed.rate <= 200) {
        return parsed.rate;
      }
    }
  } catch {
    // ignore storage errors
  }
  return DEFAULT_RATE;
})();

let fetchedOnce = false;
const listeners = new Set<(rate: number) => void>();

async function ensureFxRate(): Promise<void> {
  if (fetchedOnce) return;
  fetchedOnce = true;
  try {
    const res = await api.getUsdInrRate();
    if (typeof res.rate === "number" && res.rate >= 40 && res.rate <= 200) {
      cachedRate = res.rate;
      try {
        localStorage.setItem(STORAGE_KEY, JSON.stringify({ rate: res.rate, updated_at: res.updated_at }));
      } catch {
        // ignore storage errors
      }
      for (const cb of listeners) cb(cachedRate);
    }
  } catch {
    // keep cached/default rate when offline
  }
}

export function useUsdToInrRate(): number {
  const [rate, setRate] = useState<number>(cachedRate);

  useEffect(() => {
    listeners.add(setRate);
    void ensureFxRate();
    return () => {
      listeners.delete(setRate);
    };
  }, []);

  return rate;
}

export function formatInrAmount(usdAmount: number, rate: number): string {
  const inr = usdAmount * rate;
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    minimumFractionDigits: inr >= 100 ? 0 : 2,
    maximumFractionDigits: inr >= 100 ? 0 : 2,
  }).format(inr);
}
