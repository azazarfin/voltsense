import { initializeApp } from 'firebase/app';
import { getDatabase, ref, type DatabaseReference } from 'firebase/database';

export const FIREBASE_DATABASE_URL = (
  import.meta.env.VITE_FIREBASE_DATABASE_URL ||
  'https://smart-power-monitor-de0fc-default-rtdb.asia-southeast1.firebasedatabase.app'
).replace(/\/+$/, '');

export const FIREBASE_BASE_PREFIX = (import.meta.env.VITE_FIREBASE_BASE_PREFIX || '')
  .trim()
  .replace(/^\/+|\/+$/g, '');

const app = initializeApp({
  databaseURL: FIREBASE_DATABASE_URL,
});

export const db = getDatabase(app);

export function dbRef(path: string): DatabaseReference {
  const clean = path.replace(/^\/+/, '');
  const fullPath = FIREBASE_BASE_PREFIX ? `${FIREBASE_BASE_PREFIX}/${clean}` : clean;
  return ref(db, fullPath);
}

const PUSH_CHARS = '-0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ_abcdefghijklmnopqrstuvwxyz';

export function decodePushIdMs(pushId: string): number | null {
  if (!pushId || pushId.length < 8) return null;
  let ts = 0;
  for (let i = 0; i < 8; i++) {
    const idx = PUSH_CHARS.indexOf(pushId[i]);
    if (idx === -1) return null;
    ts = ts * 64 + idx;
  }
  if (ts >= 1_577_836_800_000 && ts <= 2_208_988_800_000) {
    return ts;
  }
  return null;
}

export function formatBdtTime(tsMs: number): string {
  return new Intl.DateTimeFormat('en-GB', {
    timeZone: 'Asia/Dhaka',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false,
  }).format(new Date(tsMs));
}
