import React from 'react';
import {
  ResponsiveContainer, BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, Cell, LabelList,
} from 'recharts';
import { FlaskConical, RefreshCw } from 'lucide-react';
import { MockBadge } from './TopBar';
import { fmtDate, fmtNumber } from '../utils/format';

// higher: larger is better. byK: only compared between rows with the same k.
const METRICS = [
  { key: 'pr_auc', label: 'PR-AUC', digits: 3, higher: true },
  { key: 'roc_auc', label: 'ROC-AUC', digits: 3, higher: true },
  { key: 'precision_at_k', label: 'Precision@k', digits: 3, higher: true, byK: true },
  { key: 'false_alerts_per_month', label: 'False alerts / mo', digits: 1, higher: false },
  { key: 'median_lead_time_months', label: 'Median lead (mo)', digits: 1, higher: true },
];

const isNum = (v) => typeof v === 'number' && Number.isFinite(v);

function bestValues(rows) {
  const best = {};
  for (const m of METRICS) {
    for (const row of rows) {
      const value = row[m.key];
      if (!isNum(value)) continue;
      const group = m.byK ? `${m.key}:${row.k}` : m.key;
      if (best[group] === undefined || (m.higher ? value > best[group] : value < best[group])) best[group] = value;
    }
  }
  return best;
}

const modelLabel = (r) => `${r.model_name} ${r.model_version}`;

function prAucSeries(rows) {
  const seen = new Map();
  for (const r of rows) {
    const label = modelLabel(r);
    if (!seen.has(label) && isNum(r.pr_auc)) seen.set(label, { model: label, pr_auc: r.pr_auc, isMock: r.is_mock });
  }
  return [...seen.values()];
}

function Card({ title, subtitle, children }) {
  return (
    <div className="bg-zinc-900 border border-zinc-800/60 rounded-lg overflow-hidden">
      <div className="px-4 py-3 border-b border-zinc-800/60">
        <h3 className="text-[13px] font-semibold text-zinc-200">{title}</h3>
        {subtitle && <p className="text-[11px] text-zinc-400 mt-0.5">{subtitle}</p>}
      </div>
      {children}
    </div>
  );
}

export default function ModelResultsView({ results, loading, error, onRetry }) {
  if (!results) {
    if (error) {
      return (
        <Card title="Model results">
          <div className="p-8 text-center">
            <div className="text-[12px] text-zinc-300">Model results could not be loaded.</div>
            <button
              onClick={onRetry}
              className="mt-2 inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md text-[12px] font-medium text-zinc-200 bg-zinc-800 border border-zinc-700 hover:bg-zinc-700"
            >
              <RefreshCw className="w-3.5 h-3.5" /> Retry
            </button>
          </div>
        </Card>
      );
    }
    return <div className="h-64 rounded-lg bg-zinc-900 border border-zinc-800/60 animate-pulse" />;
  }

  if (!results.length) {
    return (
      <div className="flex flex-col items-center justify-center gap-2 py-20 bg-zinc-900 border border-zinc-800/60 rounded-lg text-center">
        <FlaskConical className="w-6 h-6 text-zinc-400" />
        <div className="text-sm font-semibold text-zinc-100">No evaluation results loaded yet</div>
        <div className="text-[12px] text-zinc-400 max-w-md">
          Results appear here once the ML team&apos;s model_results.csv is loaded with scripts.load_model_results.
        </div>
      </div>
    );
  }

  const best = bestValues(results);
  const chartData = prAucSeries(results);

  return (
    <div className={`space-y-5 transition-opacity ${loading ? 'opacity-60' : ''}`}>
      <Card title="Evaluation results" subtitle="Best value per column highlighted. Precision@k is compared only between rows with the same k.">
        <div className="overflow-x-auto">
          <table className="w-full">
            <thead>
              <tr className="border-b border-zinc-800/40 text-[10px] font-medium text-zinc-400 uppercase tracking-wider">
                <th className="text-left px-3 py-2.5">Model</th>
                <th className="text-left px-3 py-2.5">Version</th>
                <th className="text-left px-3 py-2.5">Eval window</th>
                <th className="text-right px-3 py-2.5">k</th>
                {METRICS.map((m) => <th key={m.key} className="text-right px-3 py-2.5 leading-tight">{m.label}</th>)}
                <th className="text-left px-3 py-2.5">Notes</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-zinc-800/30">
              {results.map((r) => (
                <tr key={`${r.model_name}|${r.model_version}|${r.k}`} className="hover:bg-zinc-800/20">
                  <td className="px-3 py-3">
                    <div className="flex items-center gap-2">
                      <span className="text-[13px] font-medium text-zinc-100">{r.model_name}</span>
                      {r.is_mock && <MockBadge compact />}
                    </div>
                  </td>
                  <td className="px-3 py-3 text-[12px] font-mono text-zinc-300">{r.model_version}</td>
                  <td className="px-3 py-3 text-[12px] text-zinc-300 whitespace-nowrap">
                    {r.eval_start || r.eval_end ? `${fmtDate(r.eval_start)} – ${fmtDate(r.eval_end)}` : '—'}
                  </td>
                  <td className="px-3 py-3 text-right text-[12px] text-zinc-300 tabular-nums">{fmtNumber(r.k)}</td>
                  {METRICS.map((m) => {
                    const value = r[m.key];
                    const group = m.byK ? `${m.key}:${r.k}` : m.key;
                    const isBest = isNum(value) && value === best[group];
                    return (
                      <td key={m.key} className="px-3 py-3 text-right">
                        <span className={`text-[12px] tabular-nums ${
                          isBest ? 'font-semibold text-emerald-300 bg-emerald-500/10 border border-emerald-500/25 px-1.5 py-0.5 rounded' : 'text-zinc-200'
                        }`}>
                          {fmtNumber(value, m.digits)}
                        </span>
                      </td>
                    );
                  })}
                  <td className="px-3 py-3">
                    <div className="w-[120px] truncate text-[12px] text-zinc-400" title={r.notes || ''}>{r.notes || '—'}</div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>

      <Card title="PR-AUC by model" subtitle="One bar per model version">
        <div className="p-4">
          {!chartData.length ? (
            <div className="py-10 text-center text-[12px] text-zinc-400">No PR-AUC values in the loaded results</div>
          ) : (
            <div className="h-[240px]">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={chartData} margin={{ top: 20, right: 8, bottom: 0, left: -12 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#27272a" vertical={false} />
                  <XAxis dataKey="model" tick={{ fill: '#a1a1aa', fontSize: 11 }} axisLine={{ stroke: '#3f3f46' }} tickLine={false} />
                  <YAxis domain={[0, 1]} tick={{ fill: '#a1a1aa', fontSize: 10 }} axisLine={false} tickLine={false} />
                  <Tooltip
                    cursor={{ fill: 'rgba(255,255,255,0.04)' }}
                    contentStyle={{ background: '#18181b', border: '1px solid #3f3f46', borderRadius: 6, fontSize: 12 }}
                    labelStyle={{ color: '#a1a1aa' }}
                    itemStyle={{ color: '#fafafa' }}
                    formatter={(value, _name, item) => [value.toFixed(3), item.payload.isMock ? 'PR-AUC (mock)' : 'PR-AUC']}
                  />
                  <Bar dataKey="pr_auc" radius={[3, 3, 0, 0]} maxBarSize={56} isAnimationActive={false}>
                    {chartData.map((d) => (
                      <Cell key={d.model} fill={d.isMock ? '#c026d3' : '#3b82f6'} fillOpacity={0.85} />
                    ))}
                    <LabelList dataKey="pr_auc" position="top" fill="#d4d4d8" fontSize={11} formatter={(v) => v.toFixed(3)} />
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
        </div>
      </Card>
    </div>
  );
}
