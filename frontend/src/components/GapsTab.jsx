import React, { useState } from 'react';
import { Compass, Sparkles, Check, X, ArrowRight } from 'lucide-react';
import EvidenceBadge from './EvidenceBadge';
import { apiFetch } from '../lib/api';

const API = import.meta.env.VITE_API_URL || '';

export default function GapsTab({ gaps = [], setTab, snapshotId, onGapReviewed }) {
  const [reasons, setReasons] = useState({});
  const [busyGap, setBusyGap] = useState(null);
  const [errors, setErrors] = useState({});

  const reviewGap = async (gap, decision) => {
    const reason = (reasons[gap.gap_id] || '').trim();
    if (!snapshotId || !gap.gap_id || !reason) return;
    setBusyGap(gap.gap_id);
    setErrors((previous) => ({ ...previous, [gap.gap_id]: '' }));
    try {
      const response = await apiFetch(`${API}/api/research/gaps/${gap.gap_id}/review`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ snapshot_id: snapshotId, decision, reason })
      });
      const result = await response.json();
      if (!response.ok) {
        const message = typeof result.error === 'string' ? result.error : result.error?.message;
        throw new Error(message || 'The gap review could not be saved.');
      }
      onGapReviewed?.(gap.gap_id, result.data);
    } catch (error) {
      setErrors((previous) => ({ ...previous, [gap.gap_id]: error.message }));
    } finally {
      setBusyGap(null);
    }
  };

  return (
    <div className="space-y-6">
      <div className="bg-gradient-to-br from-indigo-500/10 via-cyan-500/5 to-transparent border border-indigo-200/60 dark:border-indigo-800/60 rounded-2xl p-5 sm:p-6">
        <div className="flex items-center gap-2.5 text-xs font-bold uppercase tracking-wider text-indigo-600 dark:text-indigo-400 mb-2">
          <Compass className="w-4 h-4" /> Research Opportunity Synthesis
        </div>
        <h3 className="font-extrabold text-slate-900 dark:text-white text-lg">
          Candidate research gaps
        </h3>
        <p className="text-xs text-slate-600 dark:text-slate-300 mt-1 max-w-2xl leading-relaxed">
          These are hypotheses from retrieved abstracts, not confirmed novelty claims. Missing evidence means no reviewed evidence was assigned; contradictory evidence is shown separately.
        </p>
      </div>

      {(!gaps || gaps.length === 0) ? (
        <div className="bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 rounded-2xl p-10 text-center">
          <Compass className="w-10 h-10 text-slate-300 dark:text-slate-600 mx-auto mb-3" />
          <h4 className="font-bold text-slate-700 dark:text-slate-200 text-sm">No research gaps synthesized</h4>
          <p className="text-xs text-slate-400 mt-1 max-w-sm mx-auto">
            Retrieved sources may be unavailable or insufficient to propose a candidate gap.
          </p>
        </div>
      ) : (
        <div className="space-y-4">
          {gaps.map((gap, idx) => {
            const supportingIds = gap.supporting_evidence_ids || [];
            const contradictingIds = gap.contradicting_evidence_ids || [];
            const evidenceAbsent = gap.evidence_status === 'absent' || (
              supportingIds.length === 0 && contradictingIds.length === 0
            );
            return (
              <div
                key={gap.gap_id || idx}
                className="bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 rounded-2xl p-5 sm:p-6 shadow-xs"
              >
                <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 mb-3">
                  <div className="flex items-center gap-2">
                    <span className="flex items-center justify-center w-6 h-6 rounded-full bg-indigo-100 dark:bg-indigo-950/80 text-indigo-700 dark:text-indigo-300 text-xs font-bold">
                      {idx + 1}
                    </span>
                    <h4 className="font-bold text-slate-900 dark:text-white text-base">
                      {gap.title || `Research Gap ${idx + 1}`}
                    </h4>
                  </div>
                  <span className="text-[11px] font-semibold px-2.5 py-0.5 rounded-full bg-amber-50 dark:bg-amber-950/60 text-amber-700 dark:text-amber-300 border border-amber-200/60 dark:border-amber-800/60 self-start sm:self-auto">
                    {gap.label || 'Hypothesis only'}
                  </span>
                </div>

                <p className="text-xs text-slate-600 dark:text-slate-300 leading-relaxed sm:text-sm">
                  {gap.description}
                </p>

                <div className="mt-4 grid gap-3 sm:grid-cols-2">
                  <div className="rounded-xl border border-slate-200 dark:border-slate-700 p-3 text-xs">
                    <div className="font-semibold text-slate-700 dark:text-slate-200">Confidence</div>
                    <div className="mt-1 text-slate-600 dark:text-slate-300">
                      {(gap.confidence_level || 'low').toUpperCase()} · {Math.round((gap.confidence_score || 0) * 100)}%
                    </div>
                    {gap.confidence_methodology && (
                      <p className="mt-1 text-slate-400">{gap.confidence_methodology}</p>
                    )}
                  </div>
                  <div className="rounded-xl border border-slate-200 dark:border-slate-700 p-3 text-xs">
                    <div className="font-semibold text-slate-700 dark:text-slate-200">Evidence assessment</div>
                    <div className="mt-1 text-slate-600 dark:text-slate-300">
                      {evidenceAbsent
                        ? 'Absent — no reviewed evidence was assigned; this does not establish that the gap is real.'
                        : `Status: ${gap.evidence_status || 'available'}`}
                    </div>
                    {!evidenceAbsent && (
                      <div className="mt-1 space-y-1 text-slate-500 dark:text-slate-400">
                        <div>Supports gap: {supportingIds.length ? supportingIds.join(', ') : 'None'}</div>
                        <div>Contradicts gap: {contradictingIds.length ? contradictingIds.join(', ') : 'None'}</div>
                      </div>
                    )}
                    {gap.excluded_evidence_ids?.length > 0 && (
                      <div className="mt-1 text-amber-700 dark:text-amber-300">
                        Excluded as unreviewed/unverified: {gap.excluded_evidence_ids.join(', ')}
                      </div>
                    )}
                  </div>
                </div>

                <EvidenceBadge
                  claimText={`${gap.title || 'Research gap'}: ${gap.description || ''}`}
                  category="research_gap"
                  evidenceIds={[...supportingIds, ...contradictingIds]}
                  status={evidenceAbsent ? 'unsupported' : 'unverified'}
                  missingEvidence={evidenceAbsent}
                  label="Claim evidence"
                />

                {gap.alternative_interpretations?.length > 0 && (
                  <div className="mt-4 rounded-xl bg-slate-50 dark:bg-slate-800/50 p-3 text-xs">
                    <div className="font-semibold text-slate-700 dark:text-slate-200 mb-1">Alternative interpretations</div>
                    <ul className="list-disc pl-5 space-y-1 text-slate-600 dark:text-slate-300">
                      {gap.alternative_interpretations.map((interpretation, alternativeIndex) => (
                        <li key={alternativeIndex}>{interpretation}</li>
                      ))}
                    </ul>
                  </div>
                )}

                {gap.basis && (
                  <div className="mt-4 p-3 rounded-xl bg-slate-50 dark:bg-slate-800/50 border border-slate-100 dark:border-slate-800 text-xs">
                    <span className="font-semibold text-slate-700 dark:text-slate-300 flex items-center gap-1.5 mb-1">
                      <Sparkles className="w-3.5 h-3.5 text-indigo-500" /> Synthesis rationale
                    </span>
                    <p className="text-slate-500 dark:text-slate-400 leading-relaxed">{gap.basis}</p>
                  </div>
                )}

                <div className="mt-4 pt-3 border-t border-slate-100 dark:border-slate-800">
                  {gap.review_status && (
                    <p className="mb-2 text-xs font-semibold text-indigo-600 dark:text-indigo-300">
                      Human review: {gap.review_status} — {gap.review_reason}
                    </p>
                  )}
                  <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1" htmlFor={`gap-review-${gap.gap_id || idx}`}>
                    Review rationale
                  </label>
                  <textarea
                    id={`gap-review-${gap.gap_id || idx}`}
                    value={reasons[gap.gap_id] || ''}
                    onChange={(event) => setReasons((previous) => ({ ...previous, [gap.gap_id]: event.target.value }))}
                    disabled={!snapshotId || !gap.gap_id || busyGap === gap.gap_id}
                    rows={2}
                    maxLength={2000}
                    placeholder="Explain why this gap is supported or should be rejected."
                    className="w-full rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 p-2 text-xs text-slate-800 dark:text-slate-100 disabled:opacity-60"
                  />
                  <div className="mt-2 flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      onClick={() => reviewGap(gap, 'confirm')}
                      disabled={!snapshotId || !gap.gap_id || !reasons[gap.gap_id]?.trim() || busyGap === gap.gap_id}
                      className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white disabled:opacity-50"
                    >
                      <Check className="h-3.5 w-3.5" /> Confirm gap
                    </button>
                    <button
                      type="button"
                      onClick={() => reviewGap(gap, 'reject')}
                      disabled={!snapshotId || !gap.gap_id || !reasons[gap.gap_id]?.trim() || busyGap === gap.gap_id}
                      className="inline-flex items-center gap-1 rounded-lg bg-rose-600 px-3 py-1.5 text-xs font-semibold text-white disabled:opacity-50"
                    >
                      <X className="h-3.5 w-3.5" /> Reject gap
                    </button>
                    {!snapshotId && <span className="text-[11px] text-slate-400">Save a live analysis snapshot to review this hypothesis.</span>}
                    {errors[gap.gap_id] && <span role="alert" className="text-xs text-rose-600">{errors[gap.gap_id]}</span>}
                  </div>
                </div>

                <div className="mt-4 flex justify-end">
                  <button
                    type="button"
                    onClick={() => setTab('Innovation')}
                    className="text-indigo-600 dark:text-indigo-400 hover:underline flex items-center gap-1 text-xs font-semibold"
                  >
                    View solution innovations <ArrowRight className="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
