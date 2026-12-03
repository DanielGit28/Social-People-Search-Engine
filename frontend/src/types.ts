// Shapes returned by the API (services/api). Kept by hand: the surface is small.

export type Degree = 0 | 1 | 2 | null;

export interface Persona {
  id: number;
  handle: string;
  full_name: string;
  title: string | null;
  company: string | null;
  city: string | null;
  connection_count: number;
  blurb: string;
}

export interface PersonItem {
  id: number;
  handle: string;
  full_name: string;
  headline: string | null;
  title: string | null;
  company: string | null;
  company_id: number | null;
  school: string | null;
  school_id: number | null;
  city: string | null;
  city_id: number | null;
  is_private: boolean;
  degree: Degree;
  mutual_count: number;
  reasons: string[];
  score: number;
  score_breakdown?: Record<string, number>;
}

export type Timings = Record<string, number>;

export interface TypeaheadResponse {
  query: string;
  query_hash: string;
  items: PersonItem[];
  cache_hit: boolean;
  timings?: Timings;
  trace_id?: string;
}

export interface Facet {
  id: number;
  name: string;
  count: number;
}

export type SearchMode = "hybrid" | "keyword";

export interface Filters {
  company_id?: number;
  school_id?: number;
  city_id?: number;
}

export interface SearchResponse extends TypeaheadResponse {
  mode: SearchMode;
  filters: Filters;
  total: number;
  next_cursor: string | null;
  facets: { company: Facet[]; school: Facet[]; city: Facet[] };
}

export interface PymkResponse {
  user_id: number;
  items: PersonItem[];
  source: "stored" | "lazy";
  computed_at: string | null;
  timings?: Timings;
  trace_id?: string;
}

export interface Profile {
  id: number;
  handle: string;
  full_name: string;
  headline: string | null;
  title: string | null;
  bio: string | null;
  is_private: boolean;
  connection_count: number;
  company_id: number | null;
  company: string | null;
  school_id: number | null;
  school: string | null;
  city_id: number | null;
  city: string | null;
  country: string | null;
  version: number;
  degree: Degree;
  mutual_count: number;
  reasons: string[];
}

export interface RefItem {
  id: number;
  name: string;
}

export interface FeedEntry {
  ts: string;
  stage: string;
  event_type: string;
  key: number | string;
  trace_id: string | null;
  [detail: string]: unknown;
}

/** What the Debug panel shows: the most recent read request. */
export interface DebugRecord {
  kind: "typeahead" | "search" | "pymk";
  label: string;
  cacheHit: boolean | null;
  timings: Timings;
  traceId: string | null;
  clientMs: number;
  items: PersonItem[];
  at: number;
}
