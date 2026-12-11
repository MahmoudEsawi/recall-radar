import React from 'react';
import { CalendarDays, FlaskConical } from 'lucide-react';

const RANKING_LABELS = {
  model: { text: 'Model scores', className: 'text-blue-300 bg-blue-500/10 border-blue-500/25' },
  spike_baseline: {
    text: 'Spike baseline: model not available yet',
    className: 'text-amber-300 bg-amber-500/10 border-amber-500/25',
  },
};

export function MockBadge({ compact = false, className = '' }) {
  return (
    <span
      className={`inline-flex items-center gap-1 whitespace-nowrap text-[10px] font-semibold uppercase tracking-wide px-1.5 py-0.5 rounded border text-fuchsia-300 bg-fuchsia-500/10 border-fuchsia-500/30 ${className}`}
      title="This data comes from the mock seed, not from NHTSA"
    >
      <FlaskConical className="w-3 h-3" />
      {compact ? 'Mock' : 'Mock data'}
    </span>
  );
}

export default function TopBar({
  title, subtitle, asOf, minMonth, maxMonth, onAsOfChange, pickerDisabled, monthLoading, rankingSource, isMock,
}) {
  const ranking = RANKING_LABELS[rankingSource];

  return (
    <header className="h-14 border-b border-zinc-800/60 bg-zinc-950/80 backdrop-blur-sm flex items-center justify-between gap-4 px-6 sticky top-0 z-30">
      <div className="min-w-0">
        <h1 className="text-sm font-semibold text-zinc-100">{title}</h1>
        {subtitle && <p className="text-[11px] text-zinc-400 truncate">{subtitle}</p>}
      </div>
      <div className="flex items-center gap-2.5 shrink-0">
        {isMock && <MockBadge />}
        {ranking && (
          <span className={`text-[11px] font-medium px-2 py-1 rounded border ${ranking.className}`}>
            {ranking.text}
          </span>
        )}
        {/* Without a month (API unreachable or no data) the native input would show "--------- ----". */}
        {!asOf ? (
          <span
            aria-disabled="true"
            className="flex items-center gap-2 h-8 px-2.5 rounded-md bg-zinc-900 border border-zinc-800 text-xs opacity-50 cursor-not-allowed"
          >
            <CalendarDays className="w-3.5 h-3.5 text-zinc-400" />
            <span className="text-zinc-400">{monthLoading ? 'Loading' : 'No data'}</span>
          </span>
        ) : (
          <label
            className={`flex items-center gap-2 h-8 px-2.5 rounded-md bg-zinc-900 border border-zinc-800 text-xs ${
              pickerDisabled ? 'opacity-50' : ''
            }`}
            title={pickerDisabled ? 'Not month-specific' : 'Show data as known at the end of this month'}
          >
            <CalendarDays className="w-3.5 h-3.5 text-zinc-400" />
            <span className="text-zinc-400">As of</span>
            <input
              type="month"
              value={asOf}
              min={minMonth || undefined}
              max={maxMonth || undefined}
              disabled={pickerDisabled}
              onChange={(e) => {
                const value = e.target.value;
                if (!value) return;
                if ((minMonth && value < minMonth) || (maxMonth && value > maxMonth)) return;
                onAsOfChange(value);
              }}
              className="bg-transparent text-zinc-100 tabular-nums focus:outline-none [color-scheme:dark] disabled:cursor-not-allowed"
              aria-label="As-of month"
            />
          </label>
        )}
      </div>
    </header>
  );
}
