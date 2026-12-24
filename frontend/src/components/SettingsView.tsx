import { LogOut, ShieldCheck, Smartphone } from 'lucide-react';
import { formatUptimeSeconds } from '../lib/format';
import type { ActiveTab, AuthRole, LiveTelemetry } from '../types';

interface SettingsViewProps {
  liveData: LiveTelemetry | null;
  username: string;
  role: AuthRole;
  isDark: boolean;
  onToggleTheme: () => void;
  soundEnabled: boolean;
  onToggleSound: () => void;
  canInstallPwa: boolean;
  onInstallPwa: () => void;
  onNavigate: (tab: ActiveTab) => void;
  onSignOut: () => void;
}

export function SettingsView({
  liveData,
  username,
  role,
  isDark,
  onToggleTheme,
  soundEnabled,
  onToggleSound,
  canInstallPwa,
  onInstallPwa,
  onNavigate,
  onSignOut,
}: SettingsViewProps) {
  return (
    <div className="space-y-5">
      {/* Display & Notification Preferences */}
      <section className="divide-y divide-[var(--border-hairline)] rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)]">
        <div className="flex items-center justify-between gap-4 px-5 py-4">
          <div>
            <div className="text-sm font-medium text-[var(--text-primary)]">Dark appearance</div>
            <div className="text-xs text-[var(--text-muted)]">
              Warm charcoal surface for low-light viewing
            </div>
          </div>
          <button
            type="button"
            role="switch"
            aria-checked={isDark}
            onClick={onToggleTheme}
            className={`relative inline-flex h-6 w-11 shrink-0 items-center rounded-full transition ${
              isDark ? 'bg-teal-500' : 'bg-slate-200 dark:bg-[#454542]'
            }`}
          >
            <span
              className={`inline-block h-4 w-4 rounded-full bg-white transition ${
                isDark ? 'translate-x-6' : 'translate-x-1'
              }`}
            />
          </button>
        </div>

        <div className="flex items-center justify-between gap-4 px-5 py-4">
          <div>
            <div className="text-sm font-medium text-[var(--text-primary)]">Trip audio alert</div>
            <div className="text-xs text-[var(--text-muted)]">
              Play sound chime in this browser when protection trips
            </div>
          </div>
          <button
            type="button"
            role="switch"
            aria-checked={soundEnabled}
            onClick={onToggleSound}
            className={`relative inline-flex h-6 w-11 shrink-0 items-center rounded-full transition ${
              soundEnabled ? 'bg-teal-600 dark:bg-teal-500' : 'bg-slate-200 dark:bg-[#454542]'
            }`}
          >
            <span
              className={`inline-block h-4 w-4 rounded-full bg-white transition ${
                soundEnabled ? 'translate-x-6' : 'translate-x-1'
              }`}
            />
          </button>
        </div>

        {canInstallPwa && (
          <div className="flex items-center justify-between gap-4 px-5 py-4">
            <div className="flex items-center gap-3">
              <Smartphone className="h-4 w-4 text-teal-600 dark:text-teal-400" />
              <div>
                <div className="text-sm font-medium text-[var(--text-primary)]">
                  Install mobile app
                </div>
                <div className="text-xs text-[var(--text-muted)]">
                  Add VoltSense to your home screen
                </div>
              </div>
            </div>
            <button
              type="button"
              onClick={onInstallPwa}
              className="rounded-lg bg-teal-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-teal-700 dark:bg-teal-500 dark:text-[#1A1A18] dark:hover:bg-teal-400"
            >
              Install
            </button>
          </div>
        )}
      </section>

      {/* Hardware Protection Thresholds & Device Info */}
      <section className="divide-y divide-[var(--border-hairline)] rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)]">
        <div className="flex items-center justify-between px-5 py-3.5 text-sm">
          <span className="text-[var(--text-secondary)]">Overload cut-off</span>
          <span className="font-data font-medium text-[var(--text-primary)]">250 W</span>
        </div>
        <div className="flex items-center justify-between px-5 py-3.5 text-sm">
          <span className="text-[var(--text-secondary)]">Over-voltage cut-off</span>
          <span className="font-data font-medium text-[var(--text-primary)]">265 V</span>
        </div>
        <div className="flex items-center justify-between px-5 py-3.5 text-sm">
          <span className="text-[var(--text-secondary)]">Device uptime</span>
          <span className="font-data font-medium text-[var(--text-primary)]">
            {formatUptimeSeconds(liveData?.uptime_sec)}
          </span>
        </div>
      </section>

      {/* Session & Admin Link */}
      <section className="divide-y divide-[var(--border-hairline)] rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)]">
        {role === 'admin' && (
          <div className="flex items-center justify-between gap-4 px-5 py-4">
            <div className="flex items-center gap-2.5">
              <ShieldCheck className="h-4 w-4 text-teal-600 dark:text-teal-400" />
              <div>
                <div className="text-sm font-medium text-[var(--text-primary)]">
                  Hardware &amp; security administration
                </div>
                <div className="text-xs text-[var(--text-muted)]">
                  Relay safety lock, switch audit log, password rotation, and CSV backups
                </div>
              </div>
            </div>
            <button
              type="button"
              onClick={() => onNavigate('admin')}
              className="shrink-0 rounded-lg border border-[var(--border-subtle)] px-3 py-1.5 text-xs font-semibold text-[var(--text-primary)] hover:bg-[var(--bg-hover)]"
            >
              Open Admin
            </button>
          </div>
        )}

        <div className="flex items-center justify-between gap-4 px-5 py-4">
          <div>
            <div className="text-sm font-medium text-[var(--text-primary)]">Account session</div>
            <div className="font-data text-xs text-[var(--text-muted)]">
              Signed in as {username} ({role === 'admin' ? 'Administrator' : 'Read-only viewer'})
            </div>
          </div>
          <button
            type="button"
            onClick={onSignOut}
            className="inline-flex shrink-0 items-center gap-1.5 rounded-lg border border-[var(--border-subtle)] px-3 py-1.5 text-xs font-semibold text-[var(--text-primary)] hover:bg-[var(--bg-hover)]"
          >
            <LogOut className="h-3.5 w-3.5" />
            Sign out
          </button>
        </div>
      </section>
    </div>
  );
}
