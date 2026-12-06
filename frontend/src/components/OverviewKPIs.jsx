import React from 'react';
import { Activity, AlertTriangle, FileWarning, MessageSquare, TrendingDown, TrendingUp, Minus } from 'lucide-react';
import { fmtMonth, fmtNumber, fmtPctChange } from '../utils/format';

function MetricCard({ label, value, icon: Icon, iconClass, footer }) {
  return (
    <div className="bg-zinc-900 border border-zinc-800/60 rounded-lg p-4 min-w-0">
      <div className="flex items-center justify-between mb-3 gap-2">
        <span className="text-[11px] font-medium text-zinc-400 uppercase tracking-wider truncate">{label}</span>
        <Icon className={`w-4 h-4 shrink-0 ${iconClass}`} />
      </div>
      <div className="text-2xl font-semibold text-zinc-100 tabular-nums">{value}</div>
      <div className="mt-2 text-[11px] text-zinc-400 min-h-[20px] flex items-center gap-1.5">{footer}</div>
    </div>
  );
}

function ChangeChip({ pct }) {
  if (pct === null || pct === undefined) {
    return <span className="px-1.5 py-0.5 rounded bg-zinc-800 text-zinc-300 font-medium">n/a</span>;
  }
  const Icon = pct > 0 ? TrendingUp : pct < 0 ? TrendingDown : Minus;
  const color = pct > 0 ? 'text-red-300 bg-red-500/10' : pct < 0 ? 'text-emerald-300 bg-emerald-500/10' : 'text-zinc-300 bg-zinc-800';
  return (
    <span className={`inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded font-medium tabular-nums ${color}`}>
      <Icon className="w-3 h-3" />
      {fmtPctChange(pct)}
    </span>
  );
}

function SkeletonCard() {
  return (
    <div className="bg-zinc-900 border border-zinc-800/60 rounded-lg p-4 animate-pulse">
      <div className="h-3 w-24 bg-zinc-800 rounded mb-4" />
      <div className="h-7 w-16 bg-zinc-800 rounded" />
      <div className="h-3 w-32 bg-zinc-800 rounded mt-3" />
    </div>
  );
}

export default function OverviewKPIs({ overview, loading }) {
  if (!overview) {
    return loading ? (
      <div className="grid grid-cols-2 xl:grid-cols-4 gap-3">
        {[0, 1, 2, 3].map((i) => <SkeletonCard key={i} />)}
      </div>
    ) : null;
  }

  const month = fmtMonth(overview.as_of_date);
  const modelMode = overview.ranking_source === 'model';
  const noData = !overview.as_of_date || overview.groups_monitored === 0;

  return (
    <div className={`space-y-2 transition-opacity ${loading ? 'opacity-60' : ''}`}>
      {noData && (
        <p className="text-[12px] text-zinc-400">No data for {overview.as_of_date ? month : 'any month'} yet.</p>
      )}
      <div className="grid grid-cols-2 xl:grid-cols-4 gap-3">
        <MetricCard
          label="Groups monitored"
          value={fmtNumber(overview.groups_monitored)}
          icon={Activity}
          iconClass="text-blue-400"
          footer={<span>Make, model, year and system with data up to {month}</span>}
        />
        <MetricCard
          label="Groups flagged this month"
          value={fmtNumber(overview.groups_flagged)}
          icon={AlertTriangle}
          iconClass="text-amber-400"
          footer={<span>{modelMode ? 'Model predicts a recall within 12 months' : 'Rule-based: complaint spike flagged'}</span>}
        />
        <MetricCard
          label="Complaints this month"
          value={fmtNumber(overview.complaints_this_month)}
          icon={MessageSquare}
          iconClass="text-zinc-300"
          footer={(
            <>
              <ChangeChip pct={overview.complaints_change_pct} />
              <span>vs {fmtNumber(overview.complaints_last_month)} last month</span>
            </>
          )}
        />
        <MetricCard
          label="Recalls, last 12 months"
          value={fmtNumber(overview.recalls_last_12m)}
          icon={FileWarning}
          iconClass="text-emerald-400"
          footer={<span>Campaigns known by the end of {month}</span>}
        />
      </div>
    </div>
  );
}
