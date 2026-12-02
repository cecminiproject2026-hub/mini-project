import React, { useCallback, useEffect, useState } from 'react';
import { Activity, Check, LoaderCircle, RotateCcw, Trash2, X } from 'lucide-react';
import { apiFetch } from '../lib/api';

const API = import.meta.env.VITE_API_URL || '';
const ITEM_LABELS = {
  paper: 'Paper',
  dataset: 'Dataset',
  innovation: 'Innovation',
};

function FeedbackCount({ label, value }) {
  return (
    <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
      <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">{label}</p>
      <p className="mt-1 text-2xl font-black text-slate-900 dark:text-white">{value}</p>
    </div>
  );
}

export default function ProjectFeedbackTab({ projectId, user }) {
  const [dashboard, setDashboard] = useState(null);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  const loadDashboard = useCallback(async () => {
    if (!user || !projectId) return;
    setLoading(true);
    setError('');
    try {
      const response = await apiFetch(`${API}/api/projects/${projectId}/feedback`);
      const result = await response.json();
      if (!response.ok) {
        const message = typeof result.error === 'string' ? result.error : result.error?.message;
        throw new Error(message || 'Feedback activity could not be loaded.');
      }
      setDashboard(result);
    } catch (loadError) {
      setDashboard(null);
      setError(loadError.message || 'Feedback activity could not be loaded.');
    } finally {
      setLoading(false);
    }
  }, [projectId, user]);

  useEffect(() => {
    setDashboard(null);
    loadDashboard();
  }, [loadDashboard]);

  const updateFeedbackData = async (path, message, confirmText) => {
    if (!window.confirm(confirmText)) return;
    setBusy(true);
    setError('');
    setNotice('');
    try {
      const response = await apiFetch(`${API}${path}`, {
        method: 'DELETE',
      });
      const result = await response.json();
      if (!response.ok) {
        const errorMessage = typeof result.error === 'string' ? result.error : result.error?.message;
        throw new Error(errorMessage || 'Feedback data could not be updated.');
      }
      setNotice(result.message || message);
      await loadDashboard();
    } catch (updateError) {
      setError(updateError.message || 'Feedback data could not be updated.');
    } finally {
      setBusy(false);
    }
  };

  const summary = dashboard?.summary || {};
  const byType = summary.by_type || {};
  const history = dashboard?.history || [];

  return (
    <div className="space-y-5">
      <section className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
        <div className="flex items-start gap-3">
          <div className="rounded-xl bg-indigo-50 p-2 text-indigo-600 dark:bg-indigo-950/60 dark:text-indigo-400">
            <Activity className="h-5 w-5" />
          </div>
          <div>
            <h2 className="font-bold text-slate-900 dark:text-white">Project feedback and ranking activity</h2>
            <p className="mt-1 text-xs leading-relaxed text-slate-500 dark:text-slate-400">
              Your accept/reject feedback creates per-user preferences for future rankings across projects.
              It changes ordering only: source scores, evidence, and visibility are not changed.
            </p>
          </div>
        </div>
      </section>

      {!user && (
        <div role="status" className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-200">
          Sign in to view or manage your private project feedback.
        </div>
      )}

      {error && (
        <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 p-3 text-xs text-rose-700 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-300">
          {error}
        </div>
      )}
      {notice && (
        <div role="status" className="rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-xs text-emerald-800 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-300">
          {notice}
        </div>
      )}

      {user && loading && !dashboard && (
        <div role="status" className="flex items-center gap-2 rounded-xl border border-slate-200 bg-white p-4 text-xs text-slate-600 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-300">
          <LoaderCircle className="h-4 w-4 animate-spin text-indigo-500" />
          Loading your feedback activity…
        </div>
      )}

      {user && dashboard && (
        <>
          <section className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <FeedbackCount label="Feedback entries" value={summary.total || 0} />
            <FeedbackCount label="Accepted" value={summary.accepted || 0} />
            <FeedbackCount label="Rejected" value={summary.rejected || 0} />
            <FeedbackCount label="Active preferences" value={summary.active_preferences || 0} />
          </section>

          <section className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
            <h3 className="text-sm font-bold text-slate-900 dark:text-white">Feedback by item type</h3>
            <div className="mt-3 grid gap-2 sm:grid-cols-3">
              {Object.entries(ITEM_LABELS).map(([type, label]) => (
                <div key={type} className="rounded-lg bg-slate-50 p-3 text-xs dark:bg-slate-800">
                  <strong className="text-slate-800 dark:text-slate-200">{label}</strong>
                  <p className="mt-1 text-slate-500 dark:text-slate-400">
                    {byType[type]?.accepted || 0} accepted · {byType[type]?.rejected || 0} rejected
                  </p>
                </div>
              ))}
            </div>
          </section>

          <section className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h3 className="text-sm font-bold text-slate-900 dark:text-white">Privacy and data controls</h3>
                <p className="mt-1 max-w-2xl text-xs text-slate-500 dark:text-slate-400">
                  This history is private to you within this project. Preferences are stored on your account
                  and can affect rankings across projects. Resetting preferences keeps history; deleting all
                  feedback removes your history and preferences across projects.
                </p>
              </div>
              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => updateFeedbackData(
                    '/api/me/feedback/preferences',
                    'Preferences reset.',
                    'Reset your ranking preferences across all projects? Your feedback history will remain.',
                  )}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800"
                >
                  <RotateCcw className="h-3.5 w-3.5" />
                  Reset preferences
                </button>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => updateFeedbackData(
                    '/api/me/feedback',
                    'Feedback history and preferences deleted.',
                    'Delete all of your feedback history and ranking preferences across projects? This cannot be undone.',
                  )}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-rose-200 px-3 py-2 text-xs font-semibold text-rose-700 hover:bg-rose-50 disabled:opacity-50 dark:border-rose-900 dark:text-rose-300 dark:hover:bg-rose-950/40"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                  Delete all my feedback
                </button>
              </div>
            </div>
          </section>

          <section className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
            <div className="flex items-center justify-between gap-3">
              <div>
                <h3 className="text-sm font-bold text-slate-900 dark:text-white">Recent feedback history</h3>
                <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">Showing the latest {history.length} entries, ordered by time.</p>
              </div>
              {loading && <LoaderCircle className="h-4 w-4 animate-spin text-indigo-500" aria-label="Loading feedback" />}
            </div>
            {history.length === 0 ? (
              <p className="mt-4 rounded-lg bg-slate-50 p-4 text-xs text-slate-500 dark:bg-slate-800 dark:text-slate-400">
                No feedback has been recorded for this project.
              </p>
            ) : (
              <ol className="mt-4 space-y-3">
                {history.map((entry) => (
                  <li key={entry.id} className="rounded-xl border border-slate-100 p-3 dark:border-slate-800">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className={`inline-flex items-center gap-1 rounded-full px-2 py-1 text-[10px] font-bold ${entry.decision === 'accepted' ? 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300' : 'bg-rose-100 text-rose-800 dark:bg-rose-950 dark:text-rose-300'}`}>
                        {entry.decision === 'accepted' ? <Check className="h-3 w-3" /> : <X className="h-3 w-3" />}
                        {entry.decision}
                      </span>
                      <span className="text-[10px] font-semibold uppercase text-slate-500 dark:text-slate-400">{ITEM_LABELS[entry.item_type] || entry.item_type}</span>
                      <time className="ml-auto text-[10px] text-slate-400" dateTime={entry.created_at}>
                        {entry.created_at ? new Date(entry.created_at).toLocaleString() : 'Time unavailable'}
                      </time>
                    </div>
                    <p className="mt-2 text-xs font-semibold text-slate-800 dark:text-slate-200">{entry.item_title}</p>
                    {entry.reason && <p className="mt-1 text-xs text-slate-600 dark:text-slate-300">{entry.reason}</p>}
                    {entry.source_url && (
                      <a href={entry.source_url} target="_blank" rel="noreferrer" className="mt-1 inline-block break-all text-[10px] text-indigo-600 hover:underline dark:text-indigo-400">
                        {entry.source_url}
                      </a>
                    )}
                  </li>
                ))}
              </ol>
            )}
          </section>
        </>
      )}
    </div>
  );
}
