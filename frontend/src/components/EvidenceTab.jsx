import React, { useCallback, useEffect, useState } from 'react';
import {
  AlertCircle,
  CheckCircle2,
  FileSearch,
  FileUp,
  Link2,
  LoaderCircle,
  Search
} from 'lucide-react';
import EvidenceBadge from './EvidenceBadge';
import { apiFetch } from '../lib/api';

const API = import.meta.env.VITE_API_URL || '';

async function requestJson(url, options) {
  const response = await apiFetch(url, options);
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || result.message || 'Evidence request failed.');
  return result;
}

function ProviderStatus({ status }) {
  const providers = Object.entries(status || {});
  const failed = providers.filter(([, message]) => message);
  if (!providers.length) {
    return (
      <div className="rounded-xl border border-slate-200 bg-slate-50 p-3 text-xs text-slate-600 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-300">
        Provider status is not included in this analysis.
      </div>
    );
  }
  if (!failed.length) {
    return (
      <div role="status" className="flex items-start gap-2 rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-xs text-emerald-800 dark:border-emerald-900 dark:bg-emerald-950/30 dark:text-emerald-200">
        <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" />
        All analysis providers completed without reported errors.
      </div>
    );
  }
  return (
    <div role="status" className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-200">
      <div className="flex items-center gap-2 font-bold">
        <AlertCircle className="h-4 w-4" /> Partial provider results
      </div>
      <ul className="mt-2 space-y-1">
        {providers.map(([name, error]) => (
          <li key={name}>
            <strong>{name.replaceAll('_', ' ')}:</strong> {error ? `Unavailable — ${error}` : 'Responded'}
          </li>
        ))}
      </ul>
    </div>
  );
}

export default function EvidenceTab({ providerStatus = {} }) {
  const [evidence, setEvidence] = useState([]);
  const [documents, setDocuments] = useState([]);
  const [claimText, setClaimText] = useState('');
  const [verification, setVerification] = useState(null);
  const [sourceUrl, setSourceUrl] = useState('');
  const [selectedFile, setSelectedFile] = useState(null);
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  const loadLibrary = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const [evidenceResult, documentResult] = await Promise.allSettled([
        requestJson(`${API}/api/evidence`),
        requestJson(`${API}/api/documents`)
      ]);
      const errors = [];
      if (evidenceResult.status === 'fulfilled') {
        setEvidence(evidenceResult.value.data || []);
      } else {
        errors.push(`Evidence records: ${evidenceResult.reason.message}`);
      }
      if (documentResult.status === 'fulfilled') {
        setDocuments(documentResult.value.data || []);
      } else {
        errors.push(`Documents: ${documentResult.reason.message}`);
      }
      if (errors.length) setError(errors.join(' '));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadLibrary();
  }, [loadLibrary]);

  const verifyClaim = async (event) => {
    event.preventDefault();
    if (!claimText.trim()) return;
    setBusy(true);
    setError('');
    setNotice('');
    setVerification(null);
    try {
      const result = await requestJson(`${API}/api/claims/verify`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ claim_text: claimText.trim() })
      });
      setVerification(result);
      setNotice(result.mode === 'demo'
        ? 'Verification used the in-memory demo evidence store.'
        : 'Verification completed using indexed source passages.');
      await loadLibrary();
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setBusy(false);
    }
  };

  const ingestUrl = async (event) => {
    event.preventDefault();
    if (!sourceUrl.trim()) return;
    setBusy(true);
    setError('');
    setNotice('');
    try {
      const result = await requestJson(`${API}/api/documents/ingest-url`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ url: sourceUrl.trim() })
      });
      setSourceUrl('');
      setNotice(`Source indexed: ${result.data?.title || 'document'}`);
      await loadLibrary();
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setBusy(false);
    }
  };

  const uploadDocument = async (event) => {
    event.preventDefault();
    if (!selectedFile) return;
    setBusy(true);
    setError('');
    setNotice('');
    try {
      const formData = new FormData();
      formData.append('file', selectedFile);
      const result = await requestJson(`${API}/api/documents/upload`, {
        method: 'POST',
        body: formData
      });
      setSelectedFile(null);
      event.currentTarget.reset();
      setNotice(`Source indexed: ${result.data?.title || result.data?.filename || 'document'}`);
      await loadLibrary();
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setBusy(false);
    }
  };

  const linkedDocuments = documents.filter((document) => document.status === 'completed');
  const failedDocuments = documents.filter((document) => document.status === 'failed');

  return (
    <div className="space-y-5">
      <section className="rounded-2xl border border-slate-200/80 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900 sm:p-6">
        <div className="flex items-start gap-3">
          <div className="rounded-xl bg-indigo-50 p-2 text-indigo-600 dark:bg-indigo-950/60 dark:text-indigo-300">
            <FileSearch className="h-5 w-5" />
          </div>
          <div>
            <h2 className="font-bold text-slate-900 dark:text-white">Evidence review workspace</h2>
            <p className="mt-1 text-xs leading-relaxed text-slate-500 dark:text-slate-400">
              Verify a claim against indexed source passages, inspect citations, and accept or reject evidence. Relevance labels are review aids, not proof.
            </p>
          </div>
        </div>
        <div className="mt-4"><ProviderStatus status={providerStatus} /></div>

        <form onSubmit={verifyClaim} className="mt-5 space-y-2">
          <label htmlFor="evidence-claim" className="block text-xs font-bold text-slate-700 dark:text-slate-200">Claim to verify</label>
          <textarea
            id="evidence-claim"
            value={claimText}
            onChange={(event) => setClaimText(event.target.value)}
            maxLength={5000}
            rows={3}
            placeholder="Enter a factual claim from your analysis..."
            className="w-full resize-y rounded-xl border border-slate-200 bg-slate-50 p-3 text-sm text-slate-900 placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-indigo-500/30 dark:border-slate-700 dark:bg-slate-800 dark:text-white"
          />
          <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
            <span className="text-[11px] text-slate-400">{claimText.length}/5000 characters</span>
            <button type="submit" disabled={busy || !claimText.trim()} className="inline-flex items-center justify-center gap-2 rounded-xl bg-indigo-600 px-4 py-2.5 text-xs font-bold text-white disabled:cursor-not-allowed disabled:opacity-50">
              {busy ? <LoaderCircle className="h-4 w-4 animate-spin" /> : <Search className="h-4 w-4" />}
              {busy ? 'Checking evidence...' : 'Verify claim'}
            </button>
          </div>
        </form>
      </section>

      <section className="grid gap-4 lg:grid-cols-2">
        <form onSubmit={ingestUrl} className="space-y-3 rounded-2xl border border-slate-200/80 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900">
          <div className="flex items-center gap-2">
            <Link2 className="h-4 w-4 text-indigo-500" />
            <h3 className="text-sm font-bold text-slate-900 dark:text-white">Add source by URL</h3>
          </div>
          <label htmlFor="evidence-source-url" className="sr-only">Public PDF or HTML source URL</label>
          <input id="evidence-source-url" type="url" required value={sourceUrl} onChange={(event) => setSourceUrl(event.target.value)} placeholder="https://example.org/paper.pdf" className="w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5 text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-800 dark:text-white" />
          <button type="submit" disabled={busy || !sourceUrl.trim()} className="w-full rounded-xl border border-slate-200 px-3 py-2 text-xs font-semibold text-slate-700 disabled:opacity-50 dark:border-slate-700 dark:text-slate-200">Index public source</button>
          <p className="text-[10px] text-slate-400">Public PDF or HTML, up to 10 MB. The source must allow public access.</p>
        </form>

        <form onSubmit={uploadDocument} className="space-y-3 rounded-2xl border border-slate-200/80 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900">
          <div className="flex items-center gap-2">
            <FileUp className="h-4 w-4 text-cyan-500" />
            <h3 className="text-sm font-bold text-slate-900 dark:text-white">Upload a source</h3>
          </div>
          <label htmlFor="evidence-file" className="sr-only">PDF or HTML document</label>
          <input id="evidence-file" type="file" accept=".pdf,.html,.htm,application/pdf,text/html" onChange={(event) => setSelectedFile(event.target.files?.[0] || null)} className="block w-full text-xs text-slate-600 file:mr-3 file:rounded-lg file:border-0 file:bg-slate-100 file:px-3 file:py-2 file:text-xs file:font-semibold dark:text-slate-300 dark:file:bg-slate-800" />
          <button type="submit" disabled={busy || !selectedFile} className="w-full rounded-xl border border-slate-200 px-3 py-2 text-xs font-semibold text-slate-700 disabled:opacity-50 dark:border-slate-700 dark:text-slate-200">Upload and index</button>
          <p className="text-[10px] text-slate-400">PDF or HTML, up to 10 MB. Page and section locations are retained when available.</p>
        </form>
      </section>

      {error && <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 p-3 text-xs text-rose-700 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-300">{error}</div>}
      {notice && <div role="status" className="rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-xs text-emerald-800 dark:border-emerald-900 dark:bg-emerald-950/30 dark:text-emerald-200">{notice}</div>}

      {verification && (
        <section className="space-y-3 rounded-2xl border border-slate-200/80 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="min-w-0">
              <h3 className="text-sm font-bold text-slate-900 dark:text-white">Claim verification result</h3>
              <p className="mt-1 break-words text-xs text-slate-500 dark:text-slate-400">{verification.data?.claim_text}</p>
            </div>
            <EvidenceBadge
              claimText={verification.data?.claim_text}
              evidence={verification.data?.evidence || []}
              status={verification.data?.status}
              label="Claim"
            />
          </div>
          {verification.data?.rationale && <p className="text-xs leading-relaxed text-slate-600 dark:text-slate-300">{verification.data.rationale}</p>}
          {verification.data?.evidence?.length ? (
            <div className="grid gap-2 sm:grid-cols-2">
              {verification.data.evidence.map((item) => (
                <article key={item.id} className="rounded-xl border border-slate-200 bg-slate-50 p-3 dark:border-slate-800 dark:bg-slate-800/50">
                  <p className="line-clamp-3 text-xs italic text-slate-700 dark:text-slate-200">“{item.quoted_text}”</p>
                  <p className="mt-2 line-clamp-1 text-[10px] font-semibold text-slate-500">{item.source?.title || 'Untitled source'}</p>
                  <div className="mt-2"><EvidenceBadge claimText={verification.data?.claim_text} evidence={[item]} status={verification.data?.status} compact /></div>
                </article>
              ))}
            </div>
          ) : (
            <div className="rounded-xl border border-dashed border-amber-300 bg-amber-50 p-4 text-xs text-amber-800 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-200">
              No matching source passages were found. This is missing evidence, not proof that the claim is false.
            </div>
          )}
        </section>
      )}

      <section className="space-y-3">
        <div className="flex flex-col gap-1 sm:flex-row sm:items-end sm:justify-between">
          <div>
            <h3 className="text-sm font-bold text-slate-900 dark:text-white">Indexed evidence library</h3>
            <p className="text-xs text-slate-500 dark:text-slate-400">{evidence.length} passage{evidence.length === 1 ? '' : 's'} · {linkedDocuments.length} indexed document{linkedDocuments.length === 1 ? '' : 's'}</p>
          </div>
          {failedDocuments.length > 0 && <span className="text-[11px] font-semibold text-amber-700 dark:text-amber-300">{failedDocuments.length} source{failedDocuments.length === 1 ? '' : 's'} failed to index</span>}
        </div>

        {loading ? (
          <div role="status" className="flex items-center justify-center gap-2 rounded-2xl border border-slate-200 bg-white p-8 text-xs text-slate-500 dark:border-slate-800 dark:bg-slate-900">
            <LoaderCircle className="h-4 w-4 animate-spin" /> Loading evidence library...
          </div>
        ) : evidence.length === 0 && !error ? (
          <div className="rounded-2xl border border-dashed border-slate-300 bg-white p-8 text-center dark:border-slate-700 dark:bg-slate-900">
            <FileSearch className="mx-auto h-8 w-8 text-slate-400" />
            <p className="mt-2 text-sm font-bold text-slate-800 dark:text-slate-200">No evidence passages yet</p>
            <p className="mt-1 text-xs text-slate-500">Index a PDF/HTML source, then verify a claim to create citable passages.</p>
          </div>
        ) : (
          <div className="grid gap-3 md:grid-cols-2">
            {evidence.map((item) => (
              <article key={item.id} className="min-w-0 rounded-2xl border border-slate-200/80 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
                <p className="line-clamp-3 break-words text-xs leading-relaxed text-slate-700 dark:text-slate-200">“{item.quoted_text}”</p>
                <p className="mt-2 line-clamp-1 text-[11px] font-bold text-slate-900 dark:text-white">{item.source?.title || 'Untitled source'}</p>
                <p className="mt-1 text-[10px] text-slate-500 dark:text-slate-400">{item.page_or_section || 'Location unavailable'}</p>
                <div className="mt-3"><EvidenceBadge claimText={claimText || item.quoted_text} evidence={[item]} /></div>
              </article>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
