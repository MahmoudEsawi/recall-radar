import React, { useState, useEffect } from 'react';
import Sidebar from './components/Sidebar';
import TopBar from './components/TopBar';
import OverviewKPIs from './components/OverviewKPIs';
import AlertsTable from './components/AlertsTable';
import RiskDistributionChart from './components/RiskDistributionChart';
import RecentActivity from './components/RecentActivity';
import TimeMachineView from './components/TimeMachineView';
import InvestigationDrawer from './components/InvestigationDrawer';
import ModelResultsView from './components/ModelResultsView';
import { getAlerts, getOverview, getModelResults, getTimeMachineSimulation } from './services/api';

const VIEW_CONFIG = {
  overview: { title: 'Overview', subtitle: 'Fleet-wide early warning risk assessment' },
  alerts: { title: 'Active Alerts', subtitle: 'Vehicles flagged for recall risk or complaint spikes' },
  timemachine: { title: 'Time Machine', subtitle: 'Historical recall prediction simulation' },
  models: { title: 'Model Results', subtitle: 'Temporal evaluation metrics across models' },
};

export default function App() {
  const [activeView, setActiveView] = useState('overview');
  const [alerts, setAlerts] = useState([]);
  const [overview, setOverview] = useState(null);
  const [modelResults, setModelResults] = useState([]);
  const [simData, setSimData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [asOf, setAsOf] = useState('');
  const [searchQuery, setSearchQuery] = useState('');

  const [selectedAlert, setSelectedAlert] = useState(null);
  const [isDrawerOpen, setIsDrawerOpen] = useState(false);

  useEffect(() => {
    async function load() {
      setLoading(true);
      try {
        const [alertsRes, overviewRes, modelsRes] = await Promise.all([
          getAlerts({ asOf: asOf || null }),
          getOverview(asOf || null),
          getModelResults(),
        ]);
        setAlerts(alertsRes);
        setOverview(overviewRes);
        setModelResults(modelsRes);

        const defaultEntity = alertsRes[0]?.entity_id || 'ford_explorer_2016_suspension';
        const simRes = await getTimeMachineSimulation(defaultEntity);
        setSimData(simRes);
      } catch (err) {
        console.error('API load failed:', err);
      } finally {
        setLoading(false);
      }
    }
    load();
  }, [asOf]);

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
    const data = await getTimeMachineSimulation(entityId);
    if (data) setSimData(data);
  };

  const handleSelectCaseStudy = async (entityId) => {
    const data = await getTimeMachineSimulation(entityId);
    if (data) setSimData(data);
  };

  const { title, subtitle } = VIEW_CONFIG[activeView] || VIEW_CONFIG.overview;

  return (
    <div className="flex min-h-screen bg-zinc-950 text-zinc-100 font-sans">
      <Sidebar activeView={activeView} setActiveView={setActiveView} alertsCount={alerts.length} />

      <div className="flex-1 ml-[220px] flex flex-col min-w-0">
        <TopBar
          title={title}
          subtitle={subtitle}
          searchQuery={searchQuery}
          onSearchChange={setSearchQuery}
          asOf={asOf}
          onAsOfChange={setAsOf}
        />

        <main className="flex-1 p-6 space-y-5">
          {loading ? (
            <div className="flex items-center justify-center h-64 text-zinc-500 text-sm">
              Loading RecallRadar early warning systems...
            </div>
          ) : activeView === 'overview' ? (
            <>
              <OverviewKPIs overview={overview} alerts={alerts} />

              <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">
                <div className="lg:col-span-2">
                  <AlertsTable alerts={alerts} onInvestigate={handleInvestigate} searchQuery={searchQuery} />
                </div>

                <div className="space-y-5">
                  <RiskDistributionChart alerts={alerts} />
                  <RecentActivity alerts={alerts} />
                </div>
              </div>
            </>
          ) : activeView === 'alerts' ? (
            <>
              <OverviewKPIs overview={overview} alerts={alerts} />
              <AlertsTable alerts={alerts} onInvestigate={handleInvestigate} searchQuery={searchQuery} />
            </>
          ) : activeView === 'timemachine' && simData ? (
            <TimeMachineView
              simulationData={simData}
              onSelectCaseStudy={handleSelectCaseStudy}
            />
          ) : activeView === 'models' ? (
            <ModelResultsView results={modelResults} />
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
