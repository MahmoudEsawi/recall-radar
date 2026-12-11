import React from 'react';
import { TrendingUp, TrendingDown, Minus, ArrowUpRight } from 'lucide-react';

function MetricCard({ label, value, unit, change, changeLabel, status, icon: Icon }) {
  const statusColors = {
    danger: 'text-red-400',
    warning: 'text-amber-400',
    success: 'text-emerald-400',
    neutral: 'text-zinc-400',
  };
  const changeColors = {
    up: 'text-red-400 bg-red-500/10',
    down: 'text-emerald-400 bg-emerald-500/10',
    flat: 'text-zinc-400 bg-zinc-800',
  };
  const changeDirection = change > 0 ? 'up' : change < 0 ? 'down' : 'flat';
  const ChangeIcon = change > 0 ? TrendingUp : change < 0 ? TrendingDown : Minus;

  return (
    <div className="bg-zinc-900 border border-zinc-800/60 rounded-lg p-4">
      <div className="flex items-center justify-between mb-3">
        <span className="text-[11px] font-medium text-zinc-500 uppercase tracking-wider">{label}</span>
        {Icon && <Icon className={`w-4 h-4 ${statusColors[status] || 'text-zinc-500'}`} />}
      </div>
      <div className="flex items-baseline gap-1.5">
        <span className="text-2xl font-semibold text-zinc-100 tabular-nums">{value}</span>
        {unit && <span className="text-xs text-zinc-500">{unit}</span>}
      </div>
      {change !== undefined && change !== null ? (
        <div className="flex items-center gap-1.5 mt-2">
          <span className={`inline-flex items-center gap-0.5 text-[11px] font-medium px-1.5 py-0.5 rounded ${changeColors[changeDirection]}`}>
            <ChangeIcon className="w-3 h-3" />
            {Math.abs(change)}%
          </span>
          {changeLabel && <span className="text-[11px] text-zinc-500">{changeLabel}</span>}
        </div>
      ) : changeLabel ? (
        <div className="mt-2 text-[11px] text-zinc-500">{changeLabel}</div>
      ) : null}
    </div>
  );
}

export default function OverviewKPIs({ overview, alerts = [] }) {
  const groupsMonitored = overview?.groups_monitored ?? alerts.length;
  const groupsFlagged = overview?.groups_flagged ?? alerts.filter(a => (a.risk_category || a.severity) === 'CRITICAL' || (a.risk_category || a.severity) === 'HIGH').length;
  const complaintsThisMonth = overview?.complaints_this_month ?? alerts.reduce((s, a) => s + (a.complaint_count || 0), 0);
  const complaintsChange = overview?.complaints_change_pct;
  const recallsLast12m = overview?.recalls_last_12m ?? alerts.filter(a => a.official_recall?.recalled).length;
  const modeLabel = overview?.ranking_source === 'model' ? 'Model mode' : 'Spike baseline';

  return (
    <div className="grid grid-cols-4 gap-3">
      <MetricCard
        label="Groups Monitored"
        value={groupsMonitored.toLocaleString()}
        status="neutral"
        changeLabel={modeLabel}
        icon={ArrowUpRight}
      />
      <MetricCard
        label="Groups Flagged"
        value={groupsFlagged.toLocaleString()}
        status="danger"
        changeLabel={overview?.as_of_date ? `as of ${overview.as_of_date}` : 'latest'}
        icon={TrendingUp}
      />
      <MetricCard
        label="Complaints This Month"
        value={complaintsThisMonth.toLocaleString()}
        status="warning"
        change={complaintsChange != null ? Math.round(complaintsChange) : undefined}
        changeLabel="vs last month"
        icon={complaintsChange > 0 ? TrendingUp : complaintsChange < 0 ? TrendingDown : Minus}
      />
      <MetricCard
        label="Recalls (Last 12m)"
        value={recallsLast12m.toLocaleString()}
        status="success"
        changeLabel="NHTSA confirmed"
        icon={Minus}
      />
    </div>
  );
}

