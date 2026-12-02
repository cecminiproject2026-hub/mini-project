import json
import unittest
from datetime import datetime
from unittest.mock import patch

import app
from config import Config
from services.workload_estimator import (
    EstimatorConfigurationError,
    estimate_workload,
    load_estimator_config,
    validate_estimate_input,
)


def estimate_inputs(**overrides):
    inputs = {
        'workload': 'image_classification',
        'model_name': 'Sample classifier',
        'dataset_size_gb': 10,
        'target_hardware': 'gpu_t4',
        'epochs': 2,
        'inference_items_per_month': 100000,
        'include_cloud_cost': False,
    }
    inputs.update(overrides)
    return inputs


class WorkloadEstimatorTests(unittest.TestCase):
    def test_estimates_use_configured_ranges_and_label_them_as_planning_estimates(self):
        estimate = estimate_workload(estimate_inputs())
        self.assertEqual(estimate['status'], 'planning_estimate')
        self.assertEqual(estimate['training_hours'], {'low': 5.4, 'expected': 9.0, 'high': 18.0})
        self.assertEqual(estimate['inference_hours_per_month']['expected'], 0.083)
        self.assertEqual(estimate['storage_gb'], {'low': 19.0, 'expected': 24.0, 'high': 34.0})
        self.assertIn('not benchmark measurements', estimate['disclaimer'])

    def test_missing_inference_volume_is_warned_and_reduces_confidence(self):
        estimate = estimate_workload(estimate_inputs(inference_items_per_month=None))
        self.assertEqual(estimate['inference_items_per_month'], 50000)
        self.assertTrue(estimate['inference_volume_assumed'])
        self.assertEqual(estimate['confidence']['level'], 'low')
        self.assertTrue(any('one dataset-equivalent pass' in warning for warning in estimate['warnings']))

    def test_optional_cloud_cost_requires_user_supplied_compute_rate(self):
        without_rate = estimate_workload(estimate_inputs(include_cloud_cost=True))
        self.assertIsNone(without_rate['cloud_cost_usd'])
        self.assertTrue(any('no hourly compute rate' in warning for warning in without_rate['warnings']))

        with_rates = estimate_workload(estimate_inputs(
            include_cloud_cost=True,
            cloud_hourly_rate_usd=2,
            cloud_storage_rate_usd_gb_month=0.1,
        ))
        self.assertEqual(with_rates['cloud_cost_usd']['expected'], 20.57)

    def test_llm_fallback_and_invalid_input_are_explicit(self):
        estimate = estimate_workload(estimate_inputs(
            workload='llm_finetuning',
            inference_items_per_month=100,
        ))
        self.assertEqual(estimate['inputs']['model_size_b'], 7.0)
        self.assertTrue(any('reference size of 7B' in warning for warning in estimate['warnings']))
        invalid, error = validate_estimate_input(estimate_inputs(dataset_size_gb=True))
        self.assertIsNone(invalid)
        self.assertIn('dataset_size_gb', error)

    def test_negative_storage_price_is_rejected(self):
        normalized, error = validate_estimate_input(estimate_inputs(
            include_cloud_cost=True,
            cloud_hourly_rate_usd=1,
            cloud_storage_rate_usd_gb_month=-0.5,
        ))
        self.assertIsNone(normalized)
        self.assertIn('cloud_storage_rate_usd_gb_month', error)

    def test_unhashable_workload_and_hardware_values_are_validation_errors(self):
        for field in ('workload', 'target_hardware'):
            invalid, error = validate_estimate_input(estimate_inputs(**{field: []}))
            self.assertIsNone(invalid)
            self.assertIn(field, error)

    def test_invalid_reference_path_fails_explicitly(self):
        with patch.object(Config, 'HARDWARE_ESTIMATOR_CONFIG', 'missing-hardware-estimator-config.json'):
            with self.assertRaises(EstimatorConfigurationError):
                load_estimator_config()


class HardwareScenarioCursor:
    def __init__(self):
        self.lastrowid = None
        self.rowcount = 1
        self.row = None

    def execute(self, query, params=None):
        if query.startswith('INSERT INTO project_hardware_scenarios'):
            self.lastrowid = 63
            self.row = {
                'id': 63,
                'project_id': 41,
                'scenario_name': params[1],
                'scenario_data': params[2],
                'created_at': datetime(2026, 12, 2, 8, 0),
            }
        elif 'FROM project_hardware_scenarios WHERE id=%s AND project_id=%s' in query:
            self.row['scenario_data'] = json.dumps({
                'inputs': estimate_inputs(),
                'estimate': estimate_workload(estimate_inputs()),
            })

    def fetchone(self):
        return self.row

    def fetchall(self):
        return [self.row] if self.row else []

    def close(self):
        pass


class HardwareScenarioConnection:
    def __init__(self):
        self.test_cursor = HardwareScenarioCursor()
        self.committed = False

    def cursor(self, **_kwargs):
        return self.test_cursor

    def commit(self):
        self.committed = True

    def rollback(self):
        pass

    def close(self):
        pass


class HardwareScenarioApiTests(unittest.TestCase):
    def setUp(self):
        self.previous_testing = app.app.config['TESTING']
        app.app.config['TESTING'] = True
        self.client = app.app.test_client()

    def tearDown(self):
        app.app.config['TESTING'] = self.previous_testing

    def test_preview_and_save_reopen_scenario(self):
        preview = self.client.post(
            '/api/projects/41/hardware-estimates/preview',
            json=estimate_inputs(),
        )
        self.assertEqual(preview.status_code, 200)
        self.assertEqual(preview.get_json()['estimate']['status'], 'planning_estimate')

        connection = HardwareScenarioConnection()
        with patch('app.db', return_value=connection):
            saved = self.client.post(
                '/api/projects/41/hardware-scenarios',
                json={'name': 'T4 baseline', 'inputs': estimate_inputs()},
            )
            listed = self.client.get('/api/projects/41/hardware-scenarios')
        self.assertEqual(saved.status_code, 201)
        self.assertEqual(saved.get_json()['scenario']['name'], 'T4 baseline')
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(listed.get_json()['scenarios'][0]['estimate']['storage_gb']['expected'], 24.0)
        self.assertTrue(connection.committed)


if __name__ == '__main__':
    unittest.main()
