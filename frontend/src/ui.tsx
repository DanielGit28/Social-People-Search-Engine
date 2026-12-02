import { Lock } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { Degree } from "./types";

export function cx(...classes: (string | false | null | undefined)[]): string {
  return classes.filter(Boolean).join(" ");
}

const AVATAR_COLORS = [
  "bg-indigo-100 text-indigo-700",
  "bg-emerald-100 text-emerald-700",
  "bg-sky-100 text-sky-700",
  "bg-amber-100 text-amber-800",
  "bg-rose-100 text-rose-700",
  "bg-violet-100 text-violet-700",
  "bg-teal-100 text-teal-700",
  "bg-orange-100 text-orange-700",
];

export function initials(name: string): string {
  const parts = name.trim().split(/\s+/);
  const first = parts[0]?.[0] ?? "?";
  const last = parts.length > 1 ? parts[parts.length - 1][0] : "";
  return (first + last).toUpperCase();
}

export function Avatar({ id, name, size = "md" }: { id: number; name: string; size?: "sm" | "md" | "lg" }) {
  const sizes = { sm: "h-8 w-8 text-xs", md: "h-11 w-11 text-sm", lg: "h-16 w-16 text-xl" };
  return (
    <div
      className={cx(
        "flex shrink-0 items-center justify-center rounded-full font-semibold",
        AVATAR_COLORS[id % AVATAR_COLORS.length],
        sizes[size],
      )}
      aria-hidden
    >
      {initials(name)}
    </div>
  );
}

export function DegreeBadge({ degree }: { degree: Degree }) {
  const styles: Record<string, [string, string]> = {
    "0": ["You", "bg-slate-900 text-white"],
    "1": ["1st", "bg-emerald-50 text-emerald-700 ring-emerald-600/20"],
    "2": ["2nd", "bg-sky-50 text-sky-700 ring-sky-600/20"],
    null: ["3rd+", "bg-slate-100 text-slate-500 ring-slate-500/10"],
  };
  const [label, style] = styles[String(degree)];
  return (
    <span className={cx("rounded-full px-2 py-0.5 text-[11px] font-medium ring-1 ring-inset", style)}>
      {label}
    </span>
  );
}

export function PrivateMark() {
  return (
    <span title="Private profile: visible to 1st-degree connections only" className="text-slate-400">
      <Lock className="h-3.5 w-3.5" />
    </span>
  );
}

export function Reasons({ reasons, max = 3 }: { reasons: string[]; max?: number }) {
  if (!reasons.length) return null;
  return (
    <div className="flex flex-wrap gap-1.5">
      {reasons.slice(0, max).map((r) => (
        <span key={r} className="rounded-md bg-indigo-50 px-2 py-0.5 text-xs text-indigo-700">
          {r}
        </span>
      ))}
    </div>
  );
}

export function Spinner({ className }: { className?: string }) {
  return (
    <span
      className={cx(
        "inline-block h-4 w-4 animate-spin rounded-full border-2 border-slate-300 border-t-indigo-600",
        className,
      )}
    />
  );
}

export function Button({
  variant = "secondary",
  className,
  ...props
}: React.ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "primary" | "secondary" | "danger" | "ghost" }) {
  const variants = {
    primary: "bg-indigo-600 text-white hover:bg-indigo-500 disabled:bg-indigo-300",
    secondary: "bg-white text-slate-700 ring-1 ring-inset ring-slate-300 hover:bg-slate-50",
    danger: "bg-white text-rose-600 ring-1 ring-inset ring-rose-200 hover:bg-rose-50",
    ghost: "text-slate-600 hover:bg-slate-100",
  };
  return (
    <button
      className={cx(
        "inline-flex items-center justify-center gap-1.5 rounded-lg px-3 py-1.5 text-sm font-medium transition-colors disabled:cursor-not-allowed",
        variants[variant],
        className,
      )}
      {...props}
    />
  );
}

export function useDebounced<T>(value: T, ms: number): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setDebounced(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return debounced;
}

/** setInterval that always calls the latest callback; null delay pauses it. */
export function useInterval(callback: () => void, delay: number | null) {
  const saved = useRef(callback);
  useEffect(() => {
    saved.current = callback;
  }, [callback]);
  useEffect(() => {
    if (delay === null) return;
    const id = setInterval(() => saved.current(), delay);
    return () => clearInterval(id);
  }, [delay]);
}

export function timeAgo(iso: string, now = Date.now()): string {
  const s = Math.max(0, Math.round((now - new Date(iso).getTime()) / 1000));
  if (s < 60) return `${s}s ago`;
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  return `${Math.floor(s / 3600)}h ago`;
}
