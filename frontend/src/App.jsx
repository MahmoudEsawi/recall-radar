import React, { useState, useEffect, useRef, useCallback } from 'react';
import Sidebar from './components/Sidebar';
import TopBar from './components/TopBar';
import OverviewKPIs from './components/OverviewKPIs';
import AlertsTable, { PAGE_SIZE } from './components/AlertsTable';
import SeverityChart from './components/SeverityChart';
import RecentActivity from './components/RecentActivity';
import TimeMachineView from './components/TimeMachineView';
import InvestigationDrawer from './components/InvestigationDrawer';
import StatusBanner, { ErrorPanel } from './components/StatusBanner';
import ModelResultsView from './components/ModelResultsView';
import useApi from './hooks/useApi';
import { getAlerts, getModelResults, getOverview, getTimeMachineSimulation } from './services/api';

const VIEW_CONFIG = {
  overview: { title: 'Overview', subtitle: 'Fleet-wide early warning risk assessment' },
  alerts: { title: 'Active Alerts', subtitle: 'Vehicle groups ranked by recall risk for the selected month' },
  timemachine: { title: 'Time Machine', subtitle: 'Historical recall prediction simulation' },
  modelresults: { title: 'Model Results', subtitle: 'Evaluation metrics per model version' },
};

// Endpoints without an as_of parameter; the month picker is disabled on these views.
const MONTHLESS_VIEWS = new Set(['timemachine', 'modelresults']);

const DEFAULT_SIM_ENTITY = 'ford_explorer_2016_suspension';

export default function App() {
  const [activeView, setActiveView] = useState('overview');
  const [asOf, setAsOf] = useState(null);
  // Time Machine playback is fetched only once the view is opened.
  const [simEntity, setSimEntity] = useState(null);

  const [selectedId, setSelectedId] = useState(null);
  const [isDrawerOpen, setIsDrawerOpen] = useState(false);

  // The first overview call has no as_of; its as_of_date becomes the selected month without a second request.
  const overviewRef = useRef(null);
  const overview = useApi((signal) => {
    const cached = overviewRef.current;
    if (asOf && cached?.as_of_date === asOf) return cached;
    return getOverview({ as_of: asOf }, { signal });
  }, [asOf]);
  overviewRef.current = overview.data;

  useEffect(() => {
    if (!asOf && overview.data?.as_of_date) setAsOf(overview.data.as_of_date);
  }, [asOf, overview.data]);

  const [severity, setSeverity] = useState('');
  const [make, setMake] = useState('');
  const [limit, setLimit] = useState(PAGE_SIZE);
  const [makeOptions, setMakeOptions] = useState([]);

  const ready = Boolean(asOf) || (overview.data && !overview.data.as_of_date);
  const alertsRes = useApi(
    (signal) => getAlerts({ as_of: asOf, severity, make, limit }, { signal }),
    [asOf, severity, make, limit],
    { enabled: ready },
  );
  const alerts = alertsRes.data || [];

  // Make options come from the unfiltered list so the dropdown doesn't shrink once a make is picked.
  useEffect(() => {
    if (alertsRes.data && !make && !severity) {
      setMakeOptions([...new Set(alertsRes.data.map((a) => a.make))].sort());
    }
  }, [alertsRes.data, make, severity]);

  const changeAsOf = (value) => { setAsOf(value); setLimit(PAGE_SIZE); };
  const changeSeverity = (value) => { setSeverity(value); setLimit(PAGE_SIZE); };
  const changeMake = (value) => { setMake(value); setLimit(PAGE_SIZE); };

  const alertsTable = (
    <AlertsTable
      alerts={alerts}
      loading={alertsRes.loading}
      error={alertsRes.error}
      onRetry={alertsRes.reload}
      rankingSource={overview.data?.ranking_source}
      severity={severity}
      onSeverityChange={changeSeverity}
      make={make}
      onMakeChange={changeMake}
      makeOptions={makeOptions}
      limit={limit}
      onLoadMore={() => setLimit((n) => n + PAGE_SIZE)}
      onSelect={handleInvestigate}
    />
  );

  const sim = useApi(() => getTimeMachineSimulation(simEntity), [simEntity], { enabled: Boolean(simEntity) });

  const [modelResultsRequested, setModelResultsRequested] = useState(false);
  const modelResults = useApi((signal) => getModelResults({ as_of: asOf }, { signal }), [],
    { enabled: modelResultsRequested });

  const openView = (view) => {
    if (view === 'timemachine' && !simEntity) setSimEntity(DEFAULT_SIM_ENTITY);
    if (view === 'modelresults') setModelResultsRequested(true);
    setActiveView(view);
  };

  const bannerErrors = [
    overview.error && { label: 'Overview', error: overview.error, reload: overview.reload },
    alertsRes.error && { label: 'Alerts', error: alertsRes.error, reload: alertsRes.reload },
    activeView === 'modelresults' && modelResults.error
      && { label: 'Model results', error: modelResults.error, reload: modelResults.reload },
  ].filter(Boolean);
  const retryAll = () => bannerErrors.forEach(({ reload }) => reload());

  function handleInvestigate(entityId) {
    setSelectedId(entityId);
    setIsDrawerOpen(true);
  }

  const closeDrawer = useCallback(() => setIsDrawerOpen(false), []);

  const handleLaunchTimeMachineFromDrawer = (entityId) => {
    setIsDrawerOpen(false);
    setSimEntity(entityId);
    setActiveView('timemachine');
  };

  const { title, subtitle } = VIEW_CONFIG[activeView] || VIEW_CONFIG.overview;
  const loading = overview.loading && !overview.data;
  const blocked = !overview.data && overview.error;

  return (
    <div className="flex min-h-screen bg-zinc-950 text-zinc-100 font-sans">
      <Sidebar
        activeView={activeView}
        setActiveView={openView}
        latestMonth={overview.data?.latest_available_month}
        isMock={overview.data?.is_mock}
      />

      <div className="flex-1 ml-[220px] flex flex-col min-w-0">
        <TopBar
          title={title}
          subtitle={subtitle}
          asOf={asOf}
          minMonth={overview.data?.earliest_available_month}
          maxMonth={overview.data?.latest_available_month}
          onAsOfChange={changeAsOf}
          pickerDisabled={MONTHLESS_VIEWS.has(activeView)}
          rankingSource={overview.data?.ranking_source}
          isMock={overview.data?.is_mock || alerts.some(a => a.is_mock)}
        />

        <main className="flex-1 p-6 space-y-5">
          {activeView !== 'timemachine' && (
            <StatusBanner
              errors={bannerErrors}
              onRetry={retryAll}
              retrying={overview.loading || alertsRes.loading || modelResults.loading}
            />
          )}
          {activeView === 'timemachine' ? (
            sim.error ? (
              <ErrorPanel
                title={sim.error.kind === 'not_found'
                  ? 'No Time Machine playback for this vehicle'
                  : 'Time Machine data could not be loaded'}
                error={sim.error}
                onRetry={sim.error.kind === 'not_found' ? null : sim.reload}
              >
                {sim.error.kind === 'not_found' && simEntity !== DEFAULT_SIM_ENTITY && (
                  <button
                    onClick={() => setSimEntity(DEFAULT_SIM_ENTITY)}
                    className="px-3 py-1.5 rounded-md text-[12px] font-medium text-blue-300 bg-blue-500/10 border border-blue-500/25 hover:bg-blue-500/20 transition-colors"
                  >
                    Open the default case study
                  </button>
                )}
              </ErrorPanel>
            ) : sim.data ? (
              <TimeMachineView
                simulationData={sim.data}
                onSelectCaseStudy={setSimEntity}
              />
            ) : (
              <div className="flex items-center justify-center h-64 text-zinc-400 text-sm">Loading Time Machine...</div>
            )
          ) : activeView === 'modelresults' ? (
            <ModelResultsView
              results={modelResults.data}
              loading={modelResults.loading}
              error={modelResults.error}
              onRetry={modelResults.reload}
            />
          ) : blocked ? null : loading ? (
            <div className="flex items-center justify-center h-64 text-zinc-400 text-sm">
              Loading RecallRadar early warning systems...
            </div>
          ) : activeView === 'overview' ? (
            <>
              <OverviewKPIs overview={overview.data} loading={overview.loading} />

              {/* Side by side only from 1536px; below that the table needs the full width. */}
              <div className="grid grid-cols-1 2xl:grid-cols-3 gap-5">
                <div className="2xl:col-span-2 min-w-0">
                  {alertsTable}
                </div>

                <div className="grid grid-cols-2 gap-5 items-start 2xl:grid-cols-1">
                  <SeverityChart overview={overview.data} loading={overview.loading} />
                  <RecentActivity alerts={alerts} asOf={asOf} loading={alertsRes.loading} />
                </div>
              </div>
            </>
          ) : activeView === 'alerts' ? (
            <>
              <OverviewKPIs overview={overview.data} loading={overview.loading} />
              {alertsTable}
            </>
          ) : null}
        </main>
      </div>

      <InvestigationDrawer
        entityId={selectedId}
        asOf={asOf}
        isOpen={isDrawerOpen}
        onClose={closeDrawer}
        onOpenTimeMachine={handleLaunchTimeMachineFromDrawer}
      />
    </div>
  );
}
