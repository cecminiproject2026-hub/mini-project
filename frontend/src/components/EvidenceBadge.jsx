import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertCircle,
  CheckCircle2,
  CircleHelp,
  ExternalLink,
  FileSearch,
  LoaderCircle,
  X,
  XCircle
} from 'lucide-react';
import { apiFetch } from '../lib/api';

const API = import.meta.env.VITE_API_URL || '';

const STATUS_STYLES = {
  verified: 'border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-800 dark:bg-emerald-950/50 dark:text-emerald-300',
  partially_supported: 'border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-800 dark:bg-amber-950/50 dark:text-amber-300',
  unsupported: 'border-rose-200 bg-rose-50 text-rose-700 dark:border-rose-800 dark:bg-rose-950/50 dark:text-rose-300',
  unverified: 'border-slate-200 bg-slate-100 text-slate-600 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300'
};

const STATUS_LABELS = {
  verified: 'Verified',
  partially_supported: 'Partially supported',
  unsupported: 'Unsupported',
  unverified: 'Unverified'
};

function normalizeStatus(status, evidenceCount) {
  if (status === 'evidence_supported' || status === 'accepted') return 'verified';
  if (status === 'partially_verified' || status === 'partially-supported') return 'partially_supported';
  if (status === 'inferred' || status === 'rejected') return 'unsupported';
  if (['verified', 'partially_supported', 'unsupported', 'unverified'].includes(status)) return status;
  return evidenceCount > 0 ? 'unverified' : 'unsupported';
}

async function requestJson(url, options) {
  const response = await apiFetch(url, options);
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || result.message || 'Evidence request failed.');
  return result;
}

function SourceDetails({ evidence }) {
  const source = evidence.source || {};
  const location = evidence.page_or_section || '';
  const page = location.match(/Page\s+([^,]+)/i)?.[1];
  const section = location.match(/Section\s+(.+)/i)?.[1];
  return (
    <article className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-700 dark:bg-slate-900">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h4 className="break-words text-sm font-bold text-slate-900 dark:text-white">
            {source.title || 'Untitled source'}
          </h4>
          <p className="mt-1 text-[11px] text-slate-500 dark:text-slate-400">
            {[source.source_provider, source.authors?.join(', '), source.year].filter(Boolean).join(' · ') || 'Source metadata unavailable'}
          </p>
        </div>
        {evidence.review_decision && (
          <span className={`rounded-full px-2 py-1 text-[10px] font-bold ${evidence.review_decision === 'accepted' ? STATUS_STYLES.verified : STATUS_STYLES.unsupported}`}>
            {evidence.review_decision === 'accepted' ? 'Accepted' : 'Rejected'}
          </span>
        )}
      </div>

      <blockquote className="mt-4 border-l-2 border-indigo-400 pl-3 text-xs leading-relaxed text-slate-700 dark:text-slate-200">
        “{evidence.quoted_text}”
      </blockquote>

      <dl className="mt-4 grid grid-cols-1 gap-2 text-[11px] sm:grid-cols-2">
        <div>
          <dt className="font-semibold text-slate-500 dark:text-slate-400">Section</dt>
          <dd className="mt-0.5 break-words text-slate-800 dark:text-slate-200">{section || (!page ? location : '') || 'Not specified'}</dd>
        </div>
        <div>
          <dt className="font-semibold text-slate-500 dark:text-slate-400">Page</dt>
          <dd className="mt-0.5 text-slate-800 dark:text-slate-200">{page?.replace(/^Page\s+/i, '') || 'Not available'}</dd>
        </div>
        <div className="sm:col-span-2">
          <dt className="font-semibold text-slate-500 dark:text-slate-400">DOI</dt>
          <dd className="mt-0.5 break-all text-slate-800 dark:text-slate-200">{source.doi || 'Not available'}</dd>
        </div>
      </dl>

      {source.url && (
        <a
          href={source.url}
          target="_blank"
          rel="noreferrer"
          className="mt-3 inline-flex max-w-full items-center gap-1.5 break-all text-xs font-semibold text-indigo-600 hover:underline dark:text-indigo-400"
        >
          View source <ExternalLink className="h-3.5 w-3.5 shrink-0" />
        </a>
      )}
      {Number.isFinite(evidence.relevance_score) && (
        <p className="mt-2 text-[10px] text-slate-400">Passage relevance: {Math.round(evidence.relevance_score * 100)}% · relevance is not proof of entailment.</p>
      )}
    </article>
  );
}

export default function EvidenceBadge({
  claimText,
  category = 'research_claim',
  evidenceIds = [],
  evidence = [],
  status,
  missingEvidence = false,
  label = 'Evidence',
  compact = false,
  onReview
}) {
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [records, setRecords] = useState(evidence || []);
  const [verification, setVerification] = useState(null);
  const [mode, setMode] = useState(null);
  const [reviewBusy, setReviewBusy] = useState(false);
  const [reviewReason, setReviewReason] = useState('Reviewed against the cited source passage.');
  const [reviews, setReviews] = useState({});
  const dialogRef = useRef(null);
  const triggerRef = useRef(null);
  const ids = useMemo(() => [...new Set((evidenceIds || []).filter(Number.isInteger))], [evidenceIds]);
  const activeStatus = normalizeStatus(verification?.status || status, records.length || ids.length);
  const hasLinkedEvidence = records.length > 0 || ids.length > 0;

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (open && !dialog.open) dialog.showModal();
    if (!open && dialog.open) dialog.close();
  }, [open]);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return undefined;
    const restoreFocus = () => triggerRef.current?.focus();
    dialog.addEventListener('close', restoreFocus);
    return () => dialog.removeEventListener('close', restoreFocus);
  }, []);

  const loadLinkedEvidence = async () => {
    if (evidence?.length) {
      setRecords(evidence);
      return;
    }
    if (!ids.length) {
      setRecords([]);
      return;
    }
    const result = await requestJson(`${API}/api/evidence`);
    const linked = (result.data || []).filter((item) => ids.includes(item.id));
    setMode(result.mode);
    setRecords(linked);
  };

  const openDrawer = async () => {
    setOpen(true);
    setError('');
    setVerification(null);
    if (!ids.length && !evidence?.length) {
      setRecords([]);
      return;
    }
    setLoading(true);
    try {
      await loadLinkedEvidence();
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setLoading(false);
    }
  };

  const verifyClaim = async () => {
    if (!claimText?.trim()) {
      setError('There is no claim text available to verify.');
      return;
    }
    setLoading(true);
    setError('');
    try {
      const result = await requestJson(`${API}/api/claims/verify`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ claim_text: claimText, category })
      });
      setVerification(result.data);
      setRecords(result.data.evidence || []);
      setMode(result.mode);
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setLoading(false);
    }
  };

  const refreshReviews = async (evidenceRecords) => {
    const reviewable = evidenceRecords.filter((item) => Number.isInteger(item.id));
    const entries = await Promise.all(reviewable.map(async (item) => {
      const result = await requestJson(`${API}/api/evidence/${item.id}/reviews`);
      return [item.id, (result.data || []).at(-1)?.decision || null];
    }));
    setReviews(Object.fromEntries(entries));
  };

  useEffect(() => {
    if (open && records.length) {
      refreshReviews(records).catch((requestError) => setError(requestError.message));
    }
  }, [open, records]);

  const reviewEvidence = async (items, decision) => {
    const reviewable = items.filter((item) => Number.isInteger(item.id));
    if (!reviewable.length) return;
    setReviewBusy(true);
    setError('');
    try {
      const responses = await Promise.all(reviewable.map((item) => requestJson(`${API}/api/evidence/${item.id}/review`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ decision, reason: reviewReason.trim() || `Claim evidence ${decision}d during review.` })
      })));
      const nextDecision = decision === 'accept' ? 'accepted' : 'rejected';
      setReviews((current) => ({
        ...current,
        ...Object.fromEntries(reviewable.map((item) => [item.id, nextDecision]))
      }));
      setRecords((current) => current.map((item) => (
        reviewable.some((reviewed) => reviewed.id === item.id)
          ? { ...item, review_decision: nextDecision }
          : item
      )));
      onReview?.(decision, reviewable.map((item) => item.id));
      if (responses.some((response) => response.mode === 'demo')) setMode('demo');
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setReviewBusy(false);
    }
  };

  const statusToDisplay = verification?.status || activeStatus;
  const StatusIcon = statusToDisplay === 'verified'
    ? CheckCircle2
    : statusToDisplay === 'partially_supported'
      ? CircleHelp
      : statusToDisplay === 'unsupported'
        ? XCircle
        : AlertCircle;

  return (
    <>
      <button
        ref={triggerRef}
        type="button"
        onClick={openDrawer}
        aria-haspopup="dialog"
        className={`inline-flex max-w-full items-center gap-1 rounded-full border px-2 py-1 text-[10px] font-bold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500 ${STATUS_STYLES[activeStatus]}`}
        title={`${STATUS_LABELS[activeStatus]}${missingEvidence ? ' · evidence missing' : ''}`}
      >
        <StatusIcon className="h-3 w-3 shrink-0" />
        {compact ? STATUS_LABELS[activeStatus] : `${label}: ${STATUS_LABELS[activeStatus]}`}
        {(missingEvidence || !hasLinkedEvidence) && <span className="font-medium">· Missing evidence</span>}
      </button>

      <dialog
        ref={dialogRef}
        aria-modal="true"
        aria-labelledby="evidence-dialog-title"
        aria-describedby="evidence-dialog-description"
        onClose={() => setOpen(false)}
        onClick={(event) => {
          if (event.target === dialogRef.current) dialogRef.current.close();
        }}
        className="fixed inset-0 m-0 h-dvh max-h-dvh w-full max-w-none overflow-hidden bg-transparent p-0 text-slate-800 backdrop:bg-slate-950/60 dark:text-slate-100 sm:m-auto sm:h-auto sm:max-h-[90vh] sm:max-w-2xl sm:rounded-2xl"
      >
        <div className="flex max-h-dvh flex-col bg-slate-50 dark:bg-slate-950 sm:max-h-[90vh] sm:rounded-2xl">
          <header className="flex items-start justify-between gap-4 border-b border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900 sm:p-5">
            <div className="min-w-0">
              <h2 id="evidence-dialog-title" className="text-base font-bold text-slate-900 dark:text-white">Claim evidence</h2>
              <p id="evidence-dialog-description" className="mt-1 line-clamp-3 break-words text-xs text-slate-500 dark:text-slate-400">{claimText || 'Review linked source passages and citation metadata.'}</p>
            </div>
            <button type="button" onClick={() => dialogRef.current?.close()} aria-label="Close evidence details" className="rounded-lg p-2 text-slate-500 hover:bg-slate-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500 dark:hover:bg-slate-800">
              <X className="h-4 w-4" />
            </button>
          </header>

          <div className="overflow-y-auto p-4 sm:p-5">
            {mode && <p className="mb-3 text-[10px] font-semibold uppercase tracking-wide text-slate-400">Evidence store: {mode}</p>}

            {verification && (
              <div className={`mb-4 rounded-xl border p-3 text-xs ${STATUS_STYLES[normalizeStatus(verification.status, records.length)]}`}>
                <p className="font-bold">{STATUS_LABELS[normalizeStatus(verification.status, records.length)]} · {Math.round((verification.confidence || 0) * 100)}% lexical relevance</p>
                <p className="mt-1 leading-relaxed">{verification.rationale}</p>
                <p className="mt-2 text-[10px]">Automated relevance is not factual verification. Human review is required.</p>
              </div>
            )}

            {error && <div role="alert" className="mb-4 rounded-xl border border-rose-200 bg-rose-50 p-3 text-xs text-rose-700 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-300">{error}</div>}

            {loading ? (
              <div role="status" className="flex items-center justify-center gap-2 py-10 text-xs text-slate-500">
                <LoaderCircle className="h-4 w-4 animate-spin" /> Loading evidence...
              </div>
            ) : records.length === 0 ? (
              <div className="rounded-xl border border-dashed border-amber-300 bg-amber-50 p-5 text-center dark:border-amber-900 dark:bg-amber-950/30">
                <FileSearch className="mx-auto h-6 w-6 text-amber-600 dark:text-amber-300" />
                <p className="mt-2 text-sm font-bold text-slate-800 dark:text-slate-200">Missing evidence</p>
                <p className="mt-1 text-xs text-slate-600 dark:text-slate-400">No stored source passage is linked to this claim. Search the ingested evidence library to find candidate passages.</p>
                <button type="button" onClick={verifyClaim} disabled={loading || !claimText} className="mt-3 rounded-lg bg-indigo-600 px-3 py-2 text-xs font-bold text-white disabled:opacity-50">
                  Verify against available evidence
                </button>
              </div>
            ) : (
              <div className="space-y-3">
                <div className="flex flex-col gap-2 rounded-xl border border-slate-200 bg-white p-3 dark:border-slate-800 dark:bg-slate-900 sm:flex-row sm:items-end sm:justify-between">
                  <label className="min-w-0 flex-1 text-[11px] font-semibold text-slate-600 dark:text-slate-300">
                    Review reason
                    <input value={reviewReason} onChange={(event) => setReviewReason(event.target.value)} maxLength={2000} className="mt-1 w-full rounded-lg border border-slate-200 bg-white px-2.5 py-2 text-xs text-slate-800 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100" />
                  </label>
                  <div className="flex gap-2">
                    <button type="button" onClick={() => reviewEvidence(records, 'accept')} disabled={reviewBusy || records.every((item) => !Number.isInteger(item.id))} className="rounded-lg bg-emerald-600 px-3 py-2 text-[11px] font-bold text-white disabled:opacity-50">
                      {reviewBusy ? 'Saving…' : 'Accept claim evidence'}
                    </button>
                    <button type="button" onClick={() => reviewEvidence(records, 'reject')} disabled={reviewBusy || records.every((item) => !Number.isInteger(item.id))} className="rounded-lg bg-rose-600 px-3 py-2 text-[11px] font-bold text-white disabled:opacity-50">
                      Reject claim evidence
                    </button>
                  </div>
                </div>
                {records.map((item, index) => (
                  <div key={item.id || `${item.source?.doi || item.source?.title}-${index}`} className="space-y-2">
                    {reviews[item.id] && (
                      <p className={`text-[10px] font-bold ${reviews[item.id] === 'accepted' ? 'text-emerald-600 dark:text-emerald-300' : 'text-rose-600 dark:text-rose-300'}`}>
                        This passage was {reviews[item.id]} in a previous review.
                      </p>
                    )}
                    <SourceDetails evidence={item} />
                  </div>
                ))}
                {verification?.methodology?.warning && <p className="text-[10px] leading-relaxed text-slate-400">{verification.methodology.warning}</p>}
              </div>
            )}
          </div>
        </div>
      </dialog>
    </>
  );
}
