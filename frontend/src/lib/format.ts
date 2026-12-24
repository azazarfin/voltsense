const UPPERCASE_TOKENS = new Set([
  'AC',
  'DC',
  'TV',
  'PC',
  'LED',
  'LCD',
  'IPS',
  'OLED',
  'USB',
  'UPS',
  'SMPS',
  'WIFI',
  'CPU',
  'GPU',
  'MSI',
  'ASUS',
  'AOC',
  'BENQ',
  'HP',
  'LG',
  'MI',
  'TCL',
]);

const COMPOUND_SUFFIXES = [
  'LAPTOP',
  'CHARGER',
  'ADAPTER',
  'HEATER',
  'COOLER',
  'ROUTER',
  'MONITOR',
  'PRINTER',
  'KETTLE',
  'BLENDER',
  'COOKER',
  'DRYER',
  'LAMP',
  'BULB',
  'IRON',
  'PUMP',
  'FAN',
];

function formatToken(token: string): string {
  const upper = token.toUpperCase();
  if (UPPERCASE_TOKENS.has(upper)) return upper;

  // Preserve unit suffixes like 45W, 65W, 100W, 12V, 5A, 9W
  if (/^\d+(\.\d+)?(KW|WH|KWH|VA|VAR|W|V|A|HZ)$/i.test(token)) {
    return token.replace(/[a-z]+$/i, (u) => {
      const up = u.toUpperCase();
      if (up === 'KW') return 'kW';
      if (up === 'KWH') return 'kWh';
      if (up === 'WH') return 'Wh';
      if (up === 'HZ') return 'Hz';
      return up;
    });
  }

  // Preserve alphanumeric model identifiers like MP225, G24, S24, ESP32
  if (/[A-Z]/i.test(token) && /\d/.test(token)) {
    return upper;
  }

  return upper.charAt(0) + upper.slice(1).toLowerCase();
}

/**
 * Formats 15-char uppercase OLED/ML appliance identifiers into clean product labels.
 * Examples:
 *  - "XIAOMI 45W"     -> "Xiaomi 45W"
 *  - "PREDATORLAPTOP" -> "Predator Laptop"
 *  - "LED BULB"       -> "LED Bulb"
 *  - "UNRECOGNIZED"   -> "Unrecognized load"
 */
export function formatApplianceLabel(raw: string | undefined | null): string {
  const clean = (raw || '').trim();
  if (!clean) return 'Identifying...';

  const upper = clean.toUpperCase();
  if (upper === 'UNRECOGNIZED' || upper === 'UNKNOWN LOAD') return 'Unrecognized load';
  if (upper === 'NO LOAD') return 'No active load';
  if (upper === 'RELAY OFF') return 'Socket off';
  if (upper === 'ML: WAITING' || upper === 'AWAITING ESP32') return 'Identifying...';
  if (upper.startsWith('FAULT')) return clean;

  let expanded = upper;
  if (!expanded.includes(' ') && expanded.length > 6) {
    for (const suffix of COMPOUND_SUFFIXES) {
      if (expanded.endsWith(suffix) && expanded.length > suffix.length + 1) {
        expanded = `${expanded.slice(0, -suffix.length)} ${suffix}`;
        break;
      }
    }
  }

  return expanded
    .split(/[\s_]+/)
    .filter(Boolean)
    .map(formatToken)
    .join(' ');
}

export function formatDurationMinutes(minutes: number | undefined | null): string {
  const m = Number(minutes ?? 0);
  if (!Number.isFinite(m) || m <= 0) return '0m';
  if (m < 1) return `${Math.max(1, Math.round(m * 60))}s`;
  const totalMins = Math.round(m);
  if (totalMins < 60) return `${totalMins}m`;
  const hrs = Math.floor(totalMins / 60);
  const rem = totalMins % 60;
  return rem === 0 ? `${hrs}h` : `${hrs}h ${String(rem).padStart(2, '0')}m`;
}

export function formatUptimeSeconds(sec: number | undefined | null): string {
  if (typeof sec !== 'number' || !Number.isFinite(sec) || sec < 0) return '--';
  const total = Math.floor(sec);
  const days = Math.floor(total / 86400);
  const hours = Math.floor((total % 86400) / 3600);
  const mins = Math.floor((total % 3600) / 60);
  const secs = total % 60;

  if (days > 0) return `${days}d ${hours}h ${mins}m`;
  if (hours > 0) return `${hours}h ${String(mins).padStart(2, '0')}m ${String(secs).padStart(2, '0')}s`;
  if (mins > 0) return `${mins}m ${String(secs).padStart(2, '0')}s`;
  return `${secs}s`;
}

export const DEVICE_CHART_PALETTE = [
  '#14B8A6', // Teal
  '#38BDF8', // Sky
  '#F59E0B', // Amber
  '#A78BFA', // Violet
  '#34D399', // Emerald
  '#FB7185', // Rose
];

export const UNRECOGNIZED_DEVICE_COLOR = '#94A3B8';

export function getDeviceColor(appliance: string, index: number): string {
  const upper = appliance.trim().toUpperCase();
  if (upper === 'UNRECOGNIZED' || upper === 'UNKNOWN LOAD') {
    return UNRECOGNIZED_DEVICE_COLOR;
  }
  return DEVICE_CHART_PALETTE[index % DEVICE_CHART_PALETTE.length];
}
