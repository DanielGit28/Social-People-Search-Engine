import { Activity, Bug, UserRound, UsersRound } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./api";
import { DebugPanel } from "./DebugPanel";
import { PipelineFeed } from "./PipelineFeed";
import { ProfileDrawer } from "./ProfileDrawer";
import { PymkPanel } from "./Pymk";
import { FilterSidebar, ResultList } from "./Results";
import { SearchBox } from "./SearchBox";
import type {
  DebugRecord,
  Filters,
  Persona,
  PersonItem,
  PymkResponse,
  SearchMode,
  SearchResponse,
} from "./types";
import { Avatar, Button, Spinner, cx } from "./ui";

const VIEWER_KEY = "people-search.viewer";
const MODE_KEY = "people-search.mode";
const IMPRESSIONS_PER_SEARCH = 10;
// Writes go API -> outbox -> Kafka -> workers; re-read a few times so the UI catches up
// within the pipeline's ~1-2 s without polling forever.
const CATCH_UP_MS = [1200, 3000, 6000];

interface SearchState {
  q: string;
  filters: Filters;
  mode: SearchMode;
}

export default function App() {
  const [personas, setPersonas] = useState<Persona[]>([]);
  const [viewer, setViewer] = useState<number | null>(() => {
    const saved = localStorage.getItem(VIEWER_KEY);
    return saved ? Number(saved) : null;
  });
  const [query, setQuery] = useState("");
  // Semantic (hybrid BM25 + k-NN) by default; Keyword is the plain BM25 baseline to compare.
  const [mode, setMode] = useState<SearchMode>(() =>
    localStorage.getItem(MODE_KEY) === "keyword" ? "keyword" : "hybrid",
  );
  const [submitted, setSubmitted] = useState<SearchState | null>(null);
  const [search, setSearch] = useState<SearchResponse | null>(null);
  const [items, setItems] = useState<PersonItem[]>([]);
  const [searching, setSearching] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [facetNames, setFacetNames] = useState<Record<string, string>>({});
  const [pymk, setPymk] = useState<PymkResponse | null>(null);
  const [pymkLoading, setPymkLoading] = useState(false);
  const [pending, setPending] = useState<Set<number>>(new Set());
  const [profileId, setProfileId] = useState<number | null>(null);
  const [profileReload, setProfileReload] = useState(0);
  const [debugOpen, setDebugOpen] = useState(false);
  const [feedOpen, setFeedOpen] = useState(false);
  const [debug, setDebug] = useState<DebugRecord | null>(null);
  const searchSeq = useRef(0);

  // --- personas / viewer --------------------------------------------------------------

  const loadPersonas = useCallback(() => {
    api.personas().then(({ data }) => {
      setPersonas(data);
      setViewer((v) => (v !== null && data.some((p) => p.id === v) ? v : (data[0]?.id ?? null)));
    });
  }, []);

  useEffect(loadPersonas, [loadPersonas]);

  useEffect(() => {
    if (viewer !== null) localStorage.setItem(VIEWER_KEY, String(viewer));
    setPending(new Set());
  }, [viewer]);

  const persona = personas.find((p) => p.id === viewer) ?? null;

  // --- search ---------------------------------------------------------------------------

  const runSearch = useCallback(
    async (state: SearchState, opts: { quiet?: boolean } = {}) => {
      const seq = ++searchSeq.current;
      if (!opts.quiet) setSearching(true);
      try {
        const { data, ms } = await api.search(viewer, state.q, state.filters, state.mode);
        if (seq !== searchSeq.current) return; // a newer search started
        setSearch(data);
        setItems(data.items);
        setFacetNames((names) => {
          const next = { ...names };
          data.facets.company.forEach((f) => (next[`company_id:${f.id}`] = f.name));
          data.facets.school.forEach((f) => (next[`school_id:${f.id}`] = f.name));
          data.facets.city.forEach((f) => (next[`city_id:${f.id}`] = f.name));
          return next;
        });
        setDebug({
          kind: "search",
          label: `${data.mode === "hybrid" ? "semantic" : "keyword"} search "${state.q}"${Object.keys(data.filters).length ? " + filters" : ""}`,
          cacheHit: data.cache_hit,
          timings: data.timings ?? {},
          traceId: data.trace_id ?? null,
          clientMs: ms,
          items: data.items,
          at: Date.now(),
        });
        if (!opts.quiet) {
          data.items
            .slice(0, IMPRESSIONS_PER_SEARCH)
            .forEach((it, i) => api.signal(viewer, "impression", data.query_hash, it.id, i));
        }
      } finally {
        if (seq === searchSeq.current) setSearching(false);
      }
    },
    [viewer],
  );

  useEffect(() => {
    if (submitted) runSearch(submitted);
  }, [submitted, runSearch]);

  const loadMore = async () => {
    if (!submitted || !search?.next_cursor) return;
    setLoadingMore(true);
    try {
      const { data } = await api.search(
        viewer,
        submitted.q,
        submitted.filters,
        submitted.mode,
        search.next_cursor,
      );
      setSearch(data);
      setItems((prev) => [...prev, ...data.items]);
    } finally {
      setLoadingMore(false);
    }
  };

  // --- PYMK -----------------------------------------------------------------------------

  const loadPymk = useCallback(
    async (record = false) => {
      if (viewer === null) return;
      setPymkLoading(true);
      try {
        const { data, ms } = await api.pymk(viewer);
        setPymk(data);
        if (record) {
          setDebug({
            kind: "pymk",
            label: `pymk (${data.source})`,
            cacheHit: null,
            timings: data.timings ?? {},
            traceId: data.trace_id ?? null,
            clientMs: ms,
            items: data.items,
            at: Date.now(),
          });
        }
      } finally {
        setPymkLoading(false);
      }
    },
    [viewer],
  );

  useEffect(() => {
    setPymk(null);
    loadPymk();
  }, [loadPymk]);

  // --- after writes ---------------------------------------------------------------------

  // Delayed refreshes must use the state current WHEN THEY FIRE, not when they were scheduled:
  // otherwise a refresh from an earlier viewer/query overwrites what the user is looking at now.
  const latest = useRef({ submitted, runSearch, loadPymk });
  useEffect(() => {
    latest.current = { submitted, runSearch, loadPymk };
  }, [submitted, runSearch, loadPymk]);
  const timers = useRef<number[]>([]);
  useEffect(
    () => () => {
      timers.current.forEach(clearTimeout); // switching viewer cancels pending catch-ups
      timers.current = [];
    },
    [viewer],
  );

  const refreshNow = useCallback(() => {
    const { submitted: s, runSearch: search, loadPymk: pymkLoad } = latest.current;
    setProfileReload((n) => n + 1);
    pymkLoad();
    loadPersonas();
    if (s) search(s, { quiet: true });
  }, [loadPersonas]);

  const catchUp = useCallback(
    (what: "connect" | "disconnect" | "block" | "edit") => {
      // Blocks are applied synchronously: the very next request already excludes them.
      if (what === "block") return refreshNow();
      for (const ms of CATCH_UP_MS) timers.current.push(window.setTimeout(refreshNow, ms));
    },
    [refreshNow],
  );

  const connectFromPymk = async (item: PersonItem) => {
    if (viewer === null) return;
    setPending((s) => new Set(s).add(item.id));
    try {
      await api.connect(viewer, item.id);
      catchUp("connect");
    } catch {
      setPending((s) => {
        const next = new Set(s);
        next.delete(item.id);
        return next;
      });
    }
  };

  // --- render ---------------------------------------------------------------------------

  const submit = (q: string) =>
    setSubmitted({ q, filters: q === submitted?.q ? submitted.filters : {}, mode });
  const changeMode = (next: SearchMode) => {
    setMode(next);
    localStorage.setItem(MODE_KEY, next);
    if (submitted) setSubmitted({ ...submitted, mode: next });
  };
  const openFromSearch = (item: PersonItem, position: number) => {
    if (search) api.signal(viewer, "click", search.query_hash, item.id, position);
    setProfileId(item.id);
  };

  return (
    <div className={cx("min-h-screen", debugOpen && "pb-80")}>
      <header className="sticky top-0 z-20 border-b border-slate-200 bg-white/90 backdrop-blur">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center gap-3 px-4 py-3 md:flex-nowrap">
          <button
            onClick={() => {
              setSubmitted(null);
              setSearch(null);
              setQuery("");
            }}
            className="flex shrink-0 items-center gap-2 font-semibold text-slate-900"
          >
            <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-indigo-600 text-white">
              <UsersRound className="h-4 w-4" />
            </span>
            <span className="hidden sm:inline">People</span>
          </button>
          {/* Own full-width row on phones, inline from md up. */}
          <div className="order-last w-full min-w-0 md:order-none md:w-auto md:max-w-2xl md:flex-1">
            <SearchBox
              viewer={viewer}
              value={query}
              onChange={setQuery}
              onSubmit={submit}
              onPick={(item, hash, position) => {
                api.signal(viewer, "click", hash, item.id, position);
                setProfileId(item.id);
              }}
              onDebug={setDebug}
            />
          </div>
          <div className="ml-auto flex shrink-0 items-center gap-2">
            <label className="hidden items-center gap-2 text-xs text-slate-500 lg:flex">
              Viewing as
            </label>
            <select
              value={viewer ?? ""}
              onChange={(e) => setViewer(e.target.value ? Number(e.target.value) : null)}
              className="max-w-40 rounded-lg bg-white py-1.5 pl-2 pr-7 text-sm ring-1 ring-inset ring-slate-300 sm:max-w-none"
              aria-label="View as persona"
            >
              {personas.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.full_name} (@{p.handle})
                </option>
              ))}
              <option value="">Anonymous</option>
            </select>
            <Button
              variant={feedOpen ? "primary" : "secondary"}
              onClick={() => setFeedOpen((o) => !o)}
              aria-pressed={feedOpen}
              title="Live pipeline feed"
              aria-label="Pipeline"
            >
              <Activity className="h-4 w-4" /> <span className="hidden md:inline">Pipeline</span>
            </Button>
            <Button
              variant={debugOpen ? "primary" : "secondary"}
              onClick={() => setDebugOpen((o) => !o)}
              aria-pressed={debugOpen}
              title="Debug: timings and score breakdown"
              aria-label="Debug"
            >
              <Bug className="h-4 w-4" /> <span className="hidden md:inline">Debug</span>
            </Button>
          </div>
        </div>
      </header>

      <main className="mx-auto grid max-w-7xl grid-cols-1 gap-6 px-4 py-6 lg:grid-cols-[13rem_minmax(0,1fr)_20rem]">
        <div className="hidden lg:block">
          {search && submitted && (
            <FilterSidebar
              facets={search.facets}
              filters={submitted.filters}
              names={facetNames}
              onChange={(filters) => setSubmitted({ ...submitted, filters })}
            />
          )}
        </div>

        <div className="min-w-0">
          {submitted && search ? (
            <ResultList
              query={submitted.q}
              total={search.total}
              mode={submitted.mode}
              onMode={changeMode}
              items={items}
              hasMore={!!search.next_cursor}
              loading={searching}
              loadingMore={loadingMore}
              onOpen={openFromSearch}
              onMore={loadMore}
            />
          ) : submitted ? (
            <div className="flex justify-center py-12">
              <Spinner />
            </div>
          ) : (
            <Welcome
              persona={persona}
              onTry={(q) => {
                setQuery(q);
                submit(q);
              }}
            />
          )}
        </div>

        <div className="space-y-4">
          {persona && (
            <button
              onClick={() => setProfileId(persona.id)}
              className="flex w-full items-center gap-3 rounded-xl bg-white p-3 text-left ring-1 ring-slate-200 hover:ring-indigo-300"
            >
              <Avatar id={persona.id} name={persona.full_name} />
              <div className="min-w-0">
                <p className="truncate text-sm font-semibold">{persona.full_name}</p>
                <p className="truncate text-xs text-slate-500">
                  {persona.title} · {persona.connection_count} connections
                </p>
              </div>
              <UserRound className="ml-auto h-4 w-4 shrink-0 text-slate-400" />
            </button>
          )}
          {viewer !== null && (
            <PymkPanel
              result={pymk}
              loading={pymkLoading}
              pending={pending}
              onConnect={connectFromPymk}
              onOpen={(item) => setProfileId(item.id)}
              onRefresh={() => loadPymk(true)}
            />
          )}
        </div>
      </main>

      {profileId !== null && (
        <ProfileDrawer
          viewer={viewer}
          userId={profileId}
          reloadKey={profileReload}
          onClose={() => setProfileId(null)}
          onChanged={(what) => {
            catchUp(what);
            if (what === "block") setProfileId(null);
          }}
        />
      )}
      {feedOpen && <PipelineFeed onClose={() => setFeedOpen(false)} raised={debugOpen} />}
      {debugOpen && <DebugPanel record={debug} onClose={() => setDebugOpen(false)} />}
    </div>
  );
}

function Welcome({ persona, onTry }: { persona: Persona | null; onTry: (q: string) => void }) {
  const tries = [
    "maria",
    "jose rodri",
    "backend engineers in Heredia",
    "product managers in Bogota",
    "Kodama Labs",
    "daniel mora",
  ];
  return (
    <section className="rounded-2xl bg-white p-8 ring-1 ring-slate-200">
      <h1 className="text-2xl font-semibold tracking-tight">Find people you know</h1>
      <p className="mt-2 max-w-prose text-sm leading-relaxed text-slate-600">
        Results are ranked for whoever you're viewing as: the same name can mean a different person
        depending on your network. Every result says why it's there.
      </p>
      {persona && (
        <p className="mt-4 rounded-lg bg-slate-50 px-3 py-2 text-sm text-slate-600">
          Viewing as <span className="font-medium text-slate-900">{persona.full_name}</span>: {persona.blurb}
        </p>
      )}
      <div className="mt-6 flex flex-wrap gap-2">
        {tries.map((t) => (
          <button
            key={t}
            onClick={() => onTry(t)}
            className="rounded-full bg-indigo-50 px-3 py-1 text-sm text-indigo-700 hover:bg-indigo-100"
          >
            {t}
          </button>
        ))}
      </div>
    </section>
  );
}
