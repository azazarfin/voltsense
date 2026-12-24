import type {
  AdminOverview,
  AnalyticsPayload,
  AuditLogEntry,
  AuthRole,
  AuthSession,
  CalibrationSample,
  ControlState,
  LiveTelemetry,
  ModelMetrics,
} from '../types';

export const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/+$/, '');

const TOKEN_STORAGE_KEY = 'voltsense-auth-token';

export function getStoredAuthToken(): string | null {
  try {
    return (
      window.localStorage.getItem(TOKEN_STORAGE_KEY) ||
      window.sessionStorage.getItem(TOKEN_STORAGE_KEY)
    );
  } catch {
    return null;
  }
}

export function setStoredAuthToken(token: string, rememberMe = true): void {
  try {
    if (rememberMe) {
      window.localStorage.setItem(TOKEN_STORAGE_KEY, token);
      window.sessionStorage.removeItem(TOKEN_STORAGE_KEY);
    } else {
      window.sessionStorage.setItem(TOKEN_STORAGE_KEY, token);
      window.localStorage.removeItem(TOKEN_STORAGE_KEY);
    }
  } catch {
    // ignore storage quota errors
  }
}

export function updateActiveStoredAuthToken(token: string): void {
  try {
    const inSession = window.sessionStorage.getItem(TOKEN_STORAGE_KEY) !== null;
    setStoredAuthToken(token, !inSession);
  } catch {
    // ignore
  }
}

export function clearStoredAuthToken(): void {
  try {
    window.localStorage.removeItem(TOKEN_STORAGE_KEY);
    window.sessionStorage.removeItem(TOKEN_STORAGE_KEY);
  } catch {
    // ignore
  }
}

async function requestJson<T>(
  path: string,
  init?: RequestInit,
  options?: { skipAuthEvent?: boolean }
): Promise<T> {
  const token = getStoredAuthToken();
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...((init?.headers as Record<string, string> | undefined) || {}),
  };
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }

  const res = await fetch(`${API_BASE_URL}${path}`, {
    ...init,
    headers,
  });

  if (!res.ok) {
    if (res.status === 401 && !options?.skipAuthEvent) {
      clearStoredAuthToken();
      window.dispatchEvent(new Event('voltsense:unauthorized'));
    }
    let detail = `HTTP ${res.status}`;
    try {
      const body = await res.json();
      if (body?.detail) detail = String(body.detail);
    } catch {
      // ignore json parse error
    }
    throw new Error(detail);
  }
  return (await res.json()) as T;
}

export interface AuthStatusResponse {
  auth_required: boolean;
  guest_access_enabled: boolean;
  relay_locked: boolean;
}

export interface LoginResponse {
  ok: boolean;
  token: string;
  role: AuthRole;
  username: string;
  expires_at: number;
  relay_locked: boolean;
  guest_access_enabled: boolean;
  using_default_password: boolean;
}

export interface SnapshotResponse {
  device: { online: boolean; age_sec: number | null; reason: string };
  live_data: LiveTelemetry | null;
  control: ControlState;
  analytics: AnalyticsPayload | null;
  model_metrics: ModelMetrics | null;
  relay_locked: boolean;
}

export interface CalibrationResponse {
  dataset_source: string;
  is_real_calibrated: boolean;
  samples: CalibrationSample[];
  metrics: ModelMetrics;
}

export interface CaptureResponse {
  ok: boolean;
  captured_count: number;
  captured: Array<{ Power: number; PF: number; Appliance: string }>;
  samples: CalibrationSample[];
  metrics: ModelMetrics;
}

export function fetchAuthStatus(): Promise<AuthStatusResponse> {
  return requestJson<AuthStatusResponse>('/api/auth/status', undefined, { skipAuthEvent: true });
}

export async function loginAdmin(payload: {
  username: string;
  password: string;
  remember_me: boolean;
}): Promise<LoginResponse> {
  const res = await requestJson<LoginResponse>(
    '/api/auth/login',
    {
      method: 'POST',
      body: JSON.stringify(payload),
    },
    { skipAuthEvent: true }
  );
  setStoredAuthToken(res.token, payload.remember_me);
  return res;
}

export async function loginGuest(): Promise<LoginResponse> {
  const res = await requestJson<LoginResponse>(
    '/api/auth/guest',
    { method: 'POST' },
    { skipAuthEvent: true }
  );
  setStoredAuthToken(res.token, false);
  return res;
}

export function verifyAuthSession(): Promise<AuthSession> {
  return requestJson<AuthSession>('/api/auth/session', undefined, { skipAuthEvent: true });
}

export function fetchSnapshot(): Promise<SnapshotResponse> {
  return requestJson<SnapshotResponse>('/api/snapshot');
}

export function sendHardwareControl(payload: {
  relay?: 0 | 1;
  demo_mode?: 0 | 1;
  reset_energy?: 1;
  ml_load?: string;
}): Promise<{ ok: boolean; sent: Record<string, unknown> }> {
  return requestJson('/api/control', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function fetchAdminOverview(): Promise<AdminOverview> {
  return requestJson<AdminOverview>('/api/admin/overview');
}

export function setAdminRelayLock(locked: boolean): Promise<{
  ok: boolean;
  relay_locked: boolean;
  audit_log: AuditLogEntry[];
}> {
  return requestJson('/api/admin/relay-lock', {
    method: 'POST',
    body: JSON.stringify({ locked }),
  });
}

export function setAdminGuestAccess(enabled: boolean): Promise<{
  ok: boolean;
  guest_access_enabled: boolean;
  audit_log: AuditLogEntry[];
}> {
  return requestJson('/api/admin/guest-access', {
    method: 'POST',
    body: JSON.stringify({ enabled }),
  });
}

export async function changeAdminPassword(payload: {
  current_password: string;
  new_password: string;
  new_username?: string;
}): Promise<{
  ok: boolean;
  token: string;
  username: string;
  using_default_password: boolean;
  audit_log: AuditLogEntry[];
}> {
  const res = await requestJson<{
    ok: boolean;
    token: string;
    username: string;
    using_default_password: boolean;
    audit_log: AuditLogEntry[];
  }>('/api/admin/password', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
  if (res.token) {
    updateActiveStoredAuthToken(res.token);
  }
  return res;
}

export async function revokeAdminSessions(): Promise<{
  ok: boolean;
  token: string;
  audit_log: AuditLogEntry[];
}> {
  const res = await requestJson<{
    ok: boolean;
    token: string;
    audit_log: AuditLogEntry[];
  }>('/api/admin/revoke-sessions', { method: 'POST' });
  if (res.token) {
    updateActiveStoredAuthToken(res.token);
  }
  return res;
}

export function clearAdminAuditLog(): Promise<{ ok: boolean; audit_log: AuditLogEntry[] }> {
  return requestJson('/api/admin/audit-log', { method: 'DELETE' });
}

export async function downloadCalibrationCsv(): Promise<void> {
  const token = getStoredAuthToken();
  const res = await fetch(`${API_BASE_URL}/api/calibration/export-csv`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
  if (!res.ok) {
    throw new Error(`Export failed (HTTP ${res.status})`);
  }
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = 'calibration_real.csv';
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

export function fetchCalibration(): Promise<CalibrationResponse> {
  return requestJson<CalibrationResponse>('/api/calibration');
}

export function addManualSample(payload: {
  appliance: string;
  power: number;
  pf: number;
  replace_baseline: boolean;
}): Promise<{ ok: boolean; samples: CalibrationSample[]; metrics: ModelMetrics }> {
  return requestJson('/api/calibration/sample', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function captureLiveSamples(payload: {
  appliance: string;
  samples: number;
  interval_sec: number;
  replace_baseline: boolean;
}): Promise<CaptureResponse> {
  return requestJson('/api/calibration/capture', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function deleteCalibrationSample(
  sampleId: number
): Promise<{ ok: boolean; samples: CalibrationSample[]; metrics: ModelMetrics }> {
  return requestJson(`/api/calibration/sample/${sampleId}`, { method: 'DELETE' });
}

export function deleteCalibrationAppliance(
  applianceName: string
): Promise<{ ok: boolean; samples: CalibrationSample[]; metrics: ModelMetrics }> {
  return requestJson(`/api/calibration/appliance/${encodeURIComponent(applianceName)}`, {
    method: 'DELETE',
  });
}

export function resetCalibrationToBaseline(): Promise<{
  ok: boolean;
  samples: CalibrationSample[];
  metrics: ModelMetrics;
}> {
  return requestJson('/api/calibration/reset', { method: 'POST' });
}

export function exportEvaluationReport(): Promise<{
  ok: boolean;
  artifacts: { json_path: string; markdown_path: string };
  metrics: ModelMetrics;
}> {
  return requestJson('/api/reports/export', { method: 'POST' });
}
