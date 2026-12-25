import { useMemo, useState } from 'react';
import {
  AlertTriangle,
  ArrowUpRight,
  CheckCircle2,
  ChevronDown,
  Info,
  ShieldAlert,
} from 'lucide-react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ComposedChart,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import {
  formatApplianceLabel,
  formatDurationMinutes,
  getDeviceColor,
} from '../lib/format';
import type {
  ActiveTab,
  AnalyticsPayload,
  DeviceUsageEntry,
  DeviceUsagePayload,
  HistoryPoint,
  LiveTelemetry,
} from '../types';

interface UsageViewProps {
  analytics: AnalyticsPayload | null;
  liveData: LiveTelemetry | null;
  history: HistoryPoint[];
  onNavigate: (tab: ActiveTab) => void;
}

type DeviceMetricMode = 'energy' | 'runtime' | 'cost';
type HourlyChartMode = 'devices' | 'load';

function buildClientFallbackUsage(
  history: HistoryPoint[],
  liveData: LiveTelemetry | null,
  effectiveRate: number,
  monthlyBdt: number,
  monthlyKwh: number
): DeviceUsagePayload {
  const valid = history.filter((h) => h.voltage > 0 && h.voltage <= 320 && h.power >= 0);
  const active = valid.filter((h) => h.power >= 1.5);
  const voltages = valid.map((v) => v.voltage);

  if (active.length === 0) {
    return {
      has_usage: false,
      window_hours: 0,
      monitored_minutes: Math.round((valid.length * 20) / 60),
      active_minutes: 0,
      duty_cycle_pct: 0,
      total_energy_wh: 0,
      total_energy_kwh: 0,
      total_cost_bdt: 0,
      top_device: null,
      top_device_share_pct: 0,
      devices: [],
      hourly_by_device: [],
      power_quality: {
        min_voltage_v: voltages.length ? Math.min(...voltages) : 0,
        mean_voltage_v: voltages.length
          ? voltages.reduce((a, b) => a + b, 0) / voltages.length
          : 0,
        max_voltage_v: voltages.length ? Math.max(...voltages) : 0,
        std_voltage_v: 0,
        mean_pf: 0,
        apparent_utilization_pct: 0,
      },
    };
  }

  const dtSec = 20;
  const groups = new Map<string, HistoryPoint[]>();
  for (const pt of active) {
    const raw = (pt.detected_load || '').trim().toUpperCase();
    const key =
      !raw ||
      raw === 'UNKNOWN LOAD' ||
      raw === 'NO LOAD' ||
      raw === 'RELAY OFF' ||
      raw === 'ML: WAITING'
        ? 'UNRECOGNIZED'
        : raw;
    const list = groups.get(key) || [];
    list.push(pt);
    groups.set(key, list);
  }

  const totalWh = active.reduce((acc, p) => acc + p.power * (dtSec / 3600), 0);
  const liveApp = (liveData?.detected_load || '').trim().toUpperCase();

  const devices: DeviceUsageEntry[] = Array.from(groups.entries())
    .map(([appName, pts]) => {
      const wh = pts.reduce((acc, p) => acc + p.power * (dtSec / 3600), 0);
      const sec = pts.length * dtSec;
      const share = totalWh > 0 ? (wh / totalWh) * 100 : 0;
      const powers = pts.map((p) => p.power);
      const meanPf = pts.reduce((acc, p) => acc + p.pf, 0) / pts.length;
      return {
        appliance: appName,
        is_unrecognized: appName === 'UNRECOGNIZED',
        is_active_now:
          (liveData?.relay_status ?? 0) === 1 &&
          (liveData?.power ?? 0) >= 1.5 &&
          appName === (liveApp === 'UNKNOWN LOAD' ? 'UNRECOGNIZED' : liveApp),
        energy_wh: Number(wh.toFixed(2)),
        energy_kwh: Number((wh / 1000).toFixed(4)),
        share_pct: Number(share.toFixed(1)),
        active_minutes: Number((sec / 60).toFixed(1)),
        runtime_share_pct: Number(((pts.length / active.length) * 100).toFixed(1)),
        avg_power_w: Number(((wh * 3600) / sec).toFixed(1)),
        min_power_w: Number(Math.min(...powers).toFixed(1)),
        peak_power_w: Number(Math.max(...powers).toFixed(1)),
        avg_pf: Number(meanPf.toFixed(2)),
        estimated_cost_bdt: Number(((wh / 1000) * effectiveRate).toFixed(2)),
        monthly_cost_share_bdt: Number(((share / 100) * monthlyBdt).toFixed(1)),
        monthly_kwh_share: Number(((share / 100) * monthlyKwh).toFixed(2)),
        samples: pts.length,
        last_seen_bdt: pts[pts.length - 1]?.timeLabel?.slice(0, 5) || '--',
      };
    })
    .sort((a, b) => b.energy_wh - a.energy_wh);

  const meanPfAll = active.reduce((acc, p) => acc + p.pf, 0) / active.length;

  return {
    has_usage: devices.length > 0,
    window_hours: Number(((valid.length * dtSec) / 3600).toFixed(1)),
    monitored_minutes: Number(((valid.length * dtSec) / 60).toFixed(1)),
    active_minutes: Number(((active.length * dtSec) / 60).toFixed(1)),
    duty_cycle_pct: valid.length > 0 ? Number(((active.length / valid.length) * 100).toFixed(1)) : 0,
    total_energy_wh: Number(totalWh.toFixed(2)),
    total_energy_kwh: Number((totalWh / 1000).toFixed(4)),
    total_cost_bdt: Number(((totalWh / 1000) * effectiveRate).toFixed(2)),
    top_device: devices[0]?.appliance || null,
    top_device_share_pct: devices[0]?.share_pct || 0,
    devices,
    hourly_by_device: [],
    power_quality: {
      min_voltage_v: voltages.length ? Number(Math.min(...voltages).toFixed(1)) : 0,
      mean_voltage_v: voltages.length
        ? Number((voltages.reduce((a, b) => a + b, 0) / voltages.length).toFixed(1))
        : 0,
      max_voltage_v: voltages.length ? Number(Math.max(...voltages).toFixed(1)) : 0,
      std_voltage_v: 0,
      mean_pf: Number(meanPfAll.toFixed(2)),
      apparent_utilization_pct: Number((meanPfAll * 100).toFixed(1)),
    },
  };
}

export function UsageView({ analytics, liveData, history, onNavigate }: UsageViewProps) {
  const [deviceMetric, setDeviceMetric] = useState<DeviceMetricMode>('energy');
  const [hourlyMode, setHourlyMode] = useState<HourlyChartMode>('devices');

  const bill = analytics?.module_2_bill;
  const anomaly = analytics?.module_3_anomaly;
  const peak = analytics?.module_5_peak_hours;
  const standby = analytics?.module_6_standby;
  const hygiene = analytics?.data_hygiene;

  const deviceUsage = useMemo<DeviceUsagePayload>(() => {
    if (analytics?.device_usage) {
      return analytics.device_usage;
    }
    return buildClientFallbackUsage(
      history,
      liveData,
      bill?.effective_rate_bdt ?? 5.26,
      bill?.estimated_monthly_bdt ?? 0,
      bill?.estimated_monthly_kwh ?? 0
    );
  }, [analytics?.device_usage, history, liveData, bill]);

  // Firebase RTDB strips empty arrays ([] -> undefined), so normalize every array safely
  const devices = useMemo(
    () => (Array.isArray(deviceUsage?.devices) ? deviceUsage.devices : []),
    [deviceUsage]
  );
  const hourlyByDevice = useMemo(
    () => (Array.isArray(deviceUsage?.hourly_by_device) ? deviceUsage.hourly_by_device : []),
    [deviceUsage]
  );
  const slabBreakdown = Array.isArray(bill?.slab_breakdown) ? bill.slab_breakdown : [];
  const hourlyProfile = Array.isArray(peak?.hourly_profile) ? peak.hourly_profile : [];
  const recs = Array.isArray(analytics?.module_7_recommendations)
    ? analytics.module_7_recommendations
    : [];

  const deviceColorMap = useMemo(() => {
    const map: Record<string, string> = {};
    devices.forEach((dev, idx) => {
      map[dev.appliance] = getDeviceColor(dev.appliance, idx);
    });
    return map;
  }, [devices]);

  const deviceBarData = useMemo(
    () =>
      devices.map((dev, idx) => ({
        appliance: dev.appliance,
        displayName: formatApplianceLabel(dev.appliance),
        energy_wh: dev.energy_wh ?? 0,
        active_minutes: dev.active_minutes ?? 0,
        monthly_cost_share_bdt: dev.monthly_cost_share_bdt ?? 0,
        share_pct: dev.share_pct ?? 0,
        avg_power_w: dev.avg_power_w ?? 0,
        peak_power_w: dev.peak_power_w ?? 0,
        color: getDeviceColor(dev.appliance, idx),
      })),
    [devices]
  );

  const stackedHourlyData = useMemo(
    () =>
      hourlyByDevice.map((row) => {
        const byDev = row.by_device_wh && typeof row.by_device_wh === 'object' ? row.by_device_wh : {};
        const entry: Record<string, number | string | boolean> = {
          hour: row.hour,
          label: row.label,
          total_wh: row.total_wh ?? 0,
          avg_power_w: row.avg_power_w ?? 0,
          max_power_w: row.max_power_w ?? 0,
          is_grid_peak: Boolean(row.is_grid_peak),
        };
        for (const dev of devices) {
          entry[dev.appliance] = Number(byDev[dev.appliance] ?? 0);
        }
        return entry;
      }),
    [hourlyByDevice, devices]
  );

  if (!analytics) {
    return (
      <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-6 text-sm text-[var(--text-muted)]">
        Analytics will appear here once the background service syncs.
      </div>
    );
  }

  const pq = deviceUsage?.power_quality;
  const meteredKwh = liveData?.energy ?? analytics.live_energy_kwh ?? 0;
  const meteredCost = liveData?.estimated_cost_bdt ?? deviceUsage.total_cost_bdt ?? 0;
  const activeSlabBadge = (bill?.active_slab || 'Step 1').split(' (')[0];
  const topDevice = devices[0] ?? null;

  // Safe voltage band gauge (185 V brownout floor to 265 V trip ceiling)
  const vMin = pq?.min_voltage_v ?? 0;
  const vMean = pq?.mean_voltage_v ?? 0;
  const vMax = pq?.max_voltage_v ?? 0;
  const bandLeftPct = vMin > 0 ? Math.max(0, Math.min(100, ((vMin - 185) / (265 - 185)) * 100)) : 0;
  const bandRightPct = vMax > 0 ? Math.max(bandLeftPct + 2, Math.min(100, ((vMax - 185) / (265 - 185)) * 100)) : 0;
  const meanMarkerPct = vMean > 0 ? Math.max(0, Math.min(100, ((vMean - 185) / (265 - 185)) * 100)) : 0;

  const canShowStackedHourly = stackedHourlyData.length > 0 && devices.length > 0;
  const effectiveHourlyMode: HourlyChartMode =
    hourlyMode === 'devices' && canShowStackedHourly ? 'devices' : 'load';

  return (
    <div className="space-y-6">
      {/* Row 1: At-a-Glance Usage & Power Quality Summary Strip */}
      <section className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5">
        <div className="grid grid-cols-2 gap-4 sm:grid-cols-4 sm:divide-x sm:divide-[var(--border-hairline)]">
          <div className="sm:pr-4">
            <div className="text-xs text-[var(--text-muted)]">Metered energy</div>
            <div className="mt-1 font-data text-2xl font-bold text-[var(--text-primary)]">
              {meteredKwh.toFixed(3)}
              <span className="ml-1 text-xs font-normal text-[var(--text-muted)]">kWh</span>
            </div>
            <div className="mt-0.5 font-data text-[11px] text-[var(--text-muted)]">
              ৳{meteredCost.toFixed(2)} total · {(deviceUsage.total_energy_wh ?? 0).toFixed(0)} Wh logged
            </div>
          </div>

          <div className="sm:px-4">
            <div className="text-xs text-[var(--text-muted)]">Projected 30-day bill</div>
            <div className="mt-1 font-data text-2xl font-bold text-[var(--text-primary)]">
              ৳{(bill?.estimated_monthly_bdt ?? 0).toFixed(0)}
              <span className="ml-1 text-xs font-normal text-[var(--text-muted)]">/mo</span>
            </div>
            <div className="mt-0.5 font-data text-[11px] text-[var(--text-muted)]">
              {(bill?.estimated_monthly_kwh ?? 0).toFixed(1)} kWh · {activeSlabBadge}
            </div>
          </div>

          <div className="border-t border-[var(--border-hairline)] pt-3 sm:border-t-0 sm:px-4 sm:pt-0">
            <div className="text-xs text-[var(--text-muted)]">Top consumer</div>
            <div className="mt-1 truncate text-lg font-semibold text-[var(--text-primary)]">
              {topDevice ? formatApplianceLabel(topDevice.appliance) : 'No active history'}
            </div>
            <div className="mt-1 font-data text-[11px] text-[var(--text-muted)]">
              {topDevice
                ? `${topDevice.share_pct.toFixed(1)}% share · ${formatDurationMinutes(topDevice.active_minutes)}`
                : 'Awaiting active load logs'}
            </div>
          </div>

          <div className="border-t border-[var(--border-hairline)] pt-3 sm:border-t-0 sm:pl-4 sm:pt-0">
            <div className="text-xs text-[var(--text-muted)]">Mains &amp; PF quality</div>
            <div className="mt-1 font-data text-2xl font-bold text-[var(--text-primary)]">
              {vMean > 0 ? vMean.toFixed(1) : '--'}
              <span className="ml-1 text-xs font-normal text-[var(--text-muted)]">V</span>
            </div>
            <div className="mt-0.5 font-data text-[11px] text-[var(--text-muted)]">
              PF {(pq?.mean_pf ?? 0).toFixed(2)} mean · {(deviceUsage.duty_cycle_pct ?? 0).toFixed(0)}% duty
            </div>
          </div>
        </div>
      </section>

      {/* Row 2: Per-Device Usage Breakdown (Charts + Detailed Attribution Table) */}
      <section className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 sm:p-6">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
          <div>
            <h2 className="text-sm font-semibold text-[var(--text-primary)]">
              Usage by appliance
            </h2>
            <p className="mt-0.5 text-xs text-[var(--text-muted)]">
              {devices.length > 0
                ? `Disaggregated across ${(deviceUsage.window_hours ?? 0).toFixed(1)}h observation window · ${formatDurationMinutes(
                    deviceUsage.active_minutes
                  )} active load (${(deviceUsage.total_energy_wh ?? 0).toFixed(1)} Wh)`
                : 'Appliance energy breakdown builds automatically as recognized devices run.'}
            </p>
          </div>

          {devices.length > 0 && (
            <div
              role="group"
              aria-label="Per-device chart metric"
              className="inline-flex self-start rounded-lg bg-[var(--bg-subtle)] p-0.5 text-xs"
            >
              {(
                [
                  { id: 'energy', label: 'Energy (Wh)' },
                  { id: 'runtime', label: 'Runtime' },
                  { id: 'cost', label: 'Est. ৳/mo' },
                ] as const
              ).map((opt) => (
                <button
                  key={opt.id}
                  type="button"
                  onClick={() => setDeviceMetric(opt.id)}
                  className={`rounded-md px-2.5 py-1 font-medium transition ${
                    deviceMetric === opt.id
                      ? 'bg-[var(--bg-surface)] text-[var(--text-primary)] shadow-xs'
                      : 'text-[var(--text-muted)] hover:text-[var(--text-primary)]'
                  }`}
                >
                  {opt.label}
                </button>
              ))}
            </div>
          )}
        </div>

        {devices.length === 0 ? (
          <div className="mt-4 flex flex-col items-center justify-center gap-2 rounded-lg bg-[var(--bg-subtle)] px-4 py-10 text-center">
            <p className="text-xs text-[var(--text-secondary)]">
              No active appliance consumption logged yet.
            </p>
            <button
              type="button"
              onClick={() => onNavigate('devices')}
              className="inline-flex items-center gap-1 text-xs font-medium text-teal-600 hover:underline dark:text-teal-400"
            >
              Manage learned appliances
              <ArrowUpRight className="h-3.5 w-3.5" />
            </button>
          </div>
        ) : (
          <>
            {/* Proportional Multi-Appliance Share Bar */}
            <div className="mt-4">
              <div
                className="flex h-2.5 w-full gap-0.5 overflow-hidden rounded-full bg-[var(--bg-subtle)]"
                aria-label="Appliance energy share distribution"
              >
                {devices.map((dev, idx) => (
                  <div
                    key={dev.appliance}
                    title={`${formatApplianceLabel(dev.appliance)}: ${dev.share_pct.toFixed(1)}% (${dev.energy_wh.toFixed(1)} Wh)`}
                    style={{
                      width: `${Math.max(dev.share_pct, 1.5)}%`,
                      backgroundColor: getDeviceColor(dev.appliance, idx),
                    }}
                    className="h-full first:rounded-l-full last:rounded-r-full transition-all duration-200"
                  />
                ))}
              </div>

              <div className="mt-2.5 flex flex-wrap items-center gap-x-4 gap-y-1.5 text-xs">
                {devices.map((dev, idx) => (
                  <div key={dev.appliance} className="inline-flex items-center gap-1.5">
                    <span
                      className="h-2.5 w-2.5 shrink-0 rounded-full"
                      style={{ backgroundColor: getDeviceColor(dev.appliance, idx) }}
                    />
                    <span className="font-medium text-[var(--text-primary)]">
                      {formatApplianceLabel(dev.appliance)}
                    </span>
                    <span className="font-data text-[var(--text-muted)]">
                      {dev.share_pct.toFixed(1)}%
                    </span>
                  </div>
                ))}
              </div>
            </div>

            {/* Split: Horizontal Comparison Chart + Rich Per-Device Table */}
            <div className="mt-5 grid grid-cols-1 gap-6 border-t border-[var(--border-hairline)] pt-5 lg:grid-cols-12">
              {/* Left: Horizontal Per-Device Bar Chart */}
              <div className="lg:col-span-5">
                <div className="mb-2 flex items-center justify-between text-xs text-[var(--text-muted)]">
                  <span>
                    {deviceMetric === 'energy'
                      ? 'Measured energy (Wh)'
                      : deviceMetric === 'runtime'
                        ? 'Active runtime (min)'
                        : 'Projected monthly bill share (৳)'}
                  </span>
                  <span className="font-data">
                    {devices.length} {devices.length === 1 ? 'device' : 'devices'}
                  </span>
                </div>

                <div
                  className="w-full"
                  style={{ height: `${Math.max(156, deviceBarData.length * 48 + 24)}px` }}
                >
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart
                      data={deviceBarData}
                      layout="vertical"
                      margin={{ top: 4, right: 26, left: 4, bottom: 4 }}
                      barCategoryGap={12}
                    >
                      <CartesianGrid
                        strokeDasharray="3 3"
                        stroke="var(--chart-grid)"
                        horizontal={false}
                      />
                      <XAxis
                        type="number"
                        tick={{ fontSize: 11, fill: 'var(--chart-axis)' }}
                        axisLine={false}
                        tickLine={false}
                        unit={
                          deviceMetric === 'energy'
                            ? ' Wh'
                            : deviceMetric === 'runtime'
                              ? 'm'
                              : ''
                        }
                      />
                      <YAxis
                        type="category"
                        dataKey="displayName"
                        width={116}
                        tick={{ fontSize: 11, fill: 'var(--text-secondary)' }}
                        axisLine={false}
                        tickLine={false}
                      />
                      <Tooltip
                        cursor={{ fill: 'var(--bg-subtle)', opacity: 0.45 }}
                        contentStyle={{
                          backgroundColor: 'var(--chart-tooltip-bg)',
                          borderColor: 'var(--chart-tooltip-border)',
                          color: 'var(--chart-tooltip-text)',
                          borderRadius: '8px',
                          fontSize: '12px',
                        }}
                        formatter={(val: unknown) => {
                          const num = Number(val ?? 0);
                          if (deviceMetric === 'energy') return [`${num.toFixed(1)} Wh`, 'Energy'];
                          if (deviceMetric === 'runtime')
                            return [formatDurationMinutes(num), 'Active time'];
                          return [`৳${num.toFixed(1)}/mo`, 'Bill share'];
                        }}
                      />
                      <Bar
                        dataKey={
                          deviceMetric === 'energy'
                            ? 'energy_wh'
                            : deviceMetric === 'runtime'
                              ? 'active_minutes'
                              : 'monthly_cost_share_bdt'
                        }
                        radius={[0, 5, 5, 0]}
                        maxBarSize={26}
                        isAnimationActive={false}
                      >
                        {deviceBarData.map((entry) => (
                          <Cell key={entry.appliance} fill={entry.color} />
                        ))}
                      </Bar>
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </div>

              {/* Right: Detailed Per-Device Breakdown Table */}
              <div className="-mx-1 overflow-x-auto px-1 lg:col-span-7">
                <table className="w-full border-collapse text-left text-xs">
                  <thead>
                    <tr className="border-b border-[var(--border-hairline)] text-[var(--text-muted)]">
                      <th className="pb-2 pr-3 font-medium">Appliance</th>
                      <th className="whitespace-nowrap pb-2 pl-3.5 text-right font-medium sm:pl-4">
                        Energy
                      </th>
                      <th className="hidden whitespace-nowrap pb-2 pl-4 text-right font-medium sm:table-cell">
                        Runtime
                      </th>
                      <th className="hidden whitespace-nowrap pb-2 pl-4 text-right font-medium sm:table-cell">
                        Avg / Peak
                      </th>
                      <th className="whitespace-nowrap pb-2 pl-3.5 text-right font-medium sm:pl-4">
                        Est. cost
                      </th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[var(--border-hairline)]">
                    {devices.map((dev, idx) => (
                      <tr key={dev.appliance}>
                        <td className="py-3 pr-3 align-top">
                          <div className="flex items-start gap-2">
                            <span
                              className="mt-1.5 h-2.5 w-2.5 shrink-0 rounded-full"
                              style={{ backgroundColor: getDeviceColor(dev.appliance, idx) }}
                            />
                            <div className="min-w-0">
                              <div className="flex flex-wrap items-center gap-x-1.5 gap-y-0.5">
                                <span className="font-medium text-[var(--text-primary)]">
                                  {formatApplianceLabel(dev.appliance)}
                                </span>
                                {dev.is_active_now && (
                                  <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2 py-0.5 text-[10px] font-semibold text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-300">
                                    <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />
                                    Live
                                  </span>
                                )}
                                {dev.is_unrecognized && (
                                  <button
                                    type="button"
                                    onClick={() => onNavigate('devices')}
                                    className="whitespace-nowrap text-[11px] font-medium text-teal-600 hover:underline dark:text-teal-400"
                                  >
                                    Learn →
                                  </button>
                                )}
                              </div>
                              <div className="mt-0.5 flex flex-wrap items-center gap-x-1.5 gap-y-0.5 font-data text-[11px] text-[var(--text-muted)]">
                                <span className="whitespace-nowrap sm:hidden">
                                  {formatDurationMinutes(dev.active_minutes)} ·
                                </span>
                                <span className="whitespace-nowrap">
                                  PF {(dev.avg_pf ?? 0).toFixed(2)} ·
                                </span>
                                <span className="whitespace-nowrap">
                                  seen {dev.last_seen_bdt}
                                </span>
                              </div>
                            </div>
                          </div>
                        </td>

                        <td className="whitespace-nowrap py-3 pl-3.5 text-right align-top font-data tabular-nums sm:pl-4">
                          <div className="font-medium text-[var(--text-primary)]">
                            {dev.energy_wh >= 1000
                              ? `${dev.energy_kwh.toFixed(2)} kWh`
                              : `${dev.energy_wh.toFixed(1)} Wh`}
                          </div>
                          <div className="mt-0.5 text-[11px] text-[var(--text-muted)]">
                            {dev.share_pct.toFixed(1)}%
                          </div>
                        </td>

                        <td className="hidden whitespace-nowrap py-3 pl-4 text-right align-top font-data tabular-nums sm:table-cell">
                          <div className="text-[var(--text-secondary)]">
                            {formatDurationMinutes(dev.active_minutes)}
                          </div>
                          <div className="mt-0.5 text-[11px] text-[var(--text-muted)]">
                            {dev.samples} logs
                          </div>
                        </td>

                        <td className="hidden whitespace-nowrap py-3 pl-4 text-right align-top font-data tabular-nums sm:table-cell">
                          <div className="text-[var(--text-secondary)]">
                            {dev.avg_power_w.toFixed(1)} W
                          </div>
                          <div className="mt-0.5 text-[11px] text-[var(--text-muted)]">
                            peak {dev.peak_power_w.toFixed(0)} W
                          </div>
                        </td>

                        <td className="whitespace-nowrap py-3 pl-3.5 text-right align-top font-data tabular-nums sm:pl-4">
                          <div className="font-medium text-[var(--text-primary)]">
                            ৳{dev.monthly_cost_share_bdt.toFixed(0)}
                            <span className="text-[10px] font-normal text-[var(--text-muted)]">
                              /mo
                            </span>
                          </div>
                          <div className="mt-0.5 text-[11px] text-[var(--text-muted)]">
                            ৳{dev.estimated_cost_bdt.toFixed(2)}
                            <span className="hidden sm:inline"> logged</span>
                            <span className="sm:hidden"> used</span>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </>
        )}
      </section>

      {/* Row 3: Hourly Consumption & Demand + BERC Progressive Bill Split */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
        {/* Left: Hourly Consumption (Stacked by Appliance OR Avg/Peak Load) */}
        <section className="flex flex-col justify-between rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 sm:p-6">
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div>
              <h2 className="text-sm font-semibold text-[var(--text-primary)]">
                Hourly consumption &amp; peak hours
              </h2>
              <p className="mt-0.5 text-xs text-[var(--text-muted)]">
                {effectiveHourlyMode === 'devices'
                  ? 'Energy (Wh) per hour stacked by appliance (BDT, UTC+6)'
                  : 'Average & peak load by hour · Teal = grid peak (5–11 PM)'}
              </p>
            </div>

            {canShowStackedHourly && (
              <div
                role="group"
                aria-label="Hourly chart mode"
                className="inline-flex rounded-lg bg-[var(--bg-subtle)] p-0.5 text-xs"
              >
                <button
                  type="button"
                  onClick={() => setHourlyMode('devices')}
                  className={`rounded-md px-2.5 py-1 font-medium transition ${
                    effectiveHourlyMode === 'devices'
                      ? 'bg-[var(--bg-surface)] text-[var(--text-primary)] shadow-xs'
                      : 'text-[var(--text-muted)] hover:text-[var(--text-primary)]'
                  }`}
                >
                  By device
                </button>
                <button
                  type="button"
                  onClick={() => setHourlyMode('load')}
                  className={`rounded-md px-2.5 py-1 font-medium transition ${
                    effectiveHourlyMode === 'load'
                      ? 'bg-[var(--bg-surface)] text-[var(--text-primary)] shadow-xs'
                      : 'text-[var(--text-muted)] hover:text-[var(--text-primary)]'
                  }`}
                >
                  Avg / Peak W
                </button>
              </div>
            )}
          </div>

          {hourlyProfile.length === 0 ? (
            <div className="mt-4 flex h-60 items-center justify-center rounded-lg bg-[var(--bg-subtle)] text-xs text-[var(--text-muted)]">
              Hourly pattern builds as usage logs accumulate.
            </div>
          ) : effectiveHourlyMode === 'devices' ? (
            <div className="mt-4 h-60 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart
                  data={stackedHourlyData}
                  margin={{ top: 8, right: 6, left: -14, bottom: 0 }}
                >
                  <CartesianGrid
                    strokeDasharray="3 3"
                    stroke="var(--chart-grid)"
                    vertical={false}
                  />
                  <XAxis
                    dataKey="label"
                    tick={{ fontSize: 11, fill: 'var(--chart-axis)' }}
                    axisLine={false}
                    tickLine={false}
                  />
                  <YAxis
                    tick={{ fontSize: 11, fill: 'var(--chart-axis)' }}
                    axisLine={false}
                    tickLine={false}
                    unit="Wh"
                  />
                  <Tooltip
                    cursor={{ fill: 'var(--bg-subtle)', opacity: 0.45 }}
                    contentStyle={{
                      backgroundColor: 'var(--chart-tooltip-bg)',
                      borderColor: 'var(--chart-tooltip-border)',
                      color: 'var(--chart-tooltip-text)',
                      borderRadius: '8px',
                      fontSize: '12px',
                    }}
                    formatter={(val: unknown, key: unknown) => [
                      `${Number(val ?? 0).toFixed(2)} Wh`,
                      formatApplianceLabel(String(key ?? '')),
                    ]}
                  />
                  {devices.map((dev, idx) => (
                    <Bar
                      key={dev.appliance}
                      dataKey={dev.appliance}
                      stackId="wh"
                      fill={deviceColorMap[dev.appliance] || getDeviceColor(dev.appliance, idx)}
                      radius={idx === devices.length - 1 ? [4, 4, 0, 0] : [0, 0, 0, 0]}
                      maxBarSize={34}
                      isAnimationActive={false}
                    />
                  ))}
                </BarChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <div className="mt-4 h-60 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <ComposedChart
                  data={hourlyProfile}
                  margin={{ top: 8, right: 6, left: -16, bottom: 0 }}
                >
                  <CartesianGrid
                    strokeDasharray="3 3"
                    stroke="var(--chart-grid)"
                    vertical={false}
                  />
                  <XAxis
                    dataKey="label"
                    tick={{ fontSize: 11, fill: 'var(--chart-axis)' }}
                    axisLine={false}
                    tickLine={false}
                  />
                  <YAxis
                    tick={{ fontSize: 11, fill: 'var(--chart-axis)' }}
                    axisLine={false}
                    tickLine={false}
                    unit="W"
                  />
                  <Tooltip
                    cursor={{ fill: 'var(--bg-subtle)', opacity: 0.45 }}
                    contentStyle={{
                      backgroundColor: 'var(--chart-tooltip-bg)',
                      borderColor: 'var(--chart-tooltip-border)',
                      color: 'var(--chart-tooltip-text)',
                      borderRadius: '8px',
                      fontSize: '12px',
                    }}
                  />
                  <Bar
                    dataKey="avg_power_w"
                    name="Avg power (W)"
                    radius={[4, 4, 0, 0]}
                    maxBarSize={34}
                    isAnimationActive={false}
                  >
                    {hourlyProfile.map((entry) => (
                      <Cell
                        key={entry.hour}
                        fill={entry.is_grid_peak ? '#14B8A6' : 'var(--chart-bar-muted)'}
                      />
                    ))}
                  </Bar>
                  <Line
                    type="monotone"
                    dataKey="max_power_w"
                    name="Peak burst (W)"
                    stroke="#F59E0B"
                    strokeWidth={1.75}
                    dot={{ r: 2.5, fill: '#F59E0B' }}
                    isAnimationActive={false}
                  />
                </ComposedChart>
              </ResponsiveContainer>
            </div>
          )}

          <div className="mt-4 grid grid-cols-2 gap-2 border-t border-[var(--border-hairline)] pt-3 text-xs sm:grid-cols-3">
            <div className="col-span-2 sm:col-span-1">
              <div className="text-[11px] text-[var(--text-muted)]">Peak window</div>
              <div className="font-data font-semibold text-[var(--text-primary)]">
                {peak?.has_history && peak.peak_window ? peak.peak_window : '--'}
              </div>
            </div>
            <div>
              <div className="text-[11px] text-[var(--text-muted)]">Grid peak (5–11 PM)</div>
              <div className="font-data font-semibold text-[var(--text-primary)]">
                {(peak?.grid_peak_share_pct ?? 0).toFixed(0)}% share
              </div>
            </div>
            <div className="text-right">
              <div className="text-[11px] text-[var(--text-muted)]">Max / Peak vs Off</div>
              <div className="font-data font-semibold text-[var(--text-primary)]">
                {(peak?.max_recorded_power_w ?? 0).toFixed(0)}W ·{' '}
                {(peak?.grid_peak_avg_power_w ?? 0).toFixed(0)}/
                {(peak?.off_peak_avg_power_w ?? 0).toFixed(0)}W
              </div>
            </div>
          </div>
        </section>

        {/* Right: Monthly Bill Projection (BERC LT-A) */}
        <section className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 sm:p-6">
          <div className="flex items-start justify-between gap-2">
            <div>
              <h2 className="text-sm font-semibold text-[var(--text-primary)]">
                Estimated monthly bill
              </h2>
              <p className="mt-0.5 text-xs text-[var(--text-muted)]">
                {bill?.tariff_authority || 'BERC residential LT-A tariff (June 2026)'}
              </p>
            </div>
            <span className="rounded-full bg-[var(--bg-subtle)] px-2.5 py-1 text-[11px] font-medium text-[var(--text-secondary)]">
              {activeSlabBadge}
            </span>
          </div>

          <div className="mt-4 flex flex-wrap items-baseline gap-x-6 gap-y-2 border-b border-[var(--border-hairline)] pb-4">
            <div>
              <span className="font-data text-3xl font-bold text-[var(--text-primary)]">
                ৳{(bill?.estimated_monthly_bdt ?? 0).toFixed(0)}
              </span>
              <span className="ml-1 text-xs text-[var(--text-muted)]">/ month</span>
            </div>
            <div className="flex flex-wrap gap-x-3 gap-y-1 font-data text-xs text-[var(--text-muted)]">
              <span>{(bill?.estimated_daily_kwh ?? 0).toFixed(2)} kWh/day</span>
              <span>·</span>
              <span>৳{(bill?.effective_rate_bdt ?? 0).toFixed(2)}/kWh avg</span>
              <span>·</span>
              <span>{(bill?.avg_power_w ?? 0).toFixed(1)} W mean</span>
            </div>
          </div>

          <div className="-mx-1 mt-3 overflow-x-auto px-1">
            <table className="w-full border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-[var(--border-hairline)] text-[var(--text-muted)]">
                  <th className="py-1.5 pr-2 font-medium">Tier</th>
                  <th className="whitespace-nowrap py-1.5 pl-2 text-right font-medium sm:pl-3">
                    Rate
                  </th>
                  <th className="whitespace-nowrap py-1.5 pl-2 text-right font-medium sm:pl-3">
                    kWh
                  </th>
                  <th className="whitespace-nowrap py-1.5 pl-2 text-right font-medium sm:pl-3">
                    Amount
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--border-hairline)]">
                {slabBreakdown.map((row) => {
                  const activeRow = (row.units_kwh ?? 0) > 0;
                  return (
                    <tr
                      key={row.slab}
                      className={
                        activeRow
                          ? 'font-medium text-[var(--text-primary)]'
                          : 'text-[var(--text-muted)]'
                      }
                    >
                      <td className="py-2 pr-2 align-middle">
                        <span className="inline-flex items-center gap-1.5">
                          {activeRow && (
                            <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-teal-500" />
                          )}
                          <span>{row.slab}</span>
                        </span>
                      </td>
                      <td className="whitespace-nowrap py-2 pl-2 text-right align-middle font-data tabular-nums sm:pl-3">
                        ৳{(row.rate_bdt ?? 0).toFixed(2)}
                      </td>
                      <td className="whitespace-nowrap py-2 pl-2 text-right align-middle font-data tabular-nums sm:pl-3">
                        {(row.units_kwh ?? 0).toFixed(1)}
                      </td>
                      <td className="whitespace-nowrap py-2 pl-2 text-right align-middle font-data font-medium tabular-nums sm:pl-3">
                        ৳{(row.cost_bdt ?? 0).toFixed(2)}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          {bill?.basis && (
            <p className="mt-3 border-t border-[var(--border-hairline)] pt-2.5 text-[11px] text-[var(--text-muted)]">
              Projection basis: {bill.basis}
            </p>
          )}
        </section>
      </div>

      {/* Row 4: Grid Voltage Stability, Anomaly Detection & Standby Power */}
      <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
        {/* Grid & Power Factor Efficiency */}
        <section className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-[var(--text-primary)]">
              Grid &amp; PF stability
            </h3>
            <span className="rounded-full bg-[var(--bg-subtle)] px-2.5 py-0.5 font-data text-[11px] font-semibold text-[var(--text-secondary)]">
              {vMean > 0 ? `±${(pq?.std_voltage_v ?? 0).toFixed(1)} V` : '--'}
            </span>
          </div>

          <p className="mt-2 text-sm text-[var(--text-secondary)]">
            {vMean > 0
              ? `Mains ranged ${vMin.toFixed(1)}–${vMax.toFixed(1)} V (${(pq?.apparent_utilization_pct ?? 0).toFixed(0)}% W/VA efficiency).`
              : 'Waiting for energized AC mains history.'}
          </p>

          {vMean > 0 && (
            <div className="mt-3">
              <div className="relative h-2 w-full rounded-full bg-[var(--bg-subtle)]">
                <div
                  className="absolute top-0 h-full rounded-full bg-teal-500/45"
                  style={{
                    left: `${bandLeftPct}%`,
                    width: `${Math.max(2, bandRightPct - bandLeftPct)}%`,
                  }}
                />
                <div
                  className="absolute -top-0.5 h-3 w-1 rounded-full bg-teal-600 dark:bg-teal-300"
                  style={{ left: `${meanMarkerPct}%` }}
                  title={`Mean voltage: ${vMean.toFixed(1)} V`}
                />
              </div>
              <div className="mt-1 flex justify-between font-data text-[10px] text-[var(--text-muted)]">
                <span>185 V sag</span>
                <span>{vMean.toFixed(1)} V avg</span>
                <span>265 V trip</span>
              </div>
            </div>
          )}
        </section>

        {/* Anomaly Detection */}
        <section className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-[var(--text-primary)]">Anomaly detection</h3>
            <span
              className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${
                anomaly?.is_anomaly
                  ? 'bg-red-50 text-red-700 dark:bg-red-500/15 dark:text-red-300'
                  : 'bg-emerald-50 text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-300'
              }`}
            >
              {anomaly?.is_anomaly ? 'Alert' : 'Normal'}
            </span>
          </div>
          <p className="mt-2 text-sm text-[var(--text-secondary)]">
            {anomaly?.label || 'Normal usage pattern'}
          </p>
          <div className="mt-3 flex flex-wrap items-center gap-x-2.5 gap-y-1 border-t border-[var(--border-hairline)] pt-2.5 font-data text-[11px] text-[var(--text-muted)]">
            <span>Isolation Forest</span>
            <span>·</span>
            <span>{anomaly?.trained_samples ?? 0} logs</span>
            {typeof anomaly?.baseline_mean_power_w === 'number' && (
              <>
                <span>·</span>
                <span>
                  {anomaly.baseline_mean_power_w.toFixed(0)} ±{' '}
                  {(anomaly.baseline_std_power_w ?? 0).toFixed(0)} W
                </span>
              </>
            )}
            {anomaly?.method === 'isolation_forest' &&
              typeof anomaly?.anomaly_score === 'number' && (
                <>
                  <span>·</span>
                  <span>s={anomaly.anomaly_score.toFixed(3)}</span>
                </>
              )}
          </div>
        </section>

        {/* Standby Power */}
        <section className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-[var(--text-primary)]">Standby power</h3>
            <span
              className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${
                standby?.detected
                  ? 'bg-amber-50 text-amber-800 dark:bg-amber-500/15 dark:text-amber-300'
                  : 'bg-emerald-50 text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-300'
              }`}
            >
              {standby?.detected ? `${(standby.power_w ?? 0).toFixed(1)} W` : 'None'}
            </span>
          </div>
          <p className="mt-2 text-sm text-[var(--text-secondary)]">
            {standby?.detected
              ? `Idle draw costs about ৳${standby.yearly_waste_bdt ?? 0}/year (${standby.yearly_kwh ?? 0} kWh).`
              : standby?.label || 'No phantom standby waste detected.'}
          </p>
          <div className="mt-3 flex flex-wrap items-center gap-x-2.5 gap-y-1 border-t border-[var(--border-hairline)] pt-2.5 font-data text-[11px] text-[var(--text-muted)]">
            <span>Band 1.5–12 W</span>
            <span>·</span>
            <span>
              ৳{(standby?.tariff_rate_used_bdt ?? bill?.marginal_rate_bdt ?? 8.5).toFixed(2)}/kWh
            </span>
            {(standby?.historical_standby_samples ?? 0) > 0 && (
              <>
                <span>·</span>
                <span>{(standby?.historical_standby_pct ?? 0).toFixed(1)}% hist</span>
              </>
            )}
          </div>
        </section>
      </div>

      {/* Row 5: Actionable Saving Tips */}
      <section className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 sm:p-6">
        <h2 className="text-sm font-semibold text-[var(--text-primary)]">Saving tips</h2>
        <div className="mt-3 divide-y divide-[var(--border-hairline)]">
          {recs.length === 0 ? (
            <p className="py-1 text-xs text-[var(--text-muted)]">
              System operating within optimal limits.
            </p>
          ) : (
            recs.map((rec, idx) => {
              const Icon =
                rec.severity === 'critical'
                  ? ShieldAlert
                  : rec.severity === 'warning'
                    ? AlertTriangle
                    : rec.severity === 'success'
                      ? CheckCircle2
                      : Info;
              const iconColor =
                rec.severity === 'critical'
                  ? 'text-red-600 dark:text-red-400'
                  : rec.severity === 'warning'
                    ? 'text-amber-600 dark:text-amber-400'
                    : rec.severity === 'success'
                      ? 'text-emerald-600 dark:text-emerald-400'
                      : 'text-teal-600 dark:text-teal-400';

              return (
                <div
                  key={`${rec.title}-${idx}`}
                  className="flex items-start gap-3 py-3 first:pt-1 last:pb-0"
                >
                  <Icon className={`mt-0.5 h-4 w-4 shrink-0 ${iconColor}`} />
                  <div>
                    <div className="text-sm font-medium text-[var(--text-primary)]">
                      {rec.title}
                    </div>
                    <p className="mt-0.5 text-xs text-[var(--text-muted)]">{rec.detail}</p>
                  </div>
                </div>
              );
            })
          )}
        </div>
      </section>

      {/* Progressive Disclosure: Pipeline Data Hygiene & Model Baseline */}
      {hygiene && (
        <details className="group rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)]">
          <summary className="flex cursor-pointer list-none items-center justify-between px-5 py-4 text-sm font-medium text-[var(--text-secondary)]">
            <span>Analytics data quality &amp; model baseline</span>
            <ChevronDown className="h-4 w-4 text-[var(--text-muted)] transition group-open:rotate-180" />
          </summary>
          <div className="grid grid-cols-2 gap-4 border-t border-[var(--border-hairline)] px-5 py-4 text-xs sm:grid-cols-4">
            <div>
              <div className="text-[11px] text-[var(--text-muted)]">History window</div>
              <div className="mt-0.5 font-data text-sm font-semibold text-[var(--text-primary)]">
                {hygiene.total_history_rows} logs ({(deviceUsage.window_hours ?? 0).toFixed(1)}h)
              </div>
            </div>
            <div>
              <div className="text-[11px] text-[var(--text-muted)]">Active load logs</div>
              <div className="mt-0.5 font-data text-sm font-semibold text-[var(--text-primary)]">
                {hygiene.active_load_rows} / {hygiene.valid_voltage_rows}
              </div>
            </div>
            <div>
              <div className="text-[11px] text-[var(--text-muted)]">Filtered 0 V / off</div>
              <div className="mt-0.5 font-data text-sm font-semibold text-[var(--text-primary)]">
                {hygiene.filtered_zero_v_rows}
                {(hygiene.filtered_corrupt_rows ?? 0) > 0
                  ? ` (+${hygiene.filtered_corrupt_rows} glitch)`
                  : ''}
              </div>
            </div>
            <div>
              <div className="text-[11px] text-[var(--text-muted)]">Grid baseline voltage</div>
              <div className="mt-0.5 font-data text-sm font-semibold text-[var(--text-primary)]">
                {typeof anomaly?.baseline_mean_voltage_v === 'number'
                  ? `${anomaly.baseline_mean_voltage_v.toFixed(1)} ± ${(anomaly.baseline_std_voltage_v ?? 0).toFixed(1)} V`
                  : '--'}
              </div>
            </div>
          </div>
        </details>
      )}
    </div>
  );
}
