import { Copy, X } from "lucide-react";
import type { DebugRecord } from "./types";
import { cx } from "./ui";

// Server timings worth showing, in pipeline order. Anything else returned is listed after.
const TIMING_LABELS: Record<string, string> = {
  embed_ms: "Query embedding",
  redis_ms: "Redis (viewer + cache)",
  os_ms: "OpenSearch (round trip)",
  os_took_ms: "OpenSearch (engine took)",
  rerank_ms: "Social re-rank",
  total_ms: "Server total",
};

const FEATURES = ["text", "deg1", "deg2", "mutuals", "same_company", "same_school", "same_city", "pop"];

export function DebugPanel({ record, onClose }: { record: DebugRecord | null; onClose: () => void }) {
  const timings = record ? Object.entries(record.timings).filter(([k]) => k !== "candidates") : [];
  const ordered = [
    ...timings.filter(([k]) => k in TIMING_LABELS).sort(([a], [b]) => Object.keys(TIMING_LABELS).indexOf(a) - Object.keys(TIMING_LABELS).indexOf(b)),
    ...timings.filter(([k]) => !(k in TIMING_LABELS)),
  ];
  const rows = record?.items.slice(0, 10) ?? [];
  const featureCols = FEATURES.filter((f) => rows.some((r) => r.score_breakdown?.[f]));

  return (
    <section className="fixed inset-x-0 bottom-0 z-30 h-72 border-t border-slate-200 bg-white/95 shadow-[0_-8px_24px_rgba(15,23,42,0.08)] backdrop-blur">
      <header className="flex items-center justify-between border-b border-slate-100 px-4 py-2">
        <div className="flex flex-wrap items-center gap-3 text-sm">
          <span className="font-semibold">Debug</span>
          {record ? (
            <>
              <span className="text-slate-500">{record.label}</span>
              {record.cacheHit !== null && (
                <span
                  className={cx(
                    "rounded-full px-2 py-0.5 text-xs font-medium",
                    record.cacheHit ? "bg-emerald-50 text-emerald-700" : "bg-amber-50 text-amber-700",
                  )}
                >
                  cache {record.cacheHit ? "hit" : "miss"}
                </span>
              )}
              {record.traceId && (
                <button
                  onClick={() => navigator.clipboard?.writeText(record.traceId!)}
                  className="inline-flex items-center gap-1 font-mono text-xs text-slate-500 hover:text-slate-800"
                  title="Copy trace_id (grep it with `make trace ID=...`)"
                >
                  trace {record.traceId.slice(0, 12)}… <Copy className="h-3 w-3" />
                </button>
              )}
            </>
          ) : (
            <span className="text-slate-400">Search or type to see timings and score breakdowns.</span>
          )}
        </div>
        <button onClick={onClose} className="text-slate-400 hover:text-slate-600" aria-label="Close debug">
          <X className="h-4 w-4" />
        </button>
      </header>

      {record && (
        <div className="grid h-[calc(100%-41px)] grid-cols-1 gap-4 overflow-y-auto p-4 md:grid-cols-[16rem_1fr]">
          <div>
            <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">Timings</h3>
            <dl className="space-y-1 text-sm">
              {ordered.map(([k, v]) => (
                <div key={k} className="flex justify-between gap-4">
                  <dt className="text-slate-500">{TIMING_LABELS[k] ?? k}</dt>
                  <dd className="font-mono tabular-nums">{v.toFixed(1)} ms</dd>
                </div>
              ))}
              <div className="flex justify-between gap-4 border-t border-slate-100 pt-1">
                <dt className="text-slate-500">Browser round trip</dt>
                <dd className="font-mono tabular-nums">{record.clientMs.toFixed(1)} ms</dd>
              </div>
              {record.timings.candidates !== undefined && (
                <div className="flex justify-between gap-4">
                  <dt className="text-slate-500">Candidates re-ranked</dt>
                  <dd className="font-mono tabular-nums">{record.timings.candidates}</dd>
                </div>
              )}
            </dl>
          </div>

          <div className="min-w-0">
            <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">
              Score breakdown (top {rows.length})
            </h3>
            {rows.length === 0 ? (
              <p className="text-sm text-slate-400">No results.</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs">
                  <thead>
                    <tr className="text-left text-slate-500">
                      <th className="py-1 pr-3 font-medium">#</th>
                      <th className="py-1 pr-3 font-medium">Person</th>
                      {record.kind !== "pymk" && <th className="py-1 pr-3 text-right font-medium">gate</th>}
                      {featureCols.map((f) => (
                        <th key={f} className="py-1 pr-3 text-right font-medium">
                          {f}
                        </th>
                      ))}
                      <th className="py-1 text-right font-medium">total</th>
                    </tr>
                  </thead>
                  <tbody className="font-mono tabular-nums">
                    {rows.map((r, i) => {
                      const b = r.score_breakdown ?? {};
                      return (
                        <tr key={r.id} className="border-t border-slate-100">
                          <td className="py-1 pr-3 text-slate-400">{i + 1}</td>
                          <td className="max-w-48 truncate py-1 pr-3 font-sans">{r.full_name}</td>
                          {record.kind !== "pymk" && (
                            <td className={cx("py-1 pr-3 text-right", b.gate === 0 && "text-rose-600")}>
                              {b.gate ?? "–"}
                            </td>
                          )}
                          {featureCols.map((f) => (
                            <td key={f} className={cx("py-1 pr-3 text-right", !b[f] && "text-slate-300")}>
                              {b[f] ? b[f].toFixed(2) : "·"}
                            </td>
                          ))}
                          <td className="py-1 text-right font-semibold">{(b.total ?? r.score).toFixed(2)}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
