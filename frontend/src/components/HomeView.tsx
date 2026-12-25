import { useMemo, useState } from 'react';
import {
  AlertTriangle,
  ArrowUpRight,
  Lock,
  Power,
  ShieldAlert,
  Zap,
} from 'lucide-react';
import {
  Area,
  CartesianGrid,
  ComposedChart,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { sendHardwareControl } from '../lib/api';
import { formatApplianceLabel } from '../lib/format';
import type {
  ActiveTab,
  AnalyticsPayload,
  ControlState,
  HistoryPoint,
  LiveTelemetry,
} from '../types';

interface HomeViewProps {
  liveData: LiveTelemetry | null;
  control: ControlState;
  analytics: AnalyticsPayload | null;
  history: HistoryPoint[];
  sessionTrend: HistoryPoint[];
  isAdmin: boolean;
  relayLocked: boolean;
  onNavigate: (tab: ActiveTab) => void;
}

type ChartWindow = 'live' | '20m' | '1h';

const MAX_POWER_W = 250;

function resolveApplianceName(raw: string | undefined, relayOn: boolean, power: number): string {
  if (!relayOn) return 'Socket off';
  if (power < 1.5) return 'No active load';
  return formatApplianceLabel(raw);
}

export function HomeView({
  liveData,
  control,
  analytics,
  history,
  sessionTrend,
  isAdmin,
  relayLocked,
  onNavigate,
}: HomeViewProps) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [showVoltage, setShowVoltage] = useState(false);
  const [chartWindow, setChartWindow] = useState<ChartWindow>('live');

  const relayOn = liveData ? liveData.relay_status === 1 : (control.relay ?? 1) === 1;
  const demoActive = liveData?.demo_mode === 1 || control.demo_mode === 1;
  const fault = liveData?.fault && liveData.fault !== 'NONE' ? liveData.fault : null;

  const rawVoltage = liveData?.voltage ?? 0;
  const rawCurrent = liveData?.current ?? 0;
  const rawPower = liveData?.power ?? 0;
  const rawPf = liveData?.pf ?? 0;
  const rawFreq = liveData?.frequency ?? 0;
  const saneFrame = rawVoltage <= 350 && rawPower <= 30000 && rawCurrent <= 120;

  const voltage = relayOn && saneFrame ? rawVoltage : 0;
  const current = relayOn && saneFrame ? rawCurrent : 0;
  const power = relayOn && saneFrame ? rawPower : 0;
  const pf = relayOn && saneFrame && rawPf <= 1.05 ? rawPf : 0;
  const energy = liveData?.energy ?? 0;
  const cost = liveData?.estimated_cost_bdt ?? 0;
  const frequency = relayOn && saneFrame && rawFreq <= 70 ? rawFreq : 0;

  const loadPct = Math.min(100, Math.round((power / MAX_POWER_W) * 100));
  const nilm = analytics?.module_1_nilm;
  const bill = analytics?.module_2_bill;
  const anomaly = analytics?.module_3_anomaly;
  const health = analytics?.module_4_health;
  const standby = analytics?.module_6_standby;

  const applianceLabel = resolveApplianceName(
    nilm?.appliance || liveData?.detected_load,
    relayOn,
    power
  );

  const chartData = useMemo(() => {
    if (chartWindow === 'live') {
      return sessionTrend.length >= 2 ? sessionTrend : history.slice(-36);
    }
    if (chartWindow === '20m') {
      return history.slice(-60);
    }
    return history;
  }, [chartWindow, sessionTrend, history]);

  const chartStats = useMemo(() => {
    if (chartData.length === 0) return null;
    const powers = chartData.map((d) => d.power);
    const avg = powers.reduce((a, b) => a + b, 0) / powers.length;
    const peak = Math.max(...powers);
    return { avg, peak };
  }, [chartData]);

  async function togglePower(nextState: 0 | 1) {
    if (!isAdmin || relayLocked) return;
    setBusy(true);
    setError(null);
    try {
      await sendHardwareControl({ relay: nextState });
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to reach device');
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-6">
      {/* Fault Trip Alert Strip — appears only during active protection trip */}
      {fault && (
        <div
          role="alert"
          className="flex flex-col gap-3 rounded-xl border border-red-200 bg-red-50 px-5 py-4 dark:border-red-500/30 dark:bg-red-500/10 sm:flex-row sm:items-center sm:justify-between"
        >
          <div className="flex items-center gap-3">
            <ShieldAlert className="h-5 w-5 shrink-0 text-red-600 dark:text-red-400" />
            <div>
              <p className="text-sm font-semibold text-red-950 dark:text-red-200">
                {fault === 'OVERVOLT' ? 'Over-voltage trip' : 'Overload trip'} ·{' '}
                <span className="font-data">{liveData?.trip_details}</span>
              </p>
              <p className="text-xs text-red-700 dark:text-red-300/90">
                {fault === 'OVERVOLT'
                  ? 'Check line voltage before restoring power.'
                  : 'Unplug the heavy appliance before restoring power.'}
              </p>
            </div>
          </div>
          <button
            type="button"
            disabled={busy || !isAdmin || relayLocked}
            onClick={() => void togglePower(1)}
            className="inline-flex shrink-0 items-center justify-center gap-2 rounded-lg bg-red-600 px-4 py-2 text-sm font-semibold text-white transition hover:bg-red-700 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {relayLocked ? <Lock className="h-4 w-4" /> : <Power className="h-4 w-4" />}
            {relayLocked ? 'Switch locked' : 'Restore power'}
          </button>
        </div>
      )}

      {/* Primary Live Power Surface */}
      <section className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 sm:p-6">
        <div className="flex flex-col gap-5 sm:flex-row sm:items-start sm:justify-between">
          {/* Left: Real-time Wattage & Active Appliance */}
          <div>
            <div className="flex items-center gap-2.5">
              <span className="text-xs font-medium text-[var(--text-muted)]">Live power</span>
              {demoActive && (
                <span className="rounded-full bg-teal-50 px-2 py-0.5 font-data text-[11px] font-semibold text-teal-700 dark:bg-teal-500/15 dark:text-teal-300">
                  60× preview
                </span>
              )}
            </div>

            <div className="mt-1.5 flex items-baseline gap-2">
              <span className="font-data text-5xl font-bold tracking-tight text-[var(--text-primary)]">
                {power.toFixed(1)}
              </span>
              <span className="text-lg font-medium text-[var(--text-muted)]">W</span>
            </div>

            <div className="mt-3 flex flex-wrap items-center gap-2">
              <span
                className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-xs font-medium ${
                  !relayOn
                    ? 'bg-[var(--bg-subtle)] text-[var(--text-secondary)]'
                    : power >= 1.5
                      ? 'bg-teal-50 text-teal-800 dark:bg-teal-500/15 dark:text-teal-300'
                      : 'bg-[var(--bg-subtle)] text-[var(--text-secondary)]'
                }`}
              >
                <Zap className="h-3.5 w-3.5" />
                {applianceLabel}
                {nilm && power >= 1.5 && !nilm.is_unknown && (
                  <span className="font-data text-teal-600 dark:text-teal-400">
                    · {Math.round((nilm.confidence ?? 0) * 100)}%
                  </span>
                )}
              </span>

              {health && power >= 1.5 && health.status !== 'IDLE' && health.status !== 'STANDBY' && (
                <span
                  className={`rounded-full px-2.5 py-1 text-xs font-medium ${
                    health.status === 'HEALTHY'
                      ? 'bg-emerald-50 text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-300'
                      : health.status === 'HIGH_LOAD' || health.status === 'LOW_LOAD'
                        ? 'bg-teal-50 text-teal-700 dark:bg-teal-500/15 dark:text-teal-300'
                        : health.status === 'UNBENCHMARKED'
                          ? 'bg-[var(--bg-subtle)] text-[var(--text-secondary)]'
                          : 'bg-amber-50 text-amber-800 dark:bg-amber-500/15 dark:text-amber-300'
                  }`}
                >
                  {health.status === 'HEALTHY'
                    ? 'Healthy'
                    : health.status === 'HIGH_LOAD'
                      ? 'High load'
                      : health.status === 'LOW_LOAD'
                        ? 'Low-power taper'
                        : health.status === 'UNBENCHMARKED'
                          ? 'Uncalibrated'
                          : 'Check appliance'}
                </span>
              )}
            </div>
          </div>

          {/* Right: Single Master Power Switch */}
          <div className="flex items-center justify-between gap-4 rounded-lg bg-[var(--bg-subtle)] px-4 py-3 sm:flex-col sm:items-end sm:bg-transparent sm:p-0">
            <div className="sm:text-right">
              <div className="text-xs font-medium text-[var(--text-muted)]">Socket power</div>
              <div
                className={`text-sm font-semibold ${
                  fault
                    ? 'text-red-600 dark:text-red-400'
                    : relayOn
                      ? 'text-emerald-700 dark:text-emerald-400'
                      : 'text-[var(--text-secondary)]'
                }`}
              >
                {fault ? 'Tripped' : relayOn ? 'On' : 'Off'}
              </div>
            </div>

            <div className="flex flex-col items-end gap-1">
              <button
                type="button"
                role="switch"
                aria-checked={relayOn && !fault}
                aria-label={relayOn ? 'Turn socket off' : 'Turn socket on'}
                disabled={busy || !isAdmin || relayLocked}
                onClick={() => void togglePower(relayOn && !fault ? 0 : 1)}
                className={`inline-flex min-h-[42px] items-center gap-2 rounded-lg px-4 py-2 text-sm font-semibold transition disabled:cursor-not-allowed disabled:opacity-55 ${
                  relayLocked || !isAdmin
                    ? 'border border-[var(--border-subtle)] bg-[var(--bg-subtle)] text-[var(--text-secondary)]'
                    : relayOn && !fault
                      ? 'bg-slate-900 text-white hover:bg-slate-800 dark:bg-[#F6F4F1] dark:text-[#262624] dark:hover:bg-[#E7E5E0]'
                      : 'bg-teal-600 text-white hover:bg-teal-700 dark:bg-teal-500 dark:text-[#1A1A18] dark:hover:bg-teal-400'
                }`}
              >
                {relayLocked || !isAdmin ? (
                  <Lock className="h-4 w-4" />
                ) : (
                  <Power className="h-4 w-4" />
                )}
                {!isAdmin
                  ? 'Read-only'
                  : relayLocked
                    ? 'Switch locked'
                    : relayOn && !fault
                      ? 'Turn off'
                      : 'Turn on'}
              </button>
              {isAdmin && relayLocked && (
                <button
                  type="button"
                  onClick={() => onNavigate('admin')}
                  className="text-[11px] font-medium text-teal-600 hover:underline dark:text-teal-400"
                >
                  Unlock in Admin →
                </button>
              )}
            </div>
          </div>
        </div>

        {/* Capacity Bar */}
        <div className="mt-5">
          <div className="h-1.5 w-full overflow-hidden rounded-full bg-[var(--bg-subtle)]">
            <div
              className={`h-full rounded-full transition-all duration-200 ${
                loadPct >= 85
                  ? 'bg-red-500'
                  : loadPct >= 65
                    ? 'bg-amber-500'
                    : 'bg-teal-600 dark:bg-teal-400'
              }`}
              style={{ width: `${loadPct}%` }}
            />
          </div>
          <div className="mt-1.5 flex justify-between text-[11px] text-[var(--text-muted)]">
            <span className="font-data">{loadPct}% load</span>
            <span className="font-data">{MAX_POWER_W} W limit</span>
          </div>
        </div>

        {/* Clean Hairline Electrical Readouts */}
        <div className="mt-5 grid grid-cols-2 gap-4 border-t border-[var(--border-hairline)] pt-5 sm:grid-cols-4">
          <div>
            <div className="text-xs text-[var(--text-muted)]">Voltage</div>
            <div className="mt-1 font-data text-xl font-semibold text-[var(--text-primary)]">
              {relayOn ? voltage.toFixed(1) : '0.0'}
              <span className="ml-1 text-xs font-normal text-[var(--text-muted)]">V</span>
            </div>
            <div className="mt-0.5 text-[11px] text-[var(--text-muted)]">
              {!relayOn ? 'Isolated' : frequency > 0 ? `${frequency.toFixed(1)} Hz` : 'No mains'}
            </div>
          </div>

          <div>
            <div className="text-xs text-[var(--text-muted)]">Current</div>
            <div className="mt-1 font-data text-xl font-semibold text-[var(--text-primary)]">
              {current.toFixed(2)}
              <span className="ml-1 text-xs font-normal text-[var(--text-muted)]">A</span>
            </div>
            <div className="mt-0.5 font-data text-[11px] text-[var(--text-muted)]">
              {power >= 1.5 && pf > 0.05 ? `${(power / pf).toFixed(0)} VA apparent` : 'RMS draw'}
            </div>
          </div>

          <div>
            <div className="text-xs text-[var(--text-muted)]">Power factor</div>
            <div className="mt-1 font-data text-xl font-semibold text-[var(--text-primary)]">
              {pf.toFixed(2)}
            </div>
            <div
              className={`mt-0.5 text-[11px] ${
                power >= 15 && pf < 0.75
                  ? 'font-medium text-amber-600 dark:text-amber-400'
                  : 'text-[var(--text-muted)]'
              }`}
            >
              {power < 1.5 ? 'Idle' : pf >= 0.85 ? 'Efficient' : pf >= 0.7 ? 'Fair' : 'Low PF'}
            </div>
          </div>

          <div>
            <div className="text-xs text-[var(--text-muted)]">Metered</div>
            <div className="mt-1 font-data text-xl font-semibold text-[var(--text-primary)]">
              ৳{cost.toFixed(2)}
            </div>
            <div className="mt-0.5 font-data text-[11px] text-[var(--text-muted)]">
              {energy.toFixed(3)} kWh
            </div>
          </div>
        </div>

        {error && <p className="mt-3 text-xs font-medium text-red-600 dark:text-red-400">{error}</p>}
      </section>

      {/* Real-Time & Historical Power Curve */}
      <section className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 sm:p-6">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-sm font-semibold text-[var(--text-primary)]">Power history</h2>
            {chartStats && (
              <p className="mt-0.5 font-data text-[11px] text-[var(--text-muted)]">
                Avg {chartStats.avg.toFixed(1)} W · Peak {chartStats.peak.toFixed(1)} W
              </p>
            )}
          </div>

          <div className="flex items-center gap-2">
            <div
              role="group"
              aria-label="History window"
              className="inline-flex rounded-lg bg-[var(--bg-subtle)] p-0.5 text-xs"
            >
              {(
                [
                  { id: 'live', label: 'Live' },
                  { id: '20m', label: '20m' },
                  { id: '1h', label: '1h' },
                ] as const
              ).map((w) => (
                <button
                  key={w.id}
                  type="button"
                  onClick={() => setChartWindow(w.id)}
                  className={`rounded-md px-2.5 py-1 font-medium transition ${
                    chartWindow === w.id
                      ? 'bg-[var(--bg-surface)] text-[var(--text-primary)] shadow-xs'
                      : 'text-[var(--text-muted)] hover:text-[var(--text-primary)]'
                  }`}
                >
                  {w.label}
                </button>
              ))}
            </div>

            <button
              type="button"
              onClick={() => setShowVoltage((v) => !v)}
              className={`rounded-md border px-2.5 py-1 text-xs font-medium transition ${
                showVoltage
                  ? 'border-slate-900 bg-slate-900 text-white dark:border-[#F6F4F1] dark:bg-[#F6F4F1] dark:text-[#262624]'
                  : 'border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--text-secondary)] hover:bg-[var(--bg-hover)]'
              }`}
            >
              {showVoltage ? 'Hide voltage' : '+ Voltage'}
            </button>
          </div>
        </div>

        {chartData.length === 0 ? (
          <div className="flex h-52 items-center justify-center rounded-lg bg-[var(--bg-subtle)] text-xs text-[var(--text-muted)]">
            Listening for readings...
          </div>
        ) : (
          <div className="h-56 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <ComposedChart data={chartData} margin={{ top: 6, right: 6, left: -16, bottom: 0 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="var(--chart-grid)" vertical={false} />
                <XAxis
                  dataKey="timeLabel"
                  tick={{ fontSize: 11, fill: 'var(--chart-axis)' }}
                  axisLine={false}
                  tickLine={false}
                  minTickGap={28}
                />
                <YAxis
                  yAxisId="power"
                  tick={{ fontSize: 11, fill: 'var(--chart-axis)' }}
                  axisLine={false}
                  tickLine={false}
                  domain={[0, 'auto']}
                  unit="W"
                />
                {showVoltage && (
                  <YAxis
                    yAxisId="voltage"
                    orientation="right"
                    tick={{ fontSize: 11, fill: 'var(--chart-axis)' }}
                    axisLine={false}
                    tickLine={false}
                    domain={[0, 280]}
                    unit="V"
                  />
                )}
                <Tooltip
                  contentStyle={{
                    backgroundColor: 'var(--chart-tooltip-bg)',
                    borderColor: 'var(--chart-tooltip-border)',
                    color: 'var(--chart-tooltip-text)',
                    borderRadius: '8px',
                    fontSize: '12px',
                    boxShadow: '0 6px 18px rgba(0, 0, 0, 0.22)',
                  }}
                  labelFormatter={(label, payload) => {
                    const pt = payload?.[0]?.payload as HistoryPoint | undefined;
                    if (pt?.detected_load && pt.power >= 1.5 && pt.relay_status !== 0) {
                      return `${String(label)} · ${formatApplianceLabel(pt.detected_load)}`;
                    }
                    return String(label);
                  }}
                />
                <Area
                  yAxisId="power"
                  type="monotone"
                  dataKey="power"
                  name="Power (W)"
                  stroke="#14B8A6"
                  strokeWidth={2}
                  fill="#14B8A6"
                  fillOpacity={0.14}
                  isAnimationActive={false}
                />
                {showVoltage && (
                  <Line
                    yAxisId="voltage"
                    type="monotone"
                    dataKey="voltage"
                    name="Voltage (V)"
                    stroke="#A4A3A0"
                    strokeWidth={1.5}
                    dot={false}
                    isAnimationActive={false}
                  />
                )}
              </ComposedChart>
            </ResponsiveContainer>
          </div>
        )}
      </section>

      {/* Quiet Summary Strip */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
        <button
          type="button"
          onClick={() => onNavigate('usage')}
          className="group rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4 text-left transition hover:border-[var(--text-muted)]/50"
        >
          <div className="flex items-center justify-between text-xs text-[var(--text-muted)]">
            <span>Est. monthly bill</span>
            <ArrowUpRight className="h-3.5 w-3.5 text-[var(--text-muted)] transition group-hover:text-[var(--text-primary)]" />
          </div>
          <div className="mt-2 font-data text-2xl font-bold text-[var(--text-primary)]">
            ৳{bill ? (bill.estimated_monthly_bdt ?? 0).toFixed(0) : '0'}
          </div>
          <div className="mt-1 font-data text-xs text-[var(--text-muted)]">
            {bill ? `${(bill.estimated_monthly_kwh ?? 0).toFixed(1)} kWh · BERC LT-A` : 'Calculating'}
          </div>
        </button>

        <button
          type="button"
          onClick={() => onNavigate('usage')}
          className="group rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4 text-left transition hover:border-[var(--text-muted)]/50"
        >
          <div className="flex items-center justify-between text-xs text-[var(--text-muted)]">
            <span>Activity &amp; per-device usage</span>
            <ArrowUpRight className="h-3.5 w-3.5 text-[var(--text-muted)] transition group-hover:text-[var(--text-primary)]" />
          </div>
          <div className="mt-2 flex items-center gap-1.5 text-lg font-semibold">
            {anomaly?.is_anomaly ? (
              <>
                <AlertTriangle className="h-4 w-4 text-amber-500" />
                <span className="text-amber-600 dark:text-amber-300">Unusual spike</span>
              </>
            ) : (
              <span className="text-[var(--text-primary)]">
                {standby?.detected ? 'Standby waste' : 'Normal'}
              </span>
            )}
          </div>
          <div className="mt-1 text-xs text-[var(--text-muted)]">
            {standby?.detected
              ? `${(standby.power_w ?? 0).toFixed(1)} W · ~৳${standby.yearly_waste_bdt ?? 0}/yr`
              : analytics?.device_usage?.top_device
                ? `Top: ${formatApplianceLabel(analytics.device_usage.top_device)} (${analytics.device_usage.top_device_share_pct.toFixed(0)}%)`
                : 'No spikes or waste'}
          </div>
        </button>

        <button
          type="button"
          onClick={() => onNavigate('devices')}
          className="group rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4 text-left transition hover:border-[var(--text-muted)]/50"
        >
          <div className="flex items-center justify-between text-xs text-[var(--text-muted)]">
            <span>Appliance</span>
            <ArrowUpRight className="h-3.5 w-3.5 text-[var(--text-muted)] transition group-hover:text-[var(--text-primary)]" />
          </div>
          <div className="mt-2 truncate text-lg font-semibold text-[var(--text-primary)]">
            {applianceLabel}
          </div>
          <div className="mt-1 text-xs text-[var(--text-muted)]">
            {health?.status === 'HEALTHY'
              ? 'Drawing within baseline'
              : health?.status === 'HIGH_LOAD'
                ? 'Dynamic high-load state'
                : health?.status === 'LOW_LOAD'
                  ? 'Low-power taper state'
                  : health?.status === 'WARNING' || health?.status === 'DEGRADED'
                    ? 'Drift from baseline'
                    : 'Manage learned devices'}
          </div>
        </button>
      </div>
    </div>
  );
}
