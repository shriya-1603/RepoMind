import React, { useEffect, useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { motion } from 'framer-motion';
import { Eye, EyeOff, Loader2 } from 'lucide-react';
import { useAuth } from '../contexts/AuthContext';
import { ApiError } from '../services/api';

interface AuthPageProps {
  mode: 'login' | 'signup';
}

const USERNAME_RE = /^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$/;

const Field: React.FC<{
  id: string;
  label: string;
  hint?: string;
  children: React.ReactNode;
}> = ({ id, label, hint, children }) => (
  <div className="space-y-1.5">
    <label htmlFor={id} className="block text-sm text-white/80">{label}</label>
    {children}
    {hint && <p className="text-xs text-[var(--muted)]">{hint}</p>}
  </div>
);

const inputClass =
  'w-full rounded-xl bg-white/[0.04] border border-white/12 px-4 py-2.5 text-[15px] text-white placeholder:text-white/25 ' +
  'outline-none focus:border-[var(--accent)] focus:ring-2 focus:ring-[var(--accent)]/25 transition';

const AuthPage: React.FC<AuthPageProps> = ({ mode }) => {
  const isSignup = mode === 'signup';
  const { user, login, signup } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const redirectTo = (location.state as { from?: string } | null)?.from || null;

  const [name, setName] = useState('');
  const [username, setUsername] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    const previous = document.title;
    document.title = isSignup ? 'Sign up · RepoMind' : 'Log in · RepoMind';
    return () => { document.title = previous; };
  }, [isSignup]);

  // Already signed in: go straight to the app.
  useEffect(() => {
    if (user && !submitting) navigate(redirectTo || '/dashboard', { replace: true });
  }, [user, submitting, navigate, redirectTo]);

  const validate = (): string | null => {
    if (isSignup) {
      if (!USERNAME_RE.test(username) || username.includes('--'))
        return 'Username may only contain letters, numbers and single hyphens.';
      if (password.length < 8) return 'Password must be at least 8 characters.';
    }
    if (!email.includes('@')) return 'Enter a valid email address.';
    if (!password) return 'Enter your password.';
    return null;
  };

  const onSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const problem = validate();
    if (problem) { setError(problem); return; }
    setSubmitting(true);
    setError(null);
    try {
      if (isSignup) {
        await signup({ username: username.trim(), email: email.trim(), password, name: name.trim() });
      } else {
        await login(email.trim(), password);
      }
      navigate(redirectTo || '/dashboard', { replace: true });
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Could not reach the server. Is the backend running?');
      setSubmitting(false);
    }
  };

  return (
    <div className="grain min-h-screen flex flex-col">
      <header className="flex items-center px-6 sm:px-10 py-6">
        <Link to="/" className="font-display text-2xl font-bold tracking-tight text-white">
          {'</> RepoMind'}
        </Link>
      </header>

      <main className="flex-1 flex items-center justify-center px-4 pb-16">
        <motion.div
          initial={{ opacity: 0, y: 16 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.4, ease: [0.16, 1, 0.3, 1] }}
          className="w-full max-w-md"
        >
          <div className="text-center mb-8">
            <p className="font-mono-plex text-xs uppercase tracking-[0.3em] text-[var(--accent)] mb-4">
              {isSignup ? '/ Create account' : '/ Welcome back'}
            </p>
            <h1 className="font-display text-4xl sm:text-5xl tracking-tight text-gradient">
              {isSignup ? 'Join RepoMind' : 'Log in to RepoMind'}
            </h1>
          </div>

          <form onSubmit={onSubmit} noValidate className="glass-panel rounded-2xl p-6 sm:p-8 space-y-5" data-testid={`${mode}-form`}>
            {isSignup && (
              <>
                <Field id="name" label="Name" hint="Optional. Shown on your profile.">
                  <input id="name" className={inputClass} value={name} maxLength={80}
                    onChange={e => setName(e.target.value)} autoComplete="name" placeholder="Ada Lovelace" />
                </Field>
                <Field id="username" label="Username" hint="Letters, numbers and hyphens. This is your profile URL.">
                  <input id="username" className={inputClass} value={username} maxLength={39} required
                    onChange={e => setUsername(e.target.value)} autoComplete="username" placeholder="ada-l" />
                </Field>
              </>
            )}
            <Field id="email" label="Email">
              <input id="email" type="email" className={inputClass} value={email} required maxLength={254}
                onChange={e => setEmail(e.target.value)} autoComplete="email" placeholder="you@example.com" />
            </Field>
            <Field id="password" label="Password" hint={isSignup ? 'At least 8 characters.' : undefined}>
              <div className="relative">
                <input id="password" type={showPassword ? 'text' : 'password'} className={`${inputClass} pr-11`}
                  value={password} required maxLength={72}
                  onChange={e => setPassword(e.target.value)}
                  autoComplete={isSignup ? 'new-password' : 'current-password'} />
                <button type="button" onClick={() => setShowPassword(s => !s)}
                  aria-label={showPassword ? 'Hide password' : 'Show password'}
                  className="absolute right-3 top-1/2 -translate-y-1/2 text-white/40 hover:text-white/80">
                  {showPassword ? <EyeOff size={16} /> : <Eye size={16} />}
                </button>
              </div>
            </Field>

            {error && (
              <div role="alert" className="rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-2.5 text-sm text-red-200">
                {error}
              </div>
            )}

            <button
              type="submit"
              disabled={submitting}
              className="w-full flex items-center justify-center gap-2 px-6 py-3 rounded-full font-medium bg-[var(--accent)] text-[#04050A] accent-glow hover:brightness-110 transition-all disabled:opacity-60"
            >
              {submitting && <Loader2 size={16} className="animate-spin" />}
              {isSignup ? 'Create account' : 'Log in'}
            </button>
          </form>

          <p className="text-center text-sm text-[var(--muted)] mt-6">
            {isSignup ? 'Already have an account? ' : 'New to RepoMind? '}
            <Link to={isSignup ? '/login' : '/signup'} state={location.state} className="text-[var(--accent-soft)] hover:underline">
              {isSignup ? 'Log in' : 'Sign up'}
            </Link>
          </p>
        </motion.div>
      </main>
    </div>
  );
};

export default AuthPage;
