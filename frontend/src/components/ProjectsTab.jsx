import React, { useEffect, useState } from 'react';
import { AlertTriangle, ExternalLink, LoaderCircle, Search, Star, Trash2 } from 'lucide-react';
import { apiFetch } from '../lib/api';
import GithubIcon from './GithubIcon';

const API = import.meta.env.VITE_API_URL || '';

function messageFrom(payload, fallback) {
  return typeof payload?.error === 'string'
    ? payload.error
    : payload?.error?.message || fallback;
}

function formatDate(value) {
  if (!value) return 'Unavailable';
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? 'Unavailable' : date.toLocaleDateString();
}

export default function ProjectsTab({ form, projectId }) {
  const [query, setQuery] = useState('');
  const [result, setResult] = useState(null);
  const [references, setReferences] = useState([]);
  const [busy, setBusy] = useState(false);
  const [pendingId, setPendingId] = useState(null);
  const [error, setError] = useState('');
  const [referenceError, setReferenceError] = useState('');

  useEffect(() => {
    const suggested = [form.title, form.domain, ...(form.technologies || []).slice(0, 5)]
      .filter(Boolean)
      .join(' ');
    setQuery(suggested);
  }, [form.title, form.domain, form.technologies]);

  useEffect(() => {
    let active = true;
    setReferences([]);
    setReferenceError('');
    if (!projectId) return () => { active = false; };

    apiFetch(`${API}/api/projects/${projectId}/repository-references`)
      .then(async (response) => {
        const payload = await response.json();
        if (!response.ok) throw new Error(messageFrom(payload, 'Saved repositories could not be loaded.'));
        if (active) setReferences(payload.references || []);
      })
      .catch((loadError) => {
        if (active) setReferenceError(loadError.message);
      });
    return () => { active = false; };
  }, [projectId]);

  const search = async (event) => {
    event.preventDefault();
    setBusy(true);
    setError('');
    setResult(null);
    try {
      const response = await apiFetch(`${API}/api/github/repositories/search`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ...form, q: query, limit: 5 }),
      });
      const payload = await response.json();
      if (!response.ok) throw new Error(messageFrom(payload, 'GitHub repository search failed.'));
      setResult(payload.data);
    } catch (searchError) {
      setError(searchError.message || 'GitHub repository search failed.');
    } finally {
      setBusy(false);
    }
  };

  const saveReference = async (repository) => {
    setPendingId(repository.id);
    setReferenceError('');
    try {
      const response = await apiFetch(`${API}/api/projects/${projectId}/repository-references`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ repository }),
      });
      const payload = await response.json();
      if (!response.ok) throw new Error(messageFrom(payload, 'Repository could not be saved.'));
      setReferences((current) => (
        current.some((item) => item.id === repository.id)
          ? current
          : [payload.reference, ...current]
      ));
    } catch (saveError) {
      setReferenceError(saveError.message || 'Repository could not be saved.');
    } finally {
      setPendingId(null);
    }
  };

  const removeReference = async (reference) => {
    setPendingId(reference.id);
    setReferenceError('');
    try {
      const response = await apiFetch(
        `${API}/api/projects/${projectId}/repository-references/${reference.reference_id}`,
        { method: 'DELETE' },
      );
      const payload = await response.json();
      if (!response.ok) throw new Error(messageFrom(payload, 'Saved repository could not be removed.'));
      setReferences((current) => current.filter((item) => item.id !== reference.id));
    } catch (removeError) {
      setReferenceError(removeError.message || 'Saved repository could not be removed.');
    } finally {
      setPendingId(null);
    }
  };

  return (
    <div className="space-y-5">
      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900">
        <div className="flex items-start gap-3">
          <span className="rounded-xl bg-slate-900 p-2 text-white dark:bg-white dark:text-slate-900">
            <GithubIcon className="h-5 w-5" />
          </span>
          <div>
            <h3 className="text-lg font-bold text-slate-900 dark:text-white">Existing GitHub projects</h3>
            <p className="mt-1 max-w-3xl text-xs leading-relaxed text-slate-500 dark:text-slate-400">
              Compare public repositories by implementation signals, reuse potential, maintenance, and licensing.
              Search terms are sent to GitHub’s public API.
            </p>
          </div>
        </div>

        <form onSubmit={search} className="mt-5 flex flex-col gap-2 sm:flex-row">
          <label className="sr-only" htmlFor="github-repository-query">Repository search terms</label>
          <input
            id="github-repository-query"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            maxLength={220}
            placeholder="Project title, domain, and technologies"
            className="min-w-0 flex-1 rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-900 outline-none focus:border-indigo-500 dark:border-slate-700 dark:bg-slate-800 dark:text-white"
          />
          <button
            type="submit"
            disabled={busy || !query.trim()}
            className="inline-flex items-center justify-center gap-2 rounded-xl bg-indigo-600 px-4 py-2.5 text-sm font-bold text-white hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {busy ? <LoaderCircle className="h-4 w-4 animate-spin" /> : <Search className="h-4 w-4" />}
            {busy ? 'Searching GitHub…' : 'Search repositories'}
          </button>
        </form>

        {error && <p role="alert" className="mt-3 text-sm text-rose-700 dark:text-rose-300">{error}</p>}
        {result?.provider_status?.status === 'rate_limited' && (
          <div role="status" className="mt-4 rounded-xl border border-amber-300 bg-amber-50 p-3 text-xs text-amber-900 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-200">
            <strong>GitHub API rate limit reached.</strong>{' '}
            {result.provider_status.retry_after
              ? `Try again in about ${result.provider_status.retry_after} seconds.`
              : 'Try again later or configure a GitHub token to increase the API quota.'}
            {result.provider_status.remaining !== undefined && result.provider_status.remaining !== null
              ? ` Remaining requests: ${result.provider_status.remaining}.`
              : ''}
            {result.repositories?.length ? ' Showing repositories fetched before the limit was reached.' : ''}
          </div>
        )}
        {result?.provider_status?.status === 'unavailable' && (
          <p role="alert" className="mt-3 text-sm text-rose-700 dark:text-rose-300">
            {result.provider_status.message || 'GitHub could not be reached. Please try again later.'}
          </p>
        )}

        <p className="mt-4 flex items-start gap-2 rounded-xl bg-indigo-50 p-3 text-xs text-indigo-900 dark:bg-indigo-950/40 dark:text-indigo-200">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
          Repository similarity compares project and implementation metadata only. It is not academic novelty,
          prior-art, or patentability assessment.
        </p>
      </section>

      {referenceError && (
        <p role="alert" className="rounded-xl border border-rose-200 bg-rose-50 p-3 text-sm text-rose-800 dark:border-rose-900 dark:bg-rose-950/30 dark:text-rose-200">
          {referenceError}
        </p>
      )}

      {projectId && references.length > 0 && (
        <section className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
          <h4 className="font-bold text-slate-900 dark:text-white">Saved project references ({references.length})</h4>
          <ul className="mt-3 divide-y divide-slate-100 dark:divide-slate-800">
            {references.map((reference) => (
              <li key={reference.reference_id} className="flex items-center justify-between gap-3 py-3">
                <a
                  href={reference.url}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex min-w-0 items-center gap-2 text-sm font-semibold text-indigo-600 hover:underline dark:text-indigo-400"
                >
                  <span className="truncate">{reference.full_name}</span>
                  <ExternalLink className="h-3.5 w-3.5 shrink-0" />
                </a>
                <button
                  type="button"
                  disabled={pendingId === reference.id}
                  onClick={() => removeReference(reference)}
                  className="inline-flex shrink-0 items-center gap-1 rounded-lg px-2 py-1 text-xs text-slate-500 hover:bg-slate-100 hover:text-rose-600 disabled:opacity-50 dark:hover:bg-slate-800"
                  aria-label={`Remove ${reference.full_name} from saved references`}
                >
                  <Trash2 className="h-3.5 w-3.5" /> Remove
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}

      {result?.repositories?.length > 0 && (
        <section className="space-y-4">
          <h4 className="font-bold text-slate-900 dark:text-white">
            Repository review cards ({result.repositories.length})
          </h4>
          {result.repositories.map((repository) => {
            const isSaved = references.some((item) => item.id === repository.id);
            return (
              <article key={repository.id} className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900">
                <div className="flex flex-col justify-between gap-3 sm:flex-row">
                  <div className="min-w-0">
                    <a
                      href={repository.url}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-2 text-base font-bold text-indigo-600 hover:underline dark:text-indigo-400"
                    >
                      <span className="truncate">{repository.full_name}</span>
                      <ExternalLink className="h-4 w-4 shrink-0" />
                    </a>
                    <p className="mt-1 text-sm text-slate-600 dark:text-slate-300">
                      {repository.description || 'No repository description provided.'}
                    </p>
                  </div>
                  {projectId ? (
                    <button
                      type="button"
                      disabled={pendingId === repository.id || isSaved}
                      onClick={() => saveReference(repository)}
                      className="h-fit shrink-0 rounded-lg border border-indigo-200 px-3 py-2 text-xs font-bold text-indigo-700 hover:bg-indigo-50 disabled:cursor-not-allowed disabled:opacity-60 dark:border-indigo-900 dark:text-indigo-300 dark:hover:bg-indigo-950/40"
                    >
                      {isSaved ? 'Saved reference' : pendingId === repository.id ? 'Saving…' : 'Save reference'}
                    </button>
                  ) : (
                    <span className="h-fit shrink-0 rounded-lg bg-slate-100 px-3 py-2 text-xs text-slate-500 dark:bg-slate-800">
                      Run or select a project to save
                    </span>
                  )}
                </div>

                <div className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                  <div className="rounded-xl bg-slate-50 p-3 dark:bg-slate-800/60">
                    <p className="text-[10px] font-bold uppercase tracking-wide text-slate-500">Popularity</p>
                    <p className="mt-1 flex items-center gap-3 text-sm font-semibold text-slate-800 dark:text-slate-100">
                      <span><Star className="mr-1 inline h-3.5 w-3.5 text-amber-500" />{repository.stars.toLocaleString()} stars</span>
                      <span>{repository.forks.toLocaleString()} forks</span>
                    </p>
                  </div>
                  <div className="rounded-xl bg-slate-50 p-3 dark:bg-slate-800/60">
                    <p className="text-[10px] font-bold uppercase tracking-wide text-slate-500">License</p>
                    <p className="mt-1 text-sm font-semibold text-slate-800 dark:text-slate-100">
                      {repository.license.name || repository.license.spdx_id || 'Unknown'}
                    </p>
                  </div>
                  <div className="rounded-xl bg-slate-50 p-3 dark:bg-slate-800/60">
                    <p className="text-[10px] font-bold uppercase tracking-wide text-slate-500">Primary language</p>
                    <p className="mt-1 text-sm font-semibold text-slate-800 dark:text-slate-100">{repository.language || 'Not reported'}</p>
                  </div>
                  <div className="rounded-xl bg-slate-50 p-3 dark:bg-slate-800/60">
                    <p className="text-[10px] font-bold uppercase tracking-wide text-slate-500">Similarity (metadata)</p>
                    <p className="mt-1 text-sm font-semibold text-slate-800 dark:text-slate-100">
                      {repository.implementation_comparison.similarity_score}%
                      <span className="ml-1 text-xs font-normal text-slate-500">term overlap</span>
                    </p>
                  </div>
                </div>

                {(repository.license_warning || repository.maintenance_risk.level !== 'low') && (
                  <div className="mt-3 space-y-2">
                    {repository.license_warning && (
                      <p className="rounded-lg border border-amber-200 bg-amber-50 p-2.5 text-xs text-amber-900 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-200">
                        <strong>License review:</strong> {repository.license_warning}
                      </p>
                    )}
                    {repository.maintenance_risk.level !== 'low' && (
                      <p className="rounded-lg border border-rose-200 bg-rose-50 p-2.5 text-xs text-rose-900 dark:border-rose-900 dark:bg-rose-950/30 dark:text-rose-200">
                        <strong>Maintenance risk: {repository.maintenance_risk.level}.</strong>{' '}
                        {repository.maintenance_risk.reasons.join(' ')}
                      </p>
                    )}
                  </div>
                )}

                <div className="mt-4 grid gap-4 md:grid-cols-2">
                  <div>
                    <h5 className="text-xs font-bold uppercase tracking-wide text-slate-500">Implementation comparison</h5>
                    <p className="mt-1 text-sm text-slate-700 dark:text-slate-200">
                      {repository.implementation_comparison.summary}
                    </p>
                    <p className="mt-1 text-xs text-slate-500">
                      Potentially reused technologies: {repository.implementation_comparison.reused_technologies.join(', ') || 'No direct match found'}
                    </p>
                    <p className="mt-1 text-xs text-slate-500">
                      Stack signals: {repository.implementation_comparison.repository_stack.join(', ') || 'Not reported'}
                    </p>
                    <p className="mt-1 text-xs text-slate-500">
                      Topics: {repository.topics.join(', ') || 'None listed'}
                    </p>
                  </div>
                  <div>
                    <h5 className="text-xs font-bold uppercase tracking-wide text-slate-500">Maintenance and issues</h5>
                    <p className="mt-1 text-sm text-slate-700 dark:text-slate-200">
                      Last push: {formatDate(repository.activity.last_push_at)} · {repository.issues.open_count} open issues/PRs
                    </p>
                    <p className="mt-1 text-xs text-slate-500">
                      Latest release: {repository.metadata_status.release === 'unavailable'
                        ? 'Unavailable from GitHub'
                        : repository.metadata_status.release === 'rate_limited'
                          ? 'Rate limited by GitHub'
                        : repository.metadata_status.release === 'not_found'
                          ? 'No published release'
                          : repository.metadata_status.release === 'available'
                            ? repository.release?.tag_name || 'Release metadata unavailable'
                            : 'Not checked'} · {formatDate(repository.release?.published_at)}
                    </p>
                    {repository.issues.recent.length > 0 && (
                      <ul className="mt-2 space-y-1">
                        {repository.issues.recent.map((issue) => (
                          <li key={issue.url} className="text-xs">
                            <a href={issue.url} target="_blank" rel="noreferrer" className="text-indigo-600 hover:underline dark:text-indigo-400">
                              {issue.title}
                            </a>
                            <span className="ml-1 text-slate-500">· updated {formatDate(issue.updated_at)}</span>
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                </div>

                <div className="mt-3 flex flex-wrap gap-x-3 gap-y-1 border-t border-slate-100 pt-3 text-[11px] text-slate-400 dark:border-slate-800">
                  <span>Sources:</span>
                  {[
                    ['Repository', repository.source_urls.repository],
                    ['Releases', repository.source_urls.releases],
                    ['Issues', repository.source_urls.issues],
                  ].map(([label, url]) => (
                    <a key={label} href={url} target="_blank" rel="noreferrer" className="hover:underline">
                      {label}
                    </a>
                  ))}
                </div>
              </article>
            );
          })}
        </section>
      )}
    </div>
  );
}
