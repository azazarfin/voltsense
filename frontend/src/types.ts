export interface LiveTelemetry {
  voltage: number;
  current: number;
  power: number;
  energy: number;
  frequency: number;
  pf: number;
  estimated_cost_bdt: number;
  relay_status: number;
  demo_mode?: number;
  detected_load: string;
  fault: string;
  trip_details: string;
  uptime_sec?: number;
  ts?: number;
}

export interface ControlState {
  relay?: number;
  demo_mode?: number;
  reset_energy?: number;
  ml_load?: string;
}

export interface HistoryPoint {
  id: string;
  timeLabel: string;
  tsMs: number | null;
  voltage: number;
  current: number;
  power: number;
  energy: number;
  pf: number;
  relay_status: number;
  detected_load?: string;
}

export interface SlabBreakdownRow {
  slab: string;
  rate_bdt: number;
  units_kwh: number;
  cost_bdt: number;
}

export interface HourlyProfileRow {
  hour: number;
  label: string;
  avg_power_w: number;
  max_power_w: number;
  samples: number;
  is_grid_peak?: boolean;
}

export interface RecommendationItem {
  severity: 'critical' | 'warning' | 'info' | 'success';
  category: string;
  title: string;
  detail: string;
}

export interface DeviceUsageEntry {
  appliance: string;
  is_unrecognized: boolean;
  is_active_now: boolean;
  energy_wh: number;
  energy_kwh: number;
  share_pct: number;
  active_minutes: number;
  runtime_share_pct: number;
  avg_power_w: number;
  min_power_w: number;
  peak_power_w: number;
  avg_pf: number;
  estimated_cost_bdt: number;
  monthly_cost_share_bdt: number;
  monthly_kwh_share: number;
  samples: number;
  last_seen_bdt: string;
}

export interface HourlyDeviceUsageRow {
  hour: number;
  label: string;
  total_wh: number;
  avg_power_w: number;
  max_power_w: number;
  avg_voltage_v: number;
  samples: number;
  is_grid_peak?: boolean;
  by_device_wh?: Record<string, number>;
}

export interface PowerQualitySummary {
  min_voltage_v: number;
  mean_voltage_v: number;
  max_voltage_v: number;
  std_voltage_v: number;
  mean_pf: number;
  apparent_utilization_pct: number;
}

export interface DeviceUsagePayload {
  has_usage: boolean;
  window_hours: number;
  monitored_minutes: number;
  active_minutes: number;
  duty_cycle_pct: number;
  total_energy_wh: number;
  total_energy_kwh: number;
  total_cost_bdt: number;
  top_device: string | null;
  top_device_share_pct: number;
  devices: DeviceUsageEntry[];
  hourly_by_device: HourlyDeviceUsageRow[];
  power_quality: PowerQualitySummary;
}

export interface AnalyticsPayload {
  computed_at: string;
  data_hygiene: {
    total_history_rows: number;
    valid_voltage_rows: number;
    active_load_rows: number;
    filtered_zero_v_rows: number;
    filtered_corrupt_rows?: number;
  };
  module_1_nilm: {
    appliance: string;
    raw_prediction: string;
    confidence: number;
    is_unknown: boolean;
    session_retained?: boolean;
    session_note?: string;
    ood_distance?: number | null;
    knn_prediction: string | null;
    models_agree?: boolean;
    oled_label: string;
    probabilities: Record<string, number>;
    derived_features?: {
      apparent_va: number;
      non_active_var: number;
    };
  };
  module_2_bill: {
    tariff_authority?: string;
    avg_power_w: number;
    estimated_daily_kwh: number;
    estimated_monthly_kwh: number;
    estimated_monthly_bdt: number;
    effective_rate_bdt: number;
    marginal_rate_bdt: number;
    active_slab: string;
    slab_breakdown: SlabBreakdownRow[];
    live_continuous_monthly_bdt: number;
    basis: string;
    valid_sample_count: number;
  };
  module_3_anomaly: {
    status: string;
    is_anomaly: boolean;
    label: string;
    anomaly_score: number;
    baseline_mean_power_w?: number;
    baseline_std_power_w?: number;
    baseline_mean_voltage_v?: number;
    baseline_std_voltage_v?: number;
    features?: string[];
    method: string;
    trained_samples: number;
  };
  module_4_health: {
    status: string;
    label: string;
    power_drift_pct: number;
    pf_drift_pct: number;
    z_score_power?: number;
    baseline_power_w: number | null;
    baseline_std_power_w?: number | null;
    baseline_pf: number | null;
    expected_range_w?: [number, number] | null;
  };
  module_5_peak_hours: {
    has_history: boolean;
    peak_hour: number | null;
    peak_window: string;
    peak_avg_power_w: number;
    max_recorded_power_w: number;
    hourly_profile: HourlyProfileRow[];
    grid_peak_window?: string;
    is_currently_grid_peak?: boolean;
    grid_peak_share_pct?: number;
    grid_peak_avg_power_w?: number;
    off_peak_avg_power_w?: number;
    summary: string;
  };
  module_6_standby: {
    detected: boolean;
    status: string;
    power_w: number;
    yearly_kwh: number;
    yearly_waste_bdt: number;
    label: string;
    historical_standby_samples?: number;
    historical_standby_pct?: number;
    tariff_rate_used_bdt?: number;
  };
  module_7_recommendations: RecommendationItem[];
  device_usage?: DeviceUsagePayload;
  live_energy_kwh: number;
}

export interface ApplianceBaseline {
  samples: number;
  mean_power_w: number;
  std_power_w: number;
  min_power_w: number;
  max_power_w: number;
  mean_pf: number;
  std_pf: number;
  mean_apparent_va?: number;
  mean_non_active_var?: number;
}

export interface ModelMetrics {
  trained_at: string;
  dataset_source: string;
  is_real_calibrated: boolean;
  total_samples: number;
  num_classes: number;
  classes: string[];
  feature_names?: string[];
  evaluation_mode?: string;
  status_note?: string;
  random_forest: {
    n_estimators: number;
    max_depth?: number;
    train_accuracy: number;
    cv_folds: number;
    cv_accuracy: number | null;
    feature_importance: {
      power: number;
      pf: number;
      apparent_va?: number;
      non_active_var?: number;
    };
  };
  knn_benchmark: {
    n_neighbors: number;
    train_accuracy: number;
    cv_folds: number;
    cv_accuracy: number | null;
  };
  confusion_matrix: {
    evaluation_mode?: string;
    labels: string[];
    matrix: number[][];
  };
  baselines: Record<string, ApplianceBaseline>;
}

export interface CalibrationSample {
  id: number;
  power: number;
  pf: number;
  appliance: string;
}

export type AuthRole = 'admin' | 'guest';

export interface AuthSession {
  authenticated: boolean;
  username: string;
  role: AuthRole;
  expires_at: number;
  relay_locked: boolean;
  guest_access_enabled: boolean;
  using_default_password: boolean;
}

export interface AuditLogEntry {
  id: string;
  ts_iso: string;
  time_bdt: string;
  actor: string;
  action: string;
  detail: string;
}

export interface AdminDiagnostics {
  api_version: string;
  firebase_root: string;
  worker_running: boolean;
  last_worker_error: string | null;
  device: {
    online: boolean;
    age_sec: number | null;
    reason: string;
  };
  history_cached_rows: number;
  calibration_source: string;
  calibration_samples: number;
  classes: string[];
  evaluation_mode: string | null;
  rf_cv_accuracy: number | null;
}

export interface AdminOverview {
  username: string;
  relay_locked: boolean;
  guest_access_enabled: boolean;
  using_default_password: boolean;
  token_version: number;
  audit_log: AuditLogEntry[];
  diagnostics: AdminDiagnostics;
}

export type ActiveTab = 'home' | 'usage' | 'devices' | 'admin' | 'settings';
