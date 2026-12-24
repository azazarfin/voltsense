import { useEffect, useMemo, useRef, useState } from 'react';
import { limitToLast, onValue, query } from 'firebase/database';
import { fetchSnapshot } from '../lib/api';
import { dbRef, decodePushIdMs, formatBdtTime } from '../lib/firebase';
import type {
  AnalyticsPayload,
  ControlState,
  HistoryPoint,
  LiveTelemetry,
  ModelMetrics,
} from '../types';

export interface EnergyStreamState {
  connected: boolean;
  loading: boolean;
  liveData: LiveTelemetry | null;
  control: ControlState;
  analytics: AnalyticsPayload | null;
  modelMetrics: ModelMetrics | null;
  history: HistoryPoint[];
  sessionTrend: HistoryPoint[];
  deviceOnline: boolean;
  lastSeenSec: number | null;
  relayLocked: boolean;
}

const OFFLINE_THRESHOLD_SEC = 6;

export function useEnergyStream(initialRelayLocked = false): EnergyStreamState {
  const [connected, setConnected] = useState(false);
  const [loading, setLoading] = useState(true);
  const [liveData, setLiveData] = useState<LiveTelemetry | null>(null);
  const [control, setControl] = useState<ControlState>({});
  const [analytics, setAnalytics] = useState<AnalyticsPayload | null>(null);
  const [modelMetrics, setModelMetrics] = useState<ModelMetrics | null>(null);
  const [history, setHistory] = useState<HistoryPoint[]>([]);
  const [sessionTrend, setSessionTrend] = useState<HistoryPoint[]>([]);
  const [relayLocked, setRelayLocked] = useState(initialRelayLocked);
  const [nowMs, setNowMs] = useState(() => Date.now());
  const [serverOffsetMs, setServerOffsetMs] = useState(0);
  const lastPacketLocalMs = useRef<number | null>(null);

  useEffect(() => {
    const timer = window.setInterval(() => setNowMs(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);

  useEffect(() => {
    let cancelled = false;
    // Authenticated fast hydration via API_BASE_URL/api/snapshot
    fetchSnapshot()
      .then((snap) => {
        if (cancelled || !snap) return;
        if (snap.live_data) {
          setLiveData((prev) => prev ?? snap.live_data);
          if (lastPacketLocalMs.current === null) lastPacketLocalMs.current = Date.now();
          setLoading(false);
        }
        if (snap.control) {
          setControl((prev) => (Object.keys(prev).length > 0 ? prev : snap.control));
        }
        if (snap.analytics) {
          setAnalytics((prev) => prev ?? snap.analytics);
        }
        if (snap.model_metrics) {
          setModelMetrics((prev) => prev ?? snap.model_metrics);
        }
        if (typeof snap.relay_locked === 'boolean') {
          setRelayLocked(snap.relay_locked);
        }
      })
      .catch(() => {
        // Firebase WebSocket listeners below still keep real-time data live
      });

    const unsubConn = onValue(dbRef('.info/connected'), (snap) => {
      setConnected(Boolean(snap.val()));
    });

    const unsubOffset = onValue(dbRef('.info/serverTimeOffset'), (snap) => {
      const offset = Number(snap.val() ?? 0);
      if (Number.isFinite(offset)) setServerOffsetMs(offset);
    });

    const unsubLive = onValue(dbRef('live_data'), (snap) => {
      const val = snap.val() as LiveTelemetry | null;
      setLiveData(val);
      setLoading(false);
      if (val) {
        const tsMs = typeof val.ts === 'number' && val.ts > 1_577_836_800_000 ? val.ts : Date.now();
        lastPacketLocalMs.current = Date.now();
        const pt: HistoryPoint = {
          id: `live-${tsMs}`,
          timeLabel: formatBdtTime(tsMs),
          tsMs,
          voltage: Number(val.voltage ?? 0),
          current: Number(val.current ?? 0),
          power: Number(val.power ?? 0),
          energy: Number(val.energy ?? 0),
          pf: Number(val.pf ?? 0),
          relay_status: Number(val.relay_status ?? 1),
          detected_load: typeof val.detected_load === 'string' ? val.detected_load : '',
        };
        setSessionTrend((prev) => [...prev.slice(-59), pt]);
      }
    });

    const unsubCtrl = onValue(dbRef('control'), (snap) => {
      setControl((snap.val() as ControlState | null) || {});
    });

    const unsubLock = onValue(dbRef('admin_meta/relay_locked'), (snap) => {
      const val = snap.val();
      if (typeof val === 'boolean') {
        setRelayLocked(val);
      }
    });

    const unsubAnalytics = onValue(dbRef('analytics'), (snap) => {
      setAnalytics((snap.val() as AnalyticsPayload | null) || null);
    });

    const unsubMetrics = onValue(dbRef('model_metrics'), (snap) => {
      setModelMetrics((snap.val() as ModelMetrics | null) || null);
    });

    const histQuery = query(dbRef('history_logs'), limitToLast(180));
    const unsubHist = onValue(histQuery, (snap) => {
      const raw = snap.val() as Record<string, Record<string, unknown>> | null;
      if (!raw) {
        setHistory([]);
        return;
      }
      const parsed: HistoryPoint[] = Object.keys(raw)
        .sort()
        .map((pushId) => {
          const entry = raw[pushId] || {};
          const serverTs = typeof entry.ts === 'number' ? entry.ts : null;
          const tsMs =
            serverTs && serverTs > 1_577_836_800_000 ? serverTs : decodePushIdMs(pushId);
          return {
            id: pushId,
            timeLabel: tsMs ? formatBdtTime(tsMs) : pushId.slice(-5),
            tsMs,
            voltage: Number(entry.voltage ?? 0),
            current: Number(entry.current ?? 0),
            power: Number(entry.power ?? 0),
            energy: Number(entry.energy ?? 0),
            pf: Number(entry.pf ?? 0),
            relay_status: Number(entry.relay_status ?? (Number(entry.voltage ?? 0) > 0 ? 1 : 0)),
            detected_load: typeof entry.detected_load === 'string' ? entry.detected_load : '',
          };
        });
      setHistory(parsed);
    });

    return () => {
      cancelled = true;
      unsubConn();
      unsubOffset();
      unsubLive();
      unsubCtrl();
      unsubLock();
      unsubAnalytics();
      unsubMetrics();
      unsubHist();
    };
  }, []);

  const { deviceOnline, lastSeenSec } = useMemo(() => {
    if (!liveData) return { deviceOnline: false, lastSeenSec: null };
    if (typeof liveData.ts === 'number' && liveData.ts > 1_577_836_800_000) {
      const serverNow = nowMs + serverOffsetMs;
      const age = Math.max(0, Math.round((serverNow - liveData.ts) / 1000));
      return { deviceOnline: age <= OFFLINE_THRESHOLD_SEC, lastSeenSec: age };
    }
    if (lastPacketLocalMs.current !== null) {
      const age = Math.max(0, Math.round((nowMs - lastPacketLocalMs.current) / 1000));
      return { deviceOnline: age <= OFFLINE_THRESHOLD_SEC, lastSeenSec: age };
    }
    return { deviceOnline: false, lastSeenSec: null };
  }, [liveData, nowMs, serverOffsetMs]);

  return {
    connected,
    loading,
    liveData,
    control,
    analytics,
    modelMetrics,
    history,
    sessionTrend,
    deviceOnline,
    lastSeenSec,
    relayLocked,
  };
}
