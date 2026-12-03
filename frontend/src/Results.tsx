import { Building2, GraduationCap, MapPin, X } from "lucide-react";
import type { Facet, Filters, PersonItem, SearchMode, SearchResponse } from "./types";
import { Avatar, Button, DegreeBadge, PrivateMark, Reasons, Spinner, cx } from "./ui";

export function ResultCard({ item, onOpen }: { item: PersonItem; onOpen: () => void }) {
  return (
    <button
      onClick={onOpen}
      className="flex w-full items-start gap-4 rounded-xl bg-white p-4 text-left ring-1 ring-slate-200 transition hover:ring-indigo-300 hover:shadow-sm"
    >
      <Avatar id={item.id} name={item.full_name} />
      <div className="min-w-0 flex-1 space-y-1.5">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-semibold">{item.full_name}</span>
          <DegreeBadge degree={item.degree} />
          {item.is_private && <PrivateMark />}
        </div>
        {item.headline && <p className="line-clamp-2 text-sm text-slate-600">{item.headline}</p>}
        <p className="flex flex-wrap gap-x-3 gap-y-0.5 text-xs text-slate-500">
          {item.company && (
            <span className="inline-flex items-center gap-1">
              <Building2 className="h-3.5 w-3.5" /> {item.company}
            </span>
          )}
          {item.city && (
            <span className="inline-flex items-center gap-1">
              <MapPin className="h-3.5 w-3.5" /> {item.city}
            </span>
          )}
          {item.mutual_count > 0 && <span>{item.mutual_count} mutual</span>}
        </p>
        <Reasons reasons={item.reasons} />
      </div>
    </button>
  );
}

const DIMENSIONS: { key: keyof SearchResponse["facets"]; filter: keyof Filters; label: string; Icon: typeof MapPin }[] = [
  { key: "company", filter: "company_id", label: "Company", Icon: Building2 },
  { key: "school", filter: "school_id", label: "School", Icon: GraduationCap },
  { key: "city", filter: "city_id", label: "City", Icon: MapPin },
];

export function FilterSidebar({
  facets,
  filters,
  names,
  onChange,
}: {
  facets: SearchResponse["facets"];
  filters: Filters;
  names: Record<string, string>;
  onChange: (f: Filters) => void;
}) {
  return (
    <aside className="space-y-5">
      {DIMENSIONS.map(({ key, filter, label, Icon }) => {
        const selected = filters[filter];
        const options: Facet[] = facets[key];
        if (!options.length && selected === undefined) return null;
        return (
          <div key={key}>
            <h3 className="mb-2 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-slate-500">
              <Icon className="h-3.5 w-3.5" /> {label}
            </h3>
            {selected !== undefined ? (
              <button
                onClick={() => onChange({ ...filters, [filter]: undefined })}
                className="flex w-full items-center justify-between rounded-lg bg-indigo-600 px-2.5 py-1.5 text-left text-sm text-white"
              >
                <span className="truncate">{names[`${filter}:${selected}`] ?? `#${selected}`}</span>
                <X className="h-3.5 w-3.5 shrink-0" />
              </button>
            ) : (
              <ul className="space-y-0.5">
                {options.map((f) => (
                  <li key={f.id}>
                    <button
                      onClick={() => onChange({ ...filters, [filter]: f.id })}
                      className="flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-1 text-left text-sm text-slate-700 hover:bg-slate-100"
                    >
                      <span className="truncate">{f.name}</span>
                      <span className="text-xs text-slate-400">{f.count}</span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>
        );
      })}
    </aside>
  );
}

export function ResultList({
  query,
  total,
  mode,
  onMode,
  items,
  hasMore,
  loading,
  loadingMore,
  onOpen,
  onMore,
}: {
  query: string;
  total: number;
  mode: SearchMode;
  onMode: (mode: SearchMode) => void;
  items: PersonItem[];
  hasMore: boolean;
  loading: boolean;
  loadingMore: boolean;
  onOpen: (item: PersonItem, position: number) => void;
  onMore: () => void;
}) {
  return (
    <section className={cx("space-y-3 transition-opacity", loading && "opacity-50")}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm text-slate-500">
          {total === 0 ? (
            <>
              No people found{query && <> for “{query}”</>}.
              {mode === "keyword" && (
                <button onClick={() => onMode("hybrid")} className="ml-1 font-medium text-indigo-600 hover:underline">
                  Try semantic search
                </button>
              )}
            </>
          ) : (
            <>
              {total === 200 ? "Top 200" : total} {total === 1 ? "person" : "people"}
              {query && <> for “{query}”</>}, ranked for you
            </>
          )}
        </p>
        <ModeToggle mode={mode} onChange={onMode} />
      </div>
      {items.map((item, i) => (
        <ResultCard key={item.id} item={item} onOpen={() => onOpen(item, i)} />
      ))}
      {hasMore && (
        <div className="flex justify-center pt-2">
          <Button onClick={onMore} disabled={loadingMore}>
            {loadingMore && <Spinner />} Show more
          </Button>
        </div>
      )}
    </section>
  );
}

const MODES: { value: SearchMode; label: string; title: string }[] = [
  {
    value: "hybrid",
    label: "Semantic",
    title: "Hybrid: keyword (BM25) + meaning (vector k-NN). Finds “backend engineers in Heredia”.",
  },
  { value: "keyword", label: "Keyword", title: "Plain BM25 text matching: the baseline to compare." },
];

function ModeToggle({ mode, onChange }: { mode: SearchMode; onChange: (m: SearchMode) => void }) {
  return (
    <div role="radiogroup" aria-label="Search mode" className="inline-flex rounded-lg bg-slate-100 p-0.5 text-xs">
      {MODES.map((m) => (
        <button
          key={m.value}
          role="radio"
          aria-checked={mode === m.value}
          title={m.title}
          onClick={() => onChange(m.value)}
          className={cx(
            "rounded-md px-2.5 py-1 font-medium transition",
            mode === m.value ? "bg-white text-slate-900 shadow-sm" : "text-slate-500 hover:text-slate-700",
          )}
        >
          {m.label}
        </button>
      ))}
    </div>
  );
}
