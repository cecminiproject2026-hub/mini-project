import unittest
from datetime import datetime, timezone
from unittest.mock import Mock, patch

import app
from services.github_repositories import search_repositories


class RepositoryCursor:
    def __init__(self):
        self.lastrowid = None
        self.rowcount = 1
        self.row = None
        self.statements = []

    def execute(self, query, params=None):
        self.statements.append((query, params))
        if query.startswith('SELECT id, project_id, repository_data'):
            self.row = None
        elif query.startswith('INSERT INTO project_repository_references'):
            self.lastrowid = 5

    def fetchone(self):
        return self.row

    def close(self):
        pass


class RepositoryConnection:
    def __init__(self):
        self.test_cursor = RepositoryCursor()
        self.committed = False

    def cursor(self, **_kwargs):
        return self.test_cursor

    def commit(self):
        self.committed = True

    def rollback(self):
        pass

    def close(self):
        pass


class GithubRepositoryTests(unittest.TestCase):
    def setUp(self):
        app.app.config.update(TESTING=True)
        self.client = app.app.test_client()
        self.project = {
            'title': 'Crop disease detection',
            'description': 'Detect disease in crop leaf images',
            'domain': 'Agriculture',
            'technologies': ['Python', 'PyTorch'],
        }

    @patch('services.github_repositories._github_get')
    def test_search_compares_implementation_and_includes_release_issue_license_and_sources(self, github_get):
        repository = {
            'id': 42,
            'full_name': 'example/crop-detection',
            'name': 'crop-detection',
            'owner': {'login': 'example'},
            'url': 'https://api.github.com/repos/example/crop-detection',
            'html_url': 'https://github.com/example/crop-detection',
            'description': 'Python crop disease detection',
            'stargazers_count': 123,
            'forks_count': 10,
            'license': {'name': 'MIT License', 'spdx_id': 'MIT'},
            'language': 'Python',
            'topics': ['pytorch', 'computer-vision'],
            'created_at': '2024-01-01T00:00:00Z',
            'updated_at': '2026-01-01T00:00:00Z',
            'pushed_at': datetime.now(timezone.utc).isoformat(),
            'open_issues_count': 4,
            'archived': False,
            'disabled': False,
        }
        github_get.side_effect = [
            ({'items': [repository], 'total_count': 1}, {'status': 'available'}),
            ({'name': 'v1', 'tag_name': 'v1.0', 'published_at': '2025-01-01T00:00:00Z',
              'html_url': 'https://github.com/example/crop-detection/releases/tag/v1'}, {'status': 'available'}),
            ([
                {'title': 'Improve docs', 'html_url': 'https://github.com/example/crop-detection/issues/4',
                 'updated_at': '2026-01-01T00:00:00Z', 'comments': 2},
                {'title': 'Pull request', 'pull_request': {}, 'html_url': 'https://github.com/example/crop-detection/pull/5'},
            ], {'status': 'available'}),
        ]

        result = search_repositories(self.project)

        self.assertIn('Crop disease detection', result['query'])
        self.assertEqual(len(result['repositories']), 1)
        item = result['repositories'][0]
        self.assertEqual(item['stars'], 123)
        self.assertEqual(item['forks'], 10)
        self.assertEqual(item['release']['tag_name'], 'v1.0')
        self.assertEqual(item['issues']['open_count'], 4)
        self.assertEqual(len(item['issues']['recent']), 1)
        self.assertEqual(item['implementation_comparison']['reused_technologies'], ['Python', 'PyTorch'])
        self.assertEqual(item['license']['risk'], 'identified')
        self.assertTrue(item['source_urls']['repository'].startswith('https://github.com/'))
        self.assertIn('not an academic novelty', result['disclaimer'])
        self.assertEqual(item['maintenance_risk']['level'], 'low')

    @patch('services.github_repositories.requests.get')
    def test_unknown_or_restrictive_licenses_and_rate_limit_are_explicit(self, get):
        limited = Mock()
        limited.status_code = 403
        limited.ok = False
        limited.headers = {
            'X-RateLimit-Limit': '60',
            'X-RateLimit-Remaining': '0',
            'X-RateLimit-Reset': str(int(datetime.now(timezone.utc).timestamp()) + 30),
        }
        get.return_value = limited

        result = search_repositories(self.project)

        self.assertEqual(result['provider_status']['status'], 'rate_limited')
        self.assertIn('retry_after', result['provider_status'])
        self.assertEqual(result['repositories'], [])

    @patch('services.github_repositories._github_get')
    def test_metadata_rate_limit_keeps_partial_repositories_renderable(self, github_get):
        repository = {
            'id': 42,
            'full_name': 'example/crop-detection',
            'name': 'crop-detection',
            'owner': {'login': 'example'},
            'url': 'https://api.github.com/repos/example/crop-detection',
            'html_url': 'https://github.com/example/crop-detection',
            'license': None,
            'topics': [],
            'pushed_at': datetime.now(timezone.utc).isoformat(),
        }
        second_repository = {**repository, 'id': 43, 'full_name': 'example/other'}
        github_get.side_effect = [
            ({'items': [repository, second_repository], 'total_count': 2}, {'status': 'available'}),
            (None, {'status': 'rate_limited', 'error': 'GitHub API rate limit reached', 'retry_after': '20'}),
        ]

        result = search_repositories(self.project)

        self.assertEqual(result['provider_status']['status'], 'rate_limited')
        self.assertEqual(len(result['repositories']), 2)
        self.assertTrue(all(item['maintenance_risk'] for item in result['repositories']))

    @patch('services.github_repositories._github_get')
    def test_license_warnings_are_set_for_unknown_and_reciprocal_licenses(self, github_get):
        raw = {
            'id': 7,
            'full_name': 'owner/repo',
            'name': 'repo',
            'owner': {'login': 'owner'},
            'url': 'https://api.github.com/repos/owner/repo',
            'html_url': 'https://github.com/owner/repo',
            'license': None,
            'topics': [],
        }
        github_get.side_effect = [
            ({'items': [raw], 'total_count': 1}, {'status': 'available'}),
            (None, {'status': 'not_found'}),
            ([], {'status': 'available'}),
        ]
        unknown = search_repositories(self.project)['repositories'][0]
        self.assertEqual(unknown['license']['risk'], 'unknown')
        self.assertIn('Verify the license', unknown['license_warning'])

        raw['license'] = {'name': 'GNU Affero General Public License v3.0', 'spdx_id': 'AGPL-3.0'}
        github_get.side_effect = [
            ({'items': [raw], 'total_count': 1}, {'status': 'available'}),
            (None, {'status': 'not_found'}),
            ([], {'status': 'available'}),
        ]
        restrictive = search_repositories(self.project)['repositories'][0]
        self.assertEqual(restrictive['license']['risk'], 'review_required')
        self.assertIn('review its obligations', restrictive['license_warning'])

    def test_search_api_validates_and_sends_project_fields(self):
        with patch('app.search_repositories', return_value={'repositories': []}) as search:
            response = self.client.post('/api/github/repositories/search', json=self.project)
            self.assertEqual(response.status_code, 200)
            search.assert_called_once_with(self.project, query=None, limit=5)

            invalid = self.client.post('/api/github/repositories/search', json={
                **self.project,
                'limit': 100,
            })
            self.assertEqual(invalid.status_code, 400)
            self.assertEqual(invalid.get_json()['error']['code'], 'validation_error')
            search.assert_called_once()

    @patch('app.db')
    def test_saved_reference_uses_canonical_github_url_and_is_persisted(self, mock_db):
        connection = RepositoryConnection()
        mock_db.return_value = connection
        response = self.client.post('/api/projects/9/repository-references', json={
            'repository': {
                'id': 42,
                'full_name': 'example/project',
                'url': 'javascript:alert(1)',
                'stars': 23,
            },
        })

        self.assertEqual(response.status_code, 201)
        reference = response.get_json()['reference']
        self.assertEqual(reference['reference_id'], 5)
        self.assertEqual(reference['url'], 'https://github.com/example/project')
        self.assertTrue(connection.committed)
        self.assertTrue(any(
            statement.startswith('INSERT INTO project_repository_references')
            for statement, _params in connection.test_cursor.statements
        ))

    def test_saved_reference_rejects_non_github_repository_names(self):
        response = self.client.post('/api/projects/9/repository-references', json={
            'repository': {'id': 42, 'full_name': 'javascript:alert(1)'},
        })

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.get_json()['error']['code'], 'validation_error')

    @patch('app._project_membership', return_value={'role': 'viewer', 'sharing_enabled': True})
    @patch('app._current_user', return_value={'id': 8, 'email': 'viewer@example.test'})
    def test_viewers_cannot_save_project_repository_references(self, _current_user, _membership):
        was_testing = app.app.config['TESTING']
        app.app.config['TESTING'] = False
        try:
            with self.client.session_transaction() as browser_session:
                browser_session['csrf_token'] = 'test-csrf-token'
            response = self.client.post(
                '/api/projects/9/repository-references',
                json={'repository': {'id': 42, 'full_name': 'example/project'}},
                headers={'X-CSRF-Token': 'test-csrf-token'},
            )
        finally:
            app.app.config['TESTING'] = was_testing

        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.get_json()['error']['code'], 'forbidden')


if __name__ == '__main__':
    unittest.main()
