import axios from 'axios';

const API_BASE = '/api';

export const getAlerts = async ({ category = null, severity = null, make = null, asOf = null, limit = 50 } = {}) => {
  try {
    const params = { limit };
    if (category) params.category = category;
    if (severity) params.severity = severity;
    if (make) params.make = make;
    if (asOf) params.as_of = asOf;
    const res = await axios.get(`${API_BASE}/alerts`, { params, timeout: 30000 });
    return res.data;
  } catch (err) {
    console.warn('API /alerts failed:', err.message);
    return [];
  }
};

export const getOverview = async (asOf = null) => {
  try {
    const params = asOf ? { as_of: asOf } : {};
    const res = await axios.get(`${API_BASE}/overview`, { params, timeout: 30000 });
    return res.data;
  } catch (err) {
    console.warn('API /overview failed:', err.message);
    return null;
  }
};

export const getVehicleDetail = async (entityId, asOf = null) => {
  try {
    const params = asOf ? { as_of: asOf } : {};
    const res = await axios.get(`${API_BASE}/vehicles/${entityId}`, { params, timeout: 30000 });
    return res.data;
  } catch (err) {
    console.warn('API /vehicles detail failed:', err.message);
    return null;
  }
};

export const getVehicleHistory = async (entityId, asOf = null) => {
  try {
    const params = asOf ? { as_of: asOf } : {};
    const res = await axios.get(`${API_BASE}/vehicles/${entityId}/history`, { params, timeout: 30000 });
    return res.data;
  } catch (err) {
    console.warn('API /vehicles history failed:', err.message);
    return null;
  }
};

export const getModelResults = async () => {
  try {
    const res = await axios.get(`${API_BASE}/model-results`, { timeout: 30000 });
    return res.data;
  } catch (err) {
    console.warn('API /model-results failed:', err.message);
    return [];
  }
};

export const getTimeMachineSimulation = async (entityId = 'ford_explorer_2016_suspension') => {
  try {
    const res = await axios.get(`${API_BASE}/timemachine/${entityId}`, { timeout: 30000 });
    return res.data;
  } catch (err) {
    console.warn('API /timemachine failed:', err.message);
    return null;
  }
};
