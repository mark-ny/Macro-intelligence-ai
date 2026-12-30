"use client";

import { useEffect, useState } from "react";
import { createClient } from "@/lib/supabase/client";
import type { Bid } from "./freshness";

const base = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

// undefined = public view, null = signed in admin waiting for verified ticks.
export function useGoldBid(enabled: boolean) {
  const [quote, setQuote] = useState<Bid | null>();
  useEffect(() => {
    let token: string | undefined | null = null;
    let active: AbortController | undefined;
    let retry: ReturnType<typeof setTimeout> | undefined;
    let disposed = false;

    function restart() {
      active?.abort();
      clearTimeout(retry);
      setQuote(token ? null : undefined);
      if (!token || document.hidden || disposed) return;
      active = new AbortController();
      void connect(token, active.signal);
    }

    async function connect(access: string, signal: AbortSignal) {

      let delay = 1000;
      try {
        const timeout = AbortSignal.timeout(75000);
        const response = await fetch(base + "/api/broker-data/admin/stream?gold_only=true", {
          headers: { Authorization: "Bearer " + access },
          cache: "no-store", signal: AbortSignal.any([signal, timeout]),
        });
        if (response.status === 401 || response.status === 403) {
          if (!signal.aborted) setQuote(null);
          return;
        }
        if (!response.ok || !response.body) throw Error();
        const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
        let buffer = "";
        try {
          while (!signal.aborted) {
            const { value, done } = await reader.read();
            if (done || signal.aborted) break;
            buffer += value;
            if (buffer.length > 65536) throw Error();
            const events = buffer.split("\n\n");
            buffer = events.pop() ?? "";
            for (const event of events) {
              if (event.startsWith("data: ")) setQuote(JSON.parse(event.slice(6)).gold ?? null);
            }
          }
        } finally {
          await reader.cancel().catch(() => {});
          reader.releaseLock();
        }
      } catch {
        if (!signal.aborted) setQuote(null);
        delay = 15000;
      }
      if (!signal.aborted) retry = setTimeout(() => void connect(access, signal), delay);
    }

    const { data } = createClient().auth.onAuthStateChange((_, session) => {
      if (disposed) return;
      const next = enabled && session?.user.app_metadata?.macro_admin === true ? session.access_token : undefined;
      if (next !== token) {
        token = next;
        restart();
      }
    });
    document.addEventListener("visibilitychange", restart);
    return () => {
      disposed = true;
      document.removeEventListener("visibilitychange", restart);
      data.subscription.unsubscribe();
      active?.abort();
      clearTimeout(retry);
    };
  }, [enabled]);
  return enabled ? quote : undefined;
}
