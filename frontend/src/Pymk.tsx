import { Check, RefreshCw, UserPlus } from "lucide-react";
import type { PersonItem, PymkResponse } from "./types";
import { Avatar, Button, Spinner, timeAgo } from "./ui";

interface Props {
  result: PymkResponse | null;
  loading: boolean;
  pending: Set<number>; // connect requests in flight / just sent
  onConnect: (item: PersonItem) => void;
  onOpen: (item: PersonItem) => void;
  onRefresh: () => void;
}

export function PymkPanel({ result, loading, pending, onConnect, onOpen, onRefresh }: Props) {
  return (
    <section className="rounded-xl bg-white p-4 ring-1 ring-slate-200">
      <header className="mb-3 flex items-center justify-between">
        <div>
          <h2 className="text-sm font-semibold">People you may know</h2>
          {result?.computed_at && (
            <p className="text-[11px] text-slate-400">
              {result.source === "lazy" ? "computed just now" : `updated ${timeAgo(result.computed_at)}`}
            </p>
          )}
        </div>
        <button onClick={onRefresh} className="text-slate-400 hover:text-slate-600" aria-label="Refresh suggestions">
          {loading ? <Spinner /> : <RefreshCw className="h-4 w-4" />}
        </button>
      </header>

      {!result && loading && <p className="text-sm text-slate-400">Finding people…</p>}
      {result && result.items.length === 0 && (
        <p className="text-sm text-slate-500">No suggestions yet. Connect with someone to get started.</p>
      )}

      <ul className="space-y-3">
        {result?.items.map((item) => {
          const sent = pending.has(item.id);
          return (
            <li key={item.id} className="flex items-start gap-3">
              <button onClick={() => onOpen(item)} className="shrink-0">
                <Avatar id={item.id} name={item.full_name} size="sm" />
              </button>
              <div className="min-w-0 flex-1">
                <button onClick={() => onOpen(item)} className="block max-w-full truncate text-left text-sm font-medium hover:underline">
                  {item.full_name}
                </button>
                <p className="truncate text-xs text-slate-500">{item.title ?? item.headline}</p>
                {item.reasons[0] && <p className="truncate text-xs text-indigo-600">{item.reasons[0]}</p>}
              </div>
              <Button
                variant={sent ? "ghost" : "secondary"}
                onClick={() => onConnect(item)}
                disabled={sent}
                className="shrink-0 px-2"
                aria-label={`Connect with ${item.full_name}`}
              >
                {sent ? <Check className="h-4 w-4 text-emerald-600" /> : <UserPlus className="h-4 w-4" />}
              </Button>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
