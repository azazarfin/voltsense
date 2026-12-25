import { useCallback, useEffect, useState } from 'react';
import {
  AlertTriangle,
  Download,
  FileSpreadsheet,
  KeyRound,
  Lock,
  LogOut,
  Power,
  RotateCcw,
  ShieldCheck,
  Trash2,
  Unlock,
} from 'lucide-react';
import {
  changeAdminPassword,
  clearAdminAuditLog,
  downloadCalibrationCsv,
  exportEvaluationReport,
  fetchAdminOverview,
  resetCalibrationToBaseline,
  revokeAdminSessions,
  sendHardwareControl,
  setAdminGuestAccess,
  setAdminRelayLock,
} from '../lib/api';
import { formatUptimeSeconds } from '../lib/format';
import type { AdminOverview, ControlState, LiveTelemetry } from '../types';

interface AdminViewProps {
  liveData: LiveTelemetry | null;
  control: ControlState;
  relayLocked: boolean;
  onRelayLockChanged: (locked: boolean) => void;
  onCredentialsUpdated: (username: string, usingDefaultPassword: boolean) => void;
  onSignOut: () => void;
}

export function AdminView({
  liveData,
  control,
  relayLocked,
  onRelayLockChanged,
  onCredentialsUpdated,
  onSignOut,
}: AdminViewProps) {
  const [overview, setOverview] = useState<AdminOverview | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [notice, setNotice] = useState<{ ok: boolean; text: string } | null>(null);

  const [confirmResetMeter, setConfirmResetMeter] = useState(false);
  const [confirmRestoreProfiles, setConfirmRestoreProfiles] = useState(false);
  const [confirmClearAudit, setConfirmClearAudit] = useState(false);

  const [newUsername, setNewUsername] = useState('');
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');

  const loadOverview = useCallback(async () => {
    try {
      const res = await fetchAdminOverview();
      setOverview(res);
      setNewUsername((prev) => prev || res.username);
    } catch (err) {
      setNotice({
        ok: false,
        text: err instanceof Error ? err.message : 'Unable to load admin overview.',
      });
    }
  }, []);

  useEffect(() => {
    void loadOverview();
  }, [loadOverview]);

  const relayOn = liveData ? liveData.relay_status === 1 : (control.relay ?? 1) === 1;
  const demoActive = liveData?.demo_mode === 1 || control.demo_mode === 1;
  const fault = liveData?.fault && liveData.fault !== 'NONE' ? liveData.fault : null;
  const livePower = relayOn && (liveData?.power ?? 0) <= 30000 ? (liveData?.power ?? 0) : 0;

  const isLocked = overview ? overview.relay_locked : relayLocked;
  const guestEnabled = overview?.guest_access_enabled ?? false;
  const auditEntries = Array.isArray(overview?.audit_log) ? overview.audit_log : [];
  const diag = overview?.diagnostics;

  async function runTask(id: string, fn: () => Promise<void>, successText?: string) {
    setBusy(id);
    setNotice(null);
    try {
      await fn();
      if (successText) {
        setNotice({ ok: true, text: successText });
      }
      await loadOverview();
    } catch (err) {
      setNotice({
        ok: false,
        text: err instanceof Error ? err.message : 'Operation failed.',
      });
    } finally {
      setBusy(null);
    }
  }

  async function handlePasswordSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!currentPassword || newPassword.length < 6) {
      setNotice({ ok: false, text: 'New password must be at least 6 characters.' });
      return;
    }
    if (newPassword !== confirmPassword) {
      setNotice({ ok: false, text: 'New password and confirmation do not match.' });
      return;
    }
    setBusy('pw');
    setNotice(null);
    try {
      const res = await changeAdminPassword({
        current_password: currentPassword,
        new_password: newPassword,
        new_username: newUsername.trim() || undefined,
      });
      setCurrentPassword('');
      setNewPassword('');
      setConfirmPassword('');
      onCredentialsUpdated(res.username, res.using_default_password);
      setNotice({
        ok: true,
        text: 'Admin password updated and other active sessions revoked.',
      });
      await loadOverview();
    } catch (err) {
      setNotice({
        ok: false,
        text: err instanceof Error ? err.message : 'Could not update password.',
      });
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="space-y-6">
      {/* Default password reminder when running with out-of-the-box local credentials */}
      {overview?.using_default_password && (
        <div className="flex items-start gap-3 rounded-xl border border-amber-200 bg-amber-50 px-5 py-3.5 text-xs dark:border-amber-500/30 dark:bg-amber-500/10">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600 dark:text-amber-400" />
          <div className="text-amber-900 dark:text-amber-200">
            <span className="font-semibold">Default admin password is active.</span> Set a custom
            password below (and configure <span className="font-data">ADMIN_PASSWORD</span> on
            Render/Railway before sharing your public link).
          </div>
        </div>
      )}

      {notice && (
        <div
          className={`rounded-lg border px-4 py-2.5 text-xs font-medium ${
            notice.ok
              ? 'border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-500/30 dark:bg-emerald-500/12 dark:text-emerald-300'
              : 'border-red-200 bg-red-50 text-red-700 dark:border-red-500/30 dark:bg-red-500/12 dark:text-red-300'
          }`}
        >
          {notice.text}
        </div>
      )}

      {/* Section 1: Relay Safety Interlock & Hardware Controls */}
      <section className="divide-y divide-[var(--border-hairline)] rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)]">
        <div className="flex items-center justify-between px-5 py-4">
          <div className="flex items-center gap-2.5">
            <ShieldCheck className="h-4 w-4 text-teal-600 dark:text-teal-400" />
            <div>
              <h2 className="text-sm font-semibold text-[var(--text-primary)]">
                Hardware controls &amp; safety interlock
              </h2>
              <p className="text-xs text-[var(--text-muted)]">
                Manage 220 V relay switching permissions and metering controls
              </p>
            </div>
          </div>
          <span
            className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${
              isLocked
                ? 'bg-amber-50 text-amber-800 dark:bg-amber-500/15 dark:text-amber-300'
                : 'bg-emerald-50 text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-300'
            }`}
          >
            {isLocked ? 'Switch locked' : 'Switch unlocked'}
          </span>
        </div>

        {/* Relay Safety Lock Toggle */}
        <div className="flex items-center justify-between gap-4 px-5 py-4">
          <div className="flex items-start gap-3">
            {isLocked ? (
              <Lock className="mt-0.5 h-4 w-4 shrink-0 text-amber-600 dark:text-amber-400" />
            ) : (
              <Unlock className="mt-0.5 h-4 w-4 shrink-0 text-[var(--text-muted)]" />
            )}
            <div>
              <div className="text-sm font-medium text-[var(--text-primary)]">
                Relay safety lock
              </div>
              <div className="text-xs text-[var(--text-muted)]">
                Freeze remote ON/OFF switching across the dashboard to prevent accidental power cuts
              </div>
            </div>
          </div>
          <button
            type="button"
            role="switch"
            aria-checked={isLocked}
            disabled={busy !== null}
            onClick={() =>
              void runTask(
                'lock',
                async () => {
                  const res = await setAdminRelayLock(!isLocked);
                  onRelayLockChanged(res.relay_locked);
                },
                !isLocked
                  ? 'Relay safety lock enabled — remote switching frozen.'
                  : 'Relay safety lock released.'
              )
            }
            className={`relative inline-flex h-6 w-11 shrink-0 items-center rounded-full transition disabled:opacity-50 ${
              isLocked ? 'bg-amber-500' : 'bg-slate-200 dark:bg-[#454542]'
            }`}
          >
            <span
              className={`inline-block h-4 w-4 rounded-full bg-white transition ${
                isLocked ? 'translate-x-6' : 'translate-x-1'
              }`}
            />
          </button>
        </div>

        {/* Direct AC Output Control */}
        <div className="flex flex-wrap items-center justify-between gap-4 px-5 py-4">
          <div>
            <div className="text-sm font-medium text-[var(--text-primary)]">
              Socket relay output
            </div>
            <div className="font-data text-xs text-[var(--text-muted)]">
              {fault
                ? `Tripped (${fault})`
                : relayOn
                  ? `Energized · ${livePower.toFixed(1)} W active`
                  : 'Isolated (0 V)'}
            </div>
          </div>

          <button
            type="button"
            disabled={busy !== null || isLocked}
            title={isLocked ? 'Release relay safety lock above first' : undefined}
            onClick={() =>
              void runTask(
                'relay',
                async () => {
                  await sendHardwareControl({ relay: relayOn && !fault ? 0 : 1 });
                },
                relayOn && !fault ? 'Socket turned OFF.' : 'Socket turned ON.'
              )
            }
            className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-semibold transition disabled:cursor-not-allowed disabled:opacity-45 ${
              relayOn && !fault
                ? 'bg-slate-900 text-white hover:bg-slate-800 dark:bg-[#F6F4F1] dark:text-[#262624]'
                : 'bg-teal-600 text-white hover:bg-teal-700 dark:bg-teal-500 dark:text-[#1A1A18]'
            }`}
          >
            <Power className="h-3.5 w-3.5" />
            {isLocked ? 'Locked' : relayOn && !fault ? 'Turn socket off' : 'Turn socket on'}
          </button>
        </div>

        {/* 60x Billing Preview */}
        <div className="flex items-center justify-between gap-4 px-5 py-4">
          <div>
            <div className="text-sm font-medium text-[var(--text-primary)]">
              Accelerated billing preview (60×)
            </div>
            <div className="text-xs text-[var(--text-muted)]">
              Simulate 1 minute of energy accumulation per second on hardware OLED
            </div>
          </div>
          <button
            type="button"
            role="switch"
            aria-checked={demoActive}
            disabled={busy !== null}
            onClick={() =>
              void runTask(
                'demo',
                async () => {
                  await sendHardwareControl({ demo_mode: demoActive ? 0 : 1 });
                },
                demoActive ? 'Real-time 1× metering restored.' : '60× billing preview enabled.'
              )
            }
            className={`relative inline-flex h-6 w-11 shrink-0 items-center rounded-full transition disabled:opacity-50 ${
              demoActive ? 'bg-teal-600 dark:bg-teal-500' : 'bg-slate-200 dark:bg-[#454542]'
            }`}
          >
            <span
              className={`inline-block h-4 w-4 rounded-full bg-white transition ${
                demoActive ? 'translate-x-6' : 'translate-x-1'
              }`}
            />
          </button>
        </div>

        {/* Reset Energy Counter */}
        <div className="flex flex-wrap items-center justify-between gap-4 px-5 py-4">
          <div>
            <div className="text-sm font-medium text-[var(--text-primary)]">
              Reset cumulative energy meter
            </div>
            <div className="text-xs text-[var(--text-muted)]">
              Zero hardware PZEM-004T counter ({(liveData?.energy ?? 0).toFixed(3)} kWh)
            </div>
          </div>

          {!confirmResetMeter ? (
            <button
              type="button"
              disabled={busy !== null}
              onClick={() => setConfirmResetMeter(true)}
              className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border-subtle)] px-3 py-1.5 text-xs font-semibold text-[var(--text-primary)] hover:bg-[var(--bg-hover)]"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              Reset to 0.00
            </button>
          ) : (
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => {
                  setConfirmResetMeter(false);
                  void runTask(
                    'meter',
                    async () => {
                      await sendHardwareControl({ reset_energy: 1 });
                    },
                    'Energy meter reset command sent.'
                  );
                }}
                className="rounded-lg bg-red-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-red-700"
              >
                Confirm reset
              </button>
              <button
                type="button"
                onClick={() => setConfirmResetMeter(false)}
                className="rounded-lg border border-[var(--border-subtle)] px-3 py-1.5 text-xs font-medium text-[var(--text-secondary)] hover:bg-[var(--bg-hover)]"
              >
                Cancel
              </button>
            </div>
          )}
        </div>
      </section>

      {/* Section 2: Recent Switch & Admin Audit Log */}
      <section className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 sm:p-6">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-sm font-semibold text-[var(--text-primary)]">
              Recent switch &amp; security audit log
            </h2>
            <p className="mt-0.5 text-xs text-[var(--text-muted)]">
              Chronological record of relay toggles, calibration changes, and admin sign-ins (BDT)
            </p>
          </div>

          {auditEntries.length > 0 &&
            (!confirmClearAudit ? (
              <button
                type="button"
                disabled={busy !== null}
                onClick={() => setConfirmClearAudit(true)}
                className="inline-flex items-center gap-1 rounded-lg border border-[var(--border-subtle)] px-2.5 py-1 text-xs font-medium text-[var(--text-secondary)] hover:bg-[var(--bg-hover)]"
              >
                <Trash2 className="h-3.5 w-3.5" />
                Clear
              </button>
            ) : (
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={() => {
                    setConfirmClearAudit(false);
                    void runTask(
                      'clear-audit',
                      async () => {
                        await clearAdminAuditLog();
                      },
                      'Audit log cleared.'
                    );
                  }}
                  className="rounded-lg bg-red-600 px-2.5 py-1 text-xs font-semibold text-white hover:bg-red-700"
                >
                  Confirm
                </button>
                <button
                  type="button"
                  onClick={() => setConfirmClearAudit(false)}
                  className="rounded-lg border border-[var(--border-subtle)] px-2.5 py-1 text-xs text-[var(--text-secondary)]"
                >
                  Cancel
                </button>
              </div>
            ))}
        </div>

        {auditEntries.length === 0 ? (
          <p className="mt-4 rounded-lg bg-[var(--bg-subtle)] px-4 py-6 text-center text-xs text-[var(--text-muted)]">
            No control or security actions recorded yet.
          </p>
        ) : (
          <div className="-mx-1 mt-4 max-h-60 overflow-x-auto overflow-y-auto px-1">
            <table className="w-full border-collapse text-left text-xs">
              <thead className="sticky top-0 bg-[var(--bg-surface)]">
                <tr className="border-b border-[var(--border-hairline)] text-[var(--text-muted)]">
                  <th className="whitespace-nowrap pb-2 pr-3 font-medium">Time (BDT)</th>
                  <th className="pb-2 pr-3 font-medium">Event</th>
                  <th className="hidden pb-2 pr-3 font-medium sm:table-cell">Details</th>
                  <th className="whitespace-nowrap pb-2 pl-3 text-right font-medium">Actor</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--border-hairline)]">
                {auditEntries.map((item) => {
                  const compactTime = item.time_bdt.replace(/^\d{4}-/, '');
                  return (
                    <tr key={item.id}>
                      <td className="whitespace-nowrap py-2.5 pr-3 align-top font-data text-[11px] tabular-nums text-[var(--text-muted)]">
                        <span className="sm:hidden">{compactTime}</span>
                        <span className="hidden sm:inline">{item.time_bdt}</span>
                      </td>
                      <td className="py-2.5 pr-3 align-top">
                        <div className="font-medium text-[var(--text-primary)]">{item.action}</div>
                        {item.detail && (
                          <div className="mt-0.5 text-[11px] text-[var(--text-muted)] sm:hidden">
                            {item.detail}
                          </div>
                        )}
                      </td>
                      <td className="hidden py-2.5 pr-3 align-top text-[var(--text-secondary)] sm:table-cell">
                        {item.detail}
                      </td>
                      <td className="whitespace-nowrap py-2.5 pl-3 text-right align-top font-data text-[11px] text-[var(--text-muted)]">
                        {item.actor}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* Section 3: Credentials & Session Policy */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
        {/* Change Password Form */}
        <form
          onSubmit={handlePasswordSubmit}
          className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 sm:p-6"
        >
          <div className="flex items-center gap-2">
            <KeyRound className="h-4 w-4 text-teal-600 dark:text-teal-400" />
            <h2 className="text-sm font-semibold text-[var(--text-primary)]">
              Admin credentials
            </h2>
          </div>
          <p className="mt-0.5 text-xs text-[var(--text-muted)]">
            Rotate your administrator login and invalidate older tokens
          </p>

          <div className="mt-4 space-y-3">
            <div>
              <label className="block text-xs font-medium text-[var(--text-secondary)]">
                Admin username
              </label>
              <input
                type="text"
                maxLength={32}
                value={newUsername}
                onChange={(e) => setNewUsername(e.target.value)}
                placeholder="admin"
                className="mt-1 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-1.5 text-sm text-[var(--text-primary)] focus:border-teal-500"
              />
            </div>

            <div>
              <label className="block text-xs font-medium text-[var(--text-secondary)]">
                Current password
              </label>
              <input
                type="password"
                autoComplete="current-password"
                value={currentPassword}
                onChange={(e) => setCurrentPassword(e.target.value)}
                placeholder="Current password"
                className="mt-1 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-1.5 text-sm text-[var(--text-primary)] focus:border-teal-500"
              />
            </div>

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div>
                <label className="block text-xs font-medium text-[var(--text-secondary)]">
                  New password
                </label>
                <input
                  type="password"
                  autoComplete="new-password"
                  value={newPassword}
                  onChange={(e) => setNewPassword(e.target.value)}
                  placeholder="Min 6 characters"
                  className="mt-1 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-1.5 text-sm text-[var(--text-primary)] focus:border-teal-500"
                />
              </div>

              <div>
                <label className="block text-xs font-medium text-[var(--text-secondary)]">
                  Confirm new
                </label>
                <input
                  type="password"
                  autoComplete="new-password"
                  value={confirmPassword}
                  onChange={(e) => setConfirmPassword(e.target.value)}
                  placeholder="Repeat password"
                  className="mt-1 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-1.5 text-sm text-[var(--text-primary)] focus:border-teal-500"
                />
              </div>
            </div>

            <button
              type="submit"
              disabled={busy !== null || !currentPassword || !newPassword || !confirmPassword}
              className="inline-flex min-h-[38px] w-full items-center justify-center rounded-lg bg-slate-900 px-4 py-1.5 text-xs font-semibold text-white transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50 dark:bg-[#F6F4F1] dark:text-[#262624]"
            >
              {busy === 'pw' ? 'Updating...' : 'Update credentials'}
            </button>
          </div>
        </form>

        {/* Session & Guest Access Controls */}
        <section className="flex flex-col justify-between divide-y divide-[var(--border-hairline)] rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)]">
          <div className="px-5 py-4">
            <h2 className="text-sm font-semibold text-[var(--text-primary)]">
              Access &amp; active sessions
            </h2>
            <p className="mt-0.5 text-xs text-[var(--text-muted)]">
              Single-admin gate by default · Token revision v{overview?.token_version ?? 1}
            </p>
          </div>

          <div className="flex items-center justify-between gap-4 px-5 py-4">
            <div>
              <div className="text-sm font-medium text-[var(--text-primary)]">
                Allow read-only guest access
              </div>
              <div className="text-xs text-[var(--text-muted)]">
                Show a view-only button on the login page (relay &amp; edits stay disabled)
              </div>
            </div>
            <button
              type="button"
              role="switch"
              aria-checked={guestEnabled}
              disabled={busy !== null}
              onClick={() =>
                void runTask(
                  'guest',
                  async () => {
                    await setAdminGuestAccess(!guestEnabled);
                  },
                  !guestEnabled
                    ? 'Guest read-only access enabled.'
                    : 'Strict single-admin login restored.'
                )
              }
              className={`relative inline-flex h-6 w-11 shrink-0 items-center rounded-full transition disabled:opacity-50 ${
                guestEnabled ? 'bg-teal-600 dark:bg-teal-500' : 'bg-slate-200 dark:bg-[#454542]'
              }`}
            >
              <span
                className={`inline-block h-4 w-4 rounded-full bg-white transition ${
                  guestEnabled ? 'translate-x-6' : 'translate-x-1'
                }`}
              />
            </button>
          </div>

          <div className="flex items-center justify-between gap-4 px-5 py-4">
            <div>
              <div className="text-sm font-medium text-[var(--text-primary)]">
                Revoke other sessions
              </div>
              <div className="text-xs text-[var(--text-muted)]">
                Invalidate signed tokens on all other phones and browsers
              </div>
            </div>
            <button
              type="button"
              disabled={busy !== null}
              onClick={() =>
                void runTask(
                  'revoke',
                  async () => {
                    await revokeAdminSessions();
                  },
                  'All other active sessions signed out.'
                )
              }
              className="shrink-0 rounded-lg border border-[var(--border-subtle)] px-3 py-1.5 text-xs font-semibold text-[var(--text-primary)] hover:bg-[var(--bg-hover)]"
            >
              Revoke tokens
            </button>
          </div>

          <div className="flex items-center justify-between gap-4 px-5 py-4">
            <div>
              <div className="text-sm font-medium text-[var(--text-primary)]">
                Current browser session
              </div>
              <div className="font-data text-xs text-[var(--text-muted)]">
                Signed in as {overview?.username || 'admin'}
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

      {/* Section 4: System Diagnostics & Data Controls */}
      <section className="divide-y divide-[var(--border-hairline)] rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)]">
        <div className="px-5 py-4">
          <h2 className="text-sm font-semibold text-[var(--text-primary)]">
            System diagnostics &amp; data management
          </h2>
          <p className="mt-0.5 text-xs text-[var(--text-muted)]">
            Cloud ML worker health, calibration backups, and report generation
          </p>
        </div>

        <div className="grid grid-cols-2 gap-4 px-5 py-4 text-xs sm:grid-cols-4">
          <div>
            <div className="text-[11px] text-[var(--text-muted)]">Backend ML worker</div>
            <div className="mt-0.5 font-data font-semibold text-[var(--text-primary)]">
              {diag
                ? `${diag.worker_running ? 'Active' : 'Stopped'} · v${diag.api_version}`
                : '--'}
            </div>
            <div className="mt-0.5 truncate text-[11px] text-[var(--text-muted)]">
              {diag?.last_worker_error || 'asia-southeast1 RTDB'}
            </div>
          </div>

          <div>
            <div className="text-[11px] text-[var(--text-muted)]">ESP32 edge node</div>
            <div className="mt-0.5 font-data font-semibold text-[var(--text-primary)]">
              {diag?.device.online ? 'Online' : 'Offline'}
            </div>
            <div className="mt-0.5 font-data text-[11px] text-[var(--text-muted)]">
              Uptime {formatUptimeSeconds(liveData?.uptime_sec)}
            </div>
          </div>

          <div>
            <div className="text-[11px] text-[var(--text-muted)]">Active NILM dataset</div>
            <div className="mt-0.5 font-data font-semibold text-[var(--text-primary)]">
              {diag ? `${diag.classes.length} classes · ${diag.calibration_samples} rows` : '--'}
            </div>
            <div className="mt-0.5 font-data text-[11px] text-[var(--text-muted)]">
              {diag?.calibration_source || '--'}
            </div>
          </div>

          <div>
            <div className="text-[11px] text-[var(--text-muted)]">CV accuracy &amp; logs</div>
            <div className="mt-0.5 font-data font-semibold text-[var(--text-primary)]">
              {typeof diag?.rf_cv_accuracy === 'number'
                ? `${(diag.rf_cv_accuracy * 100).toFixed(1)}% OOF CV`
                : 'Single-class'}
            </div>
            <div className="mt-0.5 font-data text-[11px] text-[var(--text-muted)]">
              {diag?.history_cached_rows ?? 0} cached logs
            </div>
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-4 px-5 py-4">
          <div>
            <div className="text-sm font-medium text-[var(--text-primary)]">
              Calibration dataset backup
            </div>
            <div className="text-xs text-[var(--text-muted)]">
              Download calibrated [Power, PF, Appliance] CSV for local backup
            </div>
          </div>
          <button
            type="button"
            disabled={busy !== null}
            onClick={() =>
              void runTask(
                'csv',
                async () => {
                  await downloadCalibrationCsv();
                },
                'Calibration CSV downloaded.'
              )
            }
            className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border-subtle)] px-3 py-1.5 text-xs font-semibold text-[var(--text-primary)] hover:bg-[var(--bg-hover)]"
          >
            <FileSpreadsheet className="h-3.5 w-3.5" />
            Download CSV
          </button>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-4 px-5 py-4">
          <div>
            <div className="text-sm font-medium text-[var(--text-primary)]">
              Export analytics report
            </div>
            <div className="text-xs text-[var(--text-muted)]">
              Regenerate reproducible ML evaluation summary &amp; 300-DPI figures
            </div>
          </div>
          <button
            type="button"
            disabled={busy !== null}
            onClick={() =>
              void runTask(
                'export',
                async () => {
                  await exportEvaluationReport();
                },
                'Evaluation report and 300-DPI figures updated.'
              )
            }
            className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border-subtle)] px-3 py-1.5 text-xs font-semibold text-[var(--text-primary)] hover:bg-[var(--bg-hover)]"
          >
            <Download className="h-3.5 w-3.5" />
            Export report
          </button>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-4 px-5 py-4">
          <div>
            <div className="text-sm font-medium text-[var(--text-primary)]">
              Reset appliance profiles
            </div>
            <div className="text-xs text-[var(--text-muted)]">
              Wipe custom calibrations and restore factory baseline signatures
            </div>
          </div>

          {!confirmRestoreProfiles ? (
            <button
              type="button"
              disabled={busy !== null}
              onClick={() => setConfirmRestoreProfiles(true)}
              className="rounded-lg border border-[var(--border-subtle)] px-3 py-1.5 text-xs font-semibold text-[var(--text-primary)] hover:bg-[var(--bg-hover)]"
            >
              Restore defaults
            </button>
          ) : (
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => {
                  setConfirmRestoreProfiles(false);
                  void runTask(
                    'reset-cal',
                    async () => {
                      await resetCalibrationToBaseline();
                    },
                    'Appliance profiles restored to factory baseline.'
                  );
                }}
                className="rounded-lg bg-red-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-red-700"
              >
                Confirm restore
              </button>
              <button
                type="button"
                onClick={() => setConfirmRestoreProfiles(false)}
                className="rounded-lg border border-[var(--border-subtle)] px-3 py-1.5 text-xs font-medium text-[var(--text-secondary)] hover:bg-[var(--bg-hover)]"
              >
                Cancel
              </button>
            </div>
          )}
        </div>
      </section>
    </div>
  );
}
