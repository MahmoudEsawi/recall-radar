import React, { useMemo, useState } from 'react';
import { ArrowDown, ArrowUp, ArrowUpRight, ChevronsUpDown, Loader2, RefreshCw } from 'lucide-react';
import { MockBadge } from './TopBar';
import { SEVERITIES, fmtDate, fmtNumber, fmtRatio, fmtScore, severityStyle, vehicleLabel } from '../utils/format';

export const PAGE_SIZE = 50;
export const MAX_LIMIT = 500;

const SEVERITY_RANK = { CRITICAL: 0, HIGH: 1, MODERATE: 2, LOW: 3 };

function rankValue(alert) {
  return alert.ranking_source === 'model' ? alert.risk_score : alert.spike_ratio;
}

const SORTERS = {
  rank: null, // API order
  vehicle: (a, b) => vehicleLabel(a).localeCompare(vehicleLabel(b)),
  system: (a, b) => a.component.localeCompare(b.component),
  score: (a, b) => {
    const x = rankValue(a);
    const y = rankValue(b);
    if (x == null && y == null) return 0;
    if (x == null) return -1; // nulls sort lowest, so they come last in descending order
    if (y == null) return 1;
    return x - y;
  },
  severity: (a, b) => (SEVERITY_RANK[b.severity] ?? 9) - (SEVERITY_RANK[a.severity] ?? 9),
  complaints: (a, b) => a.complaint_count - b.complaint_count,
  recall: (a, b) => (a.official_recall?.recall_date || '').localeCompare(b.official_recall?.recall_date || ''),
};

function SortHeader({ id, label, sort, onSort, align = 'left' }) {
  const active = sort.key === id;
  const Icon = !active ? ChevronsUpDown : sort.dir === 'desc' ? ArrowDown : ArrowUp;
  return (
    <th className={`px-4 py-2.5 ${align === 'right' ? 'text-right' : 'text-left'}`} aria-sort={active ? (sort.dir === 'desc' ? 'descending' : 'ascending') : 'none'}>
      <button
        onClick={() => onSort(id)}
        className={`inline-flex items-center gap-1 text-[10px] font-medium uppercase tracking-wider transition-colors ${
          active ? 'text-zinc-200' : 'text-zinc-400 hover:text-zinc-200'
        }`}
      >
        {label}
        <Icon className="w-3 h-3" />
      </button>
    </th>
  );
}

function ScoreCell({ alert }) {
  if (alert.ranking_source === 'model') {
    const score = alert.risk_score;
    const width = typeof score === 'number' ? Math.max(0, Math.min(1, score)) * 100 : 0;
    return (
      <div className="flex items-center gap-2">
        <div className="w-12 h-1.5 rounded-full bg-zinc-800 overflow-hidden">
          {width > 0 && (
            <div
              className={`h-full rounded-full ${score >= 0.8 ? 'bg-red-500' : score >= 0.6 ? 'bg-amber-500' : 'bg-blue-500'}`}
              style={{ width: `${width}%` }}
            />
          )}
        </div>
        <span className="text-[12px] font-medium text-zinc-200 tabular-nums">{fmtScore(score)}</span>
      </div>
    );
  }
  return <span className="text-[12px] font-medium text-zinc-200 tabular-nums">{fmtRatio(alert.spike_ratio)}</span>;
}

export function SeverityBadge({ severity, source }) {
  if (!severity) return <span className="text-[11px] text-zinc-400">—</span>;
  const style = severityStyle(severity);
  return (
    <span className="inline-flex items-center gap-1.5">
      <span className={`inline-flex items-center gap-1 text-[10px] font-semibold px-1.5 py-0.5 rounded border ${style.bg} ${style.text} ${style.border}`}>
        <span className={`w-1.5 h-1.5 rounded-full ${style.dot}`} />
        {severity}
      </span>
      {source && <span className="text-[10px] text-zinc-400">{source === 'model' ? 'model' : 'rule-based'}</span>}
    </span>
  );
}

function FilterSelect({ label, value, onChange, options }) {
  return (
    <label className="flex items-center gap-1.5 text-[11px] text-zinc-400">
      {label}
      <select
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="h-7 rounded-md bg-zinc-950 border border-zinc-800 px-2 text-[12px] text-zinc-200 focus:outline-none focus:border-zinc-600 [color-scheme:dark]"
      >
        {options.map(({ value: v, label: l }) => <option key={v} value={v}>{l}</option>)}
      </select>
    </label>
  );
}

const titleCase = (s) => s.charAt(0) + s.slice(1).toLowerCase();

export default function AlertsTable({
  alerts, loading, error, onRetry, rankingSource, severity, onSeverityChange, make, onMakeChange,
  makeOptions, limit, onLoadMore, onSelect,
}) {
  const [sort, setSort] = useState({ key: 'rank', dir: 'desc' });
  const modelMode = (rankingSource || alerts[0]?.ranking_source) === 'model';

  const rows = useMemo(() => {
    const sorter = SORTERS[sort.key];
    if (!sorter) return alerts;
    const sorted = [...alerts].sort(sorter);
    return sort.dir === 'desc' ? sorted.reverse() : sorted;
  }, [alerts, sort]);

  const handleSort = (key) => {
    setSort((s) => (s.key === key ? { key, dir: s.dir === 'desc' ? 'asc' : 'desc' } : { key, dir: 'desc' }));
  };

  // The rule-based mapping never returns CRITICAL, so that filter is hidden in spike mode.
  const severityOptions = [
    { value: '', label: 'All' },
    ...SEVERITIES.filter((s) => modelMode || s !== 'CRITICAL').map((s) => ({ value: s, label: titleCase(s) })),
  ];
  // A make picked in another month stays selectable when it has no groups in this one.
  const makes = make && !makeOptions.some((m) => m.make === make) ? [...makeOptions, { make, groups: 0 }] : makeOptions;
  const makeSelect = [
    { value: '', label: 'All makes' },
    ...makes.map((m) => ({ value: m.make, label: `${m.make} (${m.groups})` })),
  ];
  const canLoadMore = !error && alerts.length >= limit && limit < MAX_LIMIT;

  return (
    <div className="bg-zinc-900 border border-zinc-800/60 rounded-lg overflow-hidden">
      <div className="px-4 py-3 border-b border-zinc-800/60 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h3 className="text-[13px] font-semibold text-zinc-200">Defect alerts</h3>
          <p className="text-[11px] text-zinc-400 mt-0.5">
            {modelMode ? 'Ranked by model risk score' : 'Ranked by complaint spike (rule-based, no model scores yet)'}
          </p>
        </div>
        <div className="flex items-center gap-3">
          <FilterSelect label="Severity" value={severity} onChange={onSeverityChange} options={severityOptions} />
          <FilterSelect label="Make" value={make} onChange={onMakeChange} options={makeSelect} />
        </div>
      </div>

      <div className="overflow-x-auto">
        <table className="w-full">
          <thead>
            <tr className="border-b border-zinc-800/40">
              <SortHeader id="vehicle" label="Vehicle" sort={sort} onSort={handleSort} />
              <SortHeader id="system" label="System" sort={sort} onSort={handleSort} />
              <SortHeader id="score" label={modelMode ? 'Score' : 'Spike ratio'} sort={sort} onSort={handleSort} />
              <SortHeader id="severity" label="Severity" sort={sort} onSort={handleSort} />
              <SortHeader id="complaints" label="Complaints" sort={sort} onSort={handleSort} align="right" />
              <SortHeader id="recall" label="Last known recall" sort={sort} onSort={handleSort} />
              <th className="w-8" />
            </tr>
          </thead>
          <tbody className={`divide-y divide-zinc-800/30 transition-opacity ${loading && alerts.length ? 'opacity-60' : ''}`}>
            {loading && !alerts.length && [0, 1, 2, 3, 4].map((i) => (
              <tr key={`sk-${i}`}>
                <td colSpan={7} className="px-4 py-3"><div className="h-4 rounded bg-zinc-800/50 animate-pulse" /></td>
              </tr>
            ))}
            {error && !alerts.length && (
              <tr>
                <td colSpan={7} className="px-4 py-8 text-center">
                  <div className="text-[12px] text-zinc-300">Alerts could not be loaded.</div>
                  <button
                    onClick={onRetry}
                    className="mt-2 inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md text-[12px] font-medium text-zinc-200 bg-zinc-800 border border-zinc-700 hover:bg-zinc-700"
                  >
                    <RefreshCw className="w-3.5 h-3.5" /> Retry
                  </button>
                </td>
              </tr>
            )}
            {!loading && !error && !alerts.length && (
              <tr>
                <td colSpan={7} className="px-4 py-8 text-center text-[12px] text-zinc-400">
                  No alerts match these filters
                </td>
              </tr>
            )}
            {rows.map((alert) => {
              const recall = alert.official_recall?.recalled ? alert.official_recall : null;
              return (
                <tr
                  key={alert.entity_id}
                  tabIndex={0}
                  onClick={() => onSelect(alert.entity_id)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' || e.key === ' ') {
                      e.preventDefault();
                      onSelect(alert.entity_id);
                    }
                  }}
                  className="group cursor-pointer hover:bg-zinc-800/30 focus:bg-zinc-800/30 focus:outline-none focus-visible:ring-1 focus-visible:ring-inset focus-visible:ring-blue-500/60 transition-colors"
                >
                  <td className="px-4 py-3">
                    <div className="flex items-center gap-2">
                      <span className="text-[13px] font-medium text-zinc-100 whitespace-nowrap">{vehicleLabel(alert)}</span>
                      {alert.is_mock && <MockBadge compact />}
                    </div>
                  </td>
                  <td className="px-4 py-3 max-w-[180px]">
                    <span className="inline-block max-w-full truncate align-middle text-[12px] text-zinc-300 bg-zinc-800/60 px-2 py-0.5 rounded" title={alert.component}>
                      {alert.component}
                    </span>
                  </td>
                  <td className="px-4 py-3"><ScoreCell alert={alert} /></td>
                  <td className="px-4 py-3 whitespace-nowrap"><SeverityBadge severity={alert.severity} source={alert.severity_source} /></td>
                  <td className="px-4 py-3 text-right">
                    <span className="text-[13px] text-zinc-200 tabular-nums">{fmtNumber(alert.complaint_count)}</span>
                  </td>
                  <td className="px-4 py-3 whitespace-nowrap">
                    {recall ? (
                      <div>
                        <div className="text-[12px] font-mono text-zinc-200">{recall.campaign_id}</div>
                        <div className="text-[11px] text-zinc-400">{fmtDate(recall.recall_date)}</div>
                      </div>
                    ) : (
                      <span className="text-[11px] text-zinc-400">—</span>
                    )}
                  </td>
                  <td className="pr-3 py-3 text-right">
                    <ArrowUpRight className="w-3.5 h-3.5 text-zinc-500 group-hover:text-blue-400 group-focus:text-blue-400" />
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      <div className="px-4 py-2.5 border-t border-zinc-800/40 flex items-center justify-between gap-3">
        <span className="text-[11px] text-zinc-400">
          Showing {alerts.length} {alerts.length === 1 ? 'group' : 'groups'}
          {sort.key === 'rank' ? ' in ranking order' : ''}
        </span>
        {canLoadMore && (
          <button
            onClick={onLoadMore}
            disabled={loading}
            className="inline-flex items-center gap-1.5 px-3 py-1 rounded-md text-[11px] font-medium text-zinc-200 bg-zinc-800 border border-zinc-700 hover:bg-zinc-700 disabled:opacity-60 transition-colors"
          >
            {loading && <Loader2 className="w-3 h-3 animate-spin" />}
            Load more
          </button>
        )}
      </div>
    </div>
  );
}
