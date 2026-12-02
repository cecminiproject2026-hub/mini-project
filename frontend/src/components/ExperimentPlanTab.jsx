import React, { useEffect, useMemo, useState } from 'react';
import { Download, FlaskConical, Plus, Save, FolderOpen, Trash2, AlertCircle } from 'lucide-react';
import { apiFetch } from '../lib/api';

const API = import.meta.env.VITE_API_URL || '';
const SECTIONS = [
  { key: 'baselines', title: 'Baseline models and methods', fields: [['method', 'Method'], ['rationale', 'Why include it']] },
  { key: 'datasets', title: 'Required datasets', fields: [['name', 'Dataset'], ['purpose', 'Purpose / split requirements']] },
  { key: 'metrics', title: 'Evaluation metrics', fields: [['name', 'Metric'], ['target', 'Target / comparison']] },
  { key: 'phases', title: 'Training and testing phases', fields: [['name', 'Phase'], ['activities', 'Activities / deliverables']] },
  { key: 'resources', title: 'Resource requirements', fields: [['name', 'Resource'], ['quantity', 'Quantity / estimate']] },
  { key: 'success_criteria', title: 'Success criteria', fields: [['criterion', 'Criterion'], ['threshold', 'Threshold']] },
  { key: 'risks', title: 'Risks and dependencies', fields: [['kind', 'Risk / dependency'], ['description', 'Impact / detail'], ['mitigation', 'Mitigation']] },
];

const ROADMAP_COLUMNS = [
  { key: 'not_started', title: 'To do' },
  { key: 'in_progress', title: 'In progress' },
  { key: 'blocked', title: 'Blocked' },
  { key: 'completed', title: 'Done' },
];

function emptyPlan(project, recommendations, roadmap) {
  const selected = recommendations.filter((item) => item._selected);
  const comparisons = (project?.analysis?.comparison || []).filter(Boolean);
  const recommendationLinks = selected.map((item) => ({
    recommendation_id: item.id ?? item.feature,
    feature: item.feature || 'Innovation recommendation',
    evidence_ids: Array.isArray(item.supporting_evidence_ids) ? item.supporting_evidence_ids : [],
  }));
  const baselines = recommendationLinks.map((item) => ({
    method: item.feature,
    rationale: 'Experimentally compare this evidence-linked innovation with the current approach.',
    evidence_ids: [...item.evidence_ids],
  }));
  const literatureMethods = comparisons
    .filter((item) => item.methodology && item.methodology !== 'Information unavailable')
    .slice(0, 3)
    .map((item) => ({
      method: item.methodology,
      rationale: `Literature baseline from ${item.title || 'an analyzed paper'} (${item.year || 'year not reported'}; ${item.doi || item.url || item.source || 'source link unavailable'}). Confirm its protocol and access to the reported data before comparing.`,
      evidence_ids: [],
    }));
  baselines.push(...literatureMethods);
  if (!baselines.length) {
    baselines.push({
      method: 'Current or simplest task-appropriate baseline',
      rationale: 'Establish a reproducible reference before testing proposed changes.',
      evidence_ids: [],
    });
  }
  const literatureDatasets = [...new Set(comparisons
    .map((item) => item.dataset)
    .filter((dataset) => dataset && dataset !== 'Information unavailable'))]
    .slice(0, 3)
    .map((dataset) => ({
      name: dataset,
      purpose: 'Dataset identified in the project literature comparison; confirm access, license, split, and suitability.',
      evidence_ids: [],
    }));
  const literatureMetrics = [...new Set(comparisons
    .map((item) => item.metric)
    .filter((metric) => metric && metric !== 'Information unavailable'))]
    .slice(0, 3)
    .map((metric) => ({
      name: metric,
      target: 'Metric reported in the project literature comparison; define a comparable target and evaluation protocol.',
      evidence_ids: [],
    }));
  const evidenceIds = [...new Set(recommendationLinks.flatMap((item) => item.evidence_ids))];
  return {
    schema_version: 2,
    title: `${project?.title || 'Project'} project roadmap`,
    overview: `Plan the literature, data, implementation, evaluation, and final deliverables for ${project?.title || 'this project'}. Dates and effort are starting estimates; adjust them with the project team.`,
    evidence_ids: evidenceIds,
    baselines,
    datasets: literatureDatasets.length ? literatureDatasets : [{ name: 'Project dataset (confirm source and access)', purpose: 'Record provenance, license, preprocessing, and leakage-safe splits.', evidence_ids: [] }],
    metrics: literatureMetrics.length ? literatureMetrics : [{ name: 'Primary task metric (select)', target: 'Set an explicit target and compare against each baseline.', evidence_ids: [] }],
    phases: [
      { name: 'Training', activities: 'Prepare data; fit baseline and proposed method; record configurations and seeds.', evidence_ids: [] },
      { name: 'Testing', activities: 'Evaluate once on a held-out test set; report the selected metrics and uncertainty.', evidence_ids: [] },
    ],
    resources: [{ name: 'Compute and storage', quantity: 'Estimate from dataset size and model; record CPU/GPU, memory, and runtime.', evidence_ids: [] }],
    success_criteria: [{ criterion: 'Meet the pre-registered primary metric target and outperform the baseline.', threshold: 'Set a numeric threshold before testing.', evidence_ids: [] }],
    estimated_effort: {
      person_days: roadmap?.total_effort_days || 15,
      duration_weeks: roadmap?.total_duration_weeks || 4,
    },
    risks: [
      { kind: 'Data leakage', description: 'Train/test contamination can inflate results.', mitigation: 'Define splits before preprocessing and keep the test set untouched.', evidence_ids: [] },
      { kind: 'Dataset access', description: 'Availability, licensing, or quality may block experiments.', mitigation: 'Confirm access and identify an approved fallback dataset early.', evidence_ids: [] },
    ],
    milestones: [],
    roadmap,
    recommendation_links: recommendationLinks,
  };
}

function parseEvidenceIds(value) {
  return [...new Set(value.split(',').map((part) => Number(part.trim())).filter((id) => Number.isSafeInteger(id) && id > 0))];
}

async function responseJson(response) {
  const result = await response.json();
  if (!response.ok) {
    const message = typeof result.error === 'string' ? result.error : result.error?.message;
    throw new Error(message || 'Experiment plan request failed.');
  }
  return result;
}

export default function ExperimentPlanTab({ projectId, project, analysis }) {
  const [savedPlans, setSavedPlans] = useState([]);
  const [plan, setPlan] = useState(null);
  const [planId, setPlanId] = useState(null);
  const [selectedRecommendations, setSelectedRecommendations] = useState({});
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const recommendations = useMemo(() => analysis?.innovations || [], [analysis]);
  const baseUrl = `${API}/api/projects/${projectId}/experiment-plans`;

  const loadPlans = async () => {
    setLoading(true);
    setError('');
    try {
      const result = await responseJson(await apiFetch(baseUrl));
      setSavedPlans(result.plans || []);
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (projectId) loadPlans();
  }, [projectId]);

  const toggleRecommendation = (index) => {
    setSelectedRecommendations((current) => ({ ...current, [index]: !current[index] }));
  };

  const startDraft = async () => {
    setBusy(true);
    setError('');
    setNotice('');
    try {
      const selected = recommendations.filter((_, index) => selectedRecommendations[index]);
      const result = await responseJson(await apiFetch(`${baseUrl}/template`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          project,
          recommendations: selected,
        }),
      }));
      setPlan(emptyPlan(
        { ...project, analysis },
        recommendations.map((item, index) => ({ ...item, _selected: !!selectedRecommendations[index] })),
        result.roadmap,
      ));
      setPlanId(null);
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setBusy(false);
    }
  };

  const openPlan = async (id) => {
    setBusy(true);
    setError('');
    try {
      const result = await responseJson(await apiFetch(`${baseUrl}/${id}`));
      setPlan(result.data.plan);
      setPlanId(result.data.id);
      setNotice(`Opened saved roadmap “${result.data.plan.title}”.`);
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setBusy(false);
    }
  };

  const updatePlan = (field, value) => setPlan((current) => ({ ...current, [field]: value }));
  const updateRoadmapMilestone = (milestoneId, field, value) => setPlan((current) => {
    const milestones = current.roadmap.milestones.map((milestone) => (
      milestone.id === milestoneId ? { ...milestone, [field]: value } : milestone
    ));
    const validDates = milestones
      .flatMap((milestone) => [milestone.start_date, milestone.due_date])
      .filter((dateValue) => /^\d{4}-\d{2}-\d{2}$/.test(dateValue || ''))
      .map((dateValue) => new Date(`${dateValue}T00:00:00Z`).getTime())
      .filter(Number.isFinite);
    const duration = validDates.length
      ? Math.max(1, Math.ceil((Math.max(...validDates) - Math.min(...validDates) + 86400000) / 604800000))
      : current.roadmap.total_duration_weeks;
    return {
      ...current,
      estimated_effort: {
        person_days: Math.round(milestones.reduce((total, milestone) => total + Number(milestone.effort_days || 0), 0) * 10) / 10,
        duration_weeks: duration,
      },
      roadmap: {
        ...current.roadmap,
        schedule_start: milestones.map((milestone) => milestone.start_date).sort()[0],
        total_duration_weeks: duration,
        total_effort_days: Math.round(milestones.reduce((total, milestone) => total + Number(milestone.effort_days || 0), 0) * 10) / 10,
        milestones,
      },
    };
  });
  const updateRoadmapRisk = (milestoneId, riskIndex, field, value) => setPlan((current) => ({
    ...current,
    roadmap: {
      ...current.roadmap,
      milestones: current.roadmap.milestones.map((milestone) => (
        milestone.id === milestoneId
          ? {
            ...milestone,
            risks: milestone.risks.map((risk, index) => (
              index === riskIndex ? { ...risk, [field]: value } : risk
            )),
          }
          : milestone
      )),
    },
  }));
  const addRoadmapRisk = (milestoneId) => setPlan((current) => ({
    ...current,
    roadmap: {
      ...current.roadmap,
      milestones: current.roadmap.milestones.map((milestone) => (
        milestone.id === milestoneId
          ? {
            ...milestone,
            risks: [...milestone.risks, {
              title: 'New risk',
              description: 'Describe a project-specific risk.',
              mitigation: 'Describe an action to reduce or respond to the risk.',
            }],
          }
          : milestone
      )),
    },
  }));
  const removeRoadmapRisk = (milestoneId, riskIndex) => setPlan((current) => ({
    ...current,
    roadmap: {
      ...current.roadmap,
      milestones: current.roadmap.milestones.map((milestone) => (
        milestone.id === milestoneId
          ? { ...milestone, risks: milestone.risks.filter((_, index) => index !== riskIndex) }
          : milestone
      )),
    },
  }));
  const generateRoadmapForPlan = async () => {
    setBusy(true);
    setError('');
    try {
      const linkedRecommendations = plan.recommendation_links?.length
        ? plan.recommendation_links.map((item) => ({
          id: item.recommendation_id,
          feature: item.feature,
          supporting_evidence_ids: item.evidence_ids || [],
        }))
        : recommendations.filter((_, index) => selectedRecommendations[index]);
      const result = await responseJson(await apiFetch(`${baseUrl}/template`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ project, recommendations: linkedRecommendations }),
      }));
      setPlan((current) => ({
        ...current,
        schema_version: 2,
        estimated_effort: {
          person_days: result.roadmap.total_effort_days,
          duration_weeks: result.roadmap.total_duration_weeks,
        },
        roadmap: result.roadmap,
      }));
      setNotice('Project milestone roadmap generated. Review owners, dates, risks, and dependencies before saving.');
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setBusy(false);
    }
  };
  const updateItem = (section, index, field, value) => {
    setPlan((current) => ({
      ...current,
      [section]: current[section].map((item, itemIndex) => (
        itemIndex === index
          ? { ...item, [field]: field === 'evidence_ids' ? parseEvidenceIds(value) : value }
          : item
      )),
    }));
  };
  const addItem = (section) => {
    const fields = SECTIONS.find((item) => item.key === section)?.fields || [];
    setPlan((current) => ({
      ...current,
      [section]: [...current[section], {
        ...Object.fromEntries(fields.map(([field]) => [field, ''])),
        evidence_ids: [],
      }],
    }));
  };
  const removeItem = (section, index) => setPlan((current) => ({
    ...current,
    [section]: current[section].filter((_, itemIndex) => itemIndex !== index),
  }));

  const savePlan = async () => {
    setBusy(true);
    setError('');
    setNotice('');
    try {
      const method = planId ? 'PUT' : 'POST';
      const url = planId ? `${baseUrl}/${planId}` : baseUrl;
      const result = await responseJson(await apiFetch(url, {
        method,
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ plan }),
      }));
      setPlan(result.data.plan);
      setPlanId(result.data.id);
      setNotice('Experiment plan saved.');
      await loadPlans();
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setBusy(false);
    }
  };

  const exportPlan = async (format) => {
    if (!planId) {
      setError('Save this plan before exporting it.');
      return;
    }
    setBusy(true);
    setError('');
    try {
      const response = await apiFetch(`${baseUrl}/${planId}/export?format=${format}`);
      if (!response.ok) {
        const result = await response.json();
        const message = typeof result.error === 'string' ? result.error : result.error?.message;
        throw new Error(message || 'Experiment plan export failed.');
      }
      const blob = await response.blob();
      const downloadUrl = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = downloadUrl;
      link.download = `experiment-plan-${planId}.${format === 'markdown' ? 'md' : 'json'}`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(downloadUrl);
      setNotice(`${format.toUpperCase()} export downloaded.`);
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setBusy(false);
    }
  };

  if (!projectId) {
    return (
      <div className="rounded-2xl border border-amber-200 bg-amber-50 p-6 text-sm text-amber-900 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-200">
        Save or open a project snapshot to create a project-scoped experiment plan.
      </div>
    );
  }

  return (
    <div className="space-y-5">
      <header className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="flex gap-3">
            <span className="rounded-xl bg-indigo-50 p-2.5 text-indigo-600 dark:bg-indigo-950 dark:text-indigo-300"><FlaskConical className="h-5 w-5" /></span>
            <div>
              <h2 className="text-lg font-extrabold text-slate-900 dark:text-white">Project milestone roadmap</h2>
              <p className="mt-1 text-sm text-slate-600 dark:text-slate-300">Review a project-level schedule, manage milestone owners and status in Kanban, and connect selected innovation recommendations.</p>
            </div>
          </div>
          <button type="button" onClick={startDraft} disabled={busy} className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-3 py-2 text-sm font-bold text-white hover:bg-indigo-500 disabled:opacity-50">
            <Plus className="h-4 w-4" /> New roadmap
          </button>
        </div>
        {recommendations.length > 0 && (
          <div className="mt-5 border-t border-slate-100 pt-4 dark:border-slate-800">
            <p className="mb-2 text-xs font-bold uppercase tracking-wide text-slate-500 dark:text-slate-400">Connect innovation recommendations</p>
            <div className="flex flex-wrap gap-2">
              {recommendations.map((item, index) => (
                <label key={item.id ?? `${item.feature}-${index}`} className="inline-flex max-w-full cursor-pointer items-start gap-2 rounded-lg border border-slate-200 px-3 py-2 text-xs dark:border-slate-700">
                  <input type="checkbox" checked={!!selectedRecommendations[index]} onChange={() => toggleRecommendation(index)} className="mt-0.5 accent-indigo-600" />
                  <span><strong>{item.feature}</strong><span className="block text-slate-500 dark:text-slate-400">Evidence IDs: {(item.supporting_evidence_ids || []).join(', ') || 'none attached'}</span></span>
                </label>
              ))}
            </div>
            <p className="mt-2 text-[11px] text-slate-500 dark:text-slate-400">Selected recommendations are copied into the draft as linked experiment baselines, including their evidence identifiers.</p>
          </div>
        )}
      </header>

      <section className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
        <h3 className="mb-3 flex items-center gap-2 font-bold text-slate-900 dark:text-white"><FolderOpen className="h-4 w-4" /> Saved roadmaps and plans</h3>
        {loading ? <p role="status" className="text-sm text-slate-500">Loading saved plans…</p> : savedPlans.length === 0 ? (
          <p className="text-sm text-slate-500 dark:text-slate-400">No saved roadmaps yet. Create a roadmap to set project milestones.</p>
        ) : (
          <ul className="space-y-2">
            {savedPlans.map((item) => (
              <li key={item.id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-100 px-3 py-2 dark:border-slate-800">
                <span className="text-sm font-semibold text-slate-800 dark:text-slate-200">{item.plan.title}</span>
                <button type="button" onClick={() => openPlan(item.id)} disabled={busy} className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-bold text-slate-700 hover:bg-slate-50 disabled:opacity-50 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800">Open</button>
              </li>
            ))}
          </ul>
        )}
      </section>

      {error && <div role="alert" className="flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 p-3 text-sm text-rose-800 dark:border-rose-900 dark:bg-rose-950/30 dark:text-rose-200"><AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />{error}</div>}
      {notice && <p role="status" className="rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-800 dark:border-emerald-900 dark:bg-emerald-950/30 dark:text-emerald-200">{notice}</p>}

      {plan && (
        <div className="space-y-4 rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 pb-4 dark:border-slate-800">
            <h3 className="font-extrabold text-slate-900 dark:text-white">{planId ? 'Edit saved roadmap' : 'New project roadmap'}</h3>
            <div className="flex flex-wrap gap-2">
              {planId && <>
                <button type="button" onClick={() => exportPlan('json')} disabled={busy} className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 px-3 py-2 text-xs font-bold hover:bg-slate-50 disabled:opacity-50 dark:border-slate-700 dark:hover:bg-slate-800"><Download className="h-3.5 w-3.5" /> JSON</button>
                <button type="button" onClick={() => exportPlan('markdown')} disabled={busy} className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 px-3 py-2 text-xs font-bold hover:bg-slate-50 disabled:opacity-50 dark:border-slate-700 dark:hover:bg-slate-800"><Download className="h-3.5 w-3.5" /> Markdown</button>
              </>}
              <button type="button" onClick={savePlan} disabled={busy} className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-2 text-xs font-bold text-white hover:bg-indigo-500 disabled:opacity-50"><Save className="h-3.5 w-3.5" /> {busy ? 'Saving…' : 'Save plan'}</button>
            </div>
          </div>

          <div className="grid gap-3 sm:grid-cols-2">
            <label className="text-xs font-semibold text-slate-600 dark:text-slate-300 sm:col-span-2">Plan title<input value={plan.title} onChange={(event) => updatePlan('title', event.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-white" /></label>
            <label className="text-xs font-semibold text-slate-600 dark:text-slate-300 sm:col-span-2">Project and experiment overview<textarea value={plan.overview} onChange={(event) => updatePlan('overview', event.target.value)} rows={3} className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-white" /></label>
            {plan.roadmap ? (
              <div className="grid gap-3 sm:col-span-2 sm:grid-cols-2">
                <div className="rounded-lg bg-indigo-50 p-3 text-xs dark:bg-indigo-950/40">
                  <strong className="text-slate-900 dark:text-white">Total milestone effort</strong>
                  <p className="mt-1 text-slate-600 dark:text-slate-300">{plan.estimated_effort.person_days} person-days</p>
                </div>
                <div className="rounded-lg bg-indigo-50 p-3 text-xs dark:bg-indigo-950/40">
                  <strong className="text-slate-900 dark:text-white">Roadmap duration</strong>
                  <p className="mt-1 text-slate-600 dark:text-slate-300">{plan.estimated_effort.duration_weeks} weeks</p>
                </div>
              </div>
            ) : (
              <>
                <label className="text-xs font-semibold text-slate-600 dark:text-slate-300">Estimated person-days<input type="number" min="0" value={plan.estimated_effort.person_days} onChange={(event) => updatePlan('estimated_effort', { ...plan.estimated_effort, person_days: Number(event.target.value) })} className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-950" /></label>
                <label className="text-xs font-semibold text-slate-600 dark:text-slate-300">Estimated duration (weeks)<input type="number" min="0" value={plan.estimated_effort.duration_weeks} onChange={(event) => updatePlan('estimated_effort', { ...plan.estimated_effort, duration_weeks: Number(event.target.value) })} className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-950" /></label>
              </>
            )}
          </div>

          {!plan.roadmap ? (
            <div className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm dark:border-amber-900 dark:bg-amber-950/30">
              <p className="text-amber-900 dark:text-amber-200">This saved plan predates the milestone roadmap.</p>
              <button type="button" onClick={generateRoadmapForPlan} disabled={busy} className="mt-3 rounded-lg bg-indigo-600 px-3 py-2 text-xs font-bold text-white disabled:opacity-50">
                Generate roadmap from this project
              </button>
            </div>
          ) : (
            <section aria-labelledby="roadmap-kanban-title" className="space-y-4 rounded-xl border border-indigo-200 p-4 dark:border-indigo-900">
              <div>
                <h4 id="roadmap-kanban-title" className="text-base font-bold text-slate-900 dark:text-white">Milestone Kanban</h4>
                <p className="mt-1 text-xs text-slate-600 dark:text-slate-400">
                  {plan.roadmap.project_level} · starts {plan.roadmap.schedule_start} · {plan.roadmap.total_duration_weeks} weeks · {plan.roadmap.total_effort_days} person-days
                </p>
                <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                  Submitted technologies: {plan.roadmap.technologies.join(', ') || 'None specified'}
                </p>
                <ul className="mt-2 list-inside list-disc text-xs text-slate-500 dark:text-slate-400">
                  {plan.roadmap.adjustment_notes.map((note) => <li key={note}>{note}</li>)}
                </ul>
              </div>

              <div className="grid gap-3 xl:grid-cols-4">
                {ROADMAP_COLUMNS.map((column) => {
                  const columnMilestones = plan.roadmap.milestones.filter((item) => item.status === column.key);
                  return (
                    <section key={column.key} className="min-w-0 rounded-xl bg-slate-50 p-3 dark:bg-slate-950/50">
                      <h5 className="mb-3 flex items-center justify-between text-xs font-bold text-slate-700 dark:text-slate-200">
                        {column.title}<span className="rounded-full bg-white px-2 py-0.5 text-slate-500 dark:bg-slate-800">{columnMilestones.length}</span>
                      </h5>
                      <div className="space-y-3">
                        {columnMilestones.map((milestone) => {
                          const milestoneIndex = plan.roadmap.milestones.findIndex((item) => item.id === milestone.id);
                          const priorMilestones = plan.roadmap.milestones.slice(0, milestoneIndex);
                          return (
                            <article key={milestone.id} className="space-y-3 rounded-lg border border-slate-200 bg-white p-3 dark:border-slate-800 dark:bg-slate-900">
                              <div className="flex items-start justify-between gap-2">
                                <div>
                                  <p className="text-[10px] font-bold uppercase tracking-wide text-indigo-600 dark:text-indigo-400">{milestone.key.replaceAll('_', ' ')}</p>
                                  <h6 className="mt-1 text-sm font-bold text-slate-900 dark:text-white">{milestone.title}</h6>
                                </div>
                                <select
                                  aria-label={`Status for ${milestone.title}`}
                                  value={milestone.status}
                                  onChange={(event) => updateRoadmapMilestone(milestone.id, 'status', event.target.value)}
                                  className="max-w-28 rounded-md border border-slate-300 bg-white px-1.5 py-1 text-[10px] dark:border-slate-700 dark:bg-slate-950"
                                >
                                  {ROADMAP_COLUMNS.map((item) => <option key={item.key} value={item.key}>{item.title}</option>)}
                                </select>
                              </div>
                              <label className="block text-[10px] font-semibold text-slate-500">Milestone details
                                <textarea value={milestone.description} onChange={(event) => updateRoadmapMilestone(milestone.id, 'description', event.target.value)} rows={3} className="mt-1 w-full rounded-md border border-slate-300 px-2 py-1.5 text-xs text-slate-800 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100" />
                              </label>
                              <div className="grid grid-cols-2 gap-2">
                                <label className="text-[10px] font-semibold text-slate-500">Start<input type="date" value={milestone.start_date} onChange={(event) => updateRoadmapMilestone(milestone.id, 'start_date', event.target.value)} className="mt-1 w-full rounded-md border border-slate-300 px-1.5 py-1.5 text-[11px] dark:border-slate-700 dark:bg-slate-950" /></label>
                                <label className="text-[10px] font-semibold text-slate-500">Due<input type="date" value={milestone.due_date} onChange={(event) => updateRoadmapMilestone(milestone.id, 'due_date', event.target.value)} className="mt-1 w-full rounded-md border border-slate-300 px-1.5 py-1.5 text-[11px] dark:border-slate-700 dark:bg-slate-950" /></label>
                                <label className="text-[10px] font-semibold text-slate-500">Effort (days)<input type="number" min="0" step="0.5" value={milestone.effort_days} onChange={(event) => updateRoadmapMilestone(milestone.id, 'effort_days', Number(event.target.value))} className="mt-1 w-full rounded-md border border-slate-300 px-1.5 py-1.5 text-[11px] dark:border-slate-700 dark:bg-slate-950" /></label>
                                <label className="text-[10px] font-semibold text-slate-500">Owner<input value={milestone.owner} onChange={(event) => updateRoadmapMilestone(milestone.id, 'owner', event.target.value)} placeholder="Assign an owner" className="mt-1 w-full rounded-md border border-slate-300 px-1.5 py-1.5 text-[11px] dark:border-slate-700 dark:bg-slate-950" /></label>
                              </div>
                              <fieldset>
                                <legend className="text-[10px] font-semibold text-slate-500">Depends on</legend>
                                {priorMilestones.length ? priorMilestones.map((prior) => (
                                  <label key={prior.id} className="mt-1 flex items-start gap-1.5 text-[10px] text-slate-600 dark:text-slate-300">
                                    <input
                                      type="checkbox"
                                      checked={milestone.depends_on.includes(prior.id)}
                                      onChange={(event) => updateRoadmapMilestone(
                                        milestone.id,
                                        'depends_on',
                                        event.target.checked
                                          ? [...milestone.depends_on, prior.id]
                                          : milestone.depends_on.filter((dependency) => dependency !== prior.id),
                                      )}
                                      className="mt-0.5 accent-indigo-600"
                                    />
                                    {prior.title}
                                  </label>
                                )) : <p className="mt-1 text-[10px] text-slate-400">No prerequisites</p>}
                              </fieldset>
                              {milestone.technologies.length > 0 && (
                                <p className="text-[10px] text-slate-500">Technologies: {milestone.technologies.join(', ')}</p>
                              )}
                              {milestone.recommendations.length > 0 && (
                                <div className="rounded-md bg-indigo-50 p-2 text-[10px] text-indigo-900 dark:bg-indigo-950/40 dark:text-indigo-200">
                                  <strong>Linked innovations</strong>
                                  {milestone.recommendations.map((recommendation) => (
                                    <p key={recommendation.id} className="mt-1">
                                      {recommendation.feature} · evidence {recommendation.evidence_ids.join(', ') || 'not attached'}
                                    </p>
                                  ))}
                                </div>
                              )}
                              <div className="space-y-2 border-t border-slate-100 pt-2 dark:border-slate-800">
                                <div className="flex items-center justify-between gap-2">
                                  <strong className="text-[10px] text-slate-600 dark:text-slate-300">Risks and mitigations</strong>
                                  <button type="button" onClick={() => addRoadmapRisk(milestone.id)} className="text-[10px] font-semibold text-indigo-600 dark:text-indigo-400">Add risk</button>
                                </div>
                                {milestone.risks.map((risk, riskIndex) => (
                                  <div key={`${milestone.id}-risk-${riskIndex}`} className="space-y-1 rounded-md bg-amber-50 p-2 dark:bg-amber-950/20">
                                    <input value={risk.title} onChange={(event) => updateRoadmapRisk(milestone.id, riskIndex, 'title', event.target.value)} aria-label="Risk title" className="w-full rounded border border-amber-200 bg-white px-1.5 py-1 text-[10px] dark:border-amber-900 dark:bg-slate-950" />
                                    <textarea value={risk.description} onChange={(event) => updateRoadmapRisk(milestone.id, riskIndex, 'description', event.target.value)} aria-label="Risk description" rows={2} className="w-full rounded border border-amber-200 bg-white px-1.5 py-1 text-[10px] dark:border-amber-900 dark:bg-slate-950" />
                                    <textarea value={risk.mitigation} onChange={(event) => updateRoadmapRisk(milestone.id, riskIndex, 'mitigation', event.target.value)} aria-label="Risk mitigation" rows={2} className="w-full rounded border border-amber-200 bg-white px-1.5 py-1 text-[10px] dark:border-amber-900 dark:bg-slate-950" />
                                    <button type="button" onClick={() => removeRoadmapRisk(milestone.id, riskIndex)} className="text-[10px] font-semibold text-rose-700 dark:text-rose-300">Remove risk</button>
                                  </div>
                                ))}
                              </div>
                            </article>
                          );
                        })}
                        {columnMilestones.length === 0 && <p className="rounded-lg border border-dashed border-slate-300 p-3 text-center text-[10px] text-slate-400 dark:border-slate-700">Move milestones here with their status control.</p>}
                      </div>
                    </section>
                  );
                })}
              </div>
            </section>
          )}

          <label className="block text-xs font-semibold text-slate-600 dark:text-slate-300">Plan-level evidence IDs (comma separated)<input value={(plan.evidence_ids || []).join(', ')} onChange={(event) => updatePlan('evidence_ids', parseEvidenceIds(event.target.value))} placeholder="e.g. 12, 18" className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-950" /></label>

          {SECTIONS.map((section) => (
            <section key={section.key} className="rounded-xl border border-slate-200 p-4 dark:border-slate-800">
              <div className="mb-3 flex items-center justify-between gap-2">
                <h4 className="text-sm font-bold text-slate-900 dark:text-white">{section.title}</h4>
                <button type="button" onClick={() => addItem(section.key)} aria-label={`Add ${section.title.toLowerCase()} item`} className="inline-flex items-center gap-1 rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs font-bold dark:border-slate-700"><Plus className="h-3.5 w-3.5" /> Add</button>
              </div>
              <div className="space-y-3">
                {plan[section.key].map((item, index) => (
                  <div key={`${section.key}-${index}`} className="grid gap-2 rounded-lg bg-slate-50 p-3 dark:bg-slate-950/60 sm:grid-cols-2">
                    {section.fields.map(([field, label]) => (
                      <label key={field} className="text-[11px] font-semibold text-slate-600 dark:text-slate-300">{label}
                        <input value={item[field]} onChange={(event) => updateItem(section.key, index, field, event.target.value)} className="mt-1 w-full rounded-md border border-slate-300 bg-white px-2.5 py-2 text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-white" />
                      </label>
                    ))}
                    <label className="text-[11px] font-semibold text-slate-600 dark:text-slate-300 sm:col-span-2">Evidence IDs<input value={(item.evidence_ids || []).join(', ')} onChange={(event) => updateItem(section.key, index, 'evidence_ids', event.target.value)} placeholder="Comma-separated evidence identifiers" className="mt-1 w-full rounded-md border border-slate-300 bg-white px-2.5 py-2 text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-white" /></label>
                    <button type="button" onClick={() => removeItem(section.key, index)} className="inline-flex items-center gap-1 justify-self-start text-[11px] font-semibold text-rose-700 dark:text-rose-300"><Trash2 className="h-3.5 w-3.5" /> Remove item</button>
                  </div>
                ))}
                {plan[section.key].length === 0 && <p className="text-xs text-slate-500">No items. Add one to specify this part of the plan.</p>}
              </div>
            </section>
          ))}

          <section className="rounded-xl border border-indigo-200 bg-indigo-50/60 p-4 dark:border-indigo-900 dark:bg-indigo-950/20">
            <h4 className="text-sm font-bold text-slate-900 dark:text-white">Linked innovation recommendations</h4>
            {plan.recommendation_links.length ? (
              <ul className="mt-2 space-y-2 text-xs">
                {plan.recommendation_links.map((item, index) => <li key={`${item.recommendation_id}-${index}`} className="rounded-lg bg-white p-3 dark:bg-slate-900"><strong>{item.feature}</strong><span className="block text-slate-500 dark:text-slate-400">Recommendation ID: {item.recommendation_id} · Evidence IDs: {item.evidence_ids.join(', ') || 'none'}</span></li>)}
              </ul>
            ) : <p className="mt-2 text-xs text-slate-600 dark:text-slate-400">No innovation recommendation is linked. Select recommendations above and create a new plan to connect their evidence.</p>}
          </section>
        </div>
      )}
    </div>
  );
}
