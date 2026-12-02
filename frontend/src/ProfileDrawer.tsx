import { Ban, Building2, GraduationCap, MapPin, Pencil, UserMinus, UserPlus, Users, X } from "lucide-react";
import { useEffect, useState } from "react";
import { ApiError, api } from "./api";
import type { Profile, RefItem } from "./types";
import { Avatar, Button, DegreeBadge, PrivateMark, Reasons, Spinner, cx, useDebounced } from "./ui";

interface Props {
  viewer: number | null;
  userId: number;
  reloadKey: number; // bumped by the parent to refetch (e.g. after a pipeline write lands)
  onClose: () => void;
  onChanged: (what: "connect" | "disconnect" | "block" | "edit", userId: number) => void;
}

export function ProfileDrawer({ viewer, userId, reloadKey, onClose, onChanged }: Props) {
  const [profile, setProfile] = useState<Profile | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [editing, setEditing] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    setError(null);
    api
      .profile(viewer, userId)
      .then(({ data }) => live && setProfile(data))
      .catch((e: ApiError) => {
        if (!live) return;
        setProfile(null);
        setError(e.status === 404 ? "This profile isn't visible to you (private or blocked)." : e.message);
      });
    return () => {
      live = false;
    };
  }, [viewer, userId, reloadKey]);

  useEffect(() => {
    setEditing(false);
    setNotice(null);
  }, [userId, viewer]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const act = async (what: "connect" | "disconnect" | "block") => {
    if (viewer == null || !profile) return;
    if (what === "block" && !confirm(`Block ${profile.full_name}? They will disappear from your results immediately.`)) return;
    setBusy(true);
    setNotice(null);
    try {
      if (what === "connect") await api.connect(viewer, profile.id);
      if (what === "disconnect") await api.disconnect(viewer, profile.id);
      if (what === "block") await api.block(viewer, profile.id);
      setNotice(
        what === "block"
          ? "Blocked. Effective immediately."
          : "Saved. Flowing through the pipeline: watch the live feed.",
      );
      onChanged(what, profile.id);
    } catch (e) {
      setNotice((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const isSelf = viewer != null && viewer === userId;

  return (
    <div className="fixed inset-0 z-40 flex justify-end" role="dialog" aria-modal="true">
      <div className="absolute inset-0 bg-slate-900/20" onClick={onClose} />
      <div className="relative flex h-full w-full max-w-md flex-col overflow-y-auto bg-white shadow-2xl">
        <div className="flex items-center justify-between border-b border-slate-100 px-5 py-3">
          <span className="text-sm font-medium text-slate-500">Profile</span>
          <button onClick={onClose} className="text-slate-400 hover:text-slate-600" aria-label="Close profile">
            <X className="h-5 w-5" />
          </button>
        </div>

        {error && <p className="p-6 text-sm text-slate-500">{error}</p>}
        {!profile && !error && (
          <div className="p-6">
            <Spinner />
          </div>
        )}

        {profile && (
          <div className="space-y-5 p-5">
            <div className="flex items-start gap-4">
              <Avatar id={profile.id} name={profile.full_name} size="lg" />
              <div className="min-w-0 space-y-1">
                <div className="flex flex-wrap items-center gap-2">
                  <h2 className="text-lg font-semibold">{profile.full_name}</h2>
                  <DegreeBadge degree={profile.degree} />
                  {profile.is_private && <PrivateMark />}
                </div>
                <p className="text-xs text-slate-400">@{profile.handle}</p>
                {profile.headline && <p className="text-sm text-slate-700">{profile.headline}</p>}
              </div>
            </div>

            <Reasons reasons={profile.reasons} />

            {editing && viewer != null ? (
              <EditForm
                profile={profile}
                viewer={viewer}
                onCancel={() => setEditing(false)}
                onSaved={(version) => {
                  setEditing(false);
                  setNotice(`Saved (version ${version}). Searchable in about a second: watch the live feed.`);
                  onChanged("edit", profile.id);
                }}
              />
            ) : (
              <>
                <dl className="space-y-2 text-sm">
                  <Detail Icon={Building2} value={[profile.title, profile.company].filter(Boolean).join(" at ")} />
                  <Detail Icon={GraduationCap} value={profile.school} />
                  <Detail Icon={MapPin} value={[profile.city, profile.country].filter(Boolean).join(", ")} />
                  <Detail
                    Icon={Users}
                    value={`${profile.connection_count} ${profile.connection_count === 1 ? "connection" : "connections"}${profile.mutual_count ? ` · ${profile.mutual_count} mutual` : ""}`}
                  />
                </dl>
                {profile.bio && <p className="text-sm leading-relaxed text-slate-600">{profile.bio}</p>}

                <div className="flex flex-wrap gap-2 border-t border-slate-100 pt-4">
                  {isSelf && (
                    <Button variant="primary" onClick={() => setEditing(true)}>
                      <Pencil className="h-4 w-4" /> Edit profile
                    </Button>
                  )}
                  {!isSelf && viewer != null && profile.degree !== 1 && (
                    <Button variant="primary" disabled={busy} onClick={() => act("connect")}>
                      <UserPlus className="h-4 w-4" /> Connect
                    </Button>
                  )}
                  {!isSelf && viewer != null && profile.degree === 1 && (
                    <Button disabled={busy} onClick={() => act("disconnect")}>
                      <UserMinus className="h-4 w-4" /> Remove connection
                    </Button>
                  )}
                  {!isSelf && viewer != null && (
                    <Button variant="danger" disabled={busy} onClick={() => act("block")}>
                      <Ban className="h-4 w-4" /> Block
                    </Button>
                  )}
                  {viewer == null && <p className="text-sm text-slate-500">Pick a persona to connect or block.</p>}
                </div>
              </>
            )}

            {notice && <p className="rounded-lg bg-slate-50 px-3 py-2 text-sm text-slate-600">{notice}</p>}
          </div>
        )}
      </div>
    </div>
  );
}

function Detail({ Icon, value }: { Icon: typeof MapPin; value: string | null | undefined }) {
  if (!value) return null;
  return (
    <div className="flex items-center gap-2 text-slate-600">
      <Icon className="h-4 w-4 shrink-0 text-slate-400" />
      <dd>{value}</dd>
    </div>
  );
}

function EditForm({
  profile,
  viewer,
  onCancel,
  onSaved,
}: {
  profile: Profile;
  viewer: number;
  onCancel: () => void;
  onSaved: (version: number) => void;
}) {
  const [headline, setHeadline] = useState(profile.headline ?? "");
  const [title, setTitle] = useState(profile.title ?? "");
  const [company, setCompany] = useState<RefItem | null>(
    profile.company_id ? { id: profile.company_id, name: profile.company ?? "" } : null,
  );
  const [city, setCity] = useState<RefItem | null>(
    profile.city_id ? { id: profile.city_id, name: profile.city ?? "" } : null,
  );
  const [isPrivate, setIsPrivate] = useState(profile.is_private);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const save = async () => {
    const changes: Record<string, unknown> = {};
    if (headline !== (profile.headline ?? "")) changes.headline = headline;
    if (title !== (profile.title ?? "")) changes.title = title;
    if ((company?.id ?? null) !== profile.company_id) changes.company_id = company?.id ?? null;
    if ((city?.id ?? null) !== profile.city_id) changes.city_id = city?.id ?? null;
    if (isPrivate !== profile.is_private) changes.is_private = isPrivate;
    if (!Object.keys(changes).length) return onCancel();
    setSaving(true);
    setError(null);
    try {
      const { data } = await api.updateProfile(viewer, changes);
      onSaved(data.version);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="space-y-3">
      <Field label="Headline">
        <input value={headline} onChange={(e) => setHeadline(e.target.value)} maxLength={220} className={inputClass} />
      </Field>
      <Field label="Title">
        <input value={title} onChange={(e) => setTitle(e.target.value)} maxLength={120} className={inputClass} />
      </Field>
      <Field label="Company">
        <RefPicker kind="companies" value={company} onChange={setCompany} />
      </Field>
      <Field label="City">
        <RefPicker kind="cities" value={city} onChange={setCity} />
      </Field>
      <label className="flex items-center gap-2 text-sm text-slate-700">
        <input type="checkbox" checked={isPrivate} onChange={(e) => setIsPrivate(e.target.checked)} />
        Private profile (only 1st-degree connections can find me)
      </label>
      {error && <p className="text-sm text-rose-600">{error}</p>}
      <div className="flex gap-2 pt-1">
        <Button variant="primary" onClick={save} disabled={saving}>
          {saving && <Spinner />} Save
        </Button>
        <Button onClick={onCancel}>Cancel</Button>
      </div>
    </div>
  );
}

const inputClass =
  "w-full rounded-lg px-3 py-1.5 text-sm ring-1 ring-inset ring-slate-300 outline-none focus:ring-2 focus:ring-indigo-500";

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="block space-y-1">
      <span className="text-xs font-medium text-slate-500">{label}</span>
      {children}
    </label>
  );
}

function RefPicker({
  kind,
  value,
  onChange,
}: {
  kind: "companies" | "cities";
  value: RefItem | null;
  onChange: (v: RefItem | null) => void;
}) {
  const [text, setText] = useState(value?.name ?? "");
  const [options, setOptions] = useState<RefItem[]>([]);
  const [open, setOpen] = useState(false);
  const q = useDebounced(text, 150);

  useEffect(() => {
    if (!open) return;
    let live = true;
    api
      .reference(kind, q === value?.name ? "" : q)
      .then(({ data }) => live && setOptions(data))
      .catch(() => live && setOptions([]));
    return () => {
      live = false;
    };
  }, [kind, q, open, value?.name]);

  return (
    <div className="relative">
      <input
        value={text}
        onChange={(e) => {
          setText(e.target.value);
          setOpen(true);
        }}
        onFocus={() => setOpen(true)}
        onBlur={() => setTimeout(() => setOpen(false), 120)}
        placeholder={`Search ${kind}…`}
        className={inputClass}
      />
      {open && options.length > 0 && (
        <ul className="absolute left-0 right-0 top-10 z-10 max-h-56 overflow-y-auto rounded-lg bg-white py-1 shadow-lg ring-1 ring-slate-200">
          {options.map((o) => (
            <li key={o.id}>
              <button
                onMouseDown={(e) => {
                  e.preventDefault();
                  onChange(o);
                  setText(o.name);
                  setOpen(false);
                }}
                className={cx(
                  "w-full px-3 py-1.5 text-left text-sm hover:bg-slate-50",
                  o.id === value?.id && "font-medium text-indigo-700",
                )}
              >
                {o.name}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
