import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  AlertCircle,
  Bell,
  Check,
  Clock3,
  ExternalLink,
  Mail,
  Pause,
  Pencil,
  Play,
  RefreshCw,
  Save,
  Send,
  Trash2,
} from 'lucide-react';
import { apiFetch } from '../lib/api';

const API = import.meta.env.VITE_API_URL || '';
const SOURCE_TYPE_LABELS = {
  papers: 'Research papers',
  paper: 'Research paper',
  datasets: 'Datasets',
  dataset: 'Dataset',
  patents: 'Patents',
  patent: 'Patent',
  research_gaps: 'Project research gaps',
  research_gap: 'Project research gap',
};

async function readJson(response) {
  const result = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(result?.error?.message || result?.error || 'Alert request failed.');
  }
  return result;
}

function initialForm(project) {
  const query = [
    project?.title,
    project?.domain,
    ...(Array.isArray(project?.technologies) ? project.technologies : []),
  ].filter((item) => typeof item === 'string' && item.trim()).join(' ');
  return {
    query: query.slice(0, 500),
    source_type: 'papers',
    search_period_hours: '24',
    delivery_channel: 'in_app',
  };
}

function displayDate(value) {
  if (!value) return 'Not run yet';
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? value : parsed.toLocaleString();
}

function deliveryStatusLabel(notification) {
  if (notification.delivery_status === 'failed') {
    return `Failed${notification.delivery_error ? `: ${notification.delivery_error}` : ''}`;
  }
  if (notification.delivery_status === 'pending') return 'Pending delivery';
  if (notification.delivery_status === 'sending') return 'Sending email';
  if (notification.delivery_channel === 'in_app') return 'Delivered in app';
  return 'Email sent';
}

export default function ProjectAlertsTab({ projectId, project }) {
  const [alerts, setAlerts] = useState([]);
  const [notifications, setNotifications] = useState([]);
  const [providers, setProviders] = useState([]);
  const [channels, setChannels] = useState([]);
  const [form, setForm] = useState(() => initialForm(project));
  const [editingId, setEditingId] = useState(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const baseUrl = `${API}/api/projects/${projectId}/alerts`;
  const availableProviders = useMemo(() => providers.filter((provider) => provider.available), [providers]);

  const refresh = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const [alertData, notificationData, providerData] = await Promise.all([
        apiFetch(baseUrl).then(readJson),
        apiFetch(`${baseUrl}/notifications?limit=100`).then(readJson),
        apiFetch(`${baseUrl}/providers`).then(readJson),
      ]);
      setAlerts(alertData.alerts || []);
      setNotifications(notificationData.notifications || []);
      setProviders(providerData.providers || []);
      setChannels(providerData.delivery_channels || []);
    } catch (requestError) {
      setError(requestError.message || 'Alert subscriptions could not be loaded.');
    } finally {
      setLoading(false);
    }
  }, [baseUrl]);

  useEffect(() => {
    refresh();
  }, [refresh]);

  const resetForm = () => {
    setForm(initialForm(project));
    setEditingId(null);
  };

  const saveAlert = async (event) => {
    event.preventDefault();
    setBusy(true);
    setError('');
    setNotice('');
    try {
      const body = {
        ...form,
        search_period_hours: Number(form.search_period_hours),
      };
      const response = await apiFetch(
        editingId ? `${baseUrl}/${editingId}` : baseUrl,
        {
          method: editingId ? 'PUT' : 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(body),
        },
      );
      const result = await readJson(response);
      setNotice(editingId ? 'Alert updated.' : `Alert created for ${result.alert.source_provider}.`);
      resetForm();
      await refresh();
    } catch (requestError) {
      setError(requestError.message || 'Alert could not be saved.');
    } finally {
      setBusy(false);
    }
  };

  const editAlert = (alert) => {
    setEditingId(alert.id);
    setForm({
      query: alert.query,
      source_type: alert.source_type,
      search_period_hours: String(alert.search_period_hours),
      delivery_channel: alert.delivery_channel,
    });
    setNotice('');
    setError('');
  };

  const updateAlert = async (alert, updates, successMessage) => {
    setBusy(true);
    setError('');
    setNotice('');
    try {
      await readJson(await apiFetch(`${baseUrl}/${alert.id}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          query: alert.query,
          source_type: alert.source_type,
          search_period_hours: alert.search_period_hours,
          delivery_channel: alert.delivery_channel,
          ...updates,
        }),
      }));
      setNotice(successMessage);
      await refresh();
    } catch (requestError) {
      setError(requestError.message || 'Alert could not be updated.');
    } finally {
      setBusy(false);
    }
  };

  const deleteAlert = async (alert) => {
    setBusy(true);
    setError('');
    setNotice('');
    try {
      await readJson(await apiFetch(`${baseUrl}/${alert.id}`, { method: 'DELETE' }));
      if (editingId === alert.id) resetForm();
      setNotice('Alert and its notification history were deleted.');
      await refresh();
    } catch (requestError) {
      setError(requestError.message || 'Alert could not be deleted.');
    } finally {
      setBusy(false);
    }
  };

  const testAlert = async (alert) => {
    setBusy(true);
    setError('');
    setNotice('');
    try {
      const { result } = await readJson(await apiFetch(`${baseUrl}/${alert.id}/test`, { method: 'POST' }));
      const message = result.error
        ? `Test completed with a provider error: ${result.error}`
        : `Test found ${result.matched} match(es): ${result.new_notifications} new notification(s), ${result.duplicates} duplicate(s).`;
      setNotice(message);
      await refresh();
    } catch (requestError) {
      setError(requestError.message || 'Alert test could not be completed.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="mx-auto max-w-6xl space-y-5">
      <header className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900 sm:p-6">
        <div className="flex items-start gap-3">
          <div className="rounded-xl bg-indigo-50 p-2.5 text-indigo-600 dark:bg-indigo-950 dark:text-indigo-300">
            <Bell className="h-5 w-5" />
          </div>
          <div>
            <h1 className="text-lg font-bold text-slate-900 dark:text-white">Project topic alerts</h1>
            <p className="mt-1 max-w-3xl text-sm text-slate-600 dark:text-slate-300">
              Subscribe to new paper, dataset, configured patent-provider, or project research-gap matches.
              A separate worker checks active alerts on their configured schedule.
            </p>
          </div>
        </div>
      </header>

      {error && (
        <div role="alert" className="flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 p-3 text-sm text-rose-800 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-200">
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" /> {error}
        </div>
      )}
      {notice && (
        <div role="status" className="flex items-start gap-2 rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-800 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-200">
          <Check className="mt-0.5 h-4 w-4 shrink-0" /> {notice}
        </div>
      )}

      <section className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900 sm:p-6">
        <h2 className="mb-4 text-sm font-bold text-slate-900 dark:text-white">
          {editingId ? 'Edit alert' : 'Create alert'}
        </h2>
        <form onSubmit={saveAlert} className="grid gap-4 md:grid-cols-2">
          <label className="block md:col-span-2">
            <span className="mb-1.5 block text-sm font-semibold text-slate-700 dark:text-slate-200">Topic query</span>
            <textarea
              required
              minLength={3}
              maxLength={500}
              rows={2}
              value={form.query}
              onChange={(event) => setForm((current) => ({ ...current, query: event.target.value }))}
              className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-900 outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20 dark:border-slate-700 dark:bg-slate-950 dark:text-white"
              placeholder="e.g. low-resource crop disease detection"
            />
          </label>
          <label className="block">
            <span className="mb-1.5 block text-sm font-semibold text-slate-700 dark:text-slate-200">Match source</span>
            <select
              value={form.source_type}
              onChange={(event) => setForm((current) => ({ ...current, source_type: event.target.value }))}
              className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm dark:border-slate-700 dark:bg-slate-950"
            >
              {providers.map((provider) => (
                <option key={provider.source_type} value={provider.source_type} disabled={!provider.available}>
                  {provider.label}{provider.available ? ` - ${provider.provider}` : ' - provider not configured'}
                </option>
              ))}
            </select>
          </label>
          <label className="block">
            <span className="mb-1.5 block text-sm font-semibold text-slate-700 dark:text-slate-200">Search period (hours)</span>
            <input
              type="number"
              min="1"
              max="720"
              step="1"
              required
              value={form.search_period_hours}
              onChange={(event) => setForm((current) => ({ ...current, search_period_hours: event.target.value }))}
              className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm dark:border-slate-700 dark:bg-slate-950"
            />
            <span className="mt-1 block text-xs text-slate-500">The worker checks due alerts at least every minute. Allowed range: 1 hour to 30 days.</span>
          </label>
          <label className="block">
            <span className="mb-1.5 block text-sm font-semibold text-slate-700 dark:text-slate-200">Delivery</span>
            <select
              value={form.delivery_channel}
              onChange={(event) => setForm((current) => ({ ...current, delivery_channel: event.target.value }))}
              className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm dark:border-slate-700 dark:bg-slate-950"
            >
              {channels.map((channel) => (
                <option key={channel.id} value={channel.id} disabled={!channel.available}>
                  {channel.label}{channel.available ? '' : ' - SMTP not configured'}
                </option>
              ))}
            </select>
          </label>
          <div className="flex items-end gap-2">
            <button type="submit" disabled={busy || loading || availableProviders.length === 0} className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-indigo-700 disabled:opacity-50">
              <Save className="h-4 w-4" /> {busy ? 'Saving...' : editingId ? 'Save changes' : 'Create alert'}
            </button>
            {editingId && (
              <button type="button" onClick={resetForm} className="rounded-xl border border-slate-300 px-4 py-2.5 text-sm font-semibold dark:border-slate-700">
                Cancel
              </button>
            )}
          </div>
        </form>
        {!channels.find((channel) => channel.id === 'email')?.available && (
          <p className="mt-3 text-xs text-amber-700 dark:text-amber-300">
            Email delivery is unavailable until SMTP_HOST and SMTP_FROM are configured on the server.
          </p>
        )}
      </section>

      <section className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900 sm:p-6">
        <div className="mb-4 flex items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-bold text-slate-900 dark:text-white">Your alerts</h2>
            <p className="mt-1 text-xs text-slate-500">Each alert stores its query and provider. Use Test now to search immediately.</p>
          </div>
          <button type="button" onClick={refresh} disabled={loading || busy} className="inline-flex items-center gap-2 text-sm font-semibold text-indigo-600 hover:underline disabled:opacity-50">
            <RefreshCw className="h-4 w-4" /> Refresh
          </button>
        </div>
        {loading ? (
          <p className="text-sm text-slate-500">Loading alerts...</p>
        ) : alerts.length === 0 ? (
          <p className="text-sm text-slate-500">No alerts created for this project yet.</p>
        ) : (
          <div className="space-y-3">
            {alerts.map((alert) => (
              <article key={alert.id} className="rounded-xl border border-slate-200 p-4 dark:border-slate-800">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <h3 className="break-words text-sm font-bold text-slate-900 dark:text-white">{alert.query}</h3>
                      <span className={`rounded-full px-2 py-0.5 text-[11px] font-bold ${alert.status === 'active' ? 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300' : 'bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300'}`}>
                        {alert.status}
                      </span>
                    </div>
                    <p className="mt-1 text-xs text-slate-500">
                      {SOURCE_TYPE_LABELS[alert.source_type]} · {alert.source_provider} · every {alert.search_period_hours} hour(s) · {alert.delivery_channel}
                    </p>
                    <p className="mt-1 text-xs text-slate-500">
                      Last checked: {displayDate(alert.last_checked_at)} · Next check: {alert.status === 'paused' ? 'Paused' : displayDate(alert.next_run_at)}
                    </p>
                    {alert.last_error && <p className="mt-1 text-xs text-rose-600 dark:text-rose-300">Last provider error: {alert.last_error}</p>}
                    {alert.last_search_status?.status && (
                      <p className="mt-1 text-xs text-slate-500">
                        Last search status: {alert.last_search_status.status}; {alert.last_search_status.matched || 0} match(es), {alert.last_search_status.new_notifications || 0} new notification(s).
                      </p>
                    )}
                  </div>
                  <div className="flex flex-wrap items-center gap-1">
                    <button type="button" onClick={() => testAlert(alert)} disabled={busy} className="inline-flex items-center gap-1 rounded-lg bg-indigo-50 px-2.5 py-2 text-xs font-semibold text-indigo-700 hover:bg-indigo-100 disabled:opacity-50 dark:bg-indigo-950 dark:text-indigo-300">
                      <Send className="h-3.5 w-3.5" /> Test now
                    </button>
                    <button type="button" onClick={() => editAlert(alert)} disabled={busy} aria-label={`Edit alert ${alert.query}`} className="rounded-lg p-2 text-slate-600 hover:bg-slate-100 disabled:opacity-50 dark:text-slate-300 dark:hover:bg-slate-800">
                      <Pencil className="h-4 w-4" />
                    </button>
                    <button
                      type="button"
                      onClick={() => updateAlert(alert, { status: alert.status === 'active' ? 'paused' : 'active' }, `Alert ${alert.status === 'active' ? 'paused' : 'resumed'}.`)}
                      disabled={busy}
                      aria-label={`${alert.status === 'active' ? 'Pause' : 'Resume'} alert ${alert.query}`}
                      className="rounded-lg p-2 text-slate-600 hover:bg-slate-100 disabled:opacity-50 dark:text-slate-300 dark:hover:bg-slate-800"
                    >
                      {alert.status === 'active' ? <Pause className="h-4 w-4" /> : <Play className="h-4 w-4" />}
                    </button>
                    <button type="button" onClick={() => deleteAlert(alert)} disabled={busy} aria-label={`Delete alert ${alert.query}`} className="rounded-lg p-2 text-rose-600 hover:bg-rose-50 disabled:opacity-50 dark:hover:bg-rose-950/40">
                      <Trash2 className="h-4 w-4" />
                    </button>
                  </div>
                </div>
              </article>
            ))}
          </div>
        )}
      </section>

      <section className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900 sm:p-6">
        <div className="mb-4 flex items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-bold text-slate-900 dark:text-white">Notification delivery status</h2>
            <p className="mt-1 text-xs text-slate-500">Notifications use one provider-independent record shape. Duplicate matches are suppressed per alert.</p>
          </div>
          <span className="inline-flex items-center gap-1 text-xs text-slate-500"><Clock3 className="h-3.5 w-3.5" /> Latest 100</span>
        </div>
        {loading ? (
          <p className="text-sm text-slate-500">Loading notifications...</p>
        ) : notifications.length === 0 ? (
          <p className="text-sm text-slate-500">No notifications yet. Create an alert and use Test now to check for matches.</p>
        ) : (
          <div className="space-y-3">
            {notifications.map((notification) => (
              <article key={notification.id} className="rounded-xl border border-slate-200 p-4 dark:border-slate-800">
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="min-w-0">
                    <h3 className="text-sm font-bold text-slate-900 dark:text-white">
                      {notification.url ? (
                        <a href={notification.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 hover:text-indigo-600">
                          {notification.title}<ExternalLink className="h-3 w-3 shrink-0" />
                        </a>
                      ) : notification.title}
                    </h3>
                    <p className="mt-1 text-xs text-slate-500">
                      {SOURCE_TYPE_LABELS[notification.source_type] || notification.source_type} · {notification.source_provider} · query: {notification.alert_query}
                    </p>
                  </div>
                  <span className={`inline-flex items-center gap-1 rounded-full px-2 py-1 text-[11px] font-bold ${notification.delivery_status === 'failed' ? 'bg-rose-100 text-rose-800 dark:bg-rose-950 dark:text-rose-300' : ['pending', 'sending'].includes(notification.delivery_status) ? 'bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-300' : 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300'}`}>
                    {notification.delivery_channel === 'email' ? <Mail className="h-3 w-3" /> : <Bell className="h-3 w-3" />}
                    {deliveryStatusLabel(notification)}
                  </span>
                </div>
                {notification.summary && <p className="mt-2 line-clamp-3 text-sm text-slate-600 dark:text-slate-300">{notification.summary}</p>}
                <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-slate-500">
                  <span>Recorded {displayDate(notification.created_at)}</span>
                  {notification.published_at && <span>Source date: {notification.published_at}</span>}
                  {notification.attempt_count > 0 && <span>Email attempts: {notification.attempt_count}</span>}
                </div>
              </article>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
