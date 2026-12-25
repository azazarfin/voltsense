import { useCallback, useEffect, useState } from 'react';
import { ChevronDown, Plus, Radio, Trash2, Zap } from 'lucide-react';
import {
  addManualSample,
  captureLiveSamples,
  deleteCalibrationAppliance,
  deleteCalibrationSample,
  fetchCalibration,
} from '../lib/api';
import { formatApplianceLabel } from '../lib/format';
import type { AnalyticsPayload, CalibrationSample, LiveTelemetry, ModelMetrics } from '../types';

interface DevicesViewProps {
  liveData: LiveTelemetry | null;
  analytics: AnalyticsPayload | null;
  firebaseMetrics: ModelMetrics | null;
  isAdmin: boolean;
}

export function DevicesView({
  liveData,
  analytics,
  firebaseMetrics,
  isAdmin,
}: DevicesViewProps) {
  const [samples, setSamples] = useState<CalibrationSample[]>([]);
  const [metrics, setMetrics] = useState<ModelMetrics | null>(firebaseMetrics);
  const [apiReady, setApiReady] = useState(true);
  const [busy, setBusy] = useState<string | null>(null);
  const [confirmDeleteApp, setConfirmDeleteApp] = useState<string | null>(null);
  const [notice, setNotice] = useState<{ ok: boolean; text: string } | null>(null);

  const [name, setName] = useState('');
  const [count, setCount] = useState(5);
  const [replaceDefaults, setReplaceDefaults] = useState(true);

  const [manName, setManName] = useState('');
  const [manPower, setManPower] = useState('');
  const [manPf, setManPf] = useState('');

  const load = useCallback(async () => {
    try {
      const res = await fetchCalibration();
      setSamples(res.samples);
      setMetrics(res.metrics);
      setApiReady(true);
    } catch {
      setApiReady(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (!apiReady && firebaseMetrics) setMetrics(firebaseMetrics);
  }, [apiReady, firebaseMetrics]);

  const power = liveData?.power ?? 0;
  const pf = liveData?.pf ?? 0;
  const relayOn = (liveData?.relay_status ?? 0) === 1;
  const canMutate = apiReady && isAdmin;
  const canRecord = canMutate && relayOn && power >= 1.5;

  const nilm = analytics?.module_1_nilm;
  const health = analytics?.module_4_health;
  const baselines = metrics?.baselines || {};
  const baselineEntries = Object.entries(baselines);
  const cmLabels = Array.isArray(metrics?.confusion_matrix?.labels)
    ? metrics.confusion_matrix.labels
    : [];
  const cmMatrix = Array.isArray(metrics?.confusion_matrix?.matrix)
    ? metrics.confusion_matrix.matrix
    : [];
  const liveProbs =
    nilm?.probabilities && typeof nilm.probabilities === 'object'
      ? Object.entries(nilm.probabilities)
      : [];
  const fi = metrics?.random_forest?.feature_importance;
  const isOofEval = String(metrics?.evaluation_mode || '').includes('oof');

  async function handleRecord(e: React.FormEvent) {
    e.preventDefault();
    const clean = name.trim().toUpperCase().slice(0, 15);
    if (!clean) return;
    setBusy('record');
    setNotice(null);
    try {
      const res = await captureLiveSamples({
        appliance: clean,
        samples: count,
        interval_sec: 1.2,
        replace_baseline: replaceDefaults,
      });
      setSamples(res.samples);
      setMetrics(res.metrics);
      setReplaceDefaults(false);
      setName('');
      setNotice({
        ok: true,
        text: `Learned ${formatApplianceLabel(clean)} (${res.captured_count} fresh samples).`,
      });
    } catch (err) {
      setNotice({ ok: false, text: err instanceof Error ? err.message : 'Recording failed.' });
    } finally {
      setBusy(null);
    }
  }

  async function handleManual(e: React.FormEvent) {
    e.preventDefault();
    const clean = manName.trim().toUpperCase().slice(0, 15);
    const p = Number(manPower);
    const f = Number(manPf);
    if (!clean || !Number.isFinite(p) || p <= 0 || !Number.isFinite(f) || f < 0 || f > 1) return;
    setBusy('manual');
    setNotice(null);
    try {
      const res = await addManualSample({
        appliance: clean,
        power: p,
        pf: f,
        replace_baseline: false,
      });
      setSamples(res.samples);
      setMetrics(res.metrics);
      setManPower('');
      setManPf('');
      setNotice({ ok: true, text: `Added ${clean} (${p} W, PF ${f}).` });
    } catch (err) {
      setNotice({ ok: false, text: err instanceof Error ? err.message : 'Could not add sample.' });
    } finally {
      setBusy(null);
    }
  }

  async function removeAppliance(appName: string) {
    setBusy(appName);
    setConfirmDeleteApp(null);
    setNotice(null);
    try {
      const res = await deleteCalibrationAppliance(appName);
      setSamples(res.samples);
      setMetrics(res.metrics);
      setNotice({ ok: true, text: `Removed ${formatApplianceLabel(appName)}.` });
    } catch (err) {
      setNotice({ ok: false, text: err instanceof Error ? err.message : 'Could not remove device.' });
    } finally {
      setBusy(null);
    }
  }

  async function removeSample(id: number) {
    setBusy(`s-${id}`);
    try {
      const res = await deleteCalibrationSample(id);
      setSamples(res.samples);
      setMetrics(res.metrics);
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="space-y-6">
      {/* Live Recognized Load & Appliance Health Strip */}
      <section className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-teal-50 text-teal-700 dark:bg-teal-500/15 dark:text-teal-300">
              <Zap className="h-5 w-5" />
            </div>
            <div>
              <div className="text-xs text-[var(--text-muted)]">Currently detected</div>
              <div className="text-base font-semibold text-[var(--text-primary)]">
                {power >= 1.5 && relayOn
                  ? formatApplianceLabel(nilm?.appliance)
                  : 'No active appliance'}
              </div>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-3 text-xs">
            <div className="font-data text-[var(--text-secondary)]">
              {power.toFixed(1)} W · PF {pf.toFixed(2)}
              {nilm?.derived_features && power >= 1.5 && relayOn && (
                <span className="text-[var(--text-muted)]">
                  {' '}
                  · {(nilm.derived_features.apparent_va ?? 0).toFixed(1)} VA /{' '}
                  {(nilm.derived_features.non_active_var ?? 0).toFixed(1)} VAR
                </span>
              )}
            </div>
            {nilm && power >= 1.5 && relayOn && !nilm.is_unknown && (
              <span className="rounded-full bg-[var(--bg-subtle)] px-2.5 py-1 font-data font-medium text-[var(--text-secondary)]">
                {nilm.session_retained
                  ? 'Session locked'
                  : `${Math.round((nilm.confidence ?? 0) * 100)}% match`}
              </span>
            )}
            {health && power >= 1.5 && relayOn && typeof health.baseline_power_w === 'number' && (
              <span
                className={`rounded-full px-2.5 py-1 font-medium ${
                  health.status === 'HEALTHY'
                    ? 'bg-emerald-50 text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-300'
                    : health.status === 'HIGH_LOAD' || health.status === 'LOW_LOAD'
                      ? 'bg-teal-50 text-teal-700 dark:bg-teal-500/15 dark:text-teal-300'
                      : 'bg-amber-50 text-amber-800 dark:bg-amber-500/15 dark:text-amber-300'
                }`}
              >
                {health.status === 'HEALTHY'
                  ? 'Healthy'
                  : health.status === 'HIGH_LOAD'
                    ? 'Dynamic high load'
                    : health.status === 'LOW_LOAD'
                      ? 'Low-power taper'
                      : `${(health.power_drift_pct ?? 0) > 0 ? '+' : ''}${(health.power_drift_pct ?? 0).toFixed(1)}% drift`}
              </span>
            )}
          </div>
        </div>

        {/* Appliance Health Baseline Comparison */}
        {health && power >= 1.5 && relayOn && typeof health.baseline_power_w === 'number' && (
          <div className="mt-4 grid grid-cols-2 gap-3 border-t border-[var(--border-hairline)] pt-3 text-xs sm:grid-cols-4">
            <div>
              <div className="text-[11px] text-[var(--text-muted)]">Calibrated baseline</div>
              <div className="mt-0.5 font-data font-medium text-[var(--text-primary)]">
                {health.baseline_power_w.toFixed(1)} W · PF {(health.baseline_pf ?? 0).toFixed(2)}
              </div>
            </div>
            <div>
              <div className="text-[11px] text-[var(--text-muted)]">Power drift</div>
              <div className="mt-0.5 font-data font-medium text-[var(--text-primary)]">
                {(health.power_drift_pct ?? 0) >= 0 ? '+' : ''}
                {(health.power_drift_pct ?? 0).toFixed(1)}%
                {typeof health.z_score_power === 'number'
                  ? ` (z=${health.z_score_power.toFixed(1)})`
                  : ''}
              </div>
            </div>
            <div>
              <div className="text-[11px] text-[var(--text-muted)]">PF drift</div>
              <div className="mt-0.5 font-data font-medium text-[var(--text-primary)]">
                {(health.pf_drift_pct ?? 0) >= 0 ? '+' : ''}
                {(health.pf_drift_pct ?? 0).toFixed(1)}%
              </div>
            </div>
            <div>
              <div className="text-[11px] text-[var(--text-muted)]">KNN cross-check</div>
              <div className="mt-0.5 font-data font-medium text-[var(--text-primary)]">
                {nilm?.knn_prediction ? formatApplianceLabel(nilm.knn_prediction) : '--'}
                {nilm?.models_agree ? ' · Agrees' : ''}
              </div>
            </div>
          </div>
        )}
      </section>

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

      {/* Learned Appliances Table */}
      <section className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 sm:p-6">
        <div className="mb-3 flex items-center justify-between">
          <h2 className="text-sm font-semibold text-[var(--text-primary)]">Learned appliances</h2>
          {metrics && (
            <span className="text-xs text-[var(--text-muted)]">
              {metrics.num_classes} device{metrics.num_classes === 1 ? '' : 's'} ·{' '}
              {metrics.total_samples} samples
            </span>
          )}
        </div>

        {metrics && baselineEntries.length > 0 ? (
          <div className="-mx-1 overflow-x-auto px-1">
            <table className="w-full border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-[var(--border-hairline)] text-[var(--text-muted)]">
                  <th className="py-2 pr-2 font-medium">Name</th>
                  <th className="whitespace-nowrap py-2 pl-2.5 text-right font-medium sm:pl-4">
                    <span className="sm:hidden">Power</span>
                    <span className="hidden sm:inline">Calibrated power</span>
                  </th>
                  <th className="whitespace-nowrap py-2 pl-2.5 text-right font-medium sm:pl-4">
                    PF
                  </th>
                  <th className="hidden whitespace-nowrap py-2 pl-4 text-right font-medium sm:table-cell">
                    S / N
                  </th>
                  <th className="whitespace-nowrap py-2 pl-2.5 text-right font-medium sm:pl-4">
                    <span className="sm:hidden">Count</span>
                    <span className="hidden sm:inline">Samples</span>
                  </th>
                  {canMutate && (
                    <th className="w-7 py-2 pl-1.5 text-right font-medium" aria-label="Actions" />
                  )}
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--border-hairline)]">
                {baselineEntries.map(([appName, stat]) => {
                  const formatted = formatApplianceLabel(appName);
                  const minP = stat.min_power_w ?? stat.mean_power_w ?? 0;
                  const maxP = stat.max_power_w ?? stat.mean_power_w ?? 0;
                  const hasSpread = maxP - minP >= 2.0;

                  return (
                    <tr key={appName}>
                      <td className="py-2.5 pr-2 align-middle">
                        <div className="font-medium text-[var(--text-primary)]">{formatted}</div>
                        {formatted.toUpperCase() !== appName && (
                          <div className="mt-0.5 font-data text-[10px] text-[var(--text-muted)]">
                            {appName}
                          </div>
                        )}
                      </td>
                      <td className="whitespace-nowrap py-2.5 pl-2.5 text-right align-middle font-data tabular-nums text-[var(--text-secondary)] sm:pl-4">
                        <div>{(stat.mean_power_w ?? 0).toFixed(1)} W</div>
                        {hasSpread && (
                          <div className="text-[11px] text-[var(--text-muted)]">
                            {minP.toFixed(0)}–{maxP.toFixed(0)} W
                          </div>
                        )}
                      </td>
                      <td className="whitespace-nowrap py-2.5 pl-2.5 text-right align-middle font-data tabular-nums text-[var(--text-secondary)] sm:pl-4">
                        {(stat.mean_pf ?? 0).toFixed(2)}
                      </td>
                      <td className="hidden whitespace-nowrap py-2.5 pl-4 text-right align-middle font-data tabular-nums text-[var(--text-muted)] sm:table-cell">
                        {typeof stat.mean_apparent_va === 'number'
                          ? `${stat.mean_apparent_va.toFixed(0)} VA / ${(stat.mean_non_active_var ?? 0).toFixed(0)} VAR`
                          : '--'}
                      </td>
                      <td className="whitespace-nowrap py-2.5 pl-2.5 text-right align-middle font-data tabular-nums text-[var(--text-muted)] sm:pl-4">
                        {stat.samples}
                      </td>
                      {canMutate && (
                        <td className="whitespace-nowrap py-2.5 pl-1.5 text-right align-middle">
                          {confirmDeleteApp === appName ? (
                            <div className="inline-flex items-center gap-1.5">
                              <button
                                type="button"
                                disabled={busy !== null}
                                onClick={() => void removeAppliance(appName)}
                                className="rounded bg-red-600 px-2 py-0.5 text-[11px] font-semibold text-white hover:bg-red-700"
                              >
                                Remove
                              </button>
                              <button
                                type="button"
                                onClick={() => setConfirmDeleteApp(null)}
                                className="rounded border border-[var(--border-subtle)] px-2 py-0.5 text-[11px] text-[var(--text-secondary)] hover:bg-[var(--bg-hover)]"
                              >
                                Cancel
                              </button>
                            </div>
                          ) : (
                            <button
                              type="button"
                              disabled={busy !== null || baselineEntries.length <= 1}
                              title={
                                baselineEntries.length <= 1
                                  ? 'At least one learned appliance is required'
                                  : `Remove ${formatted}`
                              }
                              onClick={() => setConfirmDeleteApp(appName)}
                              aria-label={`Remove ${formatted}`}
                              className="rounded p-1 text-[var(--text-muted)] transition hover:bg-red-50 hover:text-red-600 disabled:opacity-40 dark:hover:bg-red-500/15 dark:hover:text-red-300"
                            >
                              <Trash2 className="h-3.5 w-3.5" />
                            </button>
                          )}
                        </td>
                      )}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="text-xs text-[var(--text-muted)]">No appliance signatures loaded.</p>
        )}
      </section>

      {/* Learn a New Appliance (Admin Only) */}
      {isAdmin && (
        <form
          onSubmit={handleRecord}
          className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 sm:p-6"
        >
        <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
          <h2 className="whitespace-nowrap text-sm font-semibold text-[var(--text-primary)]">
            Learn an appliance
          </h2>
          <span className="whitespace-nowrap font-data text-xs tabular-nums text-[var(--text-muted)]">
            Live: {power.toFixed(1)} W · PF {pf.toFixed(2)}
          </span>
        </div>

        <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-4">
          <input
            type="text"
            maxLength={15}
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="Appliance name (e.g. Table Fan)"
            className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-sm text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:border-teal-500 sm:col-span-2"
          />

          <div className="relative">
            <select
              value={count}
              onChange={(e) => setCount(Number(e.target.value))}
              aria-label="Number of samples"
              className="w-full appearance-none rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 pr-8 font-data text-sm text-[var(--text-primary)] focus:border-teal-500"
            >
              <option value={3}>3 samples</option>
              <option value={5}>5 samples</option>
              <option value={8}>8 samples</option>
            </select>
            <ChevronDown className="pointer-events-none absolute right-2.5 top-1/2 h-4 w-4 -translate-y-1/2 text-[var(--text-muted)]" />
          </div>

          <button
            type="submit"
            disabled={!canRecord || busy !== null || !name.trim()}
            className="inline-flex min-h-[40px] items-center justify-center gap-2 rounded-lg bg-teal-600 px-4 py-2 text-sm font-semibold text-white transition hover:bg-teal-700 disabled:cursor-not-allowed disabled:bg-[var(--bg-subtle)] disabled:text-[var(--text-muted)] dark:bg-teal-500 dark:text-[#1A1A18] dark:hover:bg-teal-400"
          >
            <Radio className={`h-4 w-4 ${busy === 'record' ? 'animate-pulse' : ''}`} />
            {busy === 'record' ? `Sampling (${count})...` : 'Record live'}
          </button>
        </div>

        {/* Quick-pick existing device chips for adding multi-state samples (e.g. idle + heavy load) */}
        {apiReady && metrics?.is_real_calibrated && baselineEntries.length > 0 && (
          <div className="mt-3 flex flex-wrap items-center gap-1.5 text-xs">
            <span className="text-[var(--text-muted)]">Add state to existing:</span>
            {baselineEntries.map(([appName]) => (
              <button
                key={appName}
                type="button"
                onClick={() => setName(appName)}
                className={`rounded-md border px-2 py-0.5 font-data text-[11px] transition ${
                  name.trim().toUpperCase() === appName
                    ? 'border-teal-600 bg-teal-50 text-teal-800 dark:border-teal-400 dark:bg-teal-500/15 dark:text-teal-300'
                    : 'border-[var(--border-subtle)] bg-[var(--bg-canvas)] text-[var(--text-secondary)] hover:bg-[var(--bg-hover)]'
                }`}
              >
                {appName}
              </button>
            ))}
          </div>
        )}

        {metrics && !metrics.is_real_calibrated && apiReady && (
          <label className="mt-3 flex items-center gap-2 text-xs text-[var(--text-muted)]">
            <input
              type="checkbox"
              checked={replaceDefaults}
              onChange={(e) => setReplaceDefaults(e.target.checked)}
              className="rounded border-[var(--border-subtle)] text-teal-600"
            />
            Clear sample defaults on first recording
          </label>
        )}

        {!apiReady && (
          <p className="mt-3 text-xs text-[var(--text-muted)]">
            Connect to the backend service to record new appliance profiles.
          </p>
        )}
      </form>
      )}

      {/* Progressive Disclosure: Manual Entry & Model Evaluation */}
      <div className="space-y-3">
        {canMutate && (
          <details className="group rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)]">
            <summary className="flex cursor-pointer list-none items-center justify-between px-5 py-4 text-sm font-medium text-[var(--text-secondary)]">
              <span>Add sample manually &amp; manage raw rows ({samples.length})</span>
              <ChevronDown className="h-4 w-4 text-[var(--text-muted)] transition group-open:rotate-180" />
            </summary>
            <div className="space-y-4 border-t border-[var(--border-hairline)] px-5 py-4">
              <form onSubmit={handleManual} className="grid grid-cols-1 gap-2.5 sm:grid-cols-4">
                <input
                  type="text"
                  maxLength={15}
                  value={manName}
                  onChange={(e) => setManName(e.target.value)}
                  placeholder="Name"
                  className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-1.5 text-xs uppercase text-[var(--text-primary)] placeholder:text-[var(--text-muted)]"
                />
                <input
                  type="number"
                  step="0.1"
                  value={manPower}
                  onChange={(e) => setManPower(e.target.value)}
                  placeholder="Power (W)"
                  className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-1.5 font-data text-xs text-[var(--text-primary)] placeholder:text-[var(--text-muted)]"
                />
                <input
                  type="number"
                  step="0.01"
                  min="0"
                  max="1"
                  value={manPf}
                  onChange={(e) => setManPf(e.target.value)}
                  placeholder="PF (0-1)"
                  className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-1.5 font-data text-xs text-[var(--text-primary)] placeholder:text-[var(--text-muted)]"
                />
                <button
                  type="submit"
                  disabled={busy !== null}
                  className="inline-flex items-center justify-center gap-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-subtle)] px-3 py-1.5 text-xs font-semibold text-[var(--text-primary)] hover:bg-[var(--bg-hover)]"
                >
                  <Plus className="h-3.5 w-3.5" />
                  Add
                </button>
              </form>

              <div className="max-h-52 overflow-x-auto overflow-y-auto">
                <table className="w-full border-collapse text-left text-xs">
                  <thead className="sticky top-0 bg-[var(--bg-surface)]">
                    <tr className="border-b border-[var(--border-hairline)] text-[var(--text-muted)]">
                      <th className="py-1.5 pr-3 font-medium">Appliance</th>
                      <th className="whitespace-nowrap py-1.5 pl-3 text-right font-medium">
                        Power
                      </th>
                      <th className="whitespace-nowrap py-1.5 pl-3 text-right font-medium">PF</th>
                      <th className="w-8 py-1.5 pl-2 text-right font-medium" aria-label="Delete" />
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[var(--border-hairline)]">
                    {samples.map((s) => (
                      <tr key={s.id}>
                        <td className="py-1.5 pr-3 font-medium text-[var(--text-primary)]">
                          {s.appliance}
                        </td>
                        <td className="whitespace-nowrap py-1.5 pl-3 text-right font-data tabular-nums text-[var(--text-secondary)]">
                          {s.power.toFixed(1)} W
                        </td>
                        <td className="whitespace-nowrap py-1.5 pl-3 text-right font-data tabular-nums text-[var(--text-secondary)]">
                          {s.pf.toFixed(2)}
                        </td>
                        <td className="whitespace-nowrap py-1.5 pl-2 text-right">
                          <button
                            type="button"
                            onClick={() => void removeSample(s.id)}
                            aria-label={`Delete sample ${s.id}`}
                            className="p-1 text-[var(--text-muted)] hover:text-red-500"
                          >
                            <Trash2 className="h-3 w-3" />
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </details>
        )}

        {metrics && (
          <details className="group rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)]">
            <summary className="flex cursor-pointer list-none items-center justify-between px-5 py-4 text-sm font-medium text-[var(--text-secondary)]">
              <span>Recognition accuracy &amp; model diagnostics</span>
              <ChevronDown className="h-4 w-4 text-[var(--text-muted)] transition group-open:rotate-180" />
            </summary>
            <div className="space-y-4 border-t border-[var(--border-hairline)] px-5 py-4">
              {metrics.status_note && (
                <p className="rounded-lg bg-[var(--bg-subtle)] px-3 py-2 text-xs text-[var(--text-secondary)]">
                  {metrics.status_note}
                </p>
              )}

              <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                <div>
                  <div className="text-[11px] text-[var(--text-muted)]">RF Out-of-Fold CV</div>
                  <div className="mt-0.5 font-data text-base font-semibold text-[var(--text-primary)]">
                    {typeof metrics.random_forest?.cv_accuracy === 'number'
                      ? `${(metrics.random_forest.cv_accuracy * 100).toFixed(1)}%`
                      : '--'}
                  </div>
                </div>
                <div>
                  <div className="text-[11px] text-[var(--text-muted)]">KNN Out-of-Fold CV</div>
                  <div className="mt-0.5 font-data text-base font-semibold text-[var(--text-primary)]">
                    {typeof metrics.knn_benchmark?.cv_accuracy === 'number'
                      ? `${(metrics.knn_benchmark.cv_accuracy * 100).toFixed(1)}%`
                      : '--'}
                  </div>
                </div>
                <div>
                  <div className="text-[11px] text-[var(--text-muted)]">Train (RF / KNN)</div>
                  <div className="mt-0.5 font-data text-base font-semibold text-[var(--text-primary)]">
                    {((metrics.random_forest?.train_accuracy ?? 0) * 100).toFixed(0)}% /{' '}
                    {((metrics.knn_benchmark?.train_accuracy ?? 0) * 100).toFixed(0)}%
                  </div>
                </div>
                <div>
                  <div className="text-[11px] text-[var(--text-muted)]">Weights (P / PF / S / N)</div>
                  <div className="mt-0.5 font-data text-sm font-semibold text-[var(--text-primary)]">
                    {fi
                      ? `${Math.round((fi.power ?? 0) * 100)}/${Math.round((fi.pf ?? 0) * 100)}/${Math.round(
                          (fi.apparent_va ?? 0) * 100
                        )}/${Math.round((fi.non_active_var ?? 0) * 100)}`
                      : '--'}
                  </div>
                </div>
              </div>

              {/* Live Probability Breakdown */}
              {liveProbs.length > 0 && power >= 1.5 && relayOn && (
                <div className="space-y-1.5 rounded-lg border border-[var(--border-hairline)] bg-[var(--bg-subtle)]/70 p-3">
                  <div className="flex items-center justify-between text-[11px] text-[var(--text-muted)]">
                    <span>Live class probabilities</span>
                    {typeof nilm?.ood_distance === 'number' && (
                      <span className="font-data">
                        OOD distance d = {nilm.ood_distance.toFixed(2)}
                      </span>
                    )}
                  </div>
                  {liveProbs.map(([cls, prob]) => (
                    <div key={cls} className="flex items-center gap-2 text-xs">
                      <span className="w-36 truncate font-medium text-[var(--text-primary)]">
                        {formatApplianceLabel(cls)}
                      </span>
                      <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-[var(--bg-canvas)]">
                        <div
                          className="h-full rounded-full bg-teal-600 dark:bg-teal-400"
                          style={{ width: `${Math.round(prob * 100)}%` }}
                        />
                      </div>
                      <span className="w-10 text-right font-data text-[var(--text-secondary)]">
                        {Math.round(prob * 100)}%
                      </span>
                    </div>
                  ))}
                </div>
              )}

              <div>
                <div className="mb-1.5 text-[11px] text-[var(--text-muted)]">
                  Confusion matrix ({isOofEval ? 'Stratified out-of-fold CV' : 'In-sample training'})
                </div>
                <div className="overflow-x-auto">
                  <table className="min-w-[320px] w-full border-collapse text-center text-xs">
                    <thead>
                      <tr>
                        <th className="whitespace-nowrap border border-[var(--border-hairline)] bg-[var(--bg-subtle)] px-2.5 py-2 text-left text-[var(--text-muted)]">
                          Actual \ Pred
                        </th>
                        {cmLabels.map((lbl) => (
                          <th
                            key={lbl}
                            className="whitespace-nowrap border border-[var(--border-hairline)] bg-[var(--bg-subtle)] px-2.5 py-2 font-data text-[11px] text-[var(--text-secondary)]"
                          >
                            {formatApplianceLabel(lbl)}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {cmMatrix.map((row, rIdx) => (
                        <tr key={cmLabels[rIdx] || rIdx}>
                          <th className="whitespace-nowrap border border-[var(--border-hairline)] bg-[var(--bg-subtle)] px-2.5 py-2 text-left font-data text-[11px] text-[var(--text-secondary)]">
                            {formatApplianceLabel(cmLabels[rIdx] || String(rIdx))}
                          </th>
                          {(Array.isArray(row) ? row : []).map((val, cIdx) => (
                            <td
                              key={cIdx}
                              className={`whitespace-nowrap border border-[var(--border-hairline)] px-2.5 py-2 font-data tabular-nums ${
                                rIdx === cIdx && val > 0
                                  ? 'bg-teal-50 font-semibold text-teal-800 dark:bg-teal-500/18 dark:text-teal-300'
                                  : val > 0
                                    ? 'bg-red-50 text-red-700 dark:bg-red-500/15 dark:text-red-300'
                                    : 'text-[var(--text-muted)]/60'
                              }`}
                            >
                              {val}
                            </td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </div>
          </details>
        )}
      </div>
    </div>
  );
}
