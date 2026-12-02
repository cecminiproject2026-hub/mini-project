import json
import math

from config import Config


DISCLAIMER = (
    'Planning estimates only. These configurable coefficients are not benchmark measurements '
    'and do not guarantee runtime or cost. Validate with a representative run before budgeting.'
)


class EstimatorConfigurationError(Exception):
    pass


def load_estimator_config():
    try:
        with open(Config.HARDWARE_ESTIMATOR_CONFIG, 'r', encoding='utf-8') as reference_file:
            config = json.load(reference_file)
    except (OSError, json.JSONDecodeError) as error:
        raise EstimatorConfigurationError(
            'Hardware estimator reference configuration could not be loaded.'
        ) from error
    if not isinstance(config, dict) or config.get('schema_version') != 1:
        raise EstimatorConfigurationError('Hardware estimator reference configuration has an unsupported schema.')
    required_groups = ('time_range_factors', 'storage_multipliers', 'workloads', 'hardware')
    if any(not isinstance(config.get(group), dict) for group in required_groups):
        raise EstimatorConfigurationError('Hardware estimator reference configuration is incomplete.')
    if not config['workloads'] or not config['hardware']:
        raise EstimatorConfigurationError('Hardware estimator must define at least one workload and hardware profile.')
    for group in ('time_range_factors', 'storage_multipliers'):
        values = config[group]
        if any(
            not _finite_positive(values.get(key))
            for key in ('low', 'expected', 'high')
        ):
            raise EstimatorConfigurationError(f'Hardware estimator {group} must contain positive low, expected, and high values.')
        if not values['low'] <= values['expected'] <= values['high']:
            raise EstimatorConfigurationError(f'Hardware estimator {group} values must be ordered low, expected, high.')
    for key, workload in config['workloads'].items():
        if not isinstance(workload, dict) or not isinstance(workload.get('label'), str):
            raise EstimatorConfigurationError(f'Hardware estimator workload "{key}" is invalid.')
        for field in ('training_hours_per_gb_epoch', 'inference_items_per_gb', 'inference_multiplier'):
            if not _finite_positive(workload.get(field)):
                raise EstimatorConfigurationError(f'Hardware estimator workload "{key}" has an invalid {field}.')
        if not _finite_positive(workload.get('artifact_storage_gb', workload.get('artifact_storage_gb_per_billion_params'))):
            raise EstimatorConfigurationError(f'Hardware estimator workload "{key}" has invalid artifact storage.')
        model_reference = workload.get('reference_model_size_b')
        if model_reference is not None and not _finite_positive(model_reference):
            raise EstimatorConfigurationError(f'Hardware estimator workload "{key}" has an invalid model-size reference.')
    for key, hardware in config['hardware'].items():
        if not isinstance(hardware, dict) or not isinstance(hardware.get('label'), str):
            raise EstimatorConfigurationError(f'Hardware estimator target "{key}" is invalid.')
        for field in ('training_multiplier', 'inference_items_per_hour', 'max_model_size_b'):
            if not _finite_positive(hardware.get(field)):
                raise EstimatorConfigurationError(f'Hardware estimator target "{key}" has an invalid {field}.')
    return config


def validate_estimate_input(data, config=None):
    if not isinstance(data, dict):
        return None, 'Request body must be a JSON object.'
    config = config or load_estimator_config()
    workload_id = data.get('workload')
    hardware_id = data.get('target_hardware')
    if not isinstance(workload_id, str) or workload_id not in config['workloads']:
        return None, 'workload must match a configured workload.'
    if not isinstance(hardware_id, str) or hardware_id not in config['hardware']:
        return None, 'target_hardware must match a configured hardware profile.'
    dataset_size_gb = _number(data.get('dataset_size_gb'), 0, 1000000)
    if dataset_size_gb is None:
        return None, 'dataset_size_gb must be a positive number no greater than 1,000,000.'
    epochs = _integer(data.get('epochs'), 1, 10000)
    if epochs is None:
        return None, 'epochs must be an integer between 1 and 10,000.'
    inference_items = data.get('inference_items_per_month')
    if inference_items in (None, ''):
        inference_items = None
    else:
        inference_items = _integer(inference_items, 1, 1000000000000)
        if inference_items is None:
            return None, 'inference_items_per_month must be a positive integer no greater than 1,000,000,000,000.'
    model_size = data.get('model_size_b')
    if model_size in (None, ''):
        model_size = None
    else:
        model_size = _number(model_size, 0, 10000)
        if model_size is None:
            return None, 'model_size_b must be a positive number no greater than 10,000.'
    workload = config['workloads'][workload_id]
    if workload.get('reference_model_size_b') is not None and model_size is None:
        model_size = workload['reference_model_size_b']
    if workload.get('reference_model_size_b') is None and model_size is not None:
        return None, 'model_size_b is only supported for configured parameter-scaled workloads.'
    model_name = data.get('model_name', '')
    if not isinstance(model_name, str) or len(model_name.strip()) > 120:
        return None, 'model_name must be a string of 120 characters or fewer.'
    include_cloud_cost = data.get('include_cloud_cost', False)
    if not isinstance(include_cloud_cost, bool):
        return None, 'include_cloud_cost must be a boolean.'
    cloud_hourly_rate = _optional_rate(data.get('cloud_hourly_rate_usd'), 10000)
    if cloud_hourly_rate is False:
        return None, 'cloud_hourly_rate_usd must be a positive number no greater than 10,000.'
    cloud_storage_rate = _optional_rate(data.get('cloud_storage_rate_usd_gb_month'), 1000, allow_zero=True)
    if cloud_storage_rate is False:
        return None, 'cloud_storage_rate_usd_gb_month must be a non-negative number no greater than 1,000.'
    return {
        'workload': workload_id,
        'model_name': model_name.strip(),
        'model_size_b': model_size,
        'dataset_size_gb': dataset_size_gb,
        'target_hardware': hardware_id,
        'epochs': epochs,
        'inference_items_per_month': inference_items,
        'include_cloud_cost': include_cloud_cost,
        'cloud_hourly_rate_usd': cloud_hourly_rate,
        'cloud_storage_rate_usd_gb_month': cloud_storage_rate,
    }, None


def estimate_workload(data, config=None):
    config = config or load_estimator_config()
    inputs, error = validate_estimate_input(data, config)
    if error:
        raise ValueError(error)
    workload = config['workloads'][inputs['workload']]
    hardware = config['hardware'][inputs['target_hardware']]
    model_reference = workload.get('reference_model_size_b')
    model_scale = inputs['model_size_b'] / model_reference if model_reference else 1.0
    training_expected = (
        inputs['dataset_size_gb']
        * workload['training_hours_per_gb_epoch']
        * inputs['epochs']
        * hardware['training_multiplier']
        * model_scale
    )
    inference_items = inputs['inference_items_per_month']
    inferred_inference_items = inference_items is None
    if inferred_inference_items:
        inference_items = math.ceil(inputs['dataset_size_gb'] * workload['inference_items_per_gb'])
    inference_expected = (
        inference_items
        / hardware['inference_items_per_hour']
        * workload['inference_multiplier']
        * model_scale
    )
    artifact_storage = workload.get('artifact_storage_gb')
    if artifact_storage is None:
        artifact_storage = workload['artifact_storage_gb_per_billion_params'] * inputs['model_size_b']
    time_factors = config['time_range_factors']
    storage_multipliers = config['storage_multipliers']
    training = {
        level: _rounded_hours(training_expected * time_factors[level])
        for level in ('low', 'expected', 'high')
    }
    inference = {
        level: _rounded_hours(inference_expected * time_factors[level])
        for level in ('low', 'expected', 'high')
    }
    storage = {
        level: _rounded_storage(
            inputs['dataset_size_gb'] * storage_multipliers[level] + artifact_storage
        )
        for level in ('low', 'expected', 'high')
    }
    warnings = []
    if inferred_inference_items:
        warnings.append(
            'Monthly inference volume was not provided; one dataset-equivalent pass was assumed '
            f'({inference_items:,} items from the configured items-per-GB coefficient).'
        )
    if not inputs['model_name']:
        warnings.append('No specific model name was provided; workload coefficients represent a generic model.')
    if model_reference and data.get('model_size_b') in (None, ''):
        warnings.append(
            f'Model size was not provided; the configured reference size of {inputs["model_size_b"]:g}B parameters was used.'
        )
    if model_reference and inputs['model_size_b'] > hardware['max_model_size_b']:
        warnings.append(
            f'The selected model exceeds the configured {hardware["label"]} planning limit '
            f'({hardware["max_model_size_b"]:g}B); verify memory capacity and training method.'
        )
    if inputs['include_cloud_cost'] and inputs['cloud_hourly_rate_usd'] is None:
        warnings.append('Cloud cost was requested but no hourly compute rate was supplied; cloud cost is unavailable.')
    if (
        inputs['include_cloud_cost']
        and inputs['cloud_hourly_rate_usd'] is not None
        and inputs['cloud_storage_rate_usd_gb_month'] is None
    ):
        warnings.append('Cloud storage charges are excluded because no storage rate was supplied.')
    cloud_cost = None
    if inputs['include_cloud_cost'] and inputs['cloud_hourly_rate_usd'] is not None:
        storage_rate = inputs['cloud_storage_rate_usd_gb_month'] or 0
        cloud_cost = {
            level: _rounded_currency(
                (training[level] + inference[level]) * inputs['cloud_hourly_rate_usd']
                + storage[level] * storage_rate
            )
            for level in ('low', 'expected', 'high')
        }
    model_exceeds_profile = (
        model_reference is not None
        and inputs['model_size_b'] > hardware['max_model_size_b']
    )
    if (
        inferred_inference_items
        or not inputs['model_name']
        or (model_reference and data.get('model_size_b') in (None, ''))
        or model_exceeds_profile
    ):
        confidence_level = 'low'
    else:
        confidence_level = 'medium'
    storage_artifact = _rounded_storage(artifact_storage)
    assumptions = [
        (
            'Training hours = dataset GB x configured training hours per GB per epoch '
            'x epochs x hardware multiplier x model-size scale.'
        ),
        (
            f'Configured training coefficient: {workload["training_hours_per_gb_epoch"]:g} hours/GB/epoch; '
            f'hardware multiplier: {hardware["training_multiplier"]:g}.'
        ),
        (
            'Inference hours = monthly items / configured hardware items per hour '
            'x workload multiplier x model-size scale.'
        ),
        (
            f'Configured inference throughput: {hardware["inference_items_per_hour"]:g} items/hour; '
            f'workload multiplier: {workload["inference_multiplier"]:g}.'
        ),
        (
            'Storage = dataset GB x configured storage multiplier + configured model/checkpoint artifact size.'
        ),
        (
            f'Configured storage multipliers (low/expected/high): '
            f'{storage_multipliers["low"]:g}/{storage_multipliers["expected"]:g}/{storage_multipliers["high"]:g}; '
            f'artifact size: {storage_artifact:g} GB.'
        ),
        workload.get('assumption', ''),
        hardware.get('assumption', ''),
        'The low/expected/high spread uses the multipliers in the estimator reference configuration.',
    ]
    if cloud_cost is not None:
        assumptions.append(
            'Cloud cost = (training hours + monthly inference hours) x supplied compute rate '
            '+ storage GB x supplied monthly storage rate, when provided.'
        )
    return {
        'status': 'planning_estimate',
        'reference_schema_version': config['schema_version'],
        'workload_label': workload['label'],
        'hardware_label': hardware['label'],
        'inputs': inputs,
        'inference_items_per_month': inference_items,
        'inference_volume_assumed': inferred_inference_items,
        'training_hours': training,
        'inference_hours_per_month': inference,
        'storage_gb': storage,
        'cloud_cost_usd': cloud_cost,
        'confidence': {
            'level': confidence_level,
            'basis': 'Input completeness only; this is not a statistical accuracy measure.',
        },
        'assumptions': [assumption for assumption in assumptions if assumption],
        'warnings': warnings,
        'disclaimer': DISCLAIMER,
    }


def _finite_positive(value):
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
        and value > 0
    )


def _number(value, minimum, maximum):
    if (
        not isinstance(value, (int, float))
        or isinstance(value, bool)
        or not math.isfinite(value)
        or value <= minimum
        or value > maximum
    ):
        return None
    return float(value)


def _integer(value, minimum, maximum):
    if not isinstance(value, int) or isinstance(value, bool) or value < minimum or value > maximum:
        return None
    return value


def _optional_rate(value, maximum, allow_zero=False):
    if value in (None, ''):
        return None
    minimum = -1 if allow_zero else 0
    normalized = _number(value, minimum, maximum)
    if normalized is None or (allow_zero and normalized < 0) or (not allow_zero and normalized <= 0):
        return False
    return normalized


def _rounded_hours(value):
    return round(value, 3)


def _rounded_storage(value):
    return round(value, 2)


def _rounded_currency(value):
    return round(value, 2)
