export const DASH = '—';

const isNumber = (value) => typeof value === 'number' && Number.isFinite(value);

export function fmtNumber(value, digits = 0) {
  if (!isNumber(value)) return DASH;
  return value.toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

// 0-1 score as a whole percentage, e.g. 0.874 -> "87%"
export function fmtScore(value) {
  return isNumber(value) ? `${Math.round(value * 100)}%` : DASH;
}

export function fmtRatio(value) {
  return isNumber(value) ? `${value.toFixed(2)}×` : DASH;
}

export function fmtPctChange(value) {
  if (!isNumber(value)) return 'n/a';
  return `${value > 0 ? '+' : ''}${value.toFixed(1)}%`;
}

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

// "2019-04" or "2019-04-15" -> "Apr 2019" / "15 Apr 2019"
export function fmtMonth(value) {
  if (!value) return DASH;
  const [year, month] = value.split('-');
  return MONTHS[Number(month) - 1] ? `${MONTHS[Number(month) - 1]} ${year}` : value;
}

export function fmtDate(value) {
  if (!value) return DASH;
  const [year, month, day] = value.split('-');
  return day ? `${Number(day)} ${MONTHS[Number(month) - 1]} ${year}` : fmtMonth(value);
}

export const vehicleLabel = (v) => `${v.year} ${v.make} ${v.model}`;

export const SEVERITIES = ['CRITICAL', 'HIGH', 'MODERATE', 'LOW'];

export const SEVERITY_STYLES = {
  CRITICAL: { dot: 'bg-red-500', text: 'text-red-400', bg: 'bg-red-500/10', border: 'border-red-500/25', fill: '#ef4444' },
  HIGH:     { dot: 'bg-amber-500', text: 'text-amber-400', bg: 'bg-amber-500/10', border: 'border-amber-500/25', fill: '#f59e0b' },
  MODERATE: { dot: 'bg-blue-500', text: 'text-blue-400', bg: 'bg-blue-500/10', border: 'border-blue-500/25', fill: '#3b82f6' },
  LOW:      { dot: 'bg-zinc-400', text: 'text-zinc-300', bg: 'bg-zinc-500/10', border: 'border-zinc-500/25', fill: '#71717a' },
};

export const severityStyle = (severity) => SEVERITY_STYLES[severity] || SEVERITY_STYLES.LOW;
