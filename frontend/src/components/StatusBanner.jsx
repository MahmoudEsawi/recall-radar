import React from 'react';
import { RefreshCw, WifiOff, AlertCircle } from 'lucide-react';

/** errors: [{ label, error }] where error is an ApiError. Renders nothing when the list is empty. */
export default function StatusBanner({ errors, onRetry, retrying }) {
  if (!errors.length) return null;
  const offline = errors.some(({ error }) => error?.kind === 'offline');
  const Icon = offline ? WifiOff : AlertCircle;

  return (
    <div
      role="alert"
      className="flex items-start justify-between gap-4 px-4 py-3 rounded-lg border border-red-500/30 bg-red-950/40"
    >
      <div className="flex items-start gap-2.5 min-w-0">
        <Icon className="w-4 h-4 text-red-400 mt-0.5 shrink-0" />
        <div className="min-w-0">
          <div className="text-[13px] font-semibold text-red-200">
            {offline ? "Can't reach the server" : 'Some data could not be loaded.'}
          </div>
          {offline ? (
            <div className="mt-1 text-[12px] text-red-200/80">Check that the API is running, then retry.</div>
          ) : (
            <ul className="mt-1 space-y-0.5">
              {errors.map(({ label, error }) => (
                <li key={label} className="text-[12px] text-red-200/80">
                  {label}: {error?.kind === 'http' ? `${error.message} (HTTP ${error.status})` : error?.message}
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
      <button
        onClick={onRetry}
        disabled={retrying}
        className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md text-[12px] font-medium text-red-100 bg-red-500/20 border border-red-500/30 hover:bg-red-500/30 disabled:opacity-60 shrink-0 transition-colors"
      >
        <RefreshCw className={`w-3.5 h-3.5 ${retrying ? 'animate-spin' : ''}`} />
        Retry
      </button>
    </div>
  );
}

export function ErrorPanel({ title, error, onRetry, children }) {
  return (
    <div className="flex flex-col items-center justify-center gap-3 py-16 px-6 text-center bg-zinc-900 border border-zinc-800/60 rounded-lg">
      <AlertCircle className="w-6 h-6 text-red-400" />
      <div>
        <div className="text-sm font-semibold text-zinc-100">{title}</div>
        {error?.message && <div className="text-[12px] text-zinc-400 mt-1">{error.message}</div>}
      </div>
      <div className="flex items-center gap-2">
        {onRetry && (
          <button
            onClick={onRetry}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md text-[12px] font-medium text-zinc-200 bg-zinc-800 border border-zinc-700 hover:bg-zinc-700 transition-colors"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            Retry
          </button>
        )}
        {children}
      </div>
    </div>
  );
}
