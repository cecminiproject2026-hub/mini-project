import unittest
from datetime import datetime
from unittest.mock import patch

import app as backend_app


class ProjectFeedbackCursor:
    def __init__(self, connection):
        self.connection = connection
        self.rows = []
        self.row = None
        self.rowcount = 0
        self.lastrowid = 0

    def execute(self, query, params=None):
        self.rows = []
        self.row = None
        if query.startswith('INSERT INTO project_feedback_history'):
            self.connection.history.append({
                'id': len(self.connection.history) + 1,
                'project_id': params[0],
                'user_id': params[1],
                'item_type': params[2],
                'item_key': params[3],
                'item_title': params[4],
                'source_url': params[5],
                'decision': params[7],
                'reason': params[8],
                'created_at': datetime(2026, 12, 2, 8, 0),
            })
            self.lastrowid = self.connection.history[-1]['id']
        elif query.startswith('INSERT INTO project_feedback_preferences'):
            preference = {
                'user_id': params[0],
                'item_type': params[1],
                'item_key': params[2],
                'item_title': params[3],
                'decision': params[4],
            }
            self.connection.preferences = [
                row for row in self.connection.preferences
                if (row['user_id'], row['item_type'], row['item_key'])
                != (params[0], params[1], params[2])
            ]
            self.connection.preferences.append(preference)
        elif query.startswith('SELECT item_type, decision, COUNT(*)'):
            grouped = {}
            for entry in self.connection.history:
                if entry['project_id'] == params[0] and entry['user_id'] == params[1]:
                    key = (entry['item_type'], entry['decision'])
                    grouped[key] = grouped.get(key, 0) + 1
            self.rows = [
                {'item_type': item_type, 'decision': decision, 'total': count}
                for (item_type, decision), count in grouped.items()
            ]
        elif query.startswith('SELECT COUNT(*) AS total FROM project_feedback_preferences'):
            count = sum(
                row['user_id'] == params[0]
                for row in self.connection.preferences
            )
            self.row = {'total': count}
        elif query.startswith('SELECT id, item_type, item_title, source_url, decision, reason, created_at'):
            self.rows = [
                {
                    key: entry[key]
                    for key in ('id', 'item_type', 'item_title', 'source_url', 'decision', 'reason', 'created_at')
                }
                for entry in reversed(self.connection.history)
                if entry['project_id'] == params[0] and entry['user_id'] == params[1]
            ][:100]
        elif query.startswith('SELECT item_key, item_title, decision, preference_terms'):
            self.rows = self.connection.preferences
        elif query.startswith('DELETE FROM project_feedback_preferences'):
            before = len(self.connection.preferences)
            self.connection.preferences = [
                row for row in self.connection.preferences
                if row['user_id'] != params[0]
            ]
            self.rowcount = before - len(self.connection.preferences)
        elif query.startswith('DELETE FROM project_feedback_history'):
            before = len(self.connection.history)
            self.connection.history = [
                row for row in self.connection.history
                if row['user_id'] != params[0]
            ]
            self.rowcount = before - len(self.connection.history)

    def fetchone(self):
        return self.row

    def fetchall(self):
        return self.rows

    def close(self):
        pass


class ProjectFeedbackConnection:
    def __init__(self):
        self.history = []
        self.preferences = []
        self.cursor_instance = ProjectFeedbackCursor(self)
        self.commits = 0

    def cursor(self, **_kwargs):
        return self.cursor_instance

    def commit(self):
        self.commits += 1

    def rollback(self):
        pass

    def close(self):
        pass


class ProjectFeedbackApiTests(unittest.TestCase):
    def setUp(self):
        self.previous_testing = backend_app.app.config['TESTING']
        backend_app.app.config['TESTING'] = False
        self.client = backend_app.app.test_client()
        with self.client.session_transaction() as browser_session:
            browser_session['csrf_token'] = 'feedback-test-csrf'

    def tearDown(self):
        backend_app.app.config['TESTING'] = self.previous_testing

    def test_submit_dashboard_reset_preferences_and_delete_history(self):
        connection = ProjectFeedbackConnection()
        with patch('app._current_user', return_value={'id': 8, 'email': 'student@example.test'}), \
             patch('app._project_membership', return_value={'role': 'owner'}), \
             patch('app.db', return_value=connection):
            submitted = self.client.post(
                '/api/projects/41/feedback',
                json={
                    'item_type': 'paper',
                    'item': {
                        'title': 'Crop disease field study',
                        'doi': '10.1234/field-study',
                        'url': 'https://example.test/paper',
                    },
                    'decision': 'accepted',
                    'reason': 'Relevant evaluation setting.',
                },
                headers={'X-CSRF-Token': 'feedback-test-csrf'},
            )
            self.assertEqual(submitted.status_code, 201)
            self.assertEqual(submitted.get_json()['feedback']['decision'], 'accepted')

            dashboard = self.client.get('/api/projects/41/feedback')
            self.assertEqual(dashboard.status_code, 200)
            self.assertEqual(dashboard.get_json()['summary']['accepted'], 1)
            self.assertEqual(dashboard.get_json()['summary']['active_preferences'], 1)
            self.assertEqual(dashboard.get_json()['history'][0]['reason'], 'Relevant evaluation setting.')

            reset = self.client.delete(
                '/api/me/feedback/preferences',
                headers={'X-CSRF-Token': 'feedback-test-csrf'},
            )
            self.assertEqual(reset.status_code, 200)
            self.assertEqual(reset.get_json()['deleted_preferences'], 1)
            self.assertEqual(len(connection.history), 1)

            deleted = self.client.delete(
                '/api/me/feedback',
                headers={'X-CSRF-Token': 'feedback-test-csrf'},
            )
            self.assertEqual(deleted.status_code, 200)
            self.assertEqual(deleted.get_json()['deleted_history'], 1)
            self.assertEqual(connection.history, [])
            self.assertEqual(connection.preferences, [])

    def test_invalid_feedback_is_rejected_before_persistence(self):
        with patch('app._current_user', return_value={'id': 8, 'email': 'student@example.test'}), \
             patch('app._project_membership', return_value={'role': 'owner'}):
            response = self.client.post(
                '/api/projects/41/feedback',
                json={'item_type': 'paper', 'item': {}, 'decision': 'accepted'},
                headers={'X-CSRF-Token': 'feedback-test-csrf'},
            )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.get_json()['error']['code'], 'validation_error')

    def test_project_viewer_can_save_private_personal_feedback(self):
        connection = ProjectFeedbackConnection()
        with patch('app._current_user', return_value={'id': 8, 'email': 'viewer@example.test'}), \
             patch('app._project_membership', return_value={'role': 'viewer'}), \
             patch('app.db', return_value=connection):
            response = self.client.post(
                '/api/projects/41/feedback',
                json={
                    'item_type': 'innovation',
                    'item': {'feature': 'Expand field validation', 'problem': 'Coverage'},
                    'decision': 'rejected',
                },
                headers={'X-CSRF-Token': 'feedback-test-csrf'},
            )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(connection.history[0]['user_id'], 8)

    def test_dataset_search_uses_account_preferences_without_hiding_results(self):
        from services.project_feedback import prepare_feedback

        accepted = {
            'id': 'org/crop-images',
            'title': 'Crop disease images from field studies',
            'similarity_score': 77,
        }
        feedback = prepare_feedback('dataset', accepted, 'accepted')
        connection = ProjectFeedbackConnection()
        connection.preferences = [{
            'item_key': feedback['item_key'],
            'item_title': feedback['item_title'],
            'decision': feedback['decision'],
            'preference_terms': feedback['preference_terms'],
        }]
        results = [
            {'id': 'org/other-crops', 'title': 'Crop image labels', 'similarity_score': 80},
            accepted,
        ]
        with patch('app._current_user', return_value={'id': 8, 'email': 'student@example.test'}), \
             patch('app._project_membership', return_value={'role': 'owner'}), \
             patch('app.db', return_value=connection), \
             patch('services.dataset_search.search_datasets', return_value=results):
            response = self.client.post(
                '/api/datasets/search',
                json={'q': 'crop disease', 'project_id': 41},
                headers={'X-CSRF-Token': 'feedback-test-csrf'},
            )

        self.assertEqual(response.status_code, 200)
        datasets = response.get_json()['datasets']
        self.assertEqual(len(datasets), 2)
        self.assertEqual(datasets[0]['id'], 'org/crop-images')
        self.assertEqual(datasets[0]['similarity_score'], 77)
        self.assertEqual(datasets[0]['feedback_ranking']['current_decision'], 'accepted')
        self.assertEqual(
            response.get_json()['personalized_ranking_status']['status'],
            'applied',
        )


if __name__ == '__main__':
    unittest.main()
