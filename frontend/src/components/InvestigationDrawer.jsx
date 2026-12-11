import React, { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { X, CheckCircle, ArrowRight, Printer, FileText, Wrench, RefreshCw, AlertCircle } from 'lucide-react';
import {
  ResponsiveContainer, LineChart, Line, XAxis, YAxis, CartesianGrid, Tooltip,
} from 'recharts';
import useApi from '../hooks/useApi';
import { getVehicle, getVehicleHistory } from '../services/api';
import { SeverityBadge } from './AlertsTable';
import { MockBadge } from './TopBar';
import { fmtDate, fmtMonth, fmtNumber, fmtRatio, fmtScore, vehicleLabel } from '../utils/format';

const IMPACT_STYLES = {
  Critical: 'bg-red-500/10 text-red-300 border-red-500/25',
  High: 'bg-amber-500/10 text-amber-300 border-amber-500/25',
  Moderate: 'bg-blue-500/10 text-blue-300 border-blue-500/25',
  Low: 'bg-zinc-500/10 text-zinc-300 border-zinc-500/25',
};

function SectionTitle({ children, icon: Icon }) {
  return (
    <h3 className="text-xs font-semibold text-zinc-300 uppercase tracking-wider mb-3 flex items-center justify-between">
      <span>{children}</span>
      {Icon && <Icon className="w-3.5 h-3.5 text-zinc-400" />}
    </h3>
  );
}

function Empty({ children }) {
  return <div className="p-3 rounded-lg border border-dashed border-zinc-800 text-[12px] text-zinc-400">{children}</div>;
}

function InlineError({ error, onRetry }) {
  return (
    <div className="p-3 rounded-lg border border-red-500/30 bg-red-950/30 flex items-center justify-between gap-3">
      <span className="flex items-center gap-2 text-[12px] text-red-200">
        <AlertCircle className="w-4 h-4 shrink-0" />
        {error?.message || 'Could not load this section.'}
      </span>
      <button
        onClick={onRetry}
        className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md text-[11px] font-medium text-red-100 bg-red-500/20 border border-red-500/30 hover:bg-red-500/30 shrink-0"
      >
        <RefreshCw className="w-3 h-3" /> Retry
      </button>
    </div>
  );
}

function Stat({ label, value, hint }) {
  return (
    <div className="min-w-0">
      <div className="text-[11px] text-zinc-400">{label}</div>
      <div className="text-sm font-semibold text-zinc-100 tabular-nums">{value}</div>
      {hint && <div className="text-[10px] text-zinc-400 mt-0.5">{hint}</div>}
    </div>
  );
}

// NHTSA complaint texts run up to ~2,000 characters; excerpts are clamped to five lines until expanded.
function Excerpt({ text }) {
  const ref = useRef(null);
  const [expanded, setExpanded] = useState(false);
  const [overflows, setOverflows] = useState(false);

  // The toggle only shows when the clamp actually hides text.
  useLayoutEffect(() => {
    if (!expanded && ref.current) setOverflows(ref.current.scrollHeight > ref.current.clientHeight + 1);
  }, [text, expanded]);

  return (
    <blockquote className="p-3 rounded-lg bg-zinc-900/40 border border-zinc-800/50 text-xs text-zinc-300 leading-relaxed">
      <div ref={ref} className={expanded ? '' : 'line-clamp-5 print:line-clamp-none'}>{text}</div>
      {(overflows || expanded) && (
        <button
          onClick={() => setExpanded((e) => !e)}
          className="mt-1.5 text-[11px] font-medium text-blue-300 hover:text-blue-200 print:hidden"
        >
          {expanded ? 'Show less' : 'Show full complaint'}
        </button>
      )}
    </blockquote>
  );
}

const SpikeDot = ({ cx, cy, payload }) => (
  payload?.spike_flag === 1
    ? <circle cx={cx} cy={cy} r={4} fill="#ef4444" stroke="#09090b" strokeWidth={1.5} />
    : null
);

const HistoryTooltip = ({ active, payload, label }) => {
  if (!active || !payload?.length) return null;
  const point = payload[0].payload;
  return (
    <div className="bg-zinc-900 border border-zinc-700 rounded-md px-3 py-2 shadow-lg">
      <div className="text-[11px] text-zinc-400 mb-1">{fmtMonth(label)}</div>
      <div className="text-[12px] text-zinc-100">Complaints: <span className="tabular-nums">{point.complaints}</span></div>
      {point.spike_ratio != null && (
        <div className="text-[12px] text-zinc-300">Spike ratio: <span className="tabular-nums">{fmtRatio(point.spike_ratio)}</span></div>
      )}
      {point.spike_flag === 1 && <div className="text-[11px] text-red-300 mt-0.5">Spike month</div>}
    </div>
  );
};

function HistoryChart({ history }) {
  const points = history?.points || [];
  if (!points.length) return <Empty>No monthly history up to this month.</Empty>;
  const spikes = points.filter((p) => p.spike_flag === 1).length;
  return (
    <div>
      <div className="h-[180px]">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={points} margin={{ top: 8, right: 8, bottom: 0, left: -20 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="#27272a" vertical={false} />
            <XAxis dataKey="month" tick={{ fill: '#a1a1aa', fontSize: 10 }} axisLine={{ stroke: '#3f3f46' }} tickLine={false} minTickGap={24} />
            <YAxis tick={{ fill: '#a1a1aa', fontSize: 10 }} axisLine={false} tickLine={false} allowDecimals={false} />
            <Tooltip content={<HistoryTooltip />} />
            <Line type="monotone" dataKey="complaints" stroke="#3b82f6" strokeWidth={2} dot={<SpikeDot />} activeDot={{ r: 4 }} isAnimationActive={false} />
          </LineChart>
        </ResponsiveContainer>
      </div>
      <div className="mt-2 flex items-center gap-2 text-[11px] text-zinc-400">
        <span className="w-2 h-2 rounded-full bg-red-500" />
        {spikes ? `Spike months (${spikes})` : 'No spike months flagged'}
      </div>
    </div>
  );
}

function SkeletonBlock({ h = 'h-20' }) {
  return <div className={`${h} rounded-lg bg-zinc-800/50 animate-pulse`} />;
}

export default function InvestigationDrawer({ entityId, asOf, isOpen, onClose, onOpenTimeMachine }) {
  const enabled = Boolean(isOpen && entityId);
  const detail = useApi((signal) => getVehicle(entityId, { as_of: asOf }, { signal }), [entityId, asOf], { enabled });
  const history = useApi((signal) => getVehicleHistory(entityId, { as_of: asOf }, { signal }), [entityId, asOf], { enabled });

  useEffect(() => {
    if (!isOpen) return undefined;
    const onKey = (e) => { if (e.key === 'Escape') onClose(); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [isOpen, onClose]);

  if (!isOpen || !entityId) return null;

  // Data from a previously opened vehicle is never shown for a new one.
  const v = detail.data?.entity_id === entityId ? detail.data : null;
  const h = history.data?.entity_id === entityId ? history.data : null;
  const month = fmtMonth(asOf);
  const modelMode = v?.ranking_source === 'model';
  const recall = v?.official_recall?.recalled ? v.official_recall : null;

  return (
    <div className="fixed inset-0 z-50 overflow-hidden bg-black/60 backdrop-blur-sm flex justify-end" onClick={onClose}>
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Vehicle investigation"
        className="w-full max-w-xl bg-zinc-950 border-l border-zinc-800 h-full flex flex-col shadow-2xl overflow-y-auto"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="p-6 border-b border-zinc-800 flex items-start justify-between gap-4 bg-zinc-900/60 sticky top-0 z-10 backdrop-blur">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2 mb-1.5">
              {v && <SeverityBadge severity={v.severity} source={v.severity_source} />}
              {v?.is_mock && <MockBadge />}
              <span className="text-zinc-400 text-xs font-mono truncate">{entityId}</span>
            </div>
            <h2 className="text-xl font-bold text-zinc-100">{v ? vehicleLabel(v) : detail.loading ? 'Loading…' : 'Vehicle'}</h2>
            {v && (
              <div className="flex items-center gap-1.5 text-xs text-zinc-400 mt-1">
                <Wrench className="w-3.5 h-3.5 text-blue-400" />
                System: <span className="text-zinc-200 font-medium">{v.component}</span>
                <span className="text-zinc-600">·</span>
                As of <span className="text-zinc-200">{month}</span>
              </div>
            )}
          </div>
          <button
            onClick={onClose}
            aria-label="Close"
            className="p-2 rounded-lg bg-zinc-900 hover:bg-zinc-800 text-zinc-400 hover:text-zinc-200 border border-zinc-800 transition"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className={`p-6 space-y-6 flex-1 transition-opacity ${detail.loading || history.loading ? 'opacity-70' : ''}`}>
          {detail.error ? (
            detail.error.kind === 'not_found'
              ? <Empty>Vehicle not found for {month}. It may have no data up to this month.</Empty>
              : <InlineError error={detail.error} onRetry={detail.reload} />
          ) : !v ? (
            <div className="space-y-4"><SkeletonBlock /><SkeletonBlock h="h-32" /><SkeletonBlock /></div>
          ) : (
            <>
              <div className="p-4 rounded-lg bg-zinc-900 border border-zinc-800">
                <div className="text-[11px] text-zinc-400 mb-3">
                  {modelMode
                    ? `Ranked by the model (prediction for ${fmtMonth(v.as_of_date)}).`
                    : 'No model scores yet: ranked by complaint spike, severity is rule-based.'}
                </div>
                <div className="grid grid-cols-4 gap-3">
                  <Stat label="Complaints to date" value={fmtNumber(v.complaint_count)} />
                  <Stat label="Model score" value={fmtScore(v.risk_score)} hint={v.risk_score == null ? 'Not scored' : null} />
                  <Stat label="Spike ratio" value={fmtRatio(v.spike_ratio)} hint={`${month}`} />
                  <Stat
                    label="Lead time"
                    value={v.lead_time_months != null ? `+${v.lead_time_months} mo` : '—'}
                    hint={v.lead_time_months != null ? 'before the recall' : null}
                  />
                </div>
              </div>

              <div>
                <SectionTitle>Risk factors</SectionTitle>
                {v.top_risk_factors?.length ? (
                  <div className="space-y-2">
                    {v.top_risk_factors.map((factor, idx) => (
                      <div key={idx} className="p-3 rounded-lg bg-zinc-900/60 border border-zinc-800/60 flex items-start justify-between gap-3">
                        <div className="min-w-0">
                          <div className="text-xs font-semibold text-zinc-100">{factor.factor}</div>
                          <div className="text-[11px] text-zinc-400 mt-0.5">{factor.detail}</div>
                        </div>
                        <span className={`text-[10px] font-bold px-2 py-0.5 rounded uppercase shrink-0 border ${IMPACT_STYLES[factor.impact] || IMPACT_STYLES.Low}`}>
                          {factor.impact}
                        </span>
                      </div>
                    ))}
                  </div>
                ) : <Empty>No risk factors for {month}.</Empty>}
              </div>

              <div>
                <SectionTitle icon={FileText}>{v.is_mock ? 'Mock complaint excerpts' : 'NHTSA complaint excerpts'}</SectionTitle>
                {v.sample_complaints?.length ? (
                  <div className="space-y-2.5">
                    {v.sample_complaints.slice(0, 3).map((text, idx) => (
                      <Excerpt key={`${entityId}-${idx}`} text={text} />
                    ))}
                  </div>
                ) : <Empty>No complaint excerpts available up to {month}.</Empty>}
              </div>
            </>
          )}

          {!(detail.error?.kind === 'not_found') && (
            <div>
              <SectionTitle>Monthly complaints</SectionTitle>
              {history.error ? (
                history.error.kind === 'not_found'
                  ? <Empty>No monthly history for {month}.</Empty>
                  : <InlineError error={history.error} onRetry={history.reload} />
              ) : !h ? <SkeletonBlock h="h-[180px]" /> : <HistoryChart history={h} />}
            </div>
          )}

          {v && (
            recall ? (
              <div className="p-4 rounded-lg bg-emerald-950/20 border border-emerald-500/30">
                <div className="flex items-center gap-2 text-emerald-300 text-xs font-semibold mb-1">
                  <CheckCircle className="w-4 h-4" />
                  Known recall{v.is_mock ? ' (mock)' : ''}
                </div>
                <div className="text-xs font-mono text-zinc-300 mt-1">
                  Campaign: <span className="text-zinc-50 font-bold">{recall.campaign_id}</span>
                </div>
                <div className="text-xs text-zinc-400 mt-1">
                  Recall date: <span className="text-zinc-200">{fmtDate(recall.recall_date)}</span>
                </div>
                {recall.defect_summary && (
                  <p className="text-xs text-zinc-300 mt-2 bg-zinc-950/40 p-2.5 rounded border border-emerald-500/20">
                    {recall.defect_summary}
                  </p>
                )}
              </div>
            ) : <Empty>No known recall as of {month}.</Empty>
          )}
        </div>

        <div className="p-5 border-t border-zinc-800 bg-zinc-900/80 sticky bottom-0 flex items-center justify-between gap-3">
          <button
            onClick={() => window.print()}
            className="flex items-center gap-1.5 px-3 py-2 rounded-lg bg-zinc-800 hover:bg-zinc-700 text-zinc-200 text-xs font-medium border border-zinc-700 transition"
          >
            <Printer className="w-3.5 h-3.5" />
            Print brief
          </button>
          <button
            onClick={() => onOpenTimeMachine(entityId)}
            className="flex-1 flex items-center justify-center gap-1.5 px-4 py-2 rounded-lg bg-blue-600 hover:bg-blue-500 text-white text-xs font-semibold shadow transition"
          >
            Launch in Time Machine
            <ArrowRight className="w-4 h-4" />
          </button>
        </div>
      </div>
    </div>
  );
}
