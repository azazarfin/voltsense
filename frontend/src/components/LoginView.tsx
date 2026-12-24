import { useEffect, useState } from 'react';
import { Eye, EyeOff, Lock, Moon, Sun, Zap } from 'lucide-react';
import { fetchAuthStatus, loginAdmin, loginGuest } from '../lib/api';
import type { AuthSession } from '../types';

interface LoginViewProps {
  isDark: boolean;
  onToggleTheme: () => void;
  onAuthenticated: (session: AuthSession) => void;
}

export function LoginView({ isDark, onToggleTheme, onAuthenticated }: LoginViewProps) {
  const [username, setUsername] = useState('admin');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [rememberMe, setRememberMe] = useState(true);
  const [guestAllowed, setGuestAllowed] = useState(false);
  const [busy, setBusy] = useState<'admin' | 'guest' | null>(null);
  const [wakingServer, setWakingServer] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    const slowTimer = window.setTimeout(() => {
      if (!cancelled) setWakingServer(true);
    }, 2200);

    fetchAuthStatus()
      .then((res) => {
        if (!cancelled) {
          setGuestAllowed(Boolean(res.guest_access_enabled));
          setWakingServer(false);
        }
      })
      .catch(() => {
        if (!cancelled) setWakingServer(false);
      })
      .finally(() => {
        window.clearTimeout(slowTimer);
      });

    return () => {
      cancelled = true;
      window.clearTimeout(slowTimer);
    };
  }, []);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!username.trim() || !password) return;
    setBusy('admin');
    setError(null);
    const slowTimer = window.setTimeout(() => setWakingServer(true), 2200);
    try {
      const res = await loginAdmin({
        username: username.trim(),
        password,
        remember_me: rememberMe,
      });
      onAuthenticated({
        authenticated: true,
        username: res.username,
        role: res.role,
        expires_at: res.expires_at,
        relay_locked: res.relay_locked,
        guest_access_enabled: res.guest_access_enabled,
        using_default_password: res.using_default_password,
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to reach authentication service.');
    } finally {
      window.clearTimeout(slowTimer);
      setWakingServer(false);
      setBusy(null);
    }
  }

  async function handleGuestLogin() {
    setBusy('guest');
    setError(null);
    try {
      const res = await loginGuest();
      onAuthenticated({
        authenticated: true,
        username: res.username,
        role: res.role,
        expires_at: res.expires_at,
        relay_locked: res.relay_locked,
        guest_access_enabled: res.guest_access_enabled,
        using_default_password: false,
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Guest access is unavailable.');
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="flex min-h-screen min-h-dvh flex-col bg-[var(--bg-canvas)] text-[var(--text-primary)] transition-colors duration-150">
      <header className="flex items-center justify-between px-5 py-4 sm:px-8">
        <div className="flex items-center gap-2.5">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-slate-950 text-teal-400 dark:bg-[#353531] dark:text-teal-300">
            <Zap className="h-4 w-4" />
          </div>
          <span className="text-base font-bold tracking-tight text-[var(--text-primary)]">
            VoltSense
          </span>
        </div>

        <button
          type="button"
          onClick={onToggleTheme}
          aria-label={isDark ? 'Switch to light theme' : 'Switch to dark theme'}
          title={isDark ? 'Switch to light theme' : 'Switch to dark theme'}
          className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--text-secondary)] transition hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
        >
          {isDark ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
        </button>
      </header>

      <main className="flex flex-1 items-center justify-center px-4 pb-12">
        <div className="w-full max-w-sm rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-6 sm:p-7">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-[var(--bg-subtle)] text-teal-600 dark:text-teal-400">
              <Lock className="h-4 w-4" />
            </div>
            <div>
              <h1 className="text-base font-semibold text-[var(--text-primary)]">
                Administrator sign in
              </h1>
              <p className="text-xs text-[var(--text-muted)]">
                Protected hardware &amp; telemetry console
              </p>
            </div>
          </div>

          <form onSubmit={handleSubmit} className="mt-6 space-y-4">
            <div>
              <label
                htmlFor="vs-username"
                className="block text-xs font-medium text-[var(--text-secondary)]"
              >
                Username
              </label>
              <input
                id="vs-username"
                type="text"
                autoComplete="username"
                required
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                placeholder="admin"
                className="mt-1.5 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-sm text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:border-teal-500"
              />
            </div>

            <div>
              <label
                htmlFor="vs-password"
                className="block text-xs font-medium text-[var(--text-secondary)]"
              >
                Password
              </label>
              <div className="relative mt-1.5">
                <input
                  id="vs-password"
                  type={showPassword ? 'text' : 'password'}
                  autoComplete="current-password"
                  autoFocus
                  required
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="Enter admin password"
                  className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 pr-10 text-sm text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:border-teal-500"
                />
                <button
                  type="button"
                  onClick={() => setShowPassword((v) => !v)}
                  aria-label={showPassword ? 'Hide password' : 'Show password'}
                  className="absolute right-2.5 top-1/2 -translate-y-1/2 rounded p-1 text-[var(--text-muted)] hover:text-[var(--text-primary)]"
                >
                  {showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                </button>
              </div>
            </div>

            <label className="flex cursor-pointer items-center gap-2 text-xs text-[var(--text-secondary)]">
              <input
                type="checkbox"
                checked={rememberMe}
                onChange={(e) => setRememberMe(e.target.checked)}
                className="rounded border-[var(--border-subtle)] text-teal-600"
              />
              Keep me signed in on this device
            </label>

            {wakingServer && (
              <p className="rounded-lg bg-[var(--bg-subtle)] px-3 py-2 text-xs text-[var(--text-secondary)]">
                Connecting to cloud service (waking server)...
              </p>
            )}

            {error && (
              <div
                role="alert"
                className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs font-medium text-red-700 dark:border-red-500/30 dark:bg-red-500/12 dark:text-red-300"
              >
                {error}
              </div>
            )}

            <button
              type="submit"
              disabled={busy !== null || !username.trim() || !password}
              className="inline-flex min-h-[40px] w-full items-center justify-center rounded-lg bg-slate-900 px-4 py-2 text-sm font-semibold text-white transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50 dark:bg-[#F6F4F1] dark:text-[#262624] dark:hover:bg-[#E7E5E0]"
            >
              {busy === 'admin' ? 'Signing in...' : 'Sign in'}
            </button>
          </form>

          {guestAllowed && (
            <div className="mt-4 border-t border-[var(--border-hairline)] pt-4">
              <button
                type="button"
                disabled={busy !== null}
                onClick={() => void handleGuestLogin()}
                className="inline-flex min-h-[38px] w-full items-center justify-center gap-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-1.5 text-xs font-medium text-[var(--text-secondary)] transition hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] disabled:opacity-50"
              >
                <Eye className="h-3.5 w-3.5" />
                {busy === 'guest' ? 'Opening viewer...' : 'Continue in read-only guest mode'}
              </button>
            </div>
          )}
        </div>
      </main>
    </div>
  );
}
