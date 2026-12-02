import React, { useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  Eye,
  FileText,
  LoaderCircle,
  X,
} from 'lucide-react';
import { apiFetch } from '../lib/api';

const API = import.meta.env.VITE_API_URL || '';
const EXPORTS = [
  ['pdf', 'PDF'],
  ['html', 'Printable HTML'],
  ['markdown', 'Markdown'],
  ['json', 'Complete JSON'],
  ['bibtex', 'BibTeX'],
  ['ris', 'Zotero RIS'],
  ['zotero', 'Zotero / CSL JSON'],
];

function localPreview(form, data, snapshot) {
  const analysis = data || {};
  const sources = (analysis.papers || []).map((paper) => ({
    title: paper.title,
    authors: paper.authors || [],
    year: paper.year,
    doi: paper.doi,
    url: paper.url,
    abstract: paper.abstract,
    source_provider: paper.source,
  }));
  const evidence = (analysis.evidence || []).filter((item) => item.quoted_text);
  return {
    project: {
      id: snapshot?.project_id,
      title: form?.title || 'Untitled project',
      description: form?.description || '',
      domain: form?.domain,
      project_level: form?.project_level,
      technologies: form?.technologies || [],
    },
    snapshot: {
      id: snapshot?.id,
      project_id: snapshot?.project_id,
      version: snapshot?.version || analysis.snapshot_version,
      mode: snapshot?.mode || analysis.analysis_mode,
      created_at: snapshot?.created_at || analysis.snapshot_created_at,
      source_status: snapshot?.source_status || analysis.source_status || {},
      dataset_status: snapshot?.dataset_status || analysis.dataset_status || {},
    },
    executive_summary: `${form?.description || 'No project description recorded.'} The snapshot includes ${sources.length} cited source(s) and ${evidence.length} exact evidence passage(s).`,
    sources,
    evidence,
    claims: {
      verified: analysis.verified_claims || [],
      rejected: analysis.rejected_claims || [],
      other: analysis.claims || [],
      rejected_evidence: [],
    },
    methodology: analysis.methodology || {},
    confidence: { scores: analysis.score_confidence || {}, claims: {}, recommendations: [] },
    evaluation: {
      scores: analysis.evaluation || {},
      explanations: analysis.score_explanation || analysis.evaluation_explanations || {},
      supporting_evidence: analysis.supporting_evidence || {},
      missing_evidence: analysis.missing_evidence || {},
    },
    datasets: {
      status: analysis.dataset_status || { status: 'not_recorded', message: 'Dataset status was not recorded.' },
      results: analysis.datasets || [],
    },
    innovation_recommendations: analysis.innovations || analysis.recommendations || [],
    limitations: analysis.limitations || [],
    research_gaps: analysis.research_gaps || [],
    provider_status: analysis.api_status || {},
    notice: analysis.notice || '',
  };
}

function requirements(report, hasProjectId) {
  const missing = [];
  if (!report.project?.title || !report.project?.description) {
    missing.push('A project title and description are required.');
  }
  if (!report.sources?.length) {
    missing.push('At least one cited source with a title is required.');
  }
  if (!report.evidence?.some((item) => item.quoted_text?.trim() && item.source?.title?.trim())) {
    missing.push('At least one exact quotation linked to a titled source is required.');
  }
  if (!hasProjectId) {
    missing.push('Save this analysis as a snapshot before exporting.');
  }
  return missing;
}

function statusLabel(status) {
  if (typeof status === 'string') return status.replaceAll('_', ' ');
  if (!status || typeof status !== 'object') return 'not recorded';
  return status.status?.replaceAll('_', ' ') || 'not recorded';
}

function ClaimList({ title, claims }) {
  return (
    <section>
      <h4 className="font-bold text-sm text-slate-800 dark:text-slate-100">{title}</h4>
      {claims?.length ? (
        <ul className="mt-2 space-y-2">
          {claims.map((claim, index) => (
            <li key={`${claim.id || claim.claim_text || claim.text}-${index}`} className="rounded-lg bg-slate-50 dark:bg-slate-800/70 p-3 text-sm">
              <p className="font-medium text-slate-800 dark:text-slate-100">{claim.claim_text || claim.text || 'Claim text unavailable'}</p>
              <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                Status: {claim.verification_status || claim.status || title.toLowerCase()}
                {claim.confidence !== undefined && ` · Confidence: ${Math.round(Number(claim.confidence) * 100)}%`}
              </p>
              {claim.rationale && <p className="mt-1 text-xs text-slate-600 dark:text-slate-300">{claim.rationale}</p>}
            </li>
          ))}
        </ul>
      ) : <p className="mt-2 text-sm text-slate-500 dark:text-slate-400">None recorded.</p>}
    </section>
  );
}

export default function ReportTab({ data, form, projectId, snapshot }) {
  const [previewOpen, setPreviewOpen] = useState(false);
  const [preview, setPreview] = useState(null);
  const [previewState, setPreviewState] = useState('idle');
  const [previewError, setPreviewError] = useState('');
  const [exportError, setExportError] = useState('');
  const [downloading, setDownloading] = useState('');
  const dialogRef = useRef(null);
  const closeButtonRef = useRef(null);
  const exportable = preview?.export_allowed === true;
  const missing = preview?.missing_evidence || [];

  useEffect(() => {
    if (!previewOpen) return undefined;
    const previousFocus = document.activeElement;
    closeButtonRef.current?.focus();
    const handleKeyDown = (event) => {
      if (event.key === 'Escape') {
        setPreviewOpen(false);
      } else if (event.key === 'Tab') {
        const focusable = dialogRef.current?.querySelectorAll(
          'button:not([disabled]), a[href], [tabindex]:not([tabindex="-1"])',
        );
        if (!focusable?.length) return;
        const first = focusable[0];
        const last = focusable[focusable.length - 1];
        if (event.shiftKey && document.activeElement === first) {
          event.preventDefault();
          last.focus();
        } else if (!event.shiftKey && document.activeElement === last) {
          event.preventDefault();
          first.focus();
        }
      }
    };
    document.addEventListener('keydown', handleKeyDown);
    return () => {
      document.removeEventListener('keydown', handleKeyDown);
      previousFocus?.focus?.();
    };
  }, [previewOpen]);

  const openPreview = async () => {
    setPreviewOpen(true);
    setPreview(null);
    setPreviewError('');
    setExportError('');
    setPreviewState('loading');
    try {
      if (!projectId) {
        const report = localPreview(form, data, snapshot);
        const missingEvidence = requirements(report, false);
        setPreview({ data: report, export_allowed: missingEvidence.length === 0, missing_evidence: missingEvidence });
        setPreviewState('ready');
        return;
      }
      const query = new URLSearchParams({ format: 'preview' });
      if (snapshot?.id) query.set('snapshot_id', snapshot.id);
      const response = await apiFetch(`${API}/api/project/report/${projectId}?${query}`);
      const payload = await response.json();
      if (!response.ok) {
        throw new Error(payload?.error?.message || payload?.error || 'The snapshot report could not be loaded.');
      }
      setPreview(payload);
      setPreviewState('ready');
    } catch (error) {
      setPreviewError(error.message || 'The report preview could not be loaded.');
      setPreviewState('error');
    }
  };

  const exportReport = async (format) => {
    if (!exportable || !projectId) return;
    setDownloading(format);
    setExportError('');
    try {
      const query = new URLSearchParams({ format });
      if (snapshot?.id) query.set('snapshot_id', snapshot.id);
      const response = await apiFetch(`${API}/api/project/report/${projectId}?${query}`);
      if (!response.ok) {
        const payload = await response.json().catch(() => ({}));
        const detail = payload?.error?.details?.missing_evidence;
        throw new Error(detail?.length ? detail.join(' ') : payload?.error?.message || 'Report export failed.');
      }
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = `project-${projectId}-snapshot-v${preview.data.snapshot.version || 0}-report.${format === 'markdown' ? 'md' : format === 'zotero' ? 'json' : format}`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
    } catch (error) {
      setExportError(error.message || 'Report export failed.');
    } finally {
      setDownloading('');
    }
  };

  const report = preview?.data;
  const datasetStatus = report?.datasets?.status;
  const sourceStatus = report?.snapshot?.source_status || {};

  return (
    <div className="space-y-6">
      <section className="bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 rounded-2xl p-5 sm:p-7 shadow-xs">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div>
            <h2 className="font-bold text-slate-900 dark:text-white text-lg flex items-center gap-2">
              <FileText className="w-5 h-5 text-indigo-500" />
              Complete Analysis Report
            </h2>
            <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
              Review the selected snapshot, source evidence, methodology, claims, datasets, and recommendations before exporting.
            </p>
          </div>
          <button
            type="button"
            onClick={openPreview}
            className="inline-flex items-center justify-center gap-2 rounded-xl bg-indigo-600 px-4 py-2.5 text-sm font-bold text-white hover:bg-indigo-500 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-indigo-500"
          >
            <Eye className="h-4 w-4" /> Preview report and exports
          </button>
        </div>
        {snapshot && (
          <div className="mt-5 grid grid-cols-1 sm:grid-cols-3 gap-3 text-xs">
            <div className="rounded-xl bg-slate-50 dark:bg-slate-800 p-3">
              <span className="block text-slate-500 dark:text-slate-400">Snapshot</span>
              <strong className="mt-1 block text-slate-800 dark:text-slate-100">
                v{snapshot.version || '—'} · {snapshot.mode || 'unknown'}
              </strong>
            </div>
            <div className="rounded-xl bg-slate-50 dark:bg-slate-800 p-3">
              <span className="block text-slate-500 dark:text-slate-400">Source status</span>
              <strong className="mt-1 block text-slate-800 dark:text-slate-100">
                {Object.keys(snapshot.source_status || {}).length
                  ? Object.entries(snapshot.source_status).map(([name, value]) => `${name.replaceAll('_', ' ')}: ${statusLabel(value)}`).join(' · ')
                  : 'Not recorded'}
              </strong>
            </div>
            <div className="rounded-xl bg-slate-50 dark:bg-slate-800 p-3">
              <span className="block text-slate-500 dark:text-slate-400">Dataset status</span>
              <strong className="mt-1 block text-slate-800 dark:text-slate-100">{statusLabel(snapshot.dataset_status)}</strong>
            </div>
          </div>
        )}
      </section>

      {previewOpen && (
        <div className="fixed inset-0 z-[100] flex items-center justify-center bg-slate-950/70 p-2 sm:p-5">
          <section
            ref={dialogRef}
            role="dialog"
            aria-modal="true"
            aria-labelledby="report-preview-title"
            aria-describedby="report-preview-description"
            tabIndex={-1}
            className="flex max-h-[96vh] w-full max-w-5xl flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-2xl dark:border-slate-700 dark:bg-slate-900"
          >
            <header className="flex items-start justify-between gap-4 border-b border-slate-200 p-4 sm:p-5 dark:border-slate-800">
              <div>
                <h2 id="report-preview-title" className="text-lg font-bold text-slate-900 dark:text-white">Report preview</h2>
                <p id="report-preview-description" className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                  This preview is generated from the selected, saved analysis snapshot.
                </p>
              </div>
              <button
                ref={closeButtonRef}
                type="button"
                onClick={() => setPreviewOpen(false)}
                aria-label="Close report preview"
                className="rounded-lg p-2 text-slate-500 hover:bg-slate-100 hover:text-slate-900 focus-visible:outline focus-visible:outline-2 focus-visible:outline-indigo-500 dark:hover:bg-slate-800 dark:hover:text-white"
              >
                <X className="h-5 w-5" />
              </button>
            </header>

            <div className="min-h-0 flex-1 overflow-y-auto p-4 sm:p-6">
              {previewState === 'loading' && (
                <div role="status" className="flex min-h-48 items-center justify-center gap-2 text-sm text-slate-500">
                  <LoaderCircle className="h-5 w-5 animate-spin" /> Loading snapshot report…
                </div>
              )}
              {previewState === 'error' && (
                <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-200">
                  {previewError}
                </div>
              )}
              {previewState === 'ready' && report && (
                <article className="mx-auto max-w-3xl space-y-6 text-sm text-slate-700 dark:text-slate-200">
                  <div className="border-b border-slate-200 pb-4 dark:border-slate-800">
                    <p className="text-xs font-bold uppercase tracking-wider text-indigo-600 dark:text-indigo-400">
                      {report.snapshot.mode === 'demo' ? 'Demo analysis' : 'Live analysis'} · Snapshot v{report.snapshot.version || '—'}
                    </p>
                    <h3 className="mt-2 text-2xl font-bold text-slate-900 dark:text-white">{report.project.title}</h3>
                    <p className="mt-2 text-xs text-slate-500 dark:text-slate-400">
                      Snapshot date: {report.snapshot.created_at || 'Unavailable'} · Domain: {report.project.domain || 'Not specified'} · Level: {report.project.project_level || 'Not specified'}
                    </p>
                    <p className="mt-3 leading-relaxed">{report.executive_summary}</p>
                  </div>

                  <section>
                    <h4 className="font-bold text-slate-900 dark:text-white">Project Description</h4>
                    <p className="mt-2 whitespace-pre-wrap">{report.project.description || 'Not provided.'}</p>
                    <p className="mt-2 text-xs text-slate-500 dark:text-slate-400">
                      Technologies: {report.project.technologies?.join(', ') || 'Not specified'}
                    </p>
                  </section>

                  <section>
                    <h4 className="font-bold text-slate-900 dark:text-white">Source status</h4>
                    {Object.keys(sourceStatus).length ? (
                      <ul className="mt-2 flex flex-wrap gap-2">
                        {Object.entries(sourceStatus).map(([name, value]) => (
                          <li key={name} className="rounded-full bg-slate-100 px-3 py-1 text-xs dark:bg-slate-800">
                            {name.replaceAll('_', ' ')}: {statusLabel(value)}
                            {typeof value === 'object' && value.results !== undefined && ` (${value.results} results)`}
                          </li>
                        ))}
                      </ul>
                    ) : <p className="mt-2 text-slate-500">Source status not recorded.</p>}
                  </section>

                  {Object.keys(report.provider_status || {}).length > 0 && (
                    <section>
                      <h4 className="font-bold text-slate-900 dark:text-white">Provider status</h4>
                      <ul className="mt-2 flex flex-wrap gap-2">
                        {Object.entries(report.provider_status).map(([name, value]) => (
                          <li key={name} className="rounded-full bg-slate-100 px-3 py-1 text-xs dark:bg-slate-800">
                            {name.replaceAll('_', ' ')}: {value || 'responded'}
                          </li>
                        ))}
                      </ul>
                    </section>
                  )}

                  <section>
                    <h4 className="font-bold text-slate-900 dark:text-white">Sources</h4>
                    {report.sources?.length ? (
                      <ol className="mt-2 list-decimal space-y-2 pl-5">
                        {report.sources.map((source, index) => (
                          <li key={`${source.doi || source.url || source.title}-${index}`}>
                            <strong>{source.title}</strong> ({source.year || 'n.d.'})
                            {source.authors?.length > 0 && ` · ${source.authors.map((author) => typeof author === 'string' ? author : `${author.given || ''} ${author.family || ''}`.trim()).join(', ')}`}
                            {source.doi && <div className="text-xs">DOI: {source.doi}</div>}
                            {source.url && <a className="break-all text-indigo-600 underline dark:text-indigo-400" href={source.url} target="_blank" rel="noreferrer">{source.url}</a>}
                          </li>
                        ))}
                      </ol>
                    ) : <p className="mt-2 text-slate-500">No cited sources recorded.</p>}
                  </section>

                  <section>
                    <h4 className="font-bold text-slate-900 dark:text-white">Evidence</h4>
                    {report.evidence?.length ? (
                      <ul className="mt-2 space-y-3">
                        {report.evidence.map((item, index) => (
                          <li key={item.id || index} className="rounded-xl border border-slate-200 p-3 dark:border-slate-700">
                            <blockquote className="border-l-2 border-indigo-400 pl-3 italic">“{item.quoted_text}”</blockquote>
                            <p className="mt-2 text-xs text-slate-500 dark:text-slate-400">
                              Source: {item.source?.title || 'Unavailable'} · Section/page: {item.page_or_section || 'Unavailable'}
                              {item.source?.doi && ` · DOI: ${item.source.doi}`}
                              {item.source?.url && <> · <a className="break-all text-indigo-600 underline dark:text-indigo-400" href={item.source.url} target="_blank" rel="noreferrer">URL</a></>}
                            </p>
                            {item.review_decision && <p className="mt-1 text-xs">Evidence review: {item.review_decision}</p>}
                          </li>
                        ))}
                      </ul>
                    ) : <p className="mt-2 text-slate-500">No exact source-linked quotations recorded.</p>}
                  </section>

                  <section className="space-y-4">
                    <h4 className="font-bold text-slate-900 dark:text-white">Verified and Rejected Claims</h4>
                    <ClaimList title="Verified" claims={report.claims?.verified} />
                    <ClaimList title="Rejected" claims={report.claims?.rejected} />
                    <ClaimList title="Other verification states" claims={report.claims?.other} />
                  </section>

                  <section>
                    <h4 className="font-bold text-slate-900 dark:text-white">Methodology, Confidence, and Scores</h4>
                    <p className="mt-2">{report.methodology?.warning || report.methodology?.name || 'Methodology details were not recorded.'}</p>
                    {report.methodology?.formula && <p className="mt-1 text-xs">Formula: {report.methodology.formula}</p>}
                    <ul className="mt-2 grid grid-cols-1 gap-2 sm:grid-cols-2">
                      {Object.entries(report.evaluation?.scores || {}).map(([name, value]) => (
                        <li key={name} className="rounded-lg bg-slate-50 p-3 dark:bg-slate-800">
                          <strong>{name.replaceAll('_', ' ')}</strong>: {value ?? 'Not scored'}
                          <span className="block text-xs text-slate-500 dark:text-slate-400">
                            Confidence: {report.confidence?.scores?.[name] !== undefined ? `${Math.round(Number(report.confidence.scores[name]) * 100)}%` : 'Not recorded'}
                          </span>
                          {report.evaluation?.explanations?.[name] && <span className="mt-1 block text-xs">{report.evaluation.explanations[name]}</span>}
                        </li>
                      ))}
                    </ul>
                  </section>

                  <section>
                    <h4 className="font-bold text-slate-900 dark:text-white">Dataset Information</h4>
                    <p className="mt-2">Status: {statusLabel(datasetStatus)}{datasetStatus?.message ? ` · ${datasetStatus.message}` : ''}</p>
                    {report.datasets?.results?.length ? (
                      <ul className="mt-2 list-disc space-y-1 pl-5">
                        {report.datasets.results.map((item, index) => <li key={item.id || index}>{item.title || item.id || 'Dataset'} · license: {item.license || 'Not recorded'}{item.url && <> · <a className="break-all text-indigo-600 underline dark:text-indigo-400" href={item.url} target="_blank" rel="noreferrer">{item.url}</a></>}</li>)}
                      </ul>
                    ) : <p className="mt-1 text-slate-500">No dataset results were recorded in this snapshot.</p>}
                  </section>

                  <section>
                    <h4 className="font-bold text-slate-900 dark:text-white">Innovation Recommendations</h4>
                    {report.innovation_recommendations?.length ? (
                      <ul className="mt-2 space-y-2">
                        {report.innovation_recommendations.map((item, index) => (
                          <li key={item.feature || index} className="rounded-lg bg-slate-50 p-3 dark:bg-slate-800">
                            <strong>{item.feature || 'Recommendation'}</strong>
                            <p>{item.why || item.explanation || item.problem || 'No explanation recorded.'}</p>
                            <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                              Evidence state: {item.evidence_status || 'Not recorded'} · Confidence: {item.confidence !== undefined ? `${Math.round(Number(item.confidence) * 100)}%` : 'Not recorded'}
                            </p>
                          </li>
                        ))}
                      </ul>
                    ) : <p className="mt-2 text-slate-500">None recorded.</p>}
                  </section>

                  <section>
                    <h4 className="font-bold text-slate-900 dark:text-white">Limitations</h4>
                    {report.limitations?.length ? (
                      <ul className="mt-2 list-disc space-y-1 pl-5">
                        {report.limitations.map((item, index) => <li key={index}><strong>{item.theme || item.title || 'Limitation'}:</strong> {item.evidence || item.description || item.matched_phrase || 'Details unavailable.'}</li>)}
                      </ul>
                    ) : <p className="mt-2 text-slate-500">None recorded.</p>}
                    {report.research_gaps?.length > 0 && (
                      <>
                        <h5 className="mt-4 font-semibold">Research gaps</h5>
                        <ul className="mt-2 list-disc space-y-1 pl-5">
                          {report.research_gaps.map((gap, index) => <li key={gap.gap_id || index}><strong>{gap.title || 'Research gap'}:</strong> {gap.description || 'No description recorded.'}</li>)}
                        </ul>
                      </>
                    )}
                  </section>
                </article>
              )}
            </div>

            {previewState === 'ready' && (
              <footer className="border-t border-slate-200 p-4 dark:border-slate-800">
                {!exportable && (
                  <div role="status" className="mb-3 rounded-xl border border-amber-300 bg-amber-50 p-3 text-xs text-amber-900 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-100">
                    <p className="flex items-center gap-2 font-bold"><AlertTriangle className="h-4 w-4" /> Exports are unavailable until required evidence is present.</p>
                    <ul className="mt-1 list-disc pl-5">{missing.map((item) => <li key={item}>{item}</li>)}</ul>
                  </div>
                )}
                {exportable && (
                  <p className="mb-3 flex items-center gap-2 text-xs text-emerald-700 dark:text-emerald-300">
                    <CheckCircle2 className="h-4 w-4" /> Required evidence checks passed. Choose an export format.
                  </p>
                )}
                {exportError && <p role="alert" className="mb-2 text-xs text-rose-700 dark:text-rose-300">{exportError}</p>}
                <div className="flex flex-wrap gap-2">
                  {EXPORTS.map(([format, label]) => (
                    <button
                      type="button"
                      key={format}
                      disabled={!exportable || downloading !== ''}
                      onClick={() => exportReport(format)}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-40 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800"
                    >
                      {downloading === format ? <LoaderCircle className="h-3.5 w-3.5 animate-spin" /> : <Download className="h-3.5 w-3.5" />}
                      {label}
                    </button>
                  ))}
                </div>
              </footer>
            )}
          </section>
        </div>
      )}
    </div>
  );
}
