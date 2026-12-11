import { useCallback, useEffect, useState } from 'react';
import { isCancel } from '../services/api';

/**
 * Runs fetcher(signal) whenever deps change. Previous data stays visible while a new
 * request loads and is cleared on error. Out-of-date responses are dropped.
 */
export default function useApi(fetcher, deps, { enabled = true } = {}) {
  const [state, setState] = useState({ data: null, error: null, loading: enabled });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (!enabled) return undefined;
    const controller = new AbortController();
    setState((s) => ({ data: s.data, error: null, loading: true }));
    Promise.resolve(fetcher(controller.signal))
      .then((data) => {
        if (!controller.signal.aborted) setState({ data, error: null, loading: false });
      })
      .catch((error) => {
        if (controller.signal.aborted || isCancel(error)) return;
        setState({ data: null, error, loading: false });
      });
    return () => controller.abort();
  }, [...deps, enabled, attempt]);

  const reload = useCallback(() => setAttempt((n) => n + 1), []);
  return { ...state, reload };
}
