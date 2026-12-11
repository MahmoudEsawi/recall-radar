import React from 'react';
import {
  ResponsiveContainer, BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, Cell, LabelList,
} from 'recharts';
import { SEVERITIES, fmtMonth, severityStyle } from '../utils/format';

const CustomTooltip = ({ active, payload, label }) => {
  if (!active || !payload?.length) return null;
  return (
    <div className="bg-zinc-900 border border-zinc-700 rounded-md px-3 py-2 shadow-lg">
      <div className="text-[11px] text-zinc-400 mb-1">{label}</div>
      <div className="text-[12px] font-medium text-zinc-100">
        Groups: <span className="tabular-nums">{payload[0].value}</span>
      </div>
    </div>
  );
};

export default function SeverityChart({ overview, loading }) {
  const ruleBased = overview?.severity_source === 'rule-based';
  // The rule-based mapping never produces CRITICAL, so that bar is left out in spike mode.
  const levels = ruleBased ? SEVERITIES.filter((s) => s !== 'CRITICAL') : SEVERITIES;
  const counts = overview?.severity_counts || {};
  const data = levels.map((severity) => ({
    severity: severity.charAt(0) + severity.slice(1).toLowerCase(),
    count: counts[severity] ?? 0,
    fill: severityStyle(severity).fill,
  }));
  const total = data.reduce((sum, d) => sum + d.count, 0);

  return (
    <div className="bg-zinc-900 border border-zinc-800/60 rounded-lg p-4">
      <div className="mb-4">
        <div className="flex items-center justify-between gap-2">
          <h3 className="text-[13px] font-semibold text-zinc-200">Severity distribution</h3>
          {overview?.severity_source && (
            <span className={`text-[10px] font-medium px-1.5 py-0.5 rounded border ${
              ruleBased ? 'text-amber-300 bg-amber-500/10 border-amber-500/25' : 'text-blue-300 bg-blue-500/10 border-blue-500/25'
            }`}>
              {ruleBased ? 'Rule-based (spike)' : 'Model'}
            </span>
          )}
        </div>
        <p className="text-[11px] text-zinc-400 mt-0.5">
          All groups by severity, {fmtMonth(overview?.as_of_date)}
        </p>
      </div>
      {!overview ? (
        <div className={`h-[180px] rounded bg-zinc-800/40 ${loading ? 'animate-pulse' : ''}`} />
      ) : total === 0 ? (
        <div className="h-[180px] flex items-center justify-center text-[12px] text-zinc-400">
          No alerts for {fmtMonth(overview.as_of_date)}
        </div>
      ) : (
        <div className={`h-[180px] transition-opacity ${loading ? 'opacity-60' : ''}`}>
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={data} margin={{ top: 16, right: 4, bottom: 0, left: -20 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="#27272a" vertical={false} />
              <XAxis dataKey="severity" tick={{ fill: '#a1a1aa', fontSize: 11 }} axisLine={{ stroke: '#3f3f46' }} tickLine={false} />
              <YAxis tick={{ fill: '#a1a1aa', fontSize: 10 }} axisLine={false} tickLine={false} allowDecimals={false} />
              <Tooltip content={<CustomTooltip />} cursor={{ fill: 'rgba(255,255,255,0.04)' }} />
              <Bar dataKey="count" name="Groups" radius={[3, 3, 0, 0]} maxBarSize={40} isAnimationActive={false}>
                {data.map((entry) => <Cell key={entry.severity} fill={entry.fill} fillOpacity={0.85} />)}
                <LabelList dataKey="count" position="top" fill="#d4d4d8" fontSize={11} />
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </div>
      )}
    </div>
  );
}
