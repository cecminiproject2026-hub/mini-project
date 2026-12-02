import json
import unittest
from datetime import datetime
from unittest.mock import patch

import app as backend_app


class AnalysisCursor:
    def __init__(self):
        self.lastrowid = None
        self.rowcount = 1
        self.fetchone_result = None
        self.statements = []

    def execute(self, query, params=None):
        self.statements.append((query, params))
        if query.startswith('INSERT INTO projects'):
            self.lastrowid = 41
        elif query.startswith('SELECT COALESCE(MAX(version)'):
            self.fetchone_result = {'next_version': 1}
        elif query.startswith('INSERT INTO project_analysis_snapshots'):
            self.lastrowid = 92

    def fetchone(self):
        return self.fetchone_result

    def close(self):
        pass


class AnalysisConnection:
    def __init__(self):
        self.test_cursor = AnalysisCursor()
        self.committed = False
        self.rolled_back = False

    def cursor(self, **_kwargs):
        return self.test_cursor

    def commit(self):
        self.committed = True

    def rollback(self):
        self.rolled_back = True

    def close(self):
        pass


class SnapshotCursor:
    def __init__(self, row):
        self.row = row

    def execute(self, _query, _params=None):
        pass

    def fetchone(self):
        return self.row

    def close(self):
        pass


class SnapshotConnection:
    def __init__(self, row):
        self.test_cursor = SnapshotCursor(row)

    def cursor(self, **_kwargs):
        return self.test_cursor

    def close(self):
        pass


class SnapshotApiTests(unittest.TestCase):
    def setUp(self):
        backend_app.app.config.update(TESTING=True)
        self.client = backend_app.app.test_client()

    @patch('app.analyze')
    @patch('app.db')
    def test_analysis_persists_a_versioned_complete_snapshot(self, mock_db, mock_analyze):
        connection = AnalysisConnection()
        mock_db.return_value = connection
        mock_analyze.return_value = {
            'papers': [
                {'title': 'Paper one', 'source': 'OpenAlex'},
                {'title': 'Paper two', 'source': 'Semantic Scholar'},
            ],
            'api_status': {'semantic_scholar': None, 'openalex': 'timeout'},
            'comparison': [],
            'evaluation': {'novelty': 50},
        }
        project = {
            'title': 'Snapshot test',
            'description': 'Project description',
            'domain': 'Computer Vision',
            'technologies': ['Python'],
            'project_level': 'Major Project',
        }

        response = self.client.post('/api/project/analyze', json=project)

        self.assertEqual(response.status_code, 200)
        result = response.get_json()
        self.assertEqual(result['snapshot_version'], 1)
        self.assertEqual(result['snapshot_id'], 92)
        self.assertEqual(result['project'], project)
        self.assertEqual(result['source_status']['OpenAlex']['status'], 'unavailable')
        self.assertEqual(result['source_status']['OpenAlex']['results'], 1)
        self.assertEqual(result['dataset_status']['status'], 'not_searched')
        self.assertTrue(connection.committed)

        snapshot_insert = next(
            statement for statement in connection.test_cursor.statements
            if statement[0].startswith('INSERT INTO project_analysis_snapshots')
        )
        stored = json.loads(snapshot_insert[1][3])
        self.assertEqual(stored['project'], project)
        self.assertEqual(stored['analysis']['papers'], result['papers'])

    @patch('app.db')
    def test_restore_returns_saved_form_analysis_and_source_metadata(self, mock_db):
        project = {'title': 'Earlier title', 'description': 'Original description', 'technologies': ['Python']}
        analysis = {'papers': [{'title': 'Paper', 'source': 'OpenAlex'}], 'evaluation': {'novelty': 40}}
        source_status = {'OpenAlex': {'status': 'available', 'results': 1, 'error': None}}
        row = {
            'id': 92,
            'project_id': 41,
            'version': 3,
            'mode': 'live',
            'snapshot_data': json.dumps({'project': project, 'analysis': analysis}),
            'source_status': json.dumps(source_status),
            'dataset_status': json.dumps({'status': 'not_searched'}),
            'archived': 0,
            'created_at': datetime(2026, 12, 1, 8, 30),
        }
        mock_db.return_value = SnapshotConnection(row)

        response = self.client.post('/api/projects/41/snapshots/92/restore')

        self.assertEqual(response.status_code, 200)
        snapshot = response.get_json()['snapshot']
        self.assertEqual(snapshot['project'], project)
        self.assertEqual(snapshot['analysis']['papers'], analysis['papers'])
        self.assertEqual(snapshot['analysis']['snapshot_id'], 92)
        self.assertEqual(snapshot['analysis']['snapshot_version'], 3)
        self.assertEqual(snapshot['source_status'], source_status)
        self.assertEqual(snapshot['version'], 3)

    @patch('app.db', side_effect=RuntimeError('database unavailable'))
    @patch('app.analyze', return_value={'papers': [], 'api_status': {}})
    def test_analysis_is_not_reported_successful_when_snapshot_cannot_be_saved(self, _analyze, _db):
        response = self.client.post('/api/project/analyze', json={
            'title': 'Cannot persist',
            'description': 'Database failure test',
            'technologies': [],
        })

        self.assertEqual(response.status_code, 503)
        self.assertIn('could not be saved as a snapshot', response.get_json()['error'])

    @patch('app.db')
    def test_demo_preview_is_saved_with_demo_source_status(self, mock_db):
        connection = AnalysisConnection()
        mock_db.return_value = connection
        response = self.client.post('/api/project/snapshots', json={
            'project': {
                'title': 'Demo project',
                'description': 'Sample description',
                'technologies': ['Python'],
            },
            'analysis': {
                'papers': [{'title': 'Sample paper', 'source': 'OpenAlex'}],
                'api_status': [],
            },
        })

        self.assertEqual(response.status_code, 200)
        result = response.get_json()
        self.assertEqual(result['analysis_mode'], 'demo')
        self.assertEqual(result['source_status']['OpenAlex']['status'], 'demo')
        self.assertEqual(result['dataset_status']['status'], 'not_searched')
        snapshot_insert = next(
            statement for statement in connection.test_cursor.statements
            if statement[0].startswith('INSERT INTO project_analysis_snapshots')
        )
        self.assertEqual(snapshot_insert[1][2], 'demo')


if __name__ == '__main__':
    unittest.main()
