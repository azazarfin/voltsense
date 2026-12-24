import { Component, type ReactNode, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Activity,
  BarChart3,
  Cpu,
  Download,
  Lock,
  LogOut,
  Moon,
  Settings,
  ShieldCheck,
  Sun,
  Zap,
} from 'lucide-react';
import { AdminView } from './components/AdminView';
import { DevicesView } from './components/DevicesView';
import { HomeView } from './components/HomeView';
import { LoginView } from './components/LoginView';
import { SettingsView } from './components/SettingsView';
import { UsageView } from './components/UsageView';
import { useEnergyStream } from './hooks/useEnergyStream';
import { useTheme } from './hooks/useTheme';
import { playFaultChime } from './lib/alertSound';
import { clearStoredAuthToken, getStoredAuthToken, verifyAuthSession } from './lib/api';
import { formatApplianceLabel } from './lib/format';
import type { ActiveTab, AuthSession } from './types';

interface BeforeInstallPromptEvent extends Event {
  prompt: () => Promise<void>;
  userChoice: Promise<{ outcome: 'accepted' | 'dismissed' }>;
}

const ALL_NAV_ITEMS: Array<{
  id: ActiveTab;
  label: string;
  icon: typeof Activity;
  adminOnly?: boolean;
}> = [
  { id: 'home', label: 'Home', icon: Activity },
  { id: 'usage', label: 'Usage', icon: BarChart3 },
  { id: 'devices', label: 'Devices', icon: Cpu },
  { id: 'admin', label: 'Admin', icon: ShieldCheck, adminOnly: true },
  { id: 'settings', label: 'Settings', icon: Settings },
];

const VALID_TABS = new Set<ActiveTab>(['home', 'usage', 'devices', 'admin', 'settings']);

function readTabFromHash(): ActiveTab {
  if (typeof window === 'undefined') return 'home';
  const raw = window.location.hash.replace(/^#\/?/, '').trim().toLowerCase() as ActiveTab;
  return VALID_TABS.has(raw) ? raw : 'home';
}

class ViewErrorBoundary extends Component<
  { children: ReactNode },
  { error: Error | null }
> {
  state: { error: Error | null } = { error: null };
  static getDerivedStateFromError(error: Error) {
    return { error };
  }
  render() {
    if (this.state.error) {
      return (
        <div className="rounded-xl border border-red-200 bg-[var(--bg-surface)] p-6 dark:border-red-500/30">
          <h2 className="text-sm font-semibold text-[var(--text-primary)]">
            Unable to render this view
          </h2>
          <p className="mt-1 text-xs text-[var(--text-muted)]">{this.state.error.message}</p>
          <button
            type="button"
            onClick={() => this.setState({ error: null })}
            className="mt-3 rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white dark:bg-[#F6F4F1] dark:text-[#262624]"
          >
            Retry
          </button>
        </div>
      );
    }
    return this.props.children;
  }
}

interface AuthenticatedShellProps {
  session: AuthSession;
  onUpdateSession: (patch: Partial<AuthSession>) => void;
  onSignOut: () => void;
  isDark: boolean;
  setTheme: (t: 'light' | 'dark') => void;
  toggleTheme: () => void;
  installPrompt: BeforeInstallPromptEvent | null;
  onInstallPwa: () => void;
}

function AuthenticatedShell({
  session,
  onUpdateSession,
  onSignOut,
  isDark,
  setTheme,
  toggleTheme,
  installPrompt,
  onInstallPwa,
}: AuthenticatedShellProps) {
  const isAdmin = session.role === 'admin';
  const navItems = useMemo(
    () => ALL_NAV_ITEMS.filter((item) => !item.adminOnly || isAdmin),
    [isAdmin]
  );

  const [activeTab, setActiveTab] = useState<ActiveTab>(() => {
    const initial = readTabFromHash();
    return initial === 'admin' && !isAdmin ? 'home' : initial;
  });
  const [soundEnabled, setSoundEnabled] = useState(true);
  const [localRelayLock, setLocalRelayLock] = useState(session.relay_locked);
  const lastFaultRef = useRef<string>('NONE');

  const stream = useEnergyStream(session.relay_locked);
  const effectiveRelayLocked = stream.relayLocked || localRelayLock;

  useEffect(() => {
    setLocalRelayLock(stream.relayLocked);
  }, [stream.relayLocked]);

  const handleSelectTab = useCallback(
    (nextTab: ActiveTab) => {
      const resolved = nextTab === 'admin' && !isAdmin ? 'home' : nextTab;
      setActiveTab(resolved);
      const targetHash = resolved === 'home' ? '' : `#${resolved}`;
      if (window.location.hash !== targetHash) {
        window.history.pushState(
          null,
          '',
          targetHash || `${window.location.pathname}${window.location.search}`
        );
      }
      window.scrollTo({ top: 0, behavior: 'instant' });
    },
    [isAdmin]
  );

  useEffect(() => {
    const onHashChange = () => {
      const h = readTabFromHash();
      setActiveTab(h === 'admin' && !isAdmin ? 'home' : h);
      window.scrollTo({ top: 0, behavior: 'instant' });
    };
    window.addEventListener('hashchange', onHashChange);
    window.addEventListener('popstate', onHashChange);
    return () => {
      window.removeEventListener('hashchange', onHashChange);
      window.removeEventListener('popstate', onHashChange);
    };
  }, [isAdmin]);

  useEffect(() => {
    const currentFault = stream.liveData?.fault || 'NONE';
    if (soundEnabled && currentFault !== 'NONE' && lastFaultRef.current === 'NONE') {
      playFaultChime();
    }
    lastFaultRef.current = currentFault;
  }, [stream.liveData?.fault, soundEnabled]);

  const relayOn = stream.liveData
    ? stream.liveData.relay_status === 1
    : (stream.control.relay ?? 1) === 1;
  const livePower =
    relayOn && (stream.liveData?.power ?? 0) <= 30000 ? (stream.liveData?.power ?? 0) : 0;
  const liveVoltage =
    relayOn && (stream.liveData?.voltage ?? 0) <= 350 ? (stream.liveData?.voltage ?? 0) : 0;
  const activeDeviceName =
    relayOn && livePower >= 1.5
      ? formatApplianceLabel(
          stream.analytics?.module_1_nilm?.appliance || stream.liveData?.detected_load
        )
      : null;

  return (
    <div className="flex min-h-screen min-h-dvh bg-[var(--bg-canvas)] text-[var(--text-primary)] transition-colors duration-150">
      {/* Desktop Sidebar — viewport-pinned (100dvh) so nav & footer never scroll off-screen */}
      <aside className="hidden w-56 shrink-0 flex-col border-r border-[var(--border-subtle)] bg-[var(--bg-sidebar)] md:sticky md:top-0 md:flex md:h-screen md:h-dvh md:overflow-hidden">
        <div className="flex shrink-0 items-center gap-2.5 px-5 py-5">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-slate-950 text-teal-400 dark:bg-[#353531] dark:text-teal-300">
            <Zap className="h-4 w-4" />
          </div>
          <span className="text-base font-bold tracking-tight text-[var(--text-primary)]">
            VoltSense
          </span>
        </div>

        <nav
          className="flex-1 space-y-1 overflow-y-auto overscroll-contain px-3 py-2"
          aria-label="Primary navigation"
        >
          {navItems.map((item) => {
            const Icon = item.icon;
            const active = activeTab === item.id;
            return (
              <button
                key={item.id}
                type="button"
                aria-current={active ? 'page' : undefined}
                onClick={() => handleSelectTab(item.id)}
                className={`flex w-full items-center justify-between rounded-lg px-3 py-2 text-sm font-medium transition ${
                  active
                    ? 'bg-[var(--bg-subtle)] text-[var(--text-primary)]'
                    : 'text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]'
                }`}
              >
                <span className="flex items-center gap-3">
                  <Icon
                    className={`h-4 w-4 shrink-0 ${
                      active ? 'text-teal-600 dark:text-teal-400' : 'text-[var(--text-muted)]'
                    }`}
                  />
                  <span>{item.label}</span>
                </span>
                {item.id === 'admin' && effectiveRelayLocked && (
                  <Lock
                    className="h-3.5 w-3.5 text-amber-600 dark:text-amber-400"
                    aria-label="Relay safety lock active"
                  />
                )}
              </button>
            );
          })}
        </nav>

        {/* Theme Switcher, Device Status & Sign Out pinned at Sidebar Footer */}
        <div className="shrink-0 space-y-3 border-t border-[var(--border-hairline)] px-3 py-4">
          <div
            role="group"
            aria-label="Theme"
            className="grid grid-cols-2 rounded-lg bg-[var(--bg-subtle)] p-1 text-xs"
          >
            <button
              type="button"
              onClick={() => setTheme('light')}
              aria-pressed={!isDark}
              className={`inline-flex items-center justify-center gap-1.5 rounded-md py-1.5 font-medium transition ${
                !isDark
                  ? 'bg-[var(--bg-surface)] text-[var(--text-primary)] shadow-xs'
                  : 'text-[var(--text-muted)] hover:text-[var(--text-primary)]'
              }`}
            >
              <Sun className="h-3.5 w-3.5" />
              Light
            </button>
            <button
              type="button"
              onClick={() => setTheme('dark')}
              aria-pressed={isDark}
              className={`inline-flex items-center justify-center gap-1.5 rounded-md py-1.5 font-medium transition ${
                isDark
                  ? 'bg-[var(--bg-surface)] text-[var(--text-primary)] shadow-xs'
                  : 'text-[var(--text-muted)] hover:text-[var(--text-primary)]'
              }`}
            >
              <Moon className="h-3.5 w-3.5" />
              Dark
            </button>
          </div>

          <div className="flex items-center justify-between gap-2 px-2 text-xs text-[var(--text-secondary)]">
            <div className="flex items-center gap-2 truncate">
              <span
                className={`h-2 w-2 shrink-0 rounded-full ${
                  stream.deviceOnline ? 'bg-emerald-500' : 'bg-[var(--text-muted)]'
                }`}
              />
              <span className="truncate">
                {stream.deviceOnline ? 'Device online' : 'Device offline'}
              </span>
            </div>
            <button
              type="button"
              onClick={onSignOut}
              title={`Sign out (${session.username})`}
              aria-label="Sign out"
              className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[11px] font-medium text-[var(--text-muted)] transition hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
            >
              <LogOut className="h-3 w-3" />
              Exit
            </button>
          </div>
        </div>
      </aside>

      {/* Main Content */}
      <div className="flex min-w-0 flex-1 flex-col pb-20 md:pb-0">
        <header className="sticky top-0 z-20 flex items-center justify-between border-b border-[var(--border-subtle)] bg-[var(--bg-sidebar)]/95 px-4 py-3.5 backdrop-blur-sm sm:px-8">
          <div className="flex items-center gap-2.5">
            <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-slate-950 text-teal-400 dark:bg-[#353531] dark:text-teal-300 md:hidden">
              <Zap className="h-3.5 w-3.5" />
            </div>
            <h1 className="text-base font-semibold text-[var(--text-primary)]">
              {navItems.find((i) => i.id === activeTab)?.label}
            </h1>
            {!isAdmin && (
              <span className="rounded-full bg-[var(--bg-subtle)] px-2 py-0.5 text-[11px] font-medium text-[var(--text-muted)]">
                Read-only
              </span>
            )}
          </div>

          <div className="flex items-center gap-2">
            {/* Live compact telemetry context on secondary pages */}
            {stream.deviceOnline && activeTab !== 'home' && (
              <button
                type="button"
                onClick={() => handleSelectTab('home')}
                title="View live power monitor"
                className="hidden items-center gap-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2.5 py-1 text-xs text-[var(--text-secondary)] transition hover:bg-[var(--bg-hover)] sm:inline-flex"
              >
                <span className="font-data font-medium text-[var(--text-primary)]">
                  {relayOn ? `${livePower.toFixed(1)} W` : 'Socket off'}
                </span>
                {relayOn && liveVoltage > 0 && (
                  <>
                    <span className="text-[var(--text-muted)]">·</span>
                    <span className="font-data text-[var(--text-muted)]">
                      {liveVoltage.toFixed(0)} V
                    </span>
                  </>
                )}
                {activeDeviceName && (
                  <>
                    <span className="text-[var(--text-muted)]">·</span>
                    <span className="max-w-28 truncate text-[var(--text-secondary)]">
                      {activeDeviceName}
                    </span>
                  </>
                )}
              </button>
            )}

            {effectiveRelayLocked && (
              <button
                type="button"
                onClick={() => isAdmin && handleSelectTab('admin')}
                title="Relay safety lock is active"
                className="hidden items-center gap-1 rounded-full bg-amber-50 px-2.5 py-1 text-[11px] font-medium text-amber-800 dark:bg-amber-500/15 dark:text-amber-300 sm:inline-flex"
              >
                <Lock className="h-3 w-3" />
                Locked
              </button>
            )}

            <button
              type="button"
              onClick={toggleTheme}
              aria-label={isDark ? 'Switch to light theme' : 'Switch to dark theme'}
              title={isDark ? 'Switch to light theme' : 'Switch to dark theme'}
              className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--text-secondary)] transition hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
            >
              {isDark ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
            </button>

            <span className="inline-flex items-center gap-1.5 rounded-full bg-[var(--bg-subtle)] px-2.5 py-1 text-xs font-medium text-[var(--text-secondary)]">
              <span
                className={`h-2 w-2 rounded-full ${
                  stream.deviceOnline ? 'bg-emerald-500' : 'bg-[var(--text-muted)]'
                }`}
              />
              {stream.deviceOnline ? 'Online' : 'Offline'}
            </span>

            {installPrompt && (
              <button
                type="button"
                onClick={onInstallPwa}
                className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white hover:bg-slate-800 dark:bg-[#F6F4F1] dark:text-[#262624] dark:hover:bg-[#EDEBE8]"
              >
                <Download className="h-3.5 w-3.5" />
                <span className="hidden sm:inline">Install</span>
              </button>
            )}
          </div>
        </header>

        <main className="mx-auto w-full max-w-5xl flex-1 px-4 py-6 sm:px-8">
          <ViewErrorBoundary key={activeTab}>
            {activeTab === 'home' && (
              <HomeView
                liveData={stream.liveData}
                control={stream.control}
                analytics={stream.analytics}
                history={stream.history}
                sessionTrend={stream.sessionTrend}
                isAdmin={isAdmin}
                relayLocked={effectiveRelayLocked}
                onNavigate={handleSelectTab}
              />
            )}
            {activeTab === 'usage' && (
              <UsageView
                analytics={stream.analytics}
                liveData={stream.liveData}
                history={stream.history}
                onNavigate={handleSelectTab}
              />
            )}
            {activeTab === 'devices' && (
              <DevicesView
                liveData={stream.liveData}
                analytics={stream.analytics}
                firebaseMetrics={stream.modelMetrics}
                isAdmin={isAdmin}
              />
            )}
            {activeTab === 'admin' && isAdmin && (
              <AdminView
                liveData={stream.liveData}
                control={stream.control}
                relayLocked={effectiveRelayLocked}
                onRelayLockChanged={(locked) => {
                  setLocalRelayLock(locked);
                  onUpdateSession({ relay_locked: locked });
                }}
                onCredentialsUpdated={(username, usingDefaultPassword) => {
                  onUpdateSession({
                    username,
                    using_default_password: usingDefaultPassword,
                  });
                }}
                onSignOut={onSignOut}
              />
            )}
            {activeTab === 'settings' && (
              <SettingsView
                liveData={stream.liveData}
                username={session.username}
                role={session.role}
                isDark={isDark}
                onToggleTheme={toggleTheme}
                soundEnabled={soundEnabled}
                onToggleSound={() => setSoundEnabled((v) => !v)}
                canInstallPwa={installPrompt !== null}
                onInstallPwa={onInstallPwa}
                onNavigate={handleSelectTab}
                onSignOut={onSignOut}
              />
            )}
          </ViewErrorBoundary>
        </main>
      </div>

      {/* Mobile Bottom Navigation */}
      <nav
        aria-label="Mobile navigation"
        className={`fixed inset-x-0 bottom-0 z-30 grid border-t border-[var(--border-subtle)] bg-[var(--bg-sidebar)]/95 pb-[env(safe-area-inset-bottom)] backdrop-blur-sm md:hidden ${
          navItems.length === 5 ? 'grid-cols-5' : 'grid-cols-4'
        }`}
      >
        {navItems.map((item) => {
          const Icon = item.icon;
          const active = activeTab === item.id;
          return (
            <button
              key={item.id}
              type="button"
              aria-current={active ? 'page' : undefined}
              onClick={() => handleSelectTab(item.id)}
              className={`flex min-h-[56px] touch-manipulation flex-col items-center justify-center gap-1 text-[10.5px] font-medium transition ${
                active ? 'text-teal-600 dark:text-teal-400' : 'text-[var(--text-muted)]'
              }`}
            >
              <Icon className="h-5 w-5" />
              <span>{item.label}</span>
            </button>
          );
        })}
      </nav>
    </div>
  );
}

export default function App() {
  const { isDark, setTheme, toggleTheme } = useTheme();
  const [session, setSession] = useState<AuthSession | null>(null);
  const [checkingAuth, setCheckingAuth] = useState<boolean>(() => Boolean(getStoredAuthToken()));
  const [installPrompt, setInstallPrompt] = useState<BeforeInstallPromptEvent | null>(null);

  useEffect(() => {
    const handler = (e: Event) => {
      e.preventDefault();
      setInstallPrompt(e as BeforeInstallPromptEvent);
    };
    window.addEventListener('beforeinstallprompt', handler);
    return () => window.removeEventListener('beforeinstallprompt', handler);
  }, []);

  useEffect(() => {
    const onUnauthorized = () => {
      clearStoredAuthToken();
      setSession(null);
    };
    window.addEventListener('voltsense:unauthorized', onUnauthorized);
    return () => window.removeEventListener('voltsense:unauthorized', onUnauthorized);
  }, []);

  useEffect(() => {
    const token = getStoredAuthToken();
    if (!token) {
      setCheckingAuth(false);
      return;
    }
    let cancelled = false;
    verifyAuthSession()
      .then((verified) => {
        if (!cancelled) {
          setSession(verified);
          setCheckingAuth(false);
        }
      })
      .catch(() => {
        if (!cancelled) {
          clearStoredAuthToken();
          setSession(null);
          setCheckingAuth(false);
        }
      });
    return () => {
      cancelled = true;
    };
  }, []);

  async function handleInstallPwa() {
    if (!installPrompt) return;
    await installPrompt.prompt();
    await installPrompt.userChoice;
    setInstallPrompt(null);
  }

  function handleSignOut() {
    clearStoredAuthToken();
    setSession(null);
  }

  if (checkingAuth) {
    return (
      <div className="flex min-h-screen min-h-dvh items-center justify-center bg-[var(--bg-canvas)] text-xs text-[var(--text-muted)]">
        Verifying session...
      </div>
    );
  }

  if (!session?.authenticated) {
    return (
      <LoginView
        isDark={isDark}
        onToggleTheme={toggleTheme}
        onAuthenticated={(nextSession) => setSession(nextSession)}
      />
    );
  }

  return (
    <AuthenticatedShell
      session={session}
      onUpdateSession={(patch) =>
        setSession((prev) => (prev ? { ...prev, ...patch } : prev))
      }
      onSignOut={handleSignOut}
      isDark={isDark}
      setTheme={setTheme}
      toggleTheme={toggleTheme}
      installPrompt={installPrompt}
      onInstallPwa={() => void handleInstallPwa()}
    />
  );
}
