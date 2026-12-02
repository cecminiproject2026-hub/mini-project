import React, { useEffect, useMemo, useState } from 'react';
import {
  Archive,
  Check,
  ChevronDown,
  Clock3,
  Download,
  GitCompareArrows,
  History,
  LoaderCircle,
  RotateCcw,
  Trash2
} from 'lucide-react';
import { apiFetch } from '../lib/api';

const API = import.meta.env.VITE_API_URL || '';

async function requestJson(url, options) {
  const response = await apiFetch(url, options);
  const result = await response.json();
  if (!response.ok) {
    const message = typeof result.error === 'string' ? result.error : result.error?.message;
    throw new Error(message || 'Snapshot request failed.');
  }
  return result;
}

function SourceStatus({ status }) {
  const entries = Object.entries(status || {});
  if (!entries.length) return <span className="text-slate-400">Unavailable</span>;
  return (
    <div className="flex flex-wrap gap-1.5">
      {entries.map(([source, detail]) => (
        <span
          key={source}
          title={detail.error || `${detail.results || 0} results`}
          className={`rounded-md px-2 py-1 text-[10px] font-semibold ${
            detail.status === 'available'
              ? 'bg-emerald-50 text-emerald-700 dark:bg-emerald-950/50 dark:text-emerald-300'
              : detail.status === 'unavailable'
                ? 'bg-rose-50 text-rose-700 dark:bg-rose-950/50 dark:text-rose-300'
                : 'bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300'
          }`}
        >
          {source}: {detail.status.replace('_', ' ')} ({detail.results || 0})
        </span>
      ))}
    </div>
  );
}

function DatasetStatus({ status }) {
  const text = status?.status === 'searched'
    ? `Searched · ${status.results || 0} results`
    : 'Not searched for this snapshot';
  return (
    <span
      title={status?.message || status?.source || ''}
      className="rounded-md bg-slate-100 px-2 py-1 text-[10px] font-semibold text-slate-600 dark:bg-slate-800 dark:text-slate-300"
    >
      {status?.source || 'Dataset source'}: {text}
    </span>
  );
}

function ScoreComparison({ left, right }) {
  const leftScores = left.analysis?.evaluation || {};
  const rightScores = right.analysis?.evaluation || {};
  const scoreNames = [...new Set([...Object.keys(leftScores), ...Object.keys(rightScores)])];
  return (
    <div className="grid gap-2 sm:grid-cols-2">
      {scoreNames.map((name) => {
        const oldScore = Number(leftScores[name] ?? 0);
        const newScore = Number(rightScores[name] ?? 0);
        const delta = newScore - oldScore;
        return (
          <div key={name} className="flex items-center justify-between rounded-lg bg-slate-50 p-3 text-xs dark:bg-slate-800/70">
            <span className="capitalize text-slate-600 dark:text-slate-300">{name.replaceAll('_', ' ')}</span>
            <span className="font-bold text-slate-900 dark:text-white">
              {oldScore} → {newScore}
              <span className={`ml-2 ${delta > 0 ? 'text-emerald-600' : delta < 0 ? 'text-rose-600' : 'text-slate-400'}`}>
                ({delta > 0 ? '+' : ''}{delta})
              </span>
            </span>
          </div>
        );
      })}
    </div>
  );
}

function ProjectComparison({ left, right }) {
  const fields = [
    ['title', 'Title'],
    ['domain', 'Domain'],
    ['project_level', 'Project level'],
    ['technologies', 'Technologies'],
  ];
  return (
    <div className="space-y-2">
      {fields.map(([key, label]) => {
        const oldValue = left.project?.[key];
        const newValue = right.project?.[key];
        const oldText = Array.isArray(oldValue) ? oldValue.join(', ') : oldValue || '—';
        const newText = Array.isArray(newValue) ? newValue.join(', ') : newValue || '—';
        const changed = oldText !== newText;
        return (
          <div key={key} className="grid gap-1 rounded-lg bg-white p-3 text-xs dark:bg-slate-900 sm:grid-cols-[110px_1fr_1fr]">
            <span className="font-semibold text-slate-600 dark:text-slate-300">{label}</span>
            <span className={changed ? 'text-amber-700 dark:text-amber-300' : 'text-slate-500'}>Earlier: {oldText}</span>
            <span className={changed ? 'font-semibold text-indigo-700 dark:text-indigo-300' : 'text-slate-500'}>Later: {newText}</span>
          </div>
        );
      })}
      <div className="grid gap-1 rounded-lg bg-white p-3 text-xs dark:bg-slate-900 sm:grid-cols-[110px_1fr_1fr]">
        <span className="font-semibold text-slate-600 dark:text-slate-300">Description</span>
        <span className="line-clamp-4 break-words text-slate-500">Earlier: {left.project?.description || '—'}</span>
        <span className="line-clamp-4 break-words text-slate-500">Later: {right.project?.description || '—'}</span>
      </div>
    </div>
  );
}

export default function SnapshotsTab({ projectId, onProjectChange, onRestore }) {
  const [projects, setProjects] = useState([]);
  const [snapshots, setSnapshots] = useState([]);
  const [selectedIds, setSelectedIds] = useState([]);
  const [comparison, setComparison] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  const selectedProject = useMemo(
    () => projects.find((project) => String(project.id) === String(projectId)),
    [projects, projectId]
  );

  const loadProjects = async () => {
    try {
      const result = await requestJson(`${API}/api/projects`);
      setProjects(result.projects || []);
    } catch (requestError) {
      setError(requestError.message);
    }
  };

  const loadSnapshots = async (id) => {
    if (!id) {
      setSnapshots([]);
      return;
    }
    setBusy(true);
    setError('');
    try {
      const result = await requestJson(`${API}/api/projects/${id}/snapshots`);
      setSnapshots(result.snapshots || []);
      setSelectedIds([]);
      setComparison(null);
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setBusy(false);
    }
  };

  useEffect(() => {
    loadProjects();
  }, []);

  useEffect(() => {
    loadSnapshots(projectId);
  }, [projectId]);

  const chooseProject = async (event) => {
    const id = event.target.value;
    setComparison(null);
    setNotice('');
    if (!id) {
      onProjectChange(null);
      onRestore(null);
      return;
    }
    onProjectChange(id);
    setBusy(true);
    setError('');
    try {
      const result = await requestJson(`${API}/api/projects/${id}`);
      onRestore(result.latest_snapshot || { project: result.project, analysis: null }, false);
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setBusy(false);
    }
  };

  const toggleSelected = (id) => {
    setSelectedIds((current) => current.includes(id)
      ? current.filter((selected) => selected !== id)
      : current.length < 2 ? [...current, id] : [current[1], id]);
  };

  const compareSelected = async () => {
    if (selectedIds.length !== 2) return;
    setBusy(true);
    setError('');
    try {
      const params = new URLSearchParams({ left: selectedIds[0], right: selectedIds[1] });
      const result = await requestJson(`${API}/api/projects/${projectId}/snapshots/compare?${params}`);
      setComparison(result.left.version <= result.right.version
        ? result
        : { left: result.right, right: result.left });
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setBusy(false);
    }
  };

  const updateArchive = async (snapshot) => {
    setBusy(true);
    setError('');
    setNotice('');
    try {
      await requestJson(`${API}/api/projects/${projectId}/snapshots/${snapshot.id}/archive`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ archived: !snapshot.archived }),
      });
      await loadSnapshots(projectId);
      await loadProjects();
      setNotice(snapshot.archived ? 'Snapshot unarchived.' : 'Snapshot archived.');
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setBusy(false);
    }
  };

  const deleteSnapshot = async (snapshot) => {
    if (!window.confirm(`Permanently delete snapshot v${snapshot.version}?`)) return;
    setBusy(true);
    setError('');
    setNotice('');
    try {
      await requestJson(`${API}/api/projects/${projectId}/snapshots/${snapshot.id}`, { method: 'DELETE' });
      await loadSnapshots(projectId);
      await loadProjects();
      setNotice(`Snapshot v${snapshot.version} deleted.`);
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setBusy(false);
    }
  };

  const restoreSnapshot = async (snapshot) => {
    setBusy(true);
    setError('');
    setNotice('');
    try {
      const result = await requestJson(
        `${API}/api/projects/${projectId}/snapshots/${snapshot.id}/restore`,
        { method: 'POST' }
      );
      onRestore(result.snapshot);
      setNotice(`Restored snapshot v${snapshot.version}. The saved project form and source metadata are unchanged.`);
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-5">
      <section className="rounded-2xl border border-slate-200/80 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900">
        <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <div className="flex items-center gap-2">
              <History className="h-5 w-5 text-indigo-500" />
              <h2 className="font-bold text-slate-900 dark:text-white">Analysis snapshots</h2>
            </div>
            <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
              Each successful live analysis is stored as a complete, versioned project snapshot.
            </p>
          </div>
          <label className="relative min-w-56">
            <span className="sr-only">Select project history</span>
            <select
              value={projectId || ''}
              onChange={chooseProject}
              className="w-full appearance-none rounded-xl border border-slate-200 bg-white py-2.5 pl-3 pr-9 text-xs font-semibold text-slate-800 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100"
            >
              <option value="">Select a saved project</option>
              {projects.map((project) => (
                <option key={project.id} value={project.id}>{project.title}</option>
              ))}
            </select>
            <ChevronDown className="pointer-events-none absolute right-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
          </label>
        </div>
      </section>

      {error && <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 p-3 text-xs text-rose-700 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-300">{error}</div>}
      {notice && <div role="status" className="rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-xs text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-300">{notice}</div>}

      {selectedProject && (
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="text-xs text-slate-500 dark:text-slate-400">
            Project <strong className="text-slate-800 dark:text-slate-200">{selectedProject.title}</strong>
            <span className="ml-2">{snapshots.length} snapshot{snapshots.length === 1 ? '' : 's'}</span>
          </div>
          <button
            type="button"
            onClick={compareSelected}
            disabled={busy || selectedIds.length !== 2}
            className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-3 py-2 text-xs font-bold text-white disabled:cursor-not-allowed disabled:opacity-50"
          >
            <GitCompareArrows className="h-4 w-4" /> Compare selected
          </button>
        </div>
      )}

      {busy && <div className="flex items-center gap-2 text-xs text-slate-500"><LoaderCircle className="h-4 w-4 animate-spin" /> Loading snapshot data...</div>}

      {!projectId && !busy && (
        <div className="rounded-2xl border border-dashed border-slate-300 bg-white p-8 text-center dark:border-slate-700 dark:bg-slate-900">
          <History className="mx-auto mb-3 h-8 w-8 text-slate-400" />
          <p className="text-sm font-bold text-slate-800 dark:text-slate-200">Choose a saved project</p>
          <p className="mt-1 text-xs text-slate-500">Run a live analysis to create a project and its first snapshot.</p>
        </div>
      )}

      {projectId && !busy && snapshots.length === 0 && (
        <div className="rounded-2xl border border-dashed border-slate-300 bg-white p-8 text-center dark:border-slate-700 dark:bg-slate-900">
          <Clock3 className="mx-auto mb-3 h-8 w-8 text-slate-400" />
          <p className="text-sm font-bold text-slate-800 dark:text-slate-200">No snapshots yet</p>
          <p className="mt-1 text-xs text-slate-500">The next successful live analysis will be saved here.</p>
        </div>
      )}

      {comparison && (
        <section className="space-y-4 rounded-2xl border border-indigo-200 bg-indigo-50/50 p-5 dark:border-indigo-900 dark:bg-indigo-950/20">
          <div className="flex items-center justify-between gap-3">
            <h3 className="font-bold text-slate-900 dark:text-white">Snapshot comparison</h3>
            <button type="button" onClick={() => setComparison(null)} className="text-xs font-semibold text-indigo-600 hover:underline dark:text-indigo-300">Close comparison</button>
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            {[comparison.left, comparison.right].map((snapshot) => (
              <div key={snapshot.id} className="rounded-xl border border-slate-200 bg-white p-4 text-xs dark:border-slate-800 dark:bg-slate-900">
                <p className="font-bold text-slate-900 dark:text-white">v{snapshot.version} · {snapshot.mode === 'demo' ? 'Demo' : 'Live'}</p>
                <p className="mt-1 text-slate-500">{new Date(snapshot.created_at).toLocaleString()}</p>
                <p className="mt-3 font-semibold text-slate-700 dark:text-slate-200">{snapshot.project?.title}</p>
                <p className="mt-1 line-clamp-3 text-slate-500">{snapshot.project?.description}</p>
                <p className="mt-3 text-slate-600 dark:text-slate-300">{snapshot.analysis?.papers?.length || 0} research papers · {snapshot.analysis?.research_gaps?.length || 0} research gaps</p>
                <div className="mt-3 space-y-2">
                  <SourceStatus status={snapshot.source_status} />
                  <DatasetStatus status={snapshot.dataset_status} />
                </div>
              </div>
            ))}
          </div>
          <div>
            <h4 className="mb-2 text-xs font-bold uppercase tracking-wide text-slate-500">Project form changes</h4>
            <ProjectComparison left={comparison.left} right={comparison.right} />
          </div>
          <div>
            <h4 className="mb-2 text-xs font-bold uppercase tracking-wide text-slate-500">Evaluation score changes</h4>
            <ScoreComparison left={comparison.left} right={comparison.right} />
          </div>
        </section>
      )}

      <div className="space-y-3">
        {snapshots.map((snapshot) => (
          <article key={snapshot.id} className={`rounded-2xl border bg-white p-4 shadow-xs dark:bg-slate-900 ${snapshot.archived ? 'border-slate-300 opacity-75 dark:border-slate-700' : 'border-slate-200/80 dark:border-slate-800'}`}>
            <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2">
                  <input
                    type="checkbox"
                    aria-label={`Select snapshot version ${snapshot.version} for comparison`}
                    checked={selectedIds.includes(snapshot.id)}
                    onChange={() => toggleSelected(snapshot.id)}
                    className="h-4 w-4 accent-indigo-600"
                  />
                  <h3 className="font-bold text-slate-900 dark:text-white">Version {snapshot.version}</h3>
                  <span className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${snapshot.mode === 'demo' ? 'bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-300' : 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300'}`}>
                    {snapshot.mode === 'demo' ? 'DEMO' : 'LIVE'}
                  </span>
                  {snapshot.archived && <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-bold text-slate-500 dark:bg-slate-800">ARCHIVED</span>}
                </div>
                <p className="ml-6 mt-1 flex items-center gap-1 text-[11px] text-slate-500 dark:text-slate-400">
                  <Clock3 className="h-3.5 w-3.5" /> {new Date(snapshot.created_at).toLocaleString()}
                </p>
                <div className="ml-6 mt-3 space-y-2">
                  <SourceStatus status={snapshot.source_status} />
                  <DatasetStatus status={snapshot.dataset_status} />
                </div>
              </div>
              <div className="ml-6 flex flex-wrap gap-2 sm:ml-0 sm:justify-end">
                <button type="button" onClick={() => restoreSnapshot(snapshot)} disabled={busy} className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-2.5 py-2 text-[11px] font-bold text-white disabled:opacity-50">
                  <RotateCcw className="h-3.5 w-3.5" /> Restore
                </button>
                <a href={`${API}/api/projects/${projectId}/snapshots/${snapshot.id}/export`} className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 px-2.5 py-2 text-[11px] font-semibold text-slate-700 dark:border-slate-700 dark:text-slate-200">
                  <Download className="h-3.5 w-3.5" /> JSON
                </a>
                <button type="button" onClick={() => updateArchive(snapshot)} disabled={busy} title={snapshot.archived ? 'Unarchive snapshot' : 'Archive snapshot'} className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 px-2.5 py-2 text-[11px] font-semibold text-slate-700 disabled:opacity-50 dark:border-slate-700 dark:text-slate-200">
                  {snapshot.archived ? <Check className="h-3.5 w-3.5" /> : <Archive className="h-3.5 w-3.5" />}
                  {snapshot.archived ? 'Unarchive' : 'Archive'}
                </button>
                <button type="button" onClick={() => deleteSnapshot(snapshot)} disabled={busy} title="Permanently delete snapshot" className="inline-flex items-center gap-1.5 rounded-lg border border-rose-200 px-2.5 py-2 text-[11px] font-semibold text-rose-700 disabled:opacity-50 dark:border-rose-900 dark:text-rose-300">
                  <Trash2 className="h-3.5 w-3.5" /> Delete
                </button>
              </div>
            </div>
          </article>
        ))}
      </div>
    </div>
  );
}
