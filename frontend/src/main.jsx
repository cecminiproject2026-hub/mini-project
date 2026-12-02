import React, { useState, useEffect } from 'react';
import { createRoot } from 'react-dom/client';
import { 
  LayoutDashboard, 
  Activity,
  BookOpen, 
  Database,
  FileSpreadsheet, 
  AlertTriangle, 
  Compass, 
  Lightbulb, 
  Award, 
  FileText, 
  Search, 
  Sparkles, 
  ArrowRight, 
  Zap, 
  Check, 
  Layers,
  FlaskConical,
  History,
  BadgeCheck,
  Users,
  Cpu,
  Bell
} from 'lucide-react';

import { apiFetch, setCsrfToken } from './lib/api';
import './index.css';
import { PRESET_PROJECTS } from './data/presets';
import Header from './components/Header';
import ProjectForm from './components/ProjectForm';
import GithubIcon from './components/GithubIcon';
import OverviewTab from './components/OverviewTab';
import PapersTab from './components/PapersTab';
import DatasetsTab from './components/DatasetsTab';
import ComparisonTab from './components/ComparisonTab';
import ProjectsTab from './components/ProjectsTab';
import LimitationsTab from './components/LimitationsTab';
import GapsTab from './components/GapsTab';
import InnovationsTab from './components/InnovationsTab';
import EvaluationTab from './components/EvaluationTab';
import ReportTab from './components/ReportTab';
import SnapshotsTab from './components/SnapshotsTab';
import EvidenceTab from './components/EvidenceTab';
import CollaborationTab from './components/CollaborationTab';
import ExperimentPlanTab from './components/ExperimentPlanTab';
import HardwareEstimatorTab from './components/HardwareEstimatorTab';
import ProjectAlertsTab from './components/ProjectAlertsTab';
import ProjectFeedbackTab from './components/ProjectFeedbackTab';

const API = import.meta.env.VITE_API_URL || '';

function App() {
  // Theme state
  const [theme, setTheme] = useState(() => {
    const saved = localStorage.getItem('researchlab_theme');
    if (saved) return saved;
    return window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
  });

  // Project form state
  const [form, setForm] = useState({
    title: PRESET_PROJECTS[0].title,
    description: PRESET_PROJECTS[0].description,
    domain: PRESET_PROJECTS[0].domain,
    technologies: [...PRESET_PROJECTS[0].technologies],
    project_level: PRESET_PROJECTS[0].project_level
  });

  const [data, setData] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [tab, setTab] = useState('Overview');
  const [apiStatus, setApiStatus] = useState('checking');
  const [isDemoActive, setIsDemoActive] = useState(false);
  const [projectId, setProjectId] = useState(null);
  const [activeSnapshot, setActiveSnapshot] = useState(null);
  const [demoSnapshotMessage, setDemoSnapshotMessage] = useState('');
  const [auth, setAuth] = useState({ loading: true, user: null, configured: false });

  // Sync theme to document
  useEffect(() => {
    localStorage.setItem('researchlab_theme', theme);
    if (theme === 'dark') {
      document.documentElement.classList.add('dark');
      document.documentElement.setAttribute('data-theme', 'dark');
    } else {
      document.documentElement.classList.remove('dark');
      document.documentElement.setAttribute('data-theme', 'light');
    }
  }, [theme]);

  // Check Flask API health on mount
  useEffect(() => {
    apiFetch(`${API}/api/health`)
      .then((res) => {
        if (res.ok) setApiStatus('online');
        else setApiStatus('offline');
      })
      .catch(() => setApiStatus('offline'));
  }, []);

  useEffect(() => {
    apiFetch(`${API}/api/auth/session`)
      .then(async (response) => {
        const result = await response.json();
        if (!response.ok) throw new Error(result?.error?.message || 'Authentication status could not be loaded.');
        setCsrfToken(result.csrf_token);
        setAuth({
          loading: false,
          user: result.user,
          configured: result.authentication_configured,
          emailConfigured: result.invitation_email_configured,
        });
      })
      .catch(() => setAuth({ loading: false, user: null, configured: false, error: 'Authentication status is unavailable.' }));
  }, []);

  useEffect(() => {
    const inviteToken = new URLSearchParams(window.location.search).get('invite_token');
    if (inviteToken && !auth.loading) {
      window.history.replaceState({}, '', `${window.location.pathname}${window.location.hash}`);
      if (!auth.configured) return;
      const loginForm = document.createElement('form');
      loginForm.method = 'POST';
      loginForm.action = `${API}/api/auth/login`;
      const tokenInput = document.createElement('input');
      tokenInput.type = 'hidden';
      tokenInput.name = 'invite_token';
      tokenInput.value = inviteToken;
      loginForm.appendChild(tokenInput);
      document.body.appendChild(loginForm);
      loginForm.submit();
    }
  }, [auth.configured, auth.loading]);

  const toggleTheme = () => {
    setTheme((prev) => (prev === 'dark' ? 'light' : 'dark'));
  };

  const handleUpdateForm = (key, value) => {
    setForm((prev) => ({ ...prev, [key]: value }));
  };

  const persistDemoSnapshot = async (project, sampleAnalysis) => {
    setDemoSnapshotMessage('Saving demo snapshot...');
    try {
      const response = await apiFetch(`${API}/api/project/snapshots`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ project, analysis: sampleAnalysis })
      });
      const json = await response.json();
      if (!response.ok) {
        const message = typeof json.error === 'string' ? json.error : json.error?.message;
        throw new Error(message || 'Demo snapshot could not be saved.');
      }
      setData(json);
      setProjectId(json.project_id);
      setActiveSnapshot({
        id: json.snapshot_id,
        project_id: json.project_id,
        version: json.snapshot_version,
        mode: 'demo',
        source_status: json.source_status,
        dataset_status: json.dataset_status,
        project: json.project,
        analysis: json
      });
      setDemoSnapshotMessage(`Saved as demo snapshot v${json.snapshot_version}; source records are illustrative, not live retrieval.`);
    } catch (err) {
      setDemoSnapshotMessage(`Preview only — demo snapshot was not saved: ${err.message}`);
    }
  };

  // Load preset project into form
  const handleLoadPreset = (preset) => {
    const presetForm = {
      title: preset.title,
      description: preset.description,
      domain: preset.domain,
      technologies: [...preset.technologies],
      project_level: preset.project_level
    };
    setForm(presetForm);
    setError('');

    // If demo showcase is currently open or user wants preview, load preset analysis
    if (isDemoActive || !data) {
      setData(preset.sampleAnalysis);
      setIsDemoActive(true);
      setProjectId(null);
      setActiveSnapshot(null);
      persistDemoSnapshot(presetForm, preset.sampleAnalysis);
      setTab('Overview');
    }
  };

  // Toggle sample demo showcase data
  const handleToggleDemo = () => {
    if (isDemoActive) {
      setIsDemoActive(false);
      setData(null);
      setActiveSnapshot(null);
      setDemoSnapshotMessage('');
    } else {
      const match = PRESET_PROJECTS.find((p) => p.title === form.title) || PRESET_PROJECTS[0];
      setData(match.sampleAnalysis);
      setIsDemoActive(true);
      setProjectId(null);
      setActiveSnapshot(null);
      setError('');
      persistDemoSnapshot(form, match.sampleAnalysis);
      setTab('Overview');
    }
  };

  const handleRestoreSnapshot = (snapshot, navigate = true) => {
    if (!snapshot) return;
    const restoredForm = snapshot.project || {};
    setForm({
      title: restoredForm.title || '',
      description: restoredForm.description || '',
      domain: restoredForm.domain || '',
      technologies: Array.isArray(restoredForm.technologies) ? restoredForm.technologies : [],
      project_level: restoredForm.project_level || ''
    });
    setProjectId(snapshot.project_id || restoredForm.id || projectId);
    setData(snapshot.analysis || null);
    setActiveSnapshot(snapshot);
    setIsDemoActive(snapshot.mode === 'demo' || snapshot.analysis?.analysis_mode === 'demo');
    setError('');
    if (navigate && snapshot.analysis) setTab('Overview');
  };

  const handleSelectProject = (id) => {
    setProjectId(id ? Number(id) : null);
    setActiveSnapshot(null);
  };

  const handleProjectFeedback = async (itemType, item, decision, reason) => {
    if (!projectId || !auth.user) {
      throw new Error('Sign in and open a saved project before submitting feedback.');
    }
    const response = await apiFetch(`${API}/api/projects/${projectId}/feedback`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        item_type: itemType,
        item,
        decision,
        reason,
      }),
    });
    const result = await response.json();
    if (!response.ok) {
      const message = typeof result.error === 'string' ? result.error : result.error?.message;
      throw new Error(message || 'Ranking feedback could not be saved.');
    }
    return result.feedback;
  };

  // Analyze via Flask backend
  const handleRunAnalysis = async (e) => {
    if (e && e.preventDefault) e.preventDefault();
    setBusy(true);
    setError('');
    setIsDemoActive(false);

    try {
      const response = await apiFetch(`${API}/api/project/analyze`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ...form, project_id: projectId })
      });
      const json = await response.json();
      if (!response.ok) {
        const message = typeof json.error === 'string' ? json.error : json.error?.message;
        throw new Error(message || 'Project analysis request failed.');
      }
      setData(json);
      setProjectId(json.project_id);
      setActiveSnapshot({
        id: json.snapshot_id,
        project_id: json.project_id,
        version: json.snapshot_version,
        mode: json.analysis_mode || 'live',
        created_at: json.snapshot_created_at,
        source_status: json.source_status,
        dataset_status: json.dataset_status,
        project: json.project,
        analysis: json
      });
      setTab('Overview');
      setApiStatus('online');
    } catch (err) {
      const message = err.message || '';
      setError(message.includes('Failed to fetch')
        ? `${message} — Check that Flask is running${API ? ` at ${API}` : ' and restart the Vite dev server'}.`
        : message);
      setApiStatus('offline');
    } finally {
      setBusy(false);
    }
  };

  // Tab definitions with icons and live counters
  const tabsList = [
    { id: 'Overview', label: 'Overview', icon: LayoutDashboard, count: null },
    { id: 'Research Papers', label: 'Research Papers', icon: BookOpen, count: data?.papers?.length },
    { id: 'Datasets', label: 'Datasets', icon: Database, count: null },
    { id: 'Paper Comparison', label: 'Paper Comparison', icon: FileSpreadsheet, count: data?.comparison?.length },
    { id: 'Existing Projects', label: 'Existing Projects', icon: GithubIcon, count: null },
    { id: 'Limitations', label: 'Limitations', icon: AlertTriangle, count: data?.limitations?.length },
    { id: 'Research Gaps', label: 'Research Gaps', icon: Compass, count: data?.research_gaps?.length },
    { id: 'Innovation', label: 'Innovation', icon: Lightbulb, count: data?.innovations?.length },
    { id: 'Evaluation', label: 'Evaluation', icon: Award, count: null },
    { id: 'Final Report', label: 'Final Report', icon: FileText, count: null },
    { id: 'Evidence', label: 'Evidence', icon: BadgeCheck, count: data?.evidence?.length },
    { id: 'Snapshots', label: 'Snapshots', icon: History, count: null },
    ...(projectId ? [{ id: 'Project Feedback', label: 'Feedback', icon: Activity, count: null }] : []),
    ...(projectId ? [{ id: 'Experiment Plan', label: 'Project Roadmap', icon: FlaskConical, count: null }] : []),
    ...(projectId ? [{ id: 'Hardware Estimator', label: 'Hardware & Cost', icon: Cpu, count: null }] : []),
    ...(projectId ? [{ id: 'Project Alerts', label: 'Alerts', icon: Bell, count: null }] : []),
    ...(auth.user && projectId ? [{ id: 'Collaboration', label: 'Collaboration', icon: Users, count: null }] : [])
  ];

  return (
    <div className="min-h-screen bg-slate-50 dark:bg-slate-950 text-slate-800 dark:text-slate-100 flex flex-col font-sans transition-colors duration-200">
      
      {/* Top Navigation Bar */}
      <Header
        theme={theme}
        toggleTheme={toggleTheme}
        presets={PRESET_PROJECTS}
        onLoadPreset={handleLoadPreset}
        apiStatus={apiStatus}
        onToggleDemo={handleToggleDemo}
        isDemoActive={isDemoActive}
      />

      <main className="max-w-7xl mx-auto px-4 sm:px-6 py-6 sm:py-8 flex-1 w-full">
        <div className="mb-5 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white px-4 py-3 text-xs dark:border-slate-800 dark:bg-slate-900">
          <div>
            <strong className="text-slate-900 dark:text-white">
              {auth.loading ? 'Checking sign-in…' : auth.user ? `Signed in as ${auth.user.display_name} (${auth.user.email})` : 'Project access requires sign-in'}
            </strong>
            {!auth.configured && !auth.loading && (
              <p className="mt-1 text-amber-700 dark:text-amber-300">
                {auth.error || 'OIDC is not configured.'} Private projects and collaboration APIs remain locked.
              </p>
            )}
          </div>
          {auth.user ? (
            <button
              type="button"
              onClick={async () => {
                await apiFetch(`${API}/api/auth/logout`, { method: 'POST' });
                setCsrfToken('');
                setAuth((current) => ({ ...current, user: null }));
                setProjectId(null);
                setActiveSnapshot(null);
                setData(null);
              }}
              className="rounded-lg border border-slate-300 px-3 py-2 font-semibold text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800"
            >
              Sign out
            </button>
          ) : (
            <button
              type="button"
              disabled={!auth.configured || auth.loading}
              onClick={() => window.location.assign(`${API}/api/auth/login`)}
              className="rounded-lg bg-indigo-600 px-3 py-2 font-semibold text-white hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-50"
            >
              Sign in
            </button>
          )}
        </div>
        
        {/* Hero Section */}
        <section className="mb-8 relative overflow-hidden rounded-3xl bg-gradient-to-r from-indigo-900/10 via-cyan-900/10 to-indigo-900/5 dark:from-indigo-950/40 dark:via-cyan-950/30 dark:to-slate-900/40 border border-slate-200/80 dark:border-slate-800 p-6 sm:p-8">
          <div className="max-w-3xl relative z-10">
            <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-indigo-100/80 dark:bg-indigo-950/80 text-indigo-700 dark:text-indigo-300 text-xs font-bold uppercase tracking-widest mb-3 border border-indigo-200/60 dark:border-indigo-800/60">
              <Sparkles className="w-3.5 h-3.5" />
              Research · Compare · Validate · Innovate
            </div>

            <h1 className="text-3xl sm:text-4xl font-black tracking-tight text-slate-900 dark:text-white leading-tight">
              Turn student project ideas into{' '}
              <span className="bg-gradient-to-r from-indigo-600 via-cyan-600 to-teal-500 dark:from-indigo-400 dark:via-cyan-300 dark:to-teal-300 bg-clip-text text-transparent">
                research-driven innovation.
              </span>
            </h1>

            <p className="text-sm sm:text-base text-slate-600 dark:text-slate-300 mt-3 leading-relaxed">
              Discover real academic papers from OpenAlex and Semantic Scholar, rank semantic similarity, synthesize critical research gaps, and build defensible capstone innovations.
            </p>

            {/* Quick feature tags */}
            <div className="flex flex-wrap gap-2 mt-4 text-xs font-semibold text-slate-500 dark:text-slate-400">
              <span className="flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-white/70 dark:bg-slate-800/70 border border-slate-200/60 dark:border-slate-700/60">
                <Check className="w-3.5 h-3.5 text-cyan-500" /> Vector Cosine Ranking
              </span>
              <span className="flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-white/70 dark:bg-slate-800/70 border border-slate-200/60 dark:border-slate-700/60">
                <Check className="w-3.5 h-3.5 text-indigo-500" /> Literature Matrix Table
              </span>
              <span className="flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-white/70 dark:bg-slate-800/70 border border-slate-200/60 dark:border-slate-700/60">
                <Check className="w-3.5 h-3.5 text-emerald-500" /> Print-Ready Report
              </span>
            </div>
          </div>
        </section>

        {/* 2-Column Responsive Workspace Grid */}
        <div className="grid grid-cols-1 lg:grid-cols-[380px_1fr] gap-6 items-start">
          
          {/* Left Column: Project Setup Form */}
          <ProjectForm
            form={form}
            onChange={handleUpdateForm}
            onSubmit={handleRunAnalysis}
            busy={busy}
            error={error}
            onLoadPreset={handleLoadPreset}
            onUseDemo={handleToggleDemo}
          />

          {/* Right Column: Interactive Results Hub */}
          <section className="min-w-0 space-y-5">
            
            {/* Quick Access Tab Bar */}
            <div className="no-print bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 rounded-2xl p-2 shadow-xs overflow-x-auto">
              <nav className="flex space-x-1 min-w-max" aria-label="Analysis Tabs">
                {tabsList.map((t) => {
                  const Icon = t.icon;
                  const isActive = tab === t.id;

                  return (
                    <button
                      key={t.id}
                      onClick={() => setTab(t.id)}
                      className={`flex items-center gap-2 px-3 py-2 rounded-xl text-xs font-bold transition-all duration-150 ${
                        isActive
                          ? 'bg-indigo-600 text-white shadow-xs'
                          : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white hover:bg-slate-100 dark:hover:bg-slate-800'
                      }`}
                    >
                      <Icon className="w-4 h-4 shrink-0" />
                      <span>{t.label}</span>
                      {typeof t.count === 'number' && (
                        <span
                          className={`text-[10px] px-1.5 py-0.2 rounded-full font-bold ${
                            isActive
                              ? 'bg-white/20 text-white'
                              : 'bg-slate-200 dark:bg-slate-800 text-slate-600 dark:text-slate-400'
                          }`}
                        >
                          {t.count}
                        </span>
                      )}
                    </button>
                  );
                })}
              </nav>
            </div>

            {/* Content Display: Empty Welcome Screen OR Active Tab */}
            {tab === 'Experiment Plan' ? (
              <ExperimentPlanTab projectId={projectId} project={form} analysis={data} />
            ) : tab === 'Hardware Estimator' && projectId ? (
              <HardwareEstimatorTab projectId={projectId} />
            ) : tab === 'Project Alerts' && projectId ? (
              <ProjectAlertsTab key={projectId} projectId={projectId} project={form} />
            ) : tab === 'Project Feedback' && projectId ? (
              <ProjectFeedbackTab key={projectId} projectId={projectId} user={auth.user} />
            ) : tab === 'Evidence' ? (
              <EvidenceTab providerStatus={data?.api_status || {}} />
            ) : tab === 'Snapshots' ? (
              <SnapshotsTab
                projectId={projectId}
                onProjectChange={handleSelectProject}
                onRestore={handleRestoreSnapshot}
              />
            ) : tab === 'Collaboration' && projectId ? (
              <CollaborationTab
                projectId={projectId}
                user={auth.user}
                emailConfigured={auth.emailConfigured}
              />
            ) : !data ? (
              <div className="bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 rounded-3xl p-8 sm:p-12 text-center shadow-xs">
                <div className="inline-flex p-4 rounded-2xl bg-indigo-50 dark:bg-indigo-950/80 text-indigo-600 dark:text-indigo-400 mb-4 ring-8 ring-indigo-50/50 dark:ring-indigo-950/30">
                  <FlaskConical className="w-8 h-8" />
                </div>

                <h2 className="text-xl sm:text-2xl font-black text-slate-900 dark:text-white">
                  Your Research Workspace is Ready
                </h2>

                <p className="text-xs sm:text-sm text-slate-500 dark:text-slate-400 max-w-md mx-auto mt-2 leading-relaxed">
                  Submit your problem statement to retrieve verified research papers from OpenAlex and Semantic Scholar, rank semantic closeness, and unlock transparent heuristic evaluations.
                </p>

                {/* 3 Step Onboarding Cards */}
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-3.5 mt-8 text-left max-w-2xl mx-auto">
                  <div className="p-4 rounded-2xl border border-slate-200/80 dark:border-slate-800 bg-slate-50/50 dark:bg-slate-800/40">
                    <span className="text-xs font-bold text-indigo-600 dark:text-indigo-400">Step 01</span>
                    <h3 className="font-bold text-sm text-slate-900 dark:text-white mt-1">Discover Research</h3>
                    <p className="text-[11px] text-slate-500 dark:text-slate-400 mt-1">
                      Retrieve peer-reviewed literature across public indexes.
                    </p>
                  </div>

                  <div className="p-4 rounded-2xl border border-slate-200/80 dark:border-slate-800 bg-slate-50/50 dark:bg-slate-800/40">
                    <span className="text-xs font-bold text-cyan-600 dark:text-cyan-400">Step 02</span>
                    <h3 className="font-bold text-sm text-slate-900 dark:text-white mt-1">Compare Methods</h3>
                    <p className="text-[11px] text-slate-500 dark:text-slate-400 mt-1">
                      Inspect dataset sizes, models, and benchmark gaps.
                    </p>
                  </div>

                  <div className="p-4 rounded-2xl border border-slate-200/80 dark:border-slate-800 bg-slate-50/50 dark:bg-slate-800/40">
                    <span className="text-xs font-bold text-emerald-600 dark:text-emerald-400">Step 03</span>
                    <h3 className="font-bold text-sm text-slate-900 dark:text-white mt-1">Defend Innovation</h3>
                    <p className="text-[11px] text-slate-500 dark:text-slate-400 mt-1">
                      Export executive PDF reports for advisors and reviews.
                    </p>
                  </div>
                </div>

                {/* Instant Try Demo Button */}
                <div className="mt-8 flex flex-wrap justify-center gap-3">
                  <button
                    onClick={handleToggleDemo}
                    className="inline-flex items-center gap-2 px-5 py-3 rounded-xl bg-gradient-to-r from-indigo-600 to-cyan-600 hover:from-indigo-500 hover:to-cyan-500 text-white font-bold text-xs shadow-md shadow-indigo-500/20 transition-all active:scale-95"
                  >
                    <Zap className="w-4 h-4 fill-white" />
                    <span>Explore Interactive Demo Showcase</span>
                  </button>
                </div>
              </div>
            ) : (
              <div className="space-y-6">
                
                {/* Active Demo Badge if in showcase mode */}
                {isDemoActive && (
                  <div className="no-print p-3 rounded-xl bg-amber-50 dark:bg-amber-950/40 border border-amber-200/80 dark:border-amber-800/80 flex items-center justify-between text-xs text-amber-800 dark:text-amber-200">
                    <div className="flex items-center gap-2">
                      <Sparkles className="w-4 h-4 text-amber-500 shrink-0" />
                      <span>
                        <strong>DEMO PREVIEW:</strong> Sample analysis for "{form.title}". {demoSnapshotMessage || 'Sample sources are illustrative, not live retrieval.'}
                      </span>
                    </div>
                    <button
                      onClick={handleRunAnalysis}
                      disabled={busy}
                      className="font-bold underline hover:text-amber-950 dark:hover:text-white ml-2"
                    >
                      Run Live API Analysis →
                    </button>
                  </div>
                )}

                {data?.api_status && Object.values(data.api_status).some(Boolean) && (
                  <div role="status" className="no-print rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-200">
                    <strong>
                      {Object.values(data.api_status).every(Boolean) ? 'Research providers unavailable' : 'Partial provider results'}
                    </strong>
                    <ul className="mt-1 flex flex-col gap-1 sm:flex-row sm:flex-wrap sm:gap-x-4">
                      {Object.entries(data.api_status).map(([provider, providerError]) => (
                        <li key={provider}>
                          <span className="font-semibold">{provider.replaceAll('_', ' ')}:</span>{' '}
                          {providerError ? `Unavailable — ${providerError}` : 'Responded'}
                        </li>
                      ))}
                    </ul>
                  </div>
                )}

                {data?.personalized_ranking_status?.message && (
                  <div
                    role="status"
                    className={`no-print rounded-xl border p-3 text-xs ${data.personalized_ranking_status.status === 'unavailable' ? 'border-amber-200 bg-amber-50 text-amber-900 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-200' : 'border-indigo-200 bg-indigo-50 text-indigo-900 dark:border-indigo-900 dark:bg-indigo-950/30 dark:text-indigo-200'}`}
                  >
                    <strong>Personalized ranking:</strong> {data.personalized_ranking_status.message}
                  </div>
                )}

                {!isDemoActive && (
                  <div className="no-print flex flex-wrap items-center justify-between gap-2 rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-xs text-emerald-800 dark:border-emerald-900 dark:bg-emerald-950/30 dark:text-emerald-200">
                    <span><strong>LIVE ANALYSIS</strong> · Saved snapshot {activeSnapshot?.version ? `v${activeSnapshot.version}` : ''}</span>
                    <button type="button" onClick={() => setTab('Snapshots')} className="font-bold underline">View snapshot history</button>
                  </div>
                )}

                {/* Tab Views */}
                {tab === 'Overview' && (
                  <OverviewTab 
                    data={data} 
                    form={form} 
                    theme={theme} 
                    setTab={setTab} 
                  />
                )}

                {tab === 'Research Papers' && (
                  <PapersTab
                    papers={data.papers}
                    feedbackEnabled={!!(projectId && auth.user)}
                    onFeedback={handleProjectFeedback}
                  />
                )}

                {tab === 'Datasets' && (
                  <DatasetsTab
                    form={form}
                    projectId={projectId}
                    feedbackEnabled={!!(projectId && auth.user)}
                    onFeedback={handleProjectFeedback}
                  />
                )}

                {tab === 'Paper Comparison' && (
                  <ComparisonTab comparison={data.comparison} />
                )}

                {tab === 'Existing Projects' && (
                  <ProjectsTab form={form} projectId={projectId} />
                )}

                {tab === 'Limitations' && (
                  <LimitationsTab limitations={data.limitations} />
                )}

                {tab === 'Research Gaps' && (
                  <GapsTab
                    gaps={data.research_gaps}
                    setTab={setTab}
                    snapshotId={activeSnapshot?.id || data.snapshot_id}
                    onGapReviewed={(gapId, review) => setData((current) => ({
                      ...current,
                      research_gaps: (current?.research_gaps || []).map((gap) => (
                        gap.gap_id === gapId
                          ? { ...gap, review_status: review.decision, review_reason: review.reason }
                          : gap
                      ))
                    }))}
                  />
                )}

                {tab === 'Innovation' && (
                  <InnovationsTab
                    innovations={data.innovations}
                    feedbackEnabled={!!(projectId && auth.user)}
                    onFeedback={handleProjectFeedback}
                  />
                )}

                {tab === 'Evaluation' && (
                  <EvaluationTab 
                    score={data.evaluation} 
                    explanations={data.score_explanation || data.evaluation_explanations}
                    scoreConfidence={data.score_confidence}
                    supportingEvidence={data.supporting_evidence}
                    missingEvidence={data.missing_evidence}
                    methodology={data.methodology}
                  />
                )}

                {tab === 'Final Report' && (
                  <ReportTab
                    data={data}
                    form={form}
                    projectId={projectId}
                    snapshot={activeSnapshot}
                  />
                )}

                {/* Transparency Notice Footer */}
                {data.notice && (
                  <p className="no-print text-xs text-slate-400 dark:text-slate-500 text-center pt-2">
                    {data.notice}
                  </p>
                )}

              </div>
            )}

          </section>

        </div>

      </main>

      {/* Footer */}
      <footer className="no-print mt-12 border-t border-slate-200/80 dark:border-slate-800/80 py-6 text-center text-xs text-slate-500 dark:text-slate-400">
        <div className="max-w-7xl mx-auto px-4 flex flex-col sm:flex-row items-center justify-between gap-3">
          <p>
            ResearchLab AI — Student Project Research & Innovation Intelligence Platform
          </p>
          <p className="text-slate-400 dark:text-slate-500">
            Powered by Semantic Scholar, OpenAlex & Sentence Transformers
          </p>
        </div>
      </footer>

    </div>
  );
}

createRoot(document.getElementById('root')).render(<App />);