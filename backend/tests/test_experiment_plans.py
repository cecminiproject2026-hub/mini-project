import json
import unittest
from datetime import datetime
from unittest.mock import patch

import app
from services.experiment_plans import validate_experiment_plan


def valid_plan():
    return {
        'title': 'Dataset robustness experiment',
        'overview': 'Compare the proposed method with a reproducible baseline.',
        'evidence_ids': [11, 12],
        'baselines': [{
            'method': 'Published method',
            'rationale': 'Compare with the closest cited approach.',
            'evidence_ids': [11],
        }],
        'datasets': [{
            'name': 'Benchmark dataset',
            'purpose': 'Use a fixed held-out test set.',
            'evidence_ids': [12],
        }],
        'metrics': [{'name': 'F1', 'target': 'Report against baseline.', 'evidence_ids': [11]}],
        'phases': [{'name': 'Testing', 'activities': 'Evaluate the held-out split.', 'evidence_ids': []}],
        'resources': [{'name': 'GPU', 'quantity': 'One available workstation.', 'evidence_ids': []}],
        'success_criteria': [{
            'criterion': 'Improve F1 over baseline.',
            'threshold': 'Set threshold before testing.',
            'evidence_ids': [11],
        }],
        'estimated_effort': {'person_days': 12, 'duration_weeks': 3},
        'risks': [{
            'kind': 'Data leakage',
            'description': 'Preprocessing could leak test information.',
            'mitigation': 'Fit transforms using training data only.',
            'evidence_ids': [],
        }],
        'milestones': [{
            'name': 'Baseline evaluation',
            'phase': 'Testing',
            'assigned_to': 'Student',
            'due_date': '2026-12-20',
            'evidence_ids': [12],
        }],
        'recommendation_links': [{
            'recommendation_id': '73',
            'feature': 'Add a robustness test',
            'evidence_ids': [11, 12],
        }],
    }


class ExperimentPlanValidationTests(unittest.TestCase):
    def test_plan_sections_retain_evidence_identifiers(self):
        plan, error = validate_experiment_plan(valid_plan())
        self.assertIsNone(error)
        self.assertEqual(plan['baselines'][0]['evidence_ids'], [11])
        self.assertEqual(plan['recommendation_links'][0]['recommendation_id'], '73')

    def test_plan_rejects_invalid_evidence_identifiers(self):
        candidate = valid_plan()
        candidate['metrics'][0]['evidence_ids'] = [0, 'not-an-id']
        plan, error = validate_experiment_plan(candidate)
        self.assertIsNone(plan)
        self.assertIn('positive integer evidence IDs', error)

    def test_plan_rejects_invalid_effort(self):
        candidate = valid_plan()
        candidate['estimated_effort']['person_days'] = -1
        plan, error = validate_experiment_plan(candidate)
        self.assertIsNone(plan)
        self.assertIn('person_days', error)


class PlanCursor:
    def __init__(self):
        self.lastrowid = None
        self.rowcount = 1
        self.row = None

    def execute(self, query, params=None):
        if query.startswith('INSERT INTO project_experiment_plans'):
            self.lastrowid = 91
            self.row = {
                'id': 91,
                'project_id': 41,
                'plan_data': params[1],
                'created_at': datetime(2026, 12, 2, 8, 0),
                'updated_at': datetime(2026, 12, 2, 8, 0),
            }
        elif 'FROM project_experiment_plans WHERE id=%s AND project_id=%s' in query:
            self.row = {
                'id': 91,
                'project_id': 41,
                'plan_data': json.dumps(valid_plan()),
                'created_at': datetime(2026, 12, 2, 8, 0),
                'updated_at': datetime(2026, 12, 2, 8, 0),
            }

    def fetchone(self):
        return self.row

    def fetchall(self):
        return [self.row] if self.row else []

    def close(self):
        pass


class PlanConnection:
    def __init__(self):
        self.test_cursor = PlanCursor()
        self.committed = False

    def cursor(self, **_kwargs):
        return self.test_cursor

    def commit(self):
        self.committed = True

    def rollback(self):
        pass

    def close(self):
        pass


class ExperimentPlanApiTests(unittest.TestCase):
    def setUp(self):
        app.app.config.update(TESTING=True)
        self.client = app.app.test_client()

    @patch('app.db')
    def test_save_and_reopen_plan_preserves_evidence_links(self, mock_db):
        connection = PlanConnection()
        mock_db.return_value = connection
        response = self.client.post(
            '/api/projects/41/experiment-plans',
            json={'plan': valid_plan()},
        )
        self.assertEqual(response.status_code, 201)
        saved = response.get_json()['data']
        self.assertEqual(saved['plan']['recommendation_links'][0]['evidence_ids'], [11, 12])
        self.assertTrue(connection.committed)

        reopened = self.client.get('/api/projects/41/experiment-plans/91')
        self.assertEqual(reopened.status_code, 200)
        self.assertEqual(reopened.get_json()['data']['plan']['metrics'][0]['name'], 'F1')

    @patch('app.db')
    def test_export_supports_complete_json_and_markdown(self, mock_db):
        mock_db.return_value = PlanConnection()
        json_response = self.client.get('/api/projects/41/experiment-plans/91/export?format=json')
        self.assertEqual(json_response.status_code, 200)
        self.assertEqual(json_response.get_json()['plan']['evidence_ids'], [11, 12])
        self.assertIn('attachment;', json_response.headers['Content-Disposition'])

        markdown_response = self.client.get('/api/projects/41/experiment-plans/91/export?format=markdown')
        self.assertEqual(markdown_response.status_code, 200)
        self.assertIn('## Baseline models and methods', markdown_response.get_data(as_text=True))
        self.assertIn('evidence ids: 11', markdown_response.get_data(as_text=True).lower())

    def test_rejects_unknown_export_format(self):
        with patch('app.db', return_value=PlanConnection()):
            response = self.client.get('/api/projects/41/experiment-plans/91/export?format=pdf')
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.get_json()['error']['code'], 'validation_error')


if __name__ == '__main__':
    unittest.main()
