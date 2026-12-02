import { Search, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api } from "./api";
import type { DebugRecord, PersonItem, TypeaheadResponse } from "./types";
import { Avatar, DegreeBadge, PrivateMark, Spinner, cx, useDebounced } from "./ui";

interface Props {
  viewer: number | null;
  value: string;
  onChange: (q: string) => void;
  onSubmit: (q: string) => void;
  onPick: (item: PersonItem, queryHash: string, position: number) => void;
  onDebug: (record: DebugRecord) => void;
}

export function SearchBox({ viewer, value, onChange, onSubmit, onPick, onDebug }: Props) {
  const [open, setOpen] = useState(false);
  const [result, setResult] = useState<TypeaheadResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [active, setActive] = useState(-1);
  const q = useDebounced(value.trim(), 120);
  const boxRef = useRef<HTMLDivElement>(null);

  // Fetch suggestions as you type; a newer keystroke (or viewer switch) aborts the older one.
  useEffect(() => {
    if (q.length < 2) {
      setResult(null);
      return;
    }
    const ctrl = new AbortController();
    setLoading(true);
    api
      .typeahead(viewer, q, ctrl.signal)
      .then(({ data, ms }) => {
        setResult(data);
        setActive(-1);
        onDebug({
          kind: "typeahead",
          label: `typeahead "${q}"`,
          cacheHit: data.cache_hit,
          timings: data.timings ?? {},
          traceId: data.trace_id ?? null,
          clientMs: ms,
          items: data.items,
          at: Date.now(),
        });
      })
      .catch((e) => {
        if (e.name !== "AbortError") setResult(null);
      })
      .finally(() => {
        if (!ctrl.signal.aborted) setLoading(false);
      });
    return () => ctrl.abort();
    // onDebug is App's state setter (stable); re-run only on query or viewer change.
  }, [q, viewer]);

  // Close when clicking outside.
  useEffect(() => {
    const onDoc = (e: MouseEvent) => {
      if (!boxRef.current?.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", onDoc);
    return () => document.removeEventListener("mousedown", onDoc);
  }, []);

  const items = result?.items ?? [];
  const showDropdown = open && value.trim().length >= 2 && (items.length > 0 || !loading);

  const pick = (i: number) => {
    const item = items[i];
    if (!item || !result) return;
    setOpen(false);
    onPick(item, result.query_hash, i);
  };

  const onKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setOpen(true);
      setActive((a) => Math.min(a + 1, items.length - 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setActive((a) => Math.max(a - 1, -1));
    } else if (e.key === "Enter") {
      e.preventDefault();
      if (active >= 0) pick(active);
      else {
        setOpen(false);
        onSubmit(value.trim());
      }
    } else if (e.key === "Escape") {
      setOpen(false);
    }
  };

  return (
    <div ref={boxRef} className="relative w-full">
      <div className="flex items-center gap-2 rounded-xl bg-white px-3 ring-1 ring-slate-300 focus-within:ring-2 focus-within:ring-indigo-500">
        <Search className="h-4 w-4 shrink-0 text-slate-400" />
        <input
          value={value}
          onChange={(e) => {
            onChange(e.target.value);
            setOpen(true);
          }}
          onFocus={() => setOpen(true)}
          onKeyDown={onKeyDown}
          placeholder="Search people by name, title, company…"
          className="h-10 w-full bg-transparent text-sm outline-none placeholder:text-slate-400"
          role="combobox"
          aria-label="Search people"
          aria-expanded={showDropdown}
          aria-controls="typeahead-list"
          aria-activedescendant={active >= 0 ? `ta-${items[active]?.id}` : undefined}
        />
        {loading && <Spinner />}
        {value && (
          <button
            onClick={() => {
              onChange("");
              setResult(null);
            }}
            className="text-slate-400 hover:text-slate-600"
            aria-label="Clear search"
          >
            <X className="h-4 w-4" />
          </button>
        )}
      </div>

      {showDropdown && (
        <ul
          id="typeahead-list"
          role="listbox"
          className="absolute left-0 right-0 top-12 z-30 overflow-hidden rounded-xl bg-white py-1 shadow-xl ring-1 ring-slate-200"
        >
          {items.length === 0 && (
            <li className="px-4 py-3 text-sm text-slate-500">No people match “{value.trim()}”.</li>
          )}
          {items.map((item, i) => (
            <li
              key={item.id}
              id={`ta-${item.id}`}
              role="option"
              aria-selected={i === active}
              onMouseEnter={() => setActive(i)}
              onMouseDown={(e) => {
                e.preventDefault();
                pick(i);
              }}
              className={cx(
                "flex cursor-pointer items-center gap-3 px-3 py-2",
                i === active && "bg-slate-50",
              )}
            >
              <Avatar id={item.id} name={item.full_name} size="sm" />
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-1.5">
                  <span className="truncate text-sm font-medium">{item.full_name}</span>
                  <DegreeBadge degree={item.degree} />
                  {item.is_private && <PrivateMark />}
                </div>
                <div className="truncate text-xs text-slate-500">
                  {[item.title, item.company, item.city].filter(Boolean).join(" · ")}
                </div>
              </div>
              {item.reasons[0] && (
                <span className="hidden shrink-0 text-xs text-indigo-600 sm:block">{item.reasons[0]}</span>
              )}
            </li>
          ))}
          {items.length > 0 && (
            <li
              onMouseDown={(e) => {
                e.preventDefault();
                setOpen(false);
                onSubmit(value.trim());
              }}
              className="cursor-pointer border-t border-slate-100 px-4 py-2 text-xs text-slate-500 hover:bg-slate-50"
            >
              See all results for “{value.trim()}” <kbd className="ml-1 rounded bg-slate-100 px-1">Enter</kbd>
            </li>
          )}
        </ul>
      )}
    </div>
  );
}
