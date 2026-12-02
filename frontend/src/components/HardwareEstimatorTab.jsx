import React, { useCallback, useEffect, useState } from 'react';
import { AlertCircle, Calculator, Check, Cpu, Database, DollarSign, Save, Trash2 } from 'lucide-react';
import { apiFetch } from '../lib/api';

const API = import.meta.env.VITE_API_URL || '';
const INITIAL_INPUTS = {
  workload: 'image_classification',
  model_name: '',
  model_size_b: '',
  dataset_size_gb: '10',
  target_hardware: 'gpu_t4',
  epochs: '10',
  inference_items_per_month: '',
  include_cloud_cost: false,
  cloud_hourly_rate_usd: '',
  cloud_storage_rate_usd_gb_month: '',
};
const RANGE_LABELS = [
  ['low', 'Low'],
  ['expected', 'Expected'],
  ['high', 'High'],
];

async function readJson(response) {
  const result = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(result?.error?.message || result?.error || 'Hardware estimator request failed.');
  }
  return result;
}

function requestInputs(inputs) {
  return {
    ...inputs,
    model_size_b: inputs.model_size_b === '' ? null : Number(inputs.model_size_b),
    dataset_size_gb: inputs.dataset_size_gb === '' ? null : Number(inputs.dataset_size_gb),
    epochs: inputs.epochs === '' ? null : Number(inputs.epochs),
    inference_items_per_month: inputs.inference_items_per_month === '' ? null : Number(inputs.inference_items_per_month),
    cloud_hourly_rate_usd: inputs.cloud_hourly_rate_usd === '' ? null : Number(inputs.cloud_hourly_rate_usd),
    cloud_storage_rate_usd_gb_month: inputs.cloud_storage_rate_usd_gb_month === ''
      ? null
      : Number(inputs.cloud_storage_rate_usd_gb_month),
  };
}

function RangeValues({ values, suffix = '' }) {
  if (!values) return <p className="text-sm text-slate-500">Not estimated</p>;
  return (
    <dl className="grid grid-cols-3 gap-2">
      {RANGE_LABELS.map(([key, label]) => (
        <div key={key} className="rounded-xl bg-slate-50 p-2 dark:bg-slate-800/70">
          <dt className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">{label}</dt>
          <dd className="mt-1 text-sm font-bold text-slate-900 dark:text-white">
            {Number(values[key]).toLocaleString(undefined, { maximumFractionDigits: 2 })}{suffix}
          </dd>
        </div>
      ))}
    </dl>
  );
}

function Field({ label, value, onChange, type = 'text', min, step, required = false, hint }) {
  return (
    <label className="block">
      <span className="mb-1.5 block text-sm font-semibold text-slate-700 dark:text-slate-200">{label}</span>
      <input
        className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-900 outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20 dark:border-slate-700 dark:bg-slate-950 dark:text-white"
        type={type}
        min={min}
        step={step}
        required={required}
        value={value}
        onChange={(event) => onChange(event.target.value)}
      />
      {hint && <span className="mt-1 block text-xs text-slate-500">{hint}</span>}
    </label>
  );
}

function estimateSummary(estimate) {
  if (!estimate) return '-';
  return `${estimate.training_hours.expected} h training / ${estimate.inference_hours_per_month.expected} h inference-month`;
}

export default function HardwareEstimatorTab({ projectId }) {
  const [inputs, setInputs] = useState(INITIAL_INPUTS);
  const [scenarioName, setScenarioName] = useState('');
  const [estimate, setEstimate] = useState(null);
  const [savedScenarios, setSavedScenarios] = useState([]);
  const [selectedIds, setSelectedIds] = useState([]);
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const baseUrl = `${API}/api/projects/${projectId}`;

  const loadScenarios = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const result = await readJson(await apiFetch(`${baseUrl}/hardware-scenarios`));
      setSavedScenarios(result.scenarios || []);
    } catch (requestError) {
      setError(requestError.message || 'Saved scenarios could not be loaded.');
    } finally {
      setLoading(false);
    }
  }, [baseUrl]);

  useEffect(() => {
    loadScenarios();
  }, [loadScenarios]);

  const updateInput = (field, value) => setInputs((current) => ({ ...current, [field]: value }));

  const calculate = async (event) => {
    event.preventDefault();
    setBusy(true);
    setError('');
    setNotice('');
    try {
      const result = await readJson(await apiFetch(`${baseUrl}/hardware-estimates/preview`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(requestInputs(inputs)),
      }));
      setEstimate(result.estimate);
    } catch (requestError) {
      setEstimate(null);
      setError(requestError.message || 'Estimate could not be calculated.');
    } finally {
      setBusy(false);
    }
  };

  const saveScenario = async () => {
    if (!estimate) return;
    setBusy(true);
    setError('');
    setNotice('');
    try {
      const result = await readJson(await apiFetch(`${baseUrl}/hardware-scenarios`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: scenarioName, inputs: requestInputs(inputs) }),
      }));
      setSavedScenarios((current) => [result.scenario, ...current.filter((item) => item.id !== result.scenario.id)]);
      setSelectedIds((current) => [...new Set([...current, result.scenario.id])]);
      setScenarioName('');
      setNotice(`Saved scenario "${result.scenario.name}".`);
    } catch (requestError) {
      setError(requestError.message || 'Scenario could not be saved.');
    } finally {
      setBusy(false);
    }
  };

  const openScenario = (scenario) => {
    setInputs({
      ...INITIAL_INPUTS,
      ...scenario.inputs,
      model_size_b: scenario.inputs.model_size_b == null ? '' : String(scenario.inputs.model_size_b),
      dataset_size_gb: String(scenario.inputs.dataset_size_gb),
      epochs: String(scenario.inputs.epochs),
      inference_items_per_month: scenario.inputs.inference_items_per_month == null
        ? ''
        : String(scenario.inputs.inference_items_per_month),
      cloud_hourly_rate_usd: scenario.inputs.cloud_hourly_rate_usd == null
        ? ''
        : String(scenario.inputs.cloud_hourly_rate_usd),
      cloud_storage_rate_usd_gb_month: scenario.inputs.cloud_storage_rate_usd_gb_month == null
        ? ''
        : String(scenario.inputs.cloud_storage_rate_usd_gb_month),
    });
    setScenarioName(scenario.name);
    setEstimate(scenario.estimate);
    setNotice(`Opened saved scenario "${scenario.name}".`);
    setError('');
  };

  const removeScenario = async (scenario) => {
    setBusy(true);
    setError('');
    setNotice('');
    try {
      await readJson(await apiFetch(`${baseUrl}/hardware-scenarios/${scenario.id}`, { method: 'DELETE' }));
      setSavedScenarios((current) => current.filter((item) => item.id !== scenario.id));
      setSelectedIds((current) => current.filter((id) => id !== scenario.id));
      setNotice(`Deleted scenario "${scenario.name}".`);
    } catch (requestError) {
      setError(requestError.message || 'Scenario could not be deleted.');
    } finally {
      setBusy(false);
    }
  };

  const toggleComparison = (id) => setSelectedIds((current) => (
    current.includes(id) ? current.filter((item) => item !== id) : [...current, id]
  ));
  const comparedScenarios = savedScenarios.filter((scenario) => selectedIds.includes(scenario.id));

  return (
    <div className="mx-auto max-w-6xl space-y-5">
      <header className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900 sm:p-6">
        <div className="flex items-start gap-3">
          <div className="rounded-xl bg-indigo-50 p-2.5 text-indigo-600 dark:bg-indigo-950 dark:text-indigo-300">
            <Calculator className="h-5 w-5" />
          </div>
          <div>
            <h1 className="text-lg font-bold text-slate-900 dark:text-white">Hardware and cost estimator</h1>
            <p className="mt-1 max-w-3xl text-sm text-slate-600 dark:text-slate-300">
              Explore planning ranges from editable workload and hardware coefficients. They are estimates, not measured performance.
              Validate with a representative run before committing resources.
            </p>
          </div>
        </div>
      </header>

      {error && (
        <div role="alert" className="flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-800 dark:border-red-900 dark:bg-red-950/40 dark:text-red-200">
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" /> {error}
        </div>
      )}
      {notice && (
        <div role="status" className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-800 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-200">
          <Check className="h-4 w-4 shrink-0" /> {notice}
        </div>
      )}

      <section className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900 sm:p-6">
        <h2 className="mb-4 flex items-center gap-2 text-sm font-bold text-slate-900 dark:text-white">
          <Cpu className="h-4 w-4 text-indigo-500" /> Workload inputs
        </h2>
        <form onSubmit={calculate} className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          <label className="block">
            <span className="mb-1.5 block text-sm font-semibold text-slate-700 dark:text-slate-200">Model or workload</span>
            <select
              className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm dark:border-slate-700 dark:bg-slate-950"
              value={inputs.workload}
              onChange={(event) => updateInput('workload', event.target.value)}
            >
              <option value="tabular_ml">Tabular machine learning</option>
              <option value="image_classification">Image classification</option>
              <option value="object_detection">Object detection</option>
              <option value="llm_finetuning">LLM fine-tuning</option>
            </select>
          </label>
          <Field label="Model name (optional)" value={inputs.model_name} onChange={(value) => updateInput('model_name', value)} />
          {inputs.workload === 'llm_finetuning' && (
            <Field
              label="Model size (billions of parameters)"
              type="number"
              min="0.01"
              step="0.1"
              value={inputs.model_size_b}
              onChange={(value) => updateInput('model_size_b', value)}
              hint="If omitted, the configured reference size is used and flagged."
            />
          )}
          <Field
            label="Dataset size (GB)"
            type="number"
            min="0.01"
            step="any"
            required
            value={inputs.dataset_size_gb}
            onChange={(value) => updateInput('dataset_size_gb', value)}
          />
          <label className="block">
            <span className="mb-1.5 block text-sm font-semibold text-slate-700 dark:text-slate-200">Target hardware</span>
            <select
              className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm dark:border-slate-700 dark:bg-slate-950"
              value={inputs.target_hardware}
              onChange={(event) => updateInput('target_hardware', event.target.value)}
            >
              <option value="cpu_4vcpu">Generic CPU - 4 vCPU</option>
              <option value="gpu_t4">Generic GPU - T4 class</option>
              <option value="gpu_a10">Generic GPU - A10 class</option>
              <option value="gpu_a100">Generic GPU - A100 class</option>
            </select>
          </label>
          <Field
            label="Training epochs"
            type="number"
            min="1"
            step="1"
            required
            value={inputs.epochs}
            onChange={(value) => updateInput('epochs', value)}
          />
          <Field
            label="Monthly inference items (optional)"
            type="number"
            min="1"
            step="1"
            value={inputs.inference_items_per_month}
            onChange={(value) => updateInput('inference_items_per_month', value)}
            hint="Blank uses one dataset-equivalent pass and lowers confidence."
          />
          <label className="flex items-center gap-2 self-center text-sm font-medium text-slate-700 dark:text-slate-200">
            <input
              type="checkbox"
              checked={inputs.include_cloud_cost}
              onChange={(event) => updateInput('include_cloud_cost', event.target.checked)}
            />
            Include optional cloud-cost estimate
          </label>
          {inputs.include_cloud_cost && (
            <>
              <Field
                label="Cloud compute rate (USD/hour)"
                type="number"
                min="0.01"
                step="any"
                value={inputs.cloud_hourly_rate_usd}
                onChange={(value) => updateInput('cloud_hourly_rate_usd', value)}
                hint="Use your provider and region's current price."
              />
              <Field
                label="Cloud storage rate (USD/GB-month, optional)"
                type="number"
                min="0"
                step="any"
                value={inputs.cloud_storage_rate_usd_gb_month}
                onChange={(value) => updateInput('cloud_storage_rate_usd_gb_month', value)}
                hint="Leave blank to exclude storage charges."
              />
            </>
          )}
          <div className="flex items-end">
            <button
              type="submit"
              disabled={busy}
              className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-indigo-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-indigo-700 disabled:opacity-60"
            >
              <Calculator className="h-4 w-4" /> {busy ? 'Calculating...' : 'Calculate ranges'}
            </button>
          </div>
        </form>
      </section>

      {estimate && (
        <section className="space-y-4 rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900 sm:p-6">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <h2 className="text-base font-bold text-slate-900 dark:text-white">Estimate: {estimate.workload_label}</h2>
              <p className="mt-1 text-sm text-slate-500">{estimate.hardware_label} · Confidence: {estimate.confidence.level}</p>
            </div>
            <label className="w-full max-w-xs">
              <span className="mb-1 block text-xs font-semibold text-slate-600 dark:text-slate-300">Scenario name to save</span>
              <input
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-950"
                value={scenarioName}
                onChange={(event) => setScenarioName(event.target.value)}
                maxLength={200}
                placeholder="e.g. T4 baseline"
              />
            </label>
            <button
              type="button"
              disabled={busy || !scenarioName.trim()}
              onClick={saveScenario}
              className="inline-flex items-center gap-2 rounded-xl border border-indigo-200 px-3 py-2 text-sm font-semibold text-indigo-700 hover:bg-indigo-50 disabled:opacity-50 dark:border-indigo-900 dark:text-indigo-300 dark:hover:bg-indigo-950"
            >
              <Save className="h-4 w-4" /> Save scenario
            </button>
          </div>

          <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
            <MetricCard title="Training (hours per run)" icon={Cpu} values={estimate.training_hours} suffix=" h" />
            <MetricCard title="Inference (hours per month)" icon={Calculator} values={estimate.inference_hours_per_month} suffix=" h" />
            <MetricCard title="Storage (GB)" icon={Database} values={estimate.storage_gb} suffix=" GB" />
            <MetricCard title="Cloud cost (USD)" icon={DollarSign} values={estimate.cloud_cost_usd} suffix=" USD" />
          </div>

          {estimate.warnings.length > 0 && (
            <div className="rounded-xl border border-amber-200 bg-amber-50 p-3 dark:border-amber-900 dark:bg-amber-950/30">
              <h3 className="mb-1 flex items-center gap-2 text-sm font-bold text-amber-900 dark:text-amber-200">
                <AlertCircle className="h-4 w-4" /> Assumptions and input warnings
              </h3>
              <ul className="list-disc space-y-1 pl-5 text-sm text-amber-900 dark:text-amber-100">
                {estimate.warnings.map((warning) => <li key={warning}>{warning}</li>)}
              </ul>
            </div>
          )}
          <details className="rounded-xl border border-slate-200 p-3 dark:border-slate-800">
            <summary className="cursor-pointer text-sm font-semibold">Formula assumptions and disclaimer</summary>
            <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-slate-600 dark:text-slate-300">
              {estimate.assumptions.map((assumption) => <li key={assumption}>{assumption}</li>)}
            </ul>
            <p className="mt-3 text-sm font-medium text-slate-700 dark:text-slate-200">{estimate.disclaimer}</p>
          </details>
        </section>
      )}

      <section className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900 sm:p-6">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-base font-bold text-slate-900 dark:text-white">Saved hardware scenarios</h2>
            <p className="mt-1 text-xs text-slate-500">Select scenarios to compare. Reopening restores their inputs and saved estimate.</p>
          </div>
          <button type="button" onClick={loadScenarios} disabled={loading || busy} className="text-sm font-semibold text-indigo-600 hover:underline">
            Refresh
          </button>
        </div>
        {loading ? (
          <p className="text-sm text-slate-500">Loading saved scenarios...</p>
        ) : savedScenarios.length === 0 ? (
          <p className="text-sm text-slate-500">No scenarios saved for this project yet.</p>
        ) : (
          <div className="space-y-2">
            {savedScenarios.map((scenario) => (
              <div key={scenario.id} className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 p-3 dark:border-slate-800">
                <label className="flex min-w-0 flex-1 items-start gap-3">
                  <input
                    type="checkbox"
                    checked={selectedIds.includes(scenario.id)}
                    onChange={() => toggleComparison(scenario.id)}
                    aria-label={`Compare ${scenario.name}`}
                    className="mt-1"
                  />
                  <span className="min-w-0">
                    <span className="block truncate text-sm font-bold text-slate-900 dark:text-white">{scenario.name}</span>
                    <span className="block text-xs text-slate-500">{estimateSummary(scenario.estimate)}</span>
                  </span>
                </label>
                <div className="flex items-center gap-2">
                  <button type="button" onClick={() => openScenario(scenario)} className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold hover:bg-slate-50 dark:border-slate-700 dark:hover:bg-slate-800">
                    Reopen
                  </button>
                  <button type="button" onClick={() => removeScenario(scenario)} disabled={busy} aria-label={`Delete ${scenario.name}`} className="rounded-lg p-2 text-red-600 hover:bg-red-50 disabled:opacity-50 dark:hover:bg-red-950/40">
                    <Trash2 className="h-4 w-4" />
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
        {comparedScenarios.length > 0 && (
          <div className="mt-5 overflow-x-auto">
            <h3 className="mb-2 text-sm font-bold text-slate-800 dark:text-slate-200">Scenario comparison</h3>
            <table className="min-w-full text-left text-xs">
              <thead className="text-slate-500">
                <tr>
                  <th className="p-2">Metric</th>
                  {comparedScenarios.map((scenario) => <th key={scenario.id} className="min-w-40 p-2">{scenario.name}</th>)}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                <ComparisonRow label="Workload / hardware" values={comparedScenarios.map((scenario) => `${scenario.estimate.workload_label} / ${scenario.estimate.hardware_label}`)} />
                <ComparisonRow label="Training hours (low / expected / high)" values={comparedScenarios.map((scenario) => formatRange(scenario.estimate.training_hours, ' h'))} />
                <ComparisonRow label="Inference hours / month (low / expected / high)" values={comparedScenarios.map((scenario) => formatRange(scenario.estimate.inference_hours_per_month, ' h'))} />
                <ComparisonRow label="Storage GB (low / expected / high)" values={comparedScenarios.map((scenario) => formatRange(scenario.estimate.storage_gb, ' GB'))} />
                <ComparisonRow label="Cloud cost USD (low / expected / high)" values={comparedScenarios.map((scenario) => formatRange(scenario.estimate.cloud_cost_usd, ' USD'))} />
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}

function MetricCard({ title, icon: Icon, values, suffix }) {
  return (
    <div className="rounded-xl border border-slate-200 p-3 dark:border-slate-800">
      <h3 className="mb-2 flex items-center gap-2 text-xs font-semibold text-slate-600 dark:text-slate-300">
        <Icon className="h-4 w-4 text-indigo-500" /> {title}
      </h3>
      <RangeValues values={values} suffix={suffix} />
    </div>
  );
}

function formatRange(values, suffix) {
  if (!values) return 'Not estimated';
  return RANGE_LABELS.map(([key]) => `${values[key]}${suffix}`).join(' / ');
}

function ComparisonRow({ label, values }) {
  return (
    <tr>
      <th scope="row" className="whitespace-nowrap p-2 font-semibold text-slate-600 dark:text-slate-300">{label}</th>
      {values.map((value, index) => <td key={`${index}-${value}`} className="p-2 text-slate-800 dark:text-slate-200">{value}</td>)}
    </tr>
  );
}
