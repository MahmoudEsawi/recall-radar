import React from 'react';
import { Award, CheckCircle2 } from 'lucide-react';

function fmt(val, digits = 3) {
  if (val === null || val === undefined) return '—';
  return Number(val).toFixed(digits);
}

export default function ModelResultsView({ results }) {
  if (!results || results.length === 0) {
    return (
      <div className="bg-zinc-900 border border-zinc-800/60 rounded-lg p-8 text-center">
        <Award className="w-8 h-8 text-zinc-600 mx-auto mb-3" />
        <h3 className="text-sm font-semibold text-zinc-200">No Model Evaluation Results Yet</h3>
        <p className="text-xs text-zinc-500 mt-1">
          Once the AI team loads evaluation metrics into <code className="text-zinc-400">model_results</code>,
          model comparisons (PR-AUC, ROC-AUC, Precision@k, Lead Time) will appear here.
        </p>
      </div>
    );
  }

  const bestPrAuc = Math.max(...results.map(r => r.pr_auc ?? -1));

  return (
    <div className="bg-zinc-900 border border-zinc-800/60 rounded-lg overflow-hidden">
      <div className="px-4 py-3 border-b border-zinc-800/60 flex items-center justify-between">
        <div>
          <h3 className="text-[13px] font-semibold text-zinc-200">Model Evaluation & Comparison</h3>
          <p className="text-[11px] text-zinc-500 mt-0.5">
            Strict temporal split metrics across baseline and ML models
          </p>
        </div>
        <span className="text-[11px] text-zinc-400 bg-zinc-950 border border-zinc-800 px-2.5 py-1 rounded">
          {results.length} {results.length === 1 ? 'run' : 'runs'}
        </span>
      </div>

      <div className="overflow-x-auto">
        <table className="w-full">
          <thead>
            <tr className="border-b border-zinc-800/40">
              <th className="text-left px-4 py-2.5 text-[10px] font-medium text-zinc-500 uppercase tracking-wider">Model</th>
              <th className="text-left px-4 py-2.5 text-[10px] font-medium text-zinc-500 uppercase tracking-wider">Version</th>
              <th className="text-left px-4 py-2.5 text-[10px] font-medium text-zinc-500 uppercase tracking-wider">Eval Window</th>
              <th className="text-right px-4 py-2.5 text-[10px] font-medium text-zinc-500 uppercase tracking-wider">PR-AUC</th>
              <th className="text-right px-4 py-2.5 text-[10px] font-medium text-zinc-500 uppercase tracking-wider">ROC-AUC</th>
              <th className="text-right px-4 py-2.5 text-[10px] font-medium text-zinc-500 uppercase tracking-wider">Precision@k</th>
              <th className="text-right px-4 py-2.5 text-[10px] font-medium text-zinc-500 uppercase tracking-wider">False Alerts/mo</th>
              <th className="text-right px-4 py-2.5 text-[10px] font-medium text-zinc-500 uppercase tracking-wider">Median Lead Time</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-zinc-800/30">
            {results.map((r, idx) => {
              const isBest = r.pr_auc !== null && r.pr_auc === bestPrAuc && bestPrAuc > 0;
              return (
                <tr key={idx} className="hover:bg-zinc-800/20 transition-colors">
                  <td className="px-4 py-3 text-[13px] font-medium text-zinc-200 flex items-center gap-2">
                    {isBest && <CheckCircle2 className="w-3.5 h-3.5 text-emerald-400 shrink-0" />}
                    <span>{r.model_name}</span>
                  </td>
                  <td className="px-4 py-3 text-[12px] font-mono text-zinc-400">{r.model_version}</td>
                  <td className="px-4 py-3 text-[12px] text-zinc-400">
                    {r.eval_start && r.eval_end ? `${r.eval_start} → ${r.eval_end}` : '—'}
                  </td>
                  <td className="px-4 py-3 text-right text-[12px] font-semibold text-zinc-200 tabular-nums">
                    {fmt(r.pr_auc)}
                  </td>
                  <td className="px-4 py-3 text-right text-[12px] text-zinc-300 tabular-nums">
                    {fmt(r.roc_auc)}
                  </td>
                  <td className="px-4 py-3 text-right text-[12px] text-zinc-300 tabular-nums">
                    {r.precision_at_k != null ? `${fmt(r.precision_at_k)}${r.k ? ` (@${r.k})` : ''}` : '—'}
                  </td>
                  <td className="px-4 py-3 text-right text-[12px] text-zinc-400 tabular-nums">
                    {fmt(r.false_alerts_per_month, 1)}
                  </td>
                  <td className="px-4 py-3 text-right text-[12px] font-medium text-emerald-400 tabular-nums">
                    {r.median_lead_time_months != null ? `${fmt(r.median_lead_time_months, 1)} mo` : '—'}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
