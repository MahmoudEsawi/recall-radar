import axios from 'axios';

const client = axios.create({ baseURL: '/api', timeout: 10000 });

// kind: 'offline' (no response), 'not_found' (404) or 'http' (any other error status)
export class ApiError extends Error {
  constructor(kind, message, status = null) {
    super(message);
    this.name = 'ApiError';
    this.kind = kind;
    this.status = status;
  }
}

function toApiError(err) {
  if (!err.response) {
    return new ApiError('offline', 'The API is unreachable.');
  }
  const { status, data } = err.response;
  // A proxy in front of a stopped backend answers 502-504, or 500 with an empty body (Vite dev server).
  if ([502, 503, 504].includes(status) || (status === 500 && !data)) {
    return new ApiError('offline', 'The API is unreachable.', status);
  }
  const detail = typeof data?.detail === 'string' ? data.detail : null;
  if (status === 404) {
    return new ApiError('not_found', detail || 'Not found.', status);
  }
  return new ApiError('http', detail || `Request failed with status ${status}.`, status);
}

async function get(path, params = {}, { signal } = {}) {
  const query = Object.fromEntries(
    Object.entries(params).filter(([, v]) => v !== null && v !== undefined && v !== ''),
  );
  try {
    const res = await client.get(path, { params: query, signal });
    return res.data;
  } catch (err) {
    if (axios.isCancel(err)) throw err;
    throw toApiError(err);
  }
}

export const isCancel = (err) => axios.isCancel(err);

export const getOverview = ({ as_of } = {}, opts) => get('/overview', { as_of }, opts);

export const getAlerts = ({ as_of, severity, make, limit } = {}, opts) =>
  get('/alerts', { as_of, severity, make, limit }, opts);

export const getVehicle = (entityId, { as_of } = {}, opts) =>
  get(`/vehicles/${encodeURIComponent(entityId)}`, { as_of }, opts);

export const getVehicleHistory = (entityId, { as_of } = {}, opts) =>
  get(`/vehicles/${encodeURIComponent(entityId)}/history`, { as_of }, opts);

// The endpoint has no as_of; the argument is accepted so every call has the same shape.
export const getModelResults = ({ as_of } = {}, opts) => get('/model-results', {}, opts);

export const getTimeMachineSimulation = (entityId = 'ford_explorer_2016_suspension') =>
  get(`/timemachine/${encodeURIComponent(entityId)}`);
