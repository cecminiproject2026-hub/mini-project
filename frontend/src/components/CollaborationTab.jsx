import React, { useCallback, useEffect, useState } from 'react';
import {
  AlertCircle,
  Check,
  Clock3,
  History,
  LoaderCircle,
  MessageSquareText,
  Send,
  Shield,
  Users,
} from 'lucide-react';
import { apiFetch } from '../lib/api';

const API = import.meta.env.VITE_API_URL || '';
const ROLE_OPTIONS = ['advisor', 'student', 'viewer'];
const TARGET_TYPES = ['claim', 'paper', 'dataset', 'recommendation'];

async function readJson(response) {
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(payload?.error?.message || payload?.error || 'Collaboration request failed.');
  }
  return payload;
}

function Section({ title, icon: Icon, children }) {
  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-4 shadow-xs dark:border-slate-800 dark:bg-slate-900 sm:p-5">
      <h2 className="mb-4 flex items-center gap-2 text-sm font-bold text-slate-900 dark:text-white">
        <Icon className="h-4 w-4 text-indigo-500" /> {title}
      </h2>
      {children}
    </section>
  );
}

export default function CollaborationTab({ projectId, user, emailConfigured }) {
  const [collaboration, setCollaboration] = useState(null);
  const [comments, setComments] = useState([]);
  const [approvals, setApprovals] = useState([]);
  const [activity, setActivity] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [invite, setInvite] = useState({ email: '', role: 'student' });
  const [comment, setComment] = useState({ target_type: 'claim', target_key: '', body: '' });
  const [approvalReason, setApprovalReason] = useState('');
  const [busy, setBusy] = useState(false);

  const refresh = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const [collab, commentData, approvalData, activityData] = await Promise.all([
        apiFetch(`${API}/api/projects/${projectId}/collaboration`).then(readJson),
        apiFetch(`${API}/api/projects/${projectId}/comments`).then(readJson),
        apiFetch(`${API}/api/projects/${projectId}/approvals`).then(readJson),
        apiFetch(`${API}/api/projects/${projectId}/activity?limit=50`).then(readJson),
      ]);
      setCollaboration(collab);
      setComments(commentData.comments || []);
      setApprovals(approvalData.approvals || []);
      setActivity(activityData.activity || []);
    } catch (requestError) {
      setError(requestError.message || 'Collaboration data could not be loaded.');
    } finally {
      setLoading(false);
    }
  }, [projectId]);

  useEffect(() => {
    refresh();
  }, [refresh]);

  const mutate = async (url, options, successMessage) => {
    setBusy(true);
    setNotice('');
    setError('');
    try {
      await readJson(await apiFetch(url, options));
      setNotice(successMessage);
      await refresh();
      return true;
    } catch (requestError) {
      setError(requestError.message || 'Collaboration update failed.');
      return false;
    } finally {
      setBusy(false);
    }
  };

  const sendInvite = (event) => {
    event.preventDefault();
    mutate(
      `${API}/api/projects/${projectId}/invites`,
      { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(invite) },
      'Invitation sent.',
    ).then((saved) => {
      if (saved) setInvite((current) => ({ ...current, email: '' }));
    });
  };

  const addComment = (event) => {
    event.preventDefault();
    mutate(
      `${API}/api/projects/${projectId}/comments`,
      { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(comment) },
      'Comment added.',
    ).then((saved) => {
      if (saved) setComment((current) => ({ ...current, body: '' }));
    });
  };

  const submitForApproval = () => mutate(
    `${API}/api/projects/${projectId}/approvals`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ target_type: 'project', decision: 'submitted', reason: approvalReason }),
    },
    'Project submitted for advisor review.',
  ).then((saved) => {
    if (saved) setApprovalReason('');
  });

  const decision = (value) => mutate(
    `${API}/api/projects/${projectId}/approvals`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ target_type: 'project', decision: value, reason: approvalReason }),
    },
    `Project ${value}.`,
  ).then((saved) => {
    if (saved) setApprovalReason('');
  });

  if (loading && !collaboration) {
    return <div role="status" className="flex items-center justify-center gap-2 p-12 text-sm text-slate-500"><LoaderCircle className="h-4 w-4 animate-spin" /> Loading collaboration…</div>;
  }

  const role = collaboration?.current_role;
  const owner = role === 'owner';
  const advisor = role === 'advisor';
  const canSubmit = owner || role === 'student';
  const canDecide = owner || advisor;

  return (
    <div className="space-y-4">
      <div className="rounded-2xl border border-indigo-200 bg-indigo-50 p-4 text-sm text-indigo-950 dark:border-indigo-900 dark:bg-indigo-950/30 dark:text-indigo-100">
        <div className="flex items-center gap-2 font-bold"><Shield className="h-4 w-4" /> Private project · invited members only</div>
        <p className="mt-1 text-xs">You are signed in as {user?.display_name || user?.email}; your project role is <strong>{role || 'unknown'}</strong>. Analysis history is only available to listed members.</p>
      </div>
      {error && <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 p-3 text-sm text-rose-800 dark:border-rose-900 dark:bg-rose-950/30 dark:text-rose-200"><AlertCircle className="mr-2 inline h-4 w-4" />{error}</div>}
      {notice && <p role="status" className="rounded-xl bg-emerald-50 p-3 text-sm text-emerald-800 dark:bg-emerald-950/30 dark:text-emerald-200">{notice}</p>}

      <Section title="Project members and invitations" icon={Users}>
        {owner && (
          <div className="mb-4 space-y-3">
            <label className="flex items-center justify-between gap-4 rounded-xl bg-slate-50 p-3 text-sm dark:bg-slate-800">
              <span>
                <strong>Allow invitations</strong>
                <span className="mt-1 block text-xs text-slate-500 dark:text-slate-400">Project remains private; only invited members can access it.</span>
              </span>
              <input
                type="checkbox"
                aria-label="Allow project invitations"
                checked={collaboration?.sharing_enabled === true}
                disabled={busy}
                onChange={(event) => mutate(
                  `${API}/api/projects/${projectId}/collaboration/sharing`,
                  { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ sharing_enabled: event.target.checked }) },
                  event.target.checked ? 'Invitations enabled.' : 'Invitations disabled.',
                )}
              />
            </label>
            {!emailConfigured && (
              <p role="status" className="rounded-lg bg-amber-50 p-3 text-xs text-amber-900 dark:bg-amber-950/40 dark:text-amber-200">
                SMTP is not configured. Email invitations are unavailable until the server’s SMTP settings are added.
              </p>
            )}
            {collaboration?.sharing_enabled && authEmailForm(sendInvite, invite, setInvite, busy, emailConfigured)}
          </div>
        )}
        {collaboration?.members?.length ? (
          <ul className="divide-y divide-slate-100 dark:divide-slate-800">
            {collaboration.members.map((member) => (
              <li key={member.membership_id} className="flex flex-wrap items-center justify-between gap-3 py-3">
                <div>
                  <strong className="block text-sm text-slate-800 dark:text-slate-100">{member.display_name}</strong>
                  <span className="text-xs text-slate-500 dark:text-slate-400">{member.email}</span>
                </div>
                <div className="flex items-center gap-2">
                  {owner && member.role !== 'owner' ? (
                    <>
                      <select
                        aria-label={`Role for ${member.email}`}
                        value={member.role}
                        disabled={busy}
                        onChange={(event) => mutate(
                          `${API}/api/projects/${projectId}/members/${member.membership_id}`,
                          { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ role: event.target.value }) },
                          'Member role updated.',
                        )}
                        className="rounded-lg border border-slate-300 bg-white px-2 py-1 text-xs dark:border-slate-700 dark:bg-slate-900"
                      >
                        {ROLE_OPTIONS.map((option) => <option key={option}>{option}</option>)}
                      </select>
                      <button type="button" disabled={busy} onClick={() => mutate(
                        `${API}/api/projects/${projectId}/members/${member.membership_id}`,
                        { method: 'DELETE' },
                        'Member removed.',
                      )} className="rounded-lg border border-rose-200 px-2 py-1 text-xs font-semibold text-rose-700 disabled:opacity-50 dark:border-rose-900 dark:text-rose-300">Remove</button>
                    </>
                  ) : <span className="rounded-full bg-slate-100 px-3 py-1 text-xs font-semibold capitalize dark:bg-slate-800">{member.role}</span>}
                </div>
              </li>
            ))}
          </ul>
        ) : <p className="text-sm text-slate-500">No members found.</p>}
        {owner && collaboration?.invites?.length > 0 && (
          <div className="mt-4 border-t border-slate-200 pt-3 dark:border-slate-800">
            <h3 className="mb-2 text-xs font-bold uppercase tracking-wide text-slate-500">Pending invitations</h3>
            {collaboration.invites.map((pending) => (
              <div key={pending.id} className="flex flex-wrap items-center justify-between gap-2 py-2 text-xs">
                <span>{pending.email} · {pending.role} · expires {pending.expires_at}</span>
                <button type="button" disabled={busy} onClick={() => mutate(
                  `${API}/api/projects/${projectId}/invites/${pending.id}`,
                  { method: 'DELETE' },
                  'Invitation revoked.',
                )} className="font-semibold text-rose-700 underline dark:text-rose-300">Revoke</button>
              </div>
            ))}
          </div>
        )}
      </Section>

      <Section title="Comments on analysis" icon={MessageSquareText}>
        {role !== 'viewer' && (
          <form onSubmit={addComment} className="mb-5 grid grid-cols-1 gap-2 sm:grid-cols-[150px_1fr]">
            <label className="text-xs font-semibold text-slate-600 dark:text-slate-300">
              Item type
              <select value={comment.target_type} onChange={(event) => setComment({ ...comment, target_type: event.target.value })} className="mt-1 w-full rounded-lg border border-slate-300 bg-white p-2 text-sm dark:border-slate-700 dark:bg-slate-950">
                {TARGET_TYPES.map((type) => <option key={type} value={type}>{type}</option>)}
              </select>
            </label>
            <label className="text-xs font-semibold text-slate-600 dark:text-slate-300">
              Claim/paper/dataset/recommendation key
              <input required maxLength={500} value={comment.target_key} onChange={(event) => setComment({ ...comment, target_key: event.target.value })} placeholder="Stable item ID or title" className="mt-1 w-full rounded-lg border border-slate-300 bg-white p-2 text-sm dark:border-slate-700 dark:bg-slate-950" />
            </label>
            <label className="text-xs font-semibold text-slate-600 dark:text-slate-300 sm:col-span-2">
              Comment
              <textarea required maxLength={4000} rows={3} value={comment.body} onChange={(event) => setComment({ ...comment, body: event.target.value })} className="mt-1 w-full rounded-lg border border-slate-300 bg-white p-2 text-sm dark:border-slate-700 dark:bg-slate-950" />
            </label>
            <button type="submit" disabled={busy} className="inline-flex items-center justify-center gap-2 justify-self-start rounded-lg bg-indigo-600 px-3 py-2 text-xs font-bold text-white disabled:opacity-50"><Send className="h-3.5 w-3.5" /> Add comment</button>
          </form>
        )}
        {comments.length ? (
          <ul className="space-y-3">
            {comments.map((item) => (
              <li key={item.id} className="rounded-xl border border-slate-200 p-3 dark:border-slate-800">
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="text-xs text-slate-500 dark:text-slate-400">
                    <strong className="text-slate-800 dark:text-slate-200">{item.author_name}</strong> · {item.target_type}: {item.target_key}
                  </div>
                  <button
                    type="button"
                    disabled={busy || role === 'viewer' || (role === 'student' && item.author_id !== user?.id)}
                    onClick={() => mutate(
                      `${API}/api/projects/${projectId}/comments/${item.id}/resolve`,
                      { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ resolved: !item.resolved }) },
                      item.resolved ? 'Comment reopened.' : 'Comment resolved.',
                    )}
                    className="inline-flex items-center gap-1 text-xs font-semibold text-indigo-700 underline disabled:opacity-40 dark:text-indigo-300"
                  >
                    {item.resolved ? <Clock3 className="h-3.5 w-3.5" /> : <Check className="h-3.5 w-3.5" />}
                    {item.resolved ? 'Resolved · reopen' : 'Unresolved · resolve'}
                  </button>
                </div>
                <p className="mt-2 whitespace-pre-wrap text-sm text-slate-700 dark:text-slate-200">{item.body}</p>
                <time className="mt-2 block text-[11px] text-slate-400">{item.created_at}</time>
              </li>
            ))}
          </ul>
        ) : <p className="text-sm text-slate-500">No comments yet.</p>}
      </Section>

      <Section title="Advisor approval" icon={Check}>
        <p className="mb-3 text-xs text-slate-500 dark:text-slate-400">Students submit the project for review; advisors or the owner record an approval or rejection. Decisions are retained in project history.</p>
        <label className="block text-xs font-semibold text-slate-600 dark:text-slate-300">
          Review note
          <textarea rows={2} maxLength={4000} value={approvalReason} onChange={(event) => setApprovalReason(event.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 bg-white p-2 text-sm dark:border-slate-700 dark:bg-slate-950" />
        </label>
        <div className="mt-2 flex flex-wrap gap-2">
          {canSubmit && <button type="button" disabled={busy} onClick={submitForApproval} className="rounded-lg bg-indigo-600 px-3 py-2 text-xs font-bold text-white disabled:opacity-50">Submit for approval</button>}
          {canDecide && (
            <>
              <button type="button" disabled={busy} onClick={() => decision('approved')} className="rounded-lg bg-emerald-600 px-3 py-2 text-xs font-bold text-white disabled:opacity-50">Approve</button>
              <button type="button" disabled={busy} onClick={() => decision('rejected')} className="rounded-lg bg-rose-600 px-3 py-2 text-xs font-bold text-white disabled:opacity-50">Reject</button>
            </>
          )}
        </div>
        {approvals.length ? (
          <ol className="mt-4 space-y-2 border-t border-slate-200 pt-3 dark:border-slate-800">
            {approvals.map((item) => (
              <li key={item.id} className="rounded-lg bg-slate-50 p-3 text-xs dark:bg-slate-800">
                <strong className="capitalize">{item.decision}</strong> by {item.actor_name} · {item.target_type}{item.target_key ? `: ${item.target_key}` : ''}
                {item.reason && <p className="mt-1">{item.reason}</p>}
                <time className="mt-1 block text-slate-400">{item.created_at}</time>
              </li>
            ))}
          </ol>
        ) : <p className="mt-3 text-xs text-slate-500">No approval decisions recorded.</p>}
      </Section>

      <Section title="Activity history" icon={History}>
        {activity.length ? (
          <ol className="space-y-2">
            {activity.map((item) => (
              <li key={item.id} className="flex gap-3 border-l-2 border-indigo-300 pl-3 text-xs dark:border-indigo-800">
                <div>
                  <strong className="text-slate-800 dark:text-slate-100">{item.actor_name || 'System'}</strong>{' '}
                  <span className="text-slate-600 dark:text-slate-300">{item.action.replaceAll('_', ' ')}</span>
                  {item.target_key && <span className="text-slate-500"> · {item.target_type}: {item.target_key}</span>}
                  <time className="mt-1 block text-[11px] text-slate-400">{item.created_at}</time>
                </div>
              </li>
            ))}
          </ol>
        ) : <p className="text-sm text-slate-500">No activity recorded yet.</p>}
      </Section>
      {loading && <p role="status" className="text-center text-xs text-slate-500">Refreshing…</p>}
    </div>
  );
}

function authEmailForm(onSubmit, invite, setInvite, busy, emailConfigured) {
  return (
    <form onSubmit={onSubmit} className="flex flex-col gap-2 sm:flex-row">
      <label className="sr-only" htmlFor="collaborator-email">Invitee email</label>
      <input id="collaborator-email" type="email" required maxLength={320} disabled={!emailConfigured || busy} value={invite.email} onChange={(event) => setInvite({ ...invite, email: event.target.value })} placeholder="advisor@university.edu" className="min-w-0 flex-1 rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm disabled:opacity-50 dark:border-slate-700 dark:bg-slate-950" />
      <label className="sr-only" htmlFor="collaborator-role">Invitation role</label>
      <select id="collaborator-role" disabled={!emailConfigured || busy} value={invite.role} onChange={(event) => setInvite({ ...invite, role: event.target.value })} className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm disabled:opacity-50 dark:border-slate-700 dark:bg-slate-950">
        {ROLE_OPTIONS.map((role) => <option key={role} value={role}>{role}</option>)}
      </select>
      <button type="submit" disabled={busy || !emailConfigured} className="rounded-lg bg-indigo-600 px-3 py-2 text-xs font-bold text-white disabled:opacity-50">Send email invitation</button>
    </form>
  );
}
