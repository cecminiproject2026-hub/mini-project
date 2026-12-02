import json
import unittest
from datetime import date, datetime
from unittest.mock import patch

import app
from services.experiment_plans import (
    build_milestone_roadmap,
    render_experiment_plan_markdown,
    validate_experiment_plan,
)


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

    def test_roadmap_adjusts_for_level_and_technologies_and_links_recommendations(self):
        project = {
            'project_level': 'Mini Project',
            'technologies': ['Python', 'React', 'FastAPI', 'Docker', 'PostgreSQL'],
        }
        roadmap = build_milestone_roadmap(
            project,
            [{'id': 73, 'feature': 'Add uncertainty checks', 'supporting_evidence_ids': [11]}],
            start_date=date(2026, 12, 2),
        )
        self.assertEqual(
            [item['key'] for item in roadmap['milestones']],
            [
                'literature_review', 'dataset_validation', 'baseline_implementation',
                'main_implementation', 'evaluation', 'report', 'presentation',
            ],
        )
        self.assertEqual(roadmap['total_duration_weeks'], 9)
        self.assertEqual(roadmap['milestones'][0]['start_date'], '2026-12-02')
        main_implementation = next(
            item for item in roadmap['milestones'] if item['key'] == 'main_implementation'
        )
        self.assertEqual(main_implementation['recommendations'][0]['id'], '73')
        self.assertEqual(main_implementation['recommendations'][0]['evidence_ids'], [11])
        self.assertTrue(main_implementation['technologies'])
        self.assertAlmostEqual(
            sum(item['effort_days'] for item in roadmap['milestones']),
            roadmap['total_effort_days'],
        )

        shorter = build_milestone_roadmap(
            {'project_level': 'Mini Project', 'technologies': ['Python']},
            start_date=date(2026, 12, 2),
        )
        longer = build_milestone_roadmap(
            {'project_level': 'Master / Capstone Thesis', 'technologies': ['Python']},
            start_date=date(2026, 12, 2),
        )
        self.assertGreater(longer['total_duration_weeks'], shorter['total_duration_weeks'])

    def test_roadmap_validation_and_markdown_export_include_dependencies_risks_and_status(self):
        candidate = valid_plan()
        candidate['roadmap'] = build_milestone_roadmap(
            {'project_level': 'Major Project', 'technologies': ['Python', 'PyTorch']},
            [{'id': 73, 'feature': 'Add robustness checks', 'supporting_evidence_ids': [11]}],
            start_date=date(2026, 12, 2),
        )
        candidate['roadmap']['milestones'][0]['status'] = 'completed'
        plan, error = validate_experiment_plan(candidate)
        self.assertIsNone(error)
        self.assertEqual(plan['schema_version'], 2)
        self.assertEqual(plan['roadmap']['milestones'][0]['status'], 'completed')
        markdown = render_experiment_plan_markdown(plan, 41, 91)
        self.assertIn('## Project milestone roadmap', markdown)
        self.assertIn('Dependencies: literature-review', markdown)
        self.assertIn('Linked recommendation: Add robustness checks', markdown)
        self.assertIn('Status: completed', markdown)

        candidate['roadmap']['milestones'][0]['depends_on'] = ['presentation']
        candidate['roadmap']['milestones'][-1]['depends_on'] = ['literature-review']
        invalid, error = validate_experiment_plan(candidate)
        self.assertIsNone(invalid)
        self.assertIn('cycles', error)

    def test_device_technology_adds_a_specific_integration_risk(self):
        roadmap = build_milestone_roadmap({
            'project_level': 'Major Project',
            'technologies': ['Python', 'Raspberry Pi 4'],
        })
        implementation = next(
            item for item in roadmap['milestones'] if item['key'] == 'main_implementation'
        )
        self.assertTrue(any(
            risk['title'] == 'Hardware or device integration delay'
            for risk in implementation['risks']
        ))


class PlanCursor:
    def __init__(self):
        self.lastrowid = None
        self.rowcount = 1
        self.row = None
        self.saved_plan_data = None

    def execute(self, query, params=None):
        if query.startswith('INSERT INTO project_experiment_plans'):
            self.lastrowid = 91
            self.saved_plan_data = params[1]
            self.row = {
                'id': 91,
                'project_id': 41,
                'plan_data': self.saved_plan_data,
                'created_at': datetime(2026, 12, 2, 8, 0),
                'updated_at': datetime(2026, 12, 2, 8, 0),
            }
        elif 'FROM project_experiment_plans WHERE id=%s AND project_id=%s' in query:
            self.row = {
                'id': 91,
                'project_id': 41,
                'plan_data': self.saved_plan_data or json.dumps(valid_plan()),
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

    def test_project_roadmap_template_includes_required_stages_and_recommendations(self):
        response = self.client.post('/api/projects/41/experiment-plans/template', json={
            'project': {
                'title': 'Vision classifier',
                'project_level': 'Major Project',
                'technologies': ['Python', 'PyTorch'],
            },
            'recommendations': [{
                'id': 73,
                'feature': 'Add an uncertainty estimate',
                'supporting_evidence_ids': [11],
            }],
        })

        self.assertEqual(response.status_code, 200)
        roadmap = response.get_json()['roadmap']
        self.assertEqual(len(roadmap['milestones']), 7)
        evaluation = next(item for item in roadmap['milestones'] if item['key'] == 'evaluation')
        self.assertEqual(evaluation['recommendations'][0]['evidence_ids'], [11])
        self.assertEqual(roadmap['project_level'], 'Major Project')

        invalid = self.client.post('/api/projects/41/experiment-plans/template', json={
            'project': {'title': 'Invalid project', 'technologies': 'Python'},
        })
        self.assertEqual(invalid.status_code, 400)

    @patch('app.db')
    def test_save_reopen_and_exports_preserve_the_complete_roadmap(self, mock_db):
        connection = PlanConnection()
        mock_db.return_value = connection
        candidate = valid_plan()
        candidate['roadmap'] = build_milestone_roadmap(
            {'project_level': 'Major Project', 'technologies': ['Python', 'FastAPI']},
            [{'id': 73, 'feature': 'Add a robustness check', 'supporting_evidence_ids': [11]}],
            start_date=date(2026, 12, 2),
        )

        saved = self.client.post(
            '/api/projects/41/experiment-plans',
            json={'plan': candidate},
        )
        self.assertEqual(saved.status_code, 201)
        self.assertEqual(saved.get_json()['data']['plan']['roadmap']['total_duration_weeks'], 16)

        reopened = self.client.get('/api/projects/41/experiment-plans/91')
        self.assertEqual(reopened.status_code, 200)
        self.assertEqual(len(reopened.get_json()['data']['plan']['roadmap']['milestones']), 7)

        json_export = self.client.get('/api/projects/41/experiment-plans/91/export?format=json')
        self.assertEqual(json_export.status_code, 200)
        self.assertIn('dataset-collection-validation', [
            item['id'] for item in json_export.get_json()['plan']['roadmap']['milestones']
        ])
        markdown_export = self.client.get('/api/projects/41/experiment-plans/91/export?format=markdown')
        self.assertIn('## Project milestone roadmap', markdown_export.get_data(as_text=True))


if __name__ == '__main__':
    unittest.main()
