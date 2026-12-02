import unittest
from datetime import datetime
from unittest.mock import patch

import app as backend_app


class ProjectAlertCursor:
    def __init__(self, connection):
        self.connection = connection
        self.rowcount = 1
        self.lastrowid = 32
        self.row = None
        self.rows = []

    def execute(self, query, params=None):
        self.rows = []
        if query.startswith('SELECT n.id, n.alert_id'):
            self.rows = self.connection.notifications
        elif query.startswith('INSERT INTO project_alert_subscriptions'):
            self.connection.alert = {
                'id': self.lastrowid,
                'project_id': params[0],
                'user_id': params[1],
                'query_text': params[2],
                'source_type': params[3],
                'source_provider': params[4],
                'search_period_hours': params[5],
                'delivery_channel': params[6],
                'status': params[7],
                'last_checked_at': None,
                'next_run_at': datetime(2026, 12, 2, 8, 0) if params[7] == 'active' else None,
                'last_search_status': None,
                'last_error': None,
                'created_at': datetime(2026, 12, 2, 8, 0),
                'updated_at': datetime(2026, 12, 2, 8, 0),
            }
        elif query.startswith('SELECT query_text, source_type'):
            alert = self.connection.alert
            self.row = {
                key: alert[key]
                for key in ('query_text', 'source_type', 'search_period_hours', 'delivery_channel', 'status')
            } if alert else None
        elif query.startswith('UPDATE project_alert_subscriptions SET query_text'):
            alert = self.connection.alert
            alert.update({
                'query_text': params[0],
                'source_type': params[1],
                'source_provider': params[2],
                'search_period_hours': params[3],
                'delivery_channel': params[4],
                'status': params[5],
                'next_run_at': datetime(2026, 12, 2, 8, 0) if params[5] == 'active' else None,
            })
        elif query.startswith('DELETE FROM project_alert_subscriptions'):
            self.rowcount = 1 if self.connection.alert else 0
            self.connection.alert = None
        elif query.startswith('SELECT a.*, u.email AS recipient_email'):
            self.row = {
                **self.connection.alert,
                'recipient_email': 'owner@example.test',
                'project_title': 'Crop disease project',
            } if self.connection.alert else None
        elif 'FROM project_alert_subscriptions WHERE project_id=%s AND user_id=%s' in query:
            self.row = self.connection.alert
        elif 'FROM project_alert_subscriptions WHERE id=%s AND project_id=%s' in query:
            self.row = self.connection.alert

    def fetchone(self):
        return self.row

    def fetchall(self):
        return self.rows or ([self.row] if self.row else [])

    def close(self):
        pass


class ProjectAlertConnection:
    def __init__(self):
        self.alert = None
        self.test_cursor = ProjectAlertCursor(self)
        self.commits = 0
        self.notifications = [{
            'id': 5,
            'alert_id': 32,
            'query_text': 'crop disease detection',
            'source_type': 'paper',
            'source_provider': 'OpenAlex',
            'external_id': '10.1234/example',
            'title': 'Crop disease paper',
            'source_url': 'https://example.test/paper',
            'summary': 'A matching paper record.',
            'published_at': '2026',
            'payload': '{"doi":"10.1234/example"}',
            'delivery_channel': 'in_app',
            'delivery_status': 'delivered',
            'delivery_error': None,
            'attempt_count': 0,
            'read_at': None,
            'created_at': datetime(2026, 12, 2, 8, 0),
            'delivered_at': datetime(2026, 12, 2, 8, 0),
        }]

    def cursor(self, **_kwargs):
        return self.test_cursor

    def commit(self):
        self.commits += 1

    def rollback(self):
        pass

    def close(self):
        pass


class ProjectAlertApiTests(unittest.TestCase):
    def setUp(self):
        self.previous_testing = backend_app.app.config['TESTING']
        backend_app.app.config['TESTING'] = False
        self.client = backend_app.app.test_client()
        with self.client.session_transaction() as browser_session:
            browser_session['csrf_token'] = 'alert-test-csrf'

    def tearDown(self):
        backend_app.app.config['TESTING'] = self.previous_testing

    def test_create_edit_pause_test_list_and_delete_alert(self):
        connection = ProjectAlertConnection()
        with patch('app._current_user', return_value={'id': 8, 'email': 'owner@example.test'}), \
             patch('app._project_membership', return_value={'role': 'owner'}), \
             patch('app.db', return_value=connection), \
             patch('app.process_alert', return_value={
                 'status': 'available',
                 'matched': 2,
                 'new_notifications': 1,
                 'duplicates': 1,
             }) as process:
            headers = {'X-CSRF-Token': 'alert-test-csrf'}
            created = self.client.post(
                '/api/projects/41/alerts',
                json={
                    'query': 'crop disease detection',
                    'source_type': 'papers',
                    'search_period_hours': 48,
                    'delivery_channel': 'in_app',
                },
                headers=headers,
            )
            self.assertEqual(created.status_code, 201)
            self.assertEqual(created.get_json()['alert']['source_provider'], 'Semantic Scholar and OpenAlex')

            paused = self.client.put(
                '/api/projects/41/alerts/32',
                json={'status': 'paused'},
                headers=headers,
            )
            self.assertEqual(paused.status_code, 200)
            self.assertEqual(paused.get_json()['alert']['status'], 'paused')
            self.assertIsNone(paused.get_json()['alert']['next_run_at'])

            listed = self.client.get('/api/projects/41/alerts')
            self.assertEqual(listed.status_code, 200)
            self.assertEqual(listed.get_json()['alerts'][0]['query'], 'crop disease detection')

            tested = self.client.post('/api/projects/41/alerts/32/test', headers=headers)
            self.assertEqual(tested.status_code, 200)
            self.assertEqual(tested.get_json()['result']['new_notifications'], 1)
            process.assert_called_once()

            notification_list = self.client.get('/api/projects/41/alerts/notifications')
            self.assertEqual(notification_list.status_code, 200)
            self.assertEqual(
                notification_list.get_json()['notifications'][0]['source_provider'],
                'OpenAlex',
            )

            removed = self.client.delete('/api/projects/41/alerts/32', headers=headers)
            self.assertEqual(removed.status_code, 200)
            self.assertTrue(removed.get_json()['deleted'])
        self.assertGreaterEqual(connection.commits, 3)

    def test_alert_creation_rejects_unconfigured_email_and_invalid_period(self):
        with patch('app._current_user', return_value={'id': 8, 'email': 'owner@example.test'}), \
             patch('app._project_membership', return_value={'role': 'owner'}), \
             patch.object(backend_app.Config, 'SMTP_HOST', ''), \
             patch.object(backend_app.Config, 'SMTP_FROM', ''):
            with self.client.session_transaction() as browser_session:
                browser_session['csrf_token'] = 'alert-test-csrf'
            email_response = self.client.post(
                '/api/projects/41/alerts',
                json={
                    'query': 'crop disease',
                    'source_type': 'papers',
                    'delivery_channel': 'email',
                },
                headers={'X-CSRF-Token': 'alert-test-csrf'},
            )
            period_response = self.client.post(
                '/api/projects/41/alerts',
                json={
                    'query': 'crop disease',
                    'source_type': 'papers',
                    'search_period_hours': 0,
                },
                headers={'X-CSRF-Token': 'alert-test-csrf'},
            )
        self.assertEqual(email_response.status_code, 400)
        self.assertEqual(period_response.status_code, 400)


if __name__ == '__main__':
    unittest.main()
