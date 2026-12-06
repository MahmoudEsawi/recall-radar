import React, { useState, useEffect, useRef } from 'react';
import Sidebar from './components/Sidebar';
import TopBar from './components/TopBar';
import OverviewKPIs from './components/OverviewKPIs';
import AlertsTable from './components/AlertsTable';
import RiskDistributionChart from './components/RiskDistributionChart';
import RecentActivity from './components/RecentActivity';
import TimeMachineView from './components/TimeMachineView';
import InvestigationDrawer from './components/InvestigationDrawer';
import useApi from './hooks/useApi';
import { getAlerts, getOverview, getTimeMachineSimulation } from './services/api';

const VIEW_CONFIG = {
  overview: { title: 'Overview', subtitle: 'Fleet-wide early warning risk assessment' },
  alerts: { title: 'Active Alerts', subtitle: 'Vehicles predicted to face recall within 12 months' },
  timemachine: { title: 'Time Machine', subtitle: 'Historical recall prediction simulation' },
};

export default function App() {
  const [activeView, setActiveView] = useState('overview');
  const [asOf, setAsOf] = useState(null);
  const [simData, setSimData] = useState(null);

  const [selectedAlert, setSelectedAlert] = useState(null);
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

  const ready = Boolean(asOf) || (overview.data && !overview.data.as_of_date);
  const alertsRes = useApi((signal) => getAlerts({ as_of: asOf }, { signal }), [asOf], { enabled: ready });
  const alerts = alertsRes.data || [];

  useEffect(() => {
    getTimeMachineSimulation('ford_explorer_2016_suspension').then(setSimData).catch(() => {});
  }, []);

  const handleInvestigate = (entityId) => {
    const alert = alerts.find(a => a.entity_id === entityId);
    if (alert) {
      setSelectedAlert(alert);
      setIsDrawerOpen(true);
    }
  };

  const handleLaunchTimeMachineFromDrawer = async (entityId) => {
    setIsDrawerOpen(false);
    setActiveView('timemachine');
    try {
      setSimData(await getTimeMachineSimulation(entityId));
    } catch (e) {
      console.error(e);
    }
  };

  const handleSelectCaseStudy = async (entityId) => {
    try {
      setSimData(await getTimeMachineSimulation(entityId));
    } catch (e) {
      console.error(e);
    }
  };

  const { title, subtitle } = VIEW_CONFIG[activeView] || VIEW_CONFIG.overview;
  const loading = overview.loading && !overview.data;

  return (
    <div className="flex min-h-screen bg-zinc-950 text-zinc-100 font-sans">
      <Sidebar activeView={activeView} setActiveView={setActiveView} />

      <div className="flex-1 ml-[220px] flex flex-col min-w-0">
        <TopBar
          title={title}
          subtitle={subtitle}
          asOf={asOf}
          minMonth={overview.data?.earliest_available_month}
          maxMonth={overview.data?.latest_available_month}
          onAsOfChange={setAsOf}
          pickerDisabled={activeView === 'timemachine'}
          rankingSource={overview.data?.ranking_source}
          isMock={overview.data?.is_mock || alerts.some(a => a.is_mock)}
        />

        <main className="flex-1 p-6 space-y-5">
          {loading ? (
            <div className="flex items-center justify-center h-64 text-zinc-400 text-sm">
              Loading RecallRadar early warning systems...
            </div>
          ) : activeView === 'overview' ? (
            <>
              <OverviewKPIs alerts={alerts} />

              <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">
                <div className="lg:col-span-2">
                  <AlertsTable alerts={alerts} onInvestigate={handleInvestigate} />
                </div>

                <div className="space-y-5">
                  <RiskDistributionChart alerts={alerts} />
                  <RecentActivity alerts={alerts} />
                </div>
              </div>
            </>
          ) : activeView === 'alerts' ? (
            <>
              <OverviewKPIs alerts={alerts} />
              <AlertsTable alerts={alerts} onInvestigate={handleInvestigate} />
            </>
          ) : activeView === 'timemachine' && simData ? (
            <TimeMachineView
              simulationData={simData}
              onSelectCaseStudy={handleSelectCaseStudy}
            />
          ) : null}
        </main>
      </div>

      <InvestigationDrawer
        alert={selectedAlert}
        isOpen={isDrawerOpen}
        onClose={() => setIsDrawerOpen(false)}
        onOpenTimeMachine={handleLaunchTimeMachineFromDrawer}
      />
    </div>
  );
}
