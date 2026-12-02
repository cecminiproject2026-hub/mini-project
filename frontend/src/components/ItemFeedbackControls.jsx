import React, { useEffect, useState } from 'react';
import { ThumbsDown, ThumbsUp } from 'lucide-react';

export default function ItemFeedbackControls({
  item,
  itemType,
  enabled,
  onSubmit,
}) {
  const [selectedDecision, setSelectedDecision] = useState('');
  const [savedDecision, setSavedDecision] = useState(
    item.feedback_ranking?.current_decision || '',
  );
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');

  useEffect(() => {
    setSavedDecision(item.feedback_ranking?.current_decision || '');
  }, [item.feedback_ranking?.current_decision]);

  const submit = async (event) => {
    event.preventDefault();
    if (!selectedDecision || busy || !enabled) return;
    setBusy(true);
    setError('');
    setMessage('');
    try {
      await onSubmit(itemType, item, selectedDecision, reason);
      setSavedDecision(selectedDecision);
      setSelectedDecision('');
      setReason('');
      setMessage('Saved for future rankings. This item and its evidence remain visible.');
    } catch (submitError) {
      setError(submitError.message || 'Feedback could not be saved.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="mt-4 border-t border-slate-100 pt-3 dark:border-slate-800">
      <div className="flex flex-wrap items-center gap-2">
        <span className="mr-1 text-[11px] font-semibold text-slate-500 dark:text-slate-400">
          Improve future rankings:
        </span>
        <button
          type="button"
          disabled={!enabled || busy}
          onClick={() => {
            setSelectedDecision('accepted');
            setMessage('');
            setError('');
          }}
          aria-pressed={savedDecision === 'accepted'}
          className="inline-flex items-center gap-1 rounded-lg border border-emerald-200 px-2.5 py-1.5 text-[11px] font-semibold text-emerald-700 hover:bg-emerald-50 disabled:cursor-not-allowed disabled:opacity-50 dark:border-emerald-900 dark:text-emerald-300 dark:hover:bg-emerald-950/40"
        >
          <ThumbsUp className="h-3.5 w-3.5" />
          {savedDecision === 'accepted' ? 'Accepted' : 'Accept'}
        </button>
        <button
          type="button"
          disabled={!enabled || busy}
          onClick={() => {
            setSelectedDecision('rejected');
            setMessage('');
            setError('');
          }}
          aria-pressed={savedDecision === 'rejected'}
          className="inline-flex items-center gap-1 rounded-lg border border-rose-200 px-2.5 py-1.5 text-[11px] font-semibold text-rose-700 hover:bg-rose-50 disabled:cursor-not-allowed disabled:opacity-50 dark:border-rose-900 dark:text-rose-300 dark:hover:bg-rose-950/40"
        >
          <ThumbsDown className="h-3.5 w-3.5" />
          {savedDecision === 'rejected' ? 'Rejected' : 'Reject'}
        </button>
        {!enabled && (
          <span className="text-[11px] text-slate-400">
            Sign in to save project feedback.
          </span>
        )}
      </div>
      {item.feedback_ranking?.explanation && (
        <p className="mt-2 text-[10px] leading-relaxed text-slate-500 dark:text-slate-400">
          {item.feedback_ranking.explanation}{' '}
          Ranking adjustment: {item.feedback_ranking.adjustment > 0 ? '+' : ''}
          {item.feedback_ranking.adjustment}. Ordering only; source scores and evidence are unchanged.
        </p>
      )}
      {selectedDecision && (
        <form onSubmit={submit} className="mt-3 space-y-2">
          <label className="block text-[11px] font-semibold text-slate-600 dark:text-slate-300">
            Optional reason
            <textarea
              maxLength={2000}
              rows={2}
              value={reason}
              onChange={(event) => setReason(event.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-200 bg-slate-50 p-2 text-xs text-slate-800 focus:outline-hidden focus:ring-2 focus:ring-indigo-500/30 dark:border-slate-700 dark:bg-slate-800 dark:text-white"
              placeholder="What made this item useful or unsuitable?"
            />
          </label>
          <div className="flex items-center gap-2">
            <button
              type="submit"
              disabled={busy || !enabled}
              className="rounded-lg bg-indigo-600 px-3 py-1.5 text-[11px] font-bold text-white hover:bg-indigo-500 disabled:opacity-60"
            >
              {busy ? 'Saving…' : `Save ${selectedDecision === 'accepted' ? 'acceptance' : 'rejection'}`}
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => setSelectedDecision('')}
              className="rounded-lg px-3 py-1.5 text-[11px] font-semibold text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800"
            >
              Cancel
            </button>
          </div>
        </form>
      )}
      {message && <p role="status" className="mt-2 text-[11px] text-emerald-700 dark:text-emerald-300">{message}</p>}
      {error && <p role="alert" className="mt-2 text-[11px] text-rose-700 dark:text-rose-300">{error}</p>}
    </div>
  );
}
