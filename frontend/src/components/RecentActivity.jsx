import React from 'react';
import { MockBadge } from './TopBar';
import { fmtDate, fmtMonth, fmtRatio, fmtScore, vehicleLabel } from '../utils/format';

const MAX_ITEMS = 8;

function buildEvents(alerts) {
  const events = [];
  for (const a of alerts) {
    const vehicle = `${vehicleLabel(a)} · ${a.component}`;
    const modelFlag = a.ranking_source === 'model' && a.predicted_recall_within_12m === true;
    const spikeFlag = a.ranking_source === 'spike_baseline' && a.severity === 'HIGH';
    if (modelFlag || spikeFlag) {
      events.push({
        key: `flag-${a.entity_id}`,
        kind: 'flag',
        title: modelFlag ? `Model flagged ${vehicle}` : `Complaint spike in ${vehicle}`,
        detail: modelFlag ? `Risk score ${fmtScore(a.risk_score)}` : `Spike ratio ${fmtRatio(a.spike_ratio)} (rule-based)`,
        date: fmtMonth(a.as_of_date),
        sortKey: `${a.as_of_date}-31`,
        isMock: a.is_mock,
      });
    }
    const recall = a.official_recall;
    if (recall?.recalled && recall.recall_date) {
      events.push({
        key: `recall-${a.entity_id}-${recall.campaign_id}`,
        kind: 'recall',
        title: `Recall ${recall.campaign_id} · ${vehicle}`,
        detail: recall.defect_summary,
        date: fmtDate(recall.recall_date),
        sortKey: recall.recall_date,
        isMock: a.is_mock,
      });
    }
  }
  return events.sort((x, y) => y.sortKey.localeCompare(x.sortKey)).slice(0, MAX_ITEMS);
}

export default function RecentActivity({ alerts, asOf, loading }) {
  const events = buildEvents(alerts);

  return (
    <div className="bg-zinc-900 border border-zinc-800/60 rounded-lg p-4">
      <div className="mb-3">
        <h3 className="text-[13px] font-semibold text-zinc-200">Recent activity</h3>
        <p className="text-[11px] text-zinc-400 mt-0.5">Flags and known recalls among the loaded alerts, {fmtMonth(asOf)}</p>
      </div>
      {loading && !alerts.length ? (
        <div className="space-y-3 animate-pulse">
          {[0, 1, 2].map((i) => <div key={i} className="h-9 rounded bg-zinc-800/50" />)}
        </div>
      ) : !events.length ? (
        <div className="py-6 text-center text-[12px] text-zinc-400">No recent events</div>
      ) : (
        <ul className={`transition-opacity ${loading ? 'opacity-60' : ''}`}>
          {events.map((item, i) => (
            <li key={item.key} className="flex items-start gap-3 py-2.5 border-b border-zinc-800/40 last:border-0">
              <div className="flex flex-col items-center pt-1.5">
                <div className={`w-2 h-2 rounded-full ${item.kind === 'recall' ? 'bg-emerald-500' : 'bg-amber-500'}`} />
                {i < events.length - 1 && <div className="w-px flex-1 bg-zinc-800/60 mt-1" />}
              </div>
              <div className="flex-1 min-w-0">
                <div className="text-[12px] font-medium text-zinc-200 truncate" title={item.title}>{item.title}</div>
                {item.detail && <div className="text-[11px] text-zinc-400 mt-0.5 truncate" title={item.detail}>{item.detail}</div>}
                <div className="flex items-center gap-2 mt-1">
                  <span className="text-[10px] text-zinc-400">{item.date}</span>
                  {item.isMock && <MockBadge compact />}
                </div>
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
