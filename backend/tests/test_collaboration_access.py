import unittest
from unittest.mock import patch

import app as backend_app


class ProjectPrivacyTests(unittest.TestCase):
    def setUp(self):
        self.previous_testing = backend_app.app.config['TESTING']
        backend_app.app.config['TESTING'] = False
        self.client = backend_app.app.test_client()

    def tearDown(self):
        backend_app.app.config['TESTING'] = self.previous_testing

    def test_project_history_requires_a_signed_in_user(self):
        response = self.client.get('/api/projects/41/snapshots')
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json['error']['code'], 'authentication_required')

    def test_project_lists_reports_and_recommendation_history_require_sign_in(self):
        requests = [
            self.client.get('/api/projects'),
            self.client.get('/api/project/report/41?format=json'),
            self.client.get('/api/recommendations/72/decisions'),
        ]
        self.assertEqual([response.status_code for response in requests], [401, 401, 401])

    def test_authentication_fails_closed_when_oidc_is_not_configured(self):
        response = self.client.get('/api/auth/login')
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json['error']['code'], 'authentication_not_configured')

    @patch('app._project_membership')
    @patch('app._current_user')
    def test_non_members_cannot_discover_private_project(self, current_user, membership):
        current_user.return_value = {'id': 8, 'email': 'student@example.test'}
        membership.return_value = None
        response = self.client.get('/api/projects/41/snapshots')
        self.assertEqual(response.status_code, 404)
        membership.assert_called_once_with(41, 8)

    @patch('app._project_membership')
    @patch('app._current_user')
    def test_viewers_cannot_archive_snapshots(self, current_user, membership):
        current_user.return_value = {'id': 8, 'email': 'viewer@example.test'}
        membership.return_value = {'role': 'viewer', 'sharing_enabled': True}
        with self.client.session_transaction() as browser_session:
            browser_session['csrf_token'] = 'test-csrf-token'
        response = self.client.post(
            '/api/projects/41/snapshots/12/archive',
            json={'archived': True},
            headers={'X-CSRF-Token': 'test-csrf-token'},
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json['error']['code'], 'forbidden')

    def test_mutating_project_routes_require_csrf(self):
        with patch('app._current_user', return_value={'id': 8, 'email': 'owner@example.test'}), \
             patch('app._project_membership', return_value={'role': 'owner', 'sharing_enabled': True}):
            response = self.client.post(
                '/api/projects/41/collaboration/sharing',
                json={'sharing_enabled': False},
            )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json['error']['code'], 'csrf_failed')

    @patch('app._project_membership')
    @patch('app._current_user')
    def test_viewers_cannot_create_experiment_plans(self, current_user, membership):
        current_user.return_value = {'id': 8, 'email': 'viewer@example.test'}
        membership.return_value = {'role': 'viewer', 'sharing_enabled': True}
        with self.client.session_transaction() as browser_session:
            browser_session['csrf_token'] = 'test-csrf-token'
        response = self.client.post(
            '/api/projects/41/experiment-plans',
            json={'plan': {}},
            headers={'X-CSRF-Token': 'test-csrf-token'},
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json['error']['code'], 'forbidden')

    @patch('app._project_membership')
    @patch('app._current_user')
    def test_viewers_cannot_preview_or_mutate_hardware_scenarios(self, current_user, membership):
        current_user.return_value = {'id': 8, 'email': 'viewer@example.test'}
        membership.return_value = {'role': 'viewer', 'sharing_enabled': True}
        with self.client.session_transaction() as browser_session:
            browser_session['csrf_token'] = 'test-csrf-token'
        headers = {'X-CSRF-Token': 'test-csrf-token'}
        responses = [
            self.client.post(
                '/api/projects/41/hardware-estimates/preview',
                json={},
                headers=headers,
            ),
            self.client.post(
                '/api/projects/41/hardware-scenarios',
                json={},
                headers=headers,
            ),
            self.client.delete(
                '/api/projects/41/hardware-scenarios/63',
                headers=headers,
            ),
        ]
        self.assertEqual([response.status_code for response in responses], [403, 403, 403])
        self.assertTrue(all(response.json['error']['code'] == 'forbidden' for response in responses))

    @patch('app._project_membership')
    @patch('app._current_user')
    def test_viewers_cannot_mutate_or_test_project_alerts(self, current_user, membership):
        current_user.return_value = {'id': 8, 'email': 'viewer@example.test'}
        membership.return_value = {'role': 'viewer', 'sharing_enabled': True}
        with self.client.session_transaction() as browser_session:
            browser_session['csrf_token'] = 'test-csrf-token'
        headers = {'X-CSRF-Token': 'test-csrf-token'}
        responses = [
            self.client.post(
                '/api/projects/41/alerts',
                json={'query': 'crop disease', 'source_type': 'papers'},
                headers=headers,
            ),
            self.client.put(
                '/api/projects/41/alerts/12',
                json={'status': 'paused'},
                headers=headers,
            ),
            self.client.post('/api/projects/41/alerts/12/test', headers=headers),
            self.client.delete('/api/projects/41/alerts/12', headers=headers),
        ]
        self.assertEqual([response.status_code for response in responses], [403, 403, 403, 403])
        self.assertTrue(all(response.json['error']['code'] == 'forbidden' for response in responses))

    @patch('app._project_membership')
    @patch('app._current_user')
    def test_nonmembers_cannot_access_or_submit_project_feedback(self, current_user, membership):
        current_user.return_value = {'id': 8, 'email': 'student@example.test'}
        membership.return_value = None
        with self.client.session_transaction() as browser_session:
            browser_session['csrf_token'] = 'test-csrf-token'
        headers = {'X-CSRF-Token': 'test-csrf-token'}
        responses = [
            self.client.get('/api/projects/41/feedback'),
            self.client.post(
                '/api/projects/41/feedback',
                json={
                    'item_type': 'paper',
                    'item': {'title': 'A paper'},
                    'decision': 'accepted',
                },
                headers=headers,
            ),
        ]
        self.assertEqual([response.status_code for response in responses], [404, 404])
        self.assertTrue(all(response.json['error']['code'] == 'not_found' for response in responses))


if __name__ == '__main__':
    unittest.main()
