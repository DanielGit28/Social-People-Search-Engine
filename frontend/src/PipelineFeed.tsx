import { Activity, X } from "lucide-react";
import { useCallback, useRef, useState } from "react";
import { api } from "./api";
import type { FeedEntry } from "./types";
import { cx, timeAgo, useInterval } from "./ui";

// Stages in pipeline order: API -> outbox -> Kafka (relayed) -> consumers.
const STAGES: Record<string, { label: string; style: string }> = {
  relayed: { label: "outbox → kafka", style: "bg-slate-100 text-slate-700" },
  indexed: { label: "indexer", style: "bg-indigo-50 text-indigo-700" },
  graph: { label: "graph-worker", style: "bg-emerald-50 text-emerald-700" },
  pymk: { label: "pymk", style: "bg-amber-50 text-amber-800" },
  signals: { label: "signals", style: "bg-rose-50 text-rose-700" },
};

function detail(e: FeedEntry): string {
  if (typeof e.freshness_ms === "number") return `${e.outcome ?? "applied"} · ${(e.freshness_ms / 1000).toFixed(2)}s after write`;
  if (typeof e.connected === "boolean") return e.connected ? "connected" : "disconnected";
  if (typeof e.blocked === "boolean") return e.blocked ? "blocked" : "unblocked";
  if (typeof e.ms === "number") return `recomputed in ${e.ms} ms`;
  if (typeof e.topic === "string") return e.topic;
  if (typeof e.position === "number") return `click at position ${e.position + 1}`;
  return "";
}

export function PipelineFeed({ onClose, raised }: { onClose: () => void; raised: boolean }) {
  const [entries, setEntries] = useState<FeedEntry[]>([]);
  const [error, setError] = useState(false);
  const seen = useRef<Set<string>>(new Set());
  const [fresh, setFresh] = useState<Set<string>>(new Set());
  const [now, setNow] = useState(Date.now());

  const poll = useCallback(() => {
    api
      .recentEvents()
      .then(({ data }) => {
        const keyOf = (e: FeedEntry) => `${e.ts}|${e.stage}|${e.key}`;
        const first = seen.current.size === 0;
        const newKeys = new Set(data.map(keyOf).filter((k) => !seen.current.has(k)));
        newKeys.forEach((k) => seen.current.add(k));
        setFresh(first ? new Set() : newKeys);
        setEntries(data);
        setError(false);
        setNow(Date.now());
      })
      .catch(() => setError(true));
  }, []);

  useInterval(poll, 1000);

  return (
    <section
      className={cx(
        "fixed left-4 z-30 flex max-h-[45vh] w-[26rem] max-w-[calc(100vw-2rem)] flex-col rounded-xl bg-white shadow-xl ring-1 ring-slate-200",
        raised ? "bottom-[19.5rem]" : "bottom-4",
      )}
    >
      <header className="flex items-center justify-between border-b border-slate-100 px-4 py-2">
        <span className="flex items-center gap-2 text-sm font-semibold">
          <Activity className="h-4 w-4 text-indigo-600" /> Live pipeline
          <span className={cx("h-2 w-2 rounded-full", error ? "bg-rose-500" : "animate-pulse bg-emerald-500")} />
        </span>
        <button onClick={onClose} className="text-slate-400 hover:text-slate-600" aria-label="Close pipeline feed">
          <X className="h-4 w-4" />
        </button>
      </header>
      <ol className="flex-1 space-y-1 overflow-y-auto p-2 text-xs">
        {entries.length === 0 && (
          <li className="px-2 py-3 text-slate-400">
            Waiting for events. Edit a profile, connect, block or click a result.
          </li>
        )}
        {entries.map((e) => {
          const k = `${e.ts}|${e.stage}|${e.key}`;
          const stage = STAGES[e.stage] ?? { label: e.stage, style: "bg-slate-100 text-slate-700" };
          return (
            <li
              key={k}
              className={cx(
                "grid grid-cols-[6.5rem_1fr_auto] items-center gap-2 rounded-lg px-2 py-1.5 transition-colors duration-1000",
                fresh.has(k) ? "bg-indigo-50" : "bg-transparent",
              )}
            >
              <span className={cx("truncate rounded px-1.5 py-0.5 text-center font-medium", stage.style)}>
                {stage.label}
              </span>
              <span className="min-w-0">
                <span className="font-mono text-slate-800">{e.event_type}</span>{" "}
                <span className="text-slate-500">#{e.key}</span>
                <span className="block truncate text-slate-400">
                  {detail(e)}
                  {e.trace_id && <span className="font-mono"> · {e.trace_id.slice(0, 8)}</span>}
                </span>
              </span>
              <span className="whitespace-nowrap text-slate-400">{timeAgo(e.ts, now)}</span>
            </li>
          );
        })}
      </ol>
    </section>
  );
}
