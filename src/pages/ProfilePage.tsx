import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link, Navigate, useNavigate, useParams } from 'react-router-dom';
import { motion } from 'framer-motion';
import {
  Activity, BookMarked, Calendar, Camera, FolderGit2, Link as LinkIcon, Loader2, MapPin, Pencil, Sparkles, Trash2, UserPlus,
} from 'lucide-react';
import UserAvatar from '../components/UserAvatar';
import { useAuth } from '../contexts/AuthContext';
import { useRepo } from '../contexts/RepoContext';
import { ApiError } from '../services/api';
import * as authApi from '../services/authApi';
import { deleteAnalysis } from '../services/repoApi';
import type { ActivityItem, ProfileRepository, ProfileResponse } from '../services/authApi';

// ── Helpers ────────────────────────────────────────────────────────────────

const formatDate = (iso: string, opts: Intl.DateTimeFormatOptions = { month: 'short', day: 'numeric', year: 'numeric' }) =>
  new Date(iso).toLocaleDateString(undefined, opts);

const timeAgo = (iso: string) => {
  const s = Math.max(1, Math.round((Date.now() - new Date(iso).getTime()) / 1000));
  const units: [number, string][] = [[31536000, 'year'], [2592000, 'month'], [86400, 'day'], [3600, 'hour'], [60, 'minute']];
  for (const [sec, label] of units) {
    const n = Math.floor(s / sec);
    if (n >= 1) return `${n} ${label}${n > 1 ? 's' : ''} ago`;
  }
  return 'just now';
};

const LANGUAGE_COLORS: Record<string, string> = {
  Python: '#3572A5', TypeScript: '#3178C6', JavaScript: '#F1E05A', Java: '#B07219', Go: '#00ADD8',
  Rust: '#DEA584', Ruby: '#701516', 'C++': '#F34B7D', C: '#555555', 'C#': '#178600',
};

/** Center-crop and downscale an image file to a square JPEG data URL. */
const fileToAvatarDataUrl = (file: File, size = 400): Promise<string> =>
  new Promise((resolve, reject) => {
    const img = new Image();
    const url = URL.createObjectURL(file);
    img.onload = () => {
      const side = Math.min(img.width, img.height);
      const canvas = document.createElement('canvas');
      canvas.width = canvas.height = Math.min(size, side);
      const ctx = canvas.getContext('2d');
      if (!ctx) { reject(new Error('Canvas unavailable')); return; }
      ctx.drawImage(img, (img.width - side) / 2, (img.height - side) / 2, side, side, 0, 0, canvas.width, canvas.height);
      URL.revokeObjectURL(url);
      resolve(canvas.toDataURL('image/jpeg', 0.9));
    };
    img.onerror = () => { URL.revokeObjectURL(url); reject(new Error('That file is not an image.')); };
    img.src = url;
  });

// ── Contribution calendar ──────────────────────────────────────────────────

const ActivityCalendar: React.FC<{ calendar: Record<string, number> }> = ({ calendar }) => {
  const scroller = useRef<HTMLDivElement>(null);
  // Like GitHub, show the most recent weeks first when the grid is wider than its box.
  useEffect(() => {
    if (scroller.current) scroller.current.scrollLeft = scroller.current.scrollWidth;
  }, []);
  const { weeks, total, months } = useMemo(() => {
    const today = new Date();
    today.setUTCHours(0, 0, 0, 0);
    const start = new Date(today);
    start.setUTCDate(start.getUTCDate() - 52 * 7 - today.getUTCDay());
    const weeks: { date: string; count: number; future: boolean }[][] = [];
    const months: { label: string; col: number }[] = [];
    let total = 0;
    const cursor = new Date(start);
    for (let w = 0; w < 53; w++) {
      const week = [];
      for (let d = 0; d < 7; d++) {
        const key = cursor.toISOString().slice(0, 10);
        const count = calendar[key] ?? 0;
        total += count;
        if (cursor.getUTCDate() === 1 || (w === 0 && d === 0)) {
          const label = cursor.toLocaleDateString(undefined, { month: 'short', timeZone: 'UTC' });
          if (!months.length || months[months.length - 1].col < w - 2) months.push({ label, col: w });
        }
        week.push({ date: key, count, future: cursor > today });
        cursor.setUTCDate(cursor.getUTCDate() + 1);
      }
      weeks.push(week);
    }
    return { weeks, total, months };
  }, [calendar]);

  const level = (n: number) => (n === 0 ? 0 : n === 1 ? 1 : n <= 3 ? 2 : n <= 6 ? 3 : 4);
  const fills = ['rgba(255,255,255,0.05)', 'rgba(91,140,255,0.3)', 'rgba(91,140,255,0.5)', 'rgba(91,140,255,0.75)', '#5B8CFF'];

  return (
    <section className="glass-panel rounded-2xl p-5">
      <h2 className="text-sm text-white/80 mb-4">
        <span className="font-semibold text-white">{total}</span> {total === 1 ? 'activity' : 'activities'} in the last year
      </h2>
      <div className="overflow-x-auto" ref={scroller}>
        <div className="inline-block min-w-max">
          <div className="relative h-4 ml-7 text-[10px] text-[var(--muted)]">
            {months.map(m => (
              <span key={`${m.label}-${m.col}`} className="absolute" style={{ left: m.col * 13 }}>{m.label}</span>
            ))}
          </div>
          <div className="flex gap-[3px]">
            <div className="flex flex-col gap-[3px] mr-1 text-[10px] text-[var(--muted)] w-6">
              {['', 'Mon', '', 'Wed', '', 'Fri', ''].map((d, i) => <span key={i} className="h-[10px] leading-[10px]">{d}</span>)}
            </div>
            {weeks.map((week, wi) => (
              <div key={wi} className="flex flex-col gap-[3px]">
                {week.map(day => (
                  <div
                    key={day.date}
                    title={day.future ? '' : `${day.count} ${day.count === 1 ? 'activity' : 'activities'} on ${formatDate(day.date + 'T00:00:00Z', { month: 'short', day: 'numeric', year: 'numeric', timeZone: 'UTC' })}`}
                    className="w-[10px] h-[10px] rounded-[2px]"
                    style={{ background: day.future ? 'transparent' : fills[level(day.count)] }}
                  />
                ))}
              </div>
            ))}
          </div>
          <div className="flex items-center justify-end gap-1 mt-3 text-[10px] text-[var(--muted)]">
            Less {fills.map(f => <span key={f} className="w-[10px] h-[10px] rounded-[2px]" style={{ background: f }} />)} More
          </div>
        </div>
      </div>
    </section>
  );
};

// ── Repository card ────────────────────────────────────────────────────────

const RepoCard: React.FC<{
  repo: ProfileRepository;
  onOpen?: (r: ProfileRepository) => void;
  onDelete?: (r: ProfileRepository) => void;
}> = ({ repo, onOpen, onDelete }) => {
  const isUrl = /^https?:\/\//.test(repo.url);
  return (
    <div className="glass-panel rounded-xl p-4 flex flex-col gap-3 hover:border-white/20 transition-colors">
      <div className="flex items-start justify-between gap-2">
        <div className="flex items-center gap-2 min-w-0">
          <BookMarked size={15} className="text-[var(--muted)] flex-shrink-0" />
          {onOpen && repo.analysis_id ? (
            <button onClick={() => onOpen(repo)} className="font-semibold text-[var(--accent-soft)] hover:underline truncate text-left">
              {repo.name}
            </button>
          ) : (
            <span className="font-semibold text-[var(--accent-soft)] truncate">{repo.name}</span>
          )}
        </div>
        <span className="flex items-center gap-2 flex-shrink-0">
          <span className="text-[10px] uppercase tracking-wide rounded-full border border-white/15 px-2 py-0.5 text-[var(--muted)]">
            {repo.repo_id && !repo.analysis_id ? 'Imported' : 'Analyzed'}
          </span>
          {onDelete && repo.analysis_id && (
            <button
              onClick={() => onDelete(repo)}
              className="text-[10px] text-[var(--muted)] hover:text-rose-300"
              title="Delete this analysis and everything stored for it"
            >
              Remove
            </button>
          )}
        </span>
      </div>
      {isUrl ? (
        <a href={repo.url} target="_blank" rel="noreferrer noopener" className="text-xs text-[var(--muted)] hover:text-white truncate">
          {repo.url.replace(/^https?:\/\//, '')}
        </a>
      ) : (
        <span className="text-xs text-[var(--muted)] truncate font-mono-plex">{repo.url}</span>
      )}
      <div className="flex items-center gap-4 text-xs text-[var(--muted)] mt-auto">
        {repo.language && (
          <span className="flex items-center gap-1.5">
            <span className="w-2.5 h-2.5 rounded-full" style={{ background: LANGUAGE_COLORS[repo.language] ?? '#8E95A9' }} />
            {repo.language}
          </span>
        )}
        {repo.file_count != null && <span>{repo.file_count.toLocaleString()} files</span>}
        {repo.analysis_count > 1 && <span>{repo.analysis_count} runs</span>}
        <span className="ml-auto">Updated {timeAgo(repo.created_at)}</span>
      </div>
    </div>
  );
};

const ActivityIcon: React.FC<{ kind: ActivityItem['kind'] }> = ({ kind }) => {
  const Icon = kind === 'joined' ? UserPlus : kind === 'profile' ? Pencil : kind === 'imported' ? FolderGit2 : Sparkles;
  return (
    <span className="w-8 h-8 rounded-full flex items-center justify-center bg-white/[0.05] border border-white/10 flex-shrink-0">
      <Icon size={14} className="text-[var(--accent-soft)]" />
    </span>
  );
};

// ── Edit form ──────────────────────────────────────────────────────────────

const inputClass =
  'w-full rounded-lg bg-white/[0.04] border border-white/12 px-3 py-2 text-sm text-white placeholder:text-white/25 ' +
  'outline-none focus:border-[var(--accent)] focus:ring-2 focus:ring-[var(--accent)]/25 transition';

const EditProfileForm: React.FC<{
  profile: ProfileResponse;
  onSaved: (user: authApi.User) => void;
  onCancel: () => void;
}> = ({ profile, onSaved, onCancel }) => {
  const [form, setForm] = useState({
    name: profile.user.name, bio: profile.user.bio, location: profile.user.location, website: profile.user.website,
  });
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const set = (k: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) =>
    setForm(f => ({ ...f, [k]: e.target.value }));

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setError(null);
    try {
      onSaved(await authApi.updateProfile(form));
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Could not save your profile.');
      setSaving(false);
    }
  };

  return (
    <form onSubmit={submit} className="space-y-3" data-testid="edit-profile-form">
      <label className="block text-xs text-white/70">Name
        <input className={`${inputClass} mt-1`} value={form.name} onChange={set('name')} maxLength={80} />
      </label>
      <label className="block text-xs text-white/70">Bio
        <textarea className={`${inputClass} mt-1 resize-none`} rows={3} value={form.bio} onChange={set('bio')} maxLength={280}
          placeholder="Tell us a little about yourself" />
        <span className="block text-right text-[10px] text-[var(--muted)]">{form.bio.length}/280</span>
      </label>
      <label className="block text-xs text-white/70">Location
        <input className={`${inputClass} mt-1`} value={form.location} onChange={set('location')} maxLength={80} />
      </label>
      <label className="block text-xs text-white/70">Website
        <input className={`${inputClass} mt-1`} value={form.website} onChange={set('website')} maxLength={200} placeholder="https://" />
      </label>
      {error && <p role="alert" className="text-xs text-red-300">{error}</p>}
      <div className="flex gap-2">
        <button type="submit" disabled={saving}
          className="flex items-center gap-1.5 px-4 py-1.5 rounded-lg text-sm font-medium bg-[var(--accent)] text-[#04050A] hover:brightness-110 disabled:opacity-60">
          {saving && <Loader2 size={13} className="animate-spin" />} Save
        </button>
        <button type="button" onClick={onCancel} className="px-4 py-1.5 rounded-lg text-sm border border-white/15 text-white/80 hover:bg-white/[0.06]">
          Cancel
        </button>
      </div>
    </form>
  );
};

// ── Page ───────────────────────────────────────────────────────────────────

const ProfilePage: React.FC = () => {
  const { username = '' } = useParams();
  // Remount per username so state from the previous profile never leaks across.
  return <ProfileView key={username} username={username} />;
};

const ProfileView: React.FC<{ username: string }> = ({ username }) => {
  const { user: me, setUser } = useAuth();
  const { setActiveRepository, clearActiveRepository, analysisId } = useRepo();
  const navigate = useNavigate();
  const fileInput = useRef<HTMLInputElement>(null);

  const [profile, setProfile] = useState<ProfileResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState(false);
  const [avatarBusy, setAvatarBusy] = useState(false);
  const [avatarError, setAvatarError] = useState<string | null>(null);

  const load = useCallback(() => {
    authApi.fetchProfile(username)
      .then(p => { setProfile(p); setError(null); })
      .catch(err => setError(err instanceof ApiError && err.status === 404 ? 'not-found' : 'Could not load this profile.'));
  }, [username]);

  useEffect(() => { load(); }, [load, me?.id]);

  useEffect(() => {
    const previous = document.title;
    return () => { document.title = previous; };
  }, []);

  useEffect(() => {
    if (profile) document.title = `${profile.user.username}${profile.user.name ? ` (${profile.user.name})` : ''} · RepoMind`;
  }, [profile]);

  const onUserUpdated = (u: authApi.User) => {
    setUser(u);
    setEditing(false);
    load();
  };

  const onAvatarPicked = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file) return;
    setAvatarBusy(true);
    setAvatarError(null);
    try {
      const dataUrl = await fileToAvatarDataUrl(file);
      onUserUpdated(await authApi.uploadAvatar(dataUrl));
    } catch (err) {
      setAvatarError(err instanceof ApiError ? err.detail : err instanceof Error ? err.message : 'Upload failed.');
    } finally {
      setAvatarBusy(false);
    }
  };

  const onRemoveAvatar = async () => {
    setAvatarBusy(true);
    try { onUserUpdated(await authApi.removeAvatar()); } finally { setAvatarBusy(false); }
  };

  const removeRepo = async (repo: ProfileRepository) => {
    if (!repo.analysis_id) return;
    if (!window.confirm(`Delete the analysis of ${repo.name}? Its graph, search index and cached source are removed. This can't be undone.`)) return;
    try {
      await deleteAnalysis(repo.analysis_id);
      if (repo.analysis_id === analysisId) clearActiveRepository();
      load();
    } catch (err) {
      window.alert(err instanceof Error ? err.message : 'Could not delete this analysis.');
    }
  };

  const openRepo = (repo: ProfileRepository) => {
    if (!repo.analysis_id) return;
    setActiveRepository(repo.name, repo.url, repo.analysis_id, 'neo4j');
    navigate('/dashboard');
  };

  if (error === 'not-found') {
    return (
      <div className="max-w-xl mx-auto px-6 py-24 text-center">
        <h1 className="font-display text-4xl text-white">No one here</h1>
        <p className="text-[var(--muted)] mt-3">There is no RepoMind user called @{username}.</p>
        <Link to="/dashboard" className="inline-block mt-8 text-[var(--accent-soft)] hover:underline">Back to the dashboard</Link>
      </div>
    );
  }
  if (error) return <p className="p-10 text-center text-red-300">{error}</p>;
  if (!profile) {
    return (
      <div className="flex items-center justify-center py-32 text-[var(--muted)] gap-3">
        <Loader2 className="animate-spin" size={18} /> Loading profile…
      </div>
    );
  }

  const u = profile.user;
  const isSelf = profile.is_self;

  return (
    <div className="max-w-6xl mx-auto px-4 sm:px-8 py-8 grid grid-cols-1 md:grid-cols-[280px_1fr] gap-8" style={{ ['--muted' as string]: '#8E95A9', ['--accent-soft' as string]: '#7DA3FF', ['--accent' as string]: '#5B8CFF' }}>
      {/* Sidebar: identity */}
      <aside className="space-y-4" data-testid="profile-sidebar">
        <div className="relative group w-fit mx-auto md:mx-0">
          <UserAvatar username={u.username} name={u.name} avatarUrl={u.avatar_url} size={260} className="max-w-[260px] w-full h-auto aspect-square" />
          {isSelf && (
            <>
              <button
                onClick={() => fileInput.current?.click()}
                disabled={avatarBusy}
                className="absolute bottom-3 left-3 flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs bg-black/70 border border-white/20 text-white backdrop-blur hover:bg-black/85"
              >
                {avatarBusy ? <Loader2 size={12} className="animate-spin" /> : <Camera size={12} />} Edit
              </button>
              {u.avatar_url && (
                <button onClick={onRemoveAvatar} disabled={avatarBusy} aria-label="Remove avatar"
                  className="absolute bottom-3 right-3 rounded-lg p-1.5 bg-black/70 border border-white/20 text-white/80 hover:text-red-300">
                  <Trash2 size={12} />
                </button>
              )}
              <input ref={fileInput} type="file" accept="image/png,image/jpeg,image/gif,image/webp" hidden onChange={onAvatarPicked} />
            </>
          )}
        </div>
        {avatarError && <p role="alert" className="text-xs text-red-300">{avatarError}</p>}

        <div>
          {u.name && <h1 className="font-display text-2xl text-white leading-tight">{u.name}</h1>}
          <p className={`text-[var(--muted)] ${u.name ? 'text-lg' : 'font-display text-2xl text-white'}`}>{u.username}</p>
        </div>

        {editing ? (
          <EditProfileForm profile={profile} onSaved={onUserUpdated} onCancel={() => setEditing(false)} />
        ) : (
          <>
            {u.bio && <p className="text-[15px] text-white/85 whitespace-pre-wrap break-words">{u.bio}</p>}
            {isSelf && (
              <button onClick={() => setEditing(true)} data-testid="edit-profile-btn"
                className="w-full rounded-lg border border-white/15 bg-white/[0.04] py-1.5 text-sm text-white hover:bg-white/[0.08]">
                Edit profile
              </button>
            )}
            <ul className="space-y-1.5 text-sm text-white/75">
              {u.location && <li className="flex items-center gap-2"><MapPin size={14} className="text-[var(--muted)]" />{u.location}</li>}
              {u.website && (
                <li className="flex items-center gap-2 min-w-0">
                  <LinkIcon size={14} className="text-[var(--muted)] flex-shrink-0" />
                  <a href={u.website} target="_blank" rel="noreferrer noopener me" className="truncate hover:text-[var(--accent-soft)] hover:underline">
                    {u.website.replace(/^https?:\/\//, '')}
                  </a>
                </li>
              )}
              <li className="flex items-center gap-2"><Calendar size={14} className="text-[var(--muted)]" />Joined {formatDate(u.created_at, { month: 'long', year: 'numeric' })}</li>
            </ul>
          </>
        )}

        <div className="flex gap-4 text-sm text-[var(--muted)] pt-2 border-t border-white/10">
          <span><b className="text-white">{profile.stats.repositories}</b> repositories</span>
          <span><b className="text-white">{profile.stats.analyses}</b> analyses</span>
        </div>
      </aside>

      {/* Main: repos, calendar, activity */}
      <motion.div initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} className="space-y-8 min-w-0">
        <section>
          <h2 className="flex items-center gap-2 text-sm font-medium text-white/90 mb-3">
            <FolderGit2 size={15} /> Repositories
          </h2>
          {profile.repositories.length ? (
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-3" data-testid="profile-repos">
              {profile.repositories.map(r => <RepoCard key={r.id} repo={r} onOpen={isSelf ? openRepo : undefined} onDelete={isSelf ? removeRepo : undefined} />)}
            </div>
          ) : (
            <div className="glass-panel rounded-xl p-6 text-sm text-[var(--muted)]">
              {isSelf ? (
                <>No repositories yet. <Link to="/dashboard" className="text-[var(--accent-soft)] hover:underline">Analyze one from the dashboard</Link> and it will show up here.</>
              ) : `${u.username} hasn't analyzed any repositories yet.`}
            </div>
          )}
        </section>

        <ActivityCalendar calendar={profile.calendar} />

        <section>
          <h2 className="flex items-center gap-2 text-sm font-medium text-white/90 mb-3">
            <Activity size={15} /> Recent activity
          </h2>
          <ol className="relative space-y-4 before:absolute before:left-4 before:top-2 before:bottom-2 before:w-px before:bg-white/10" data-testid="profile-activity">
            {profile.activity.map((a, i) => (
              <li key={i} className="relative flex items-center gap-3">
                <ActivityIcon kind={a.kind} />
                <span className="text-sm text-white/85 min-w-0 truncate">{a.message}</span>
                <span className="ml-auto text-xs text-[var(--muted)] flex-shrink-0" title={new Date(a.created_at).toLocaleString()}>
                  {timeAgo(a.created_at)}
                </span>
              </li>
            ))}
          </ol>
        </section>
      </motion.div>
    </div>
  );
};

export const MyProfileRedirect: React.FC = () => {
  const { user, loading } = useAuth();
  if (loading) return null;
  return user ? <Navigate to={`/u/${user.username}`} replace /> : <Navigate to="/login" replace state={{ from: '/profile' }} />;
};

export default ProfilePage;
