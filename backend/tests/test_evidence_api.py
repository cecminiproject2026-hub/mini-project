import unittest
from unittest.mock import patch

import mysql.connector

import app


class EvidenceApiTests(unittest.TestCase):
    def setUp(self):
        app.app.config.update(TESTING=True)
        app._demo_snapshots.clear()
        app._demo_sources.clear()
        app._demo_evidence.clear()
        app._demo_ids.update({'snapshot': 0, 'source': 0, 'evidence': 0, 'claim': 0})
        self.client = app.app.test_client()
        self.database_unavailable = patch(
            'app.db', side_effect=mysql.connector.Error('database unavailable')
        )
        self.database_unavailable.start()
        self.addCleanup(self.database_unavailable.stop)

    def test_snapshot_create_and_get_use_demo_storage_when_mysql_is_unavailable(self):
        response = self.client.post('/api/project-snapshots', json={
            'project': {'id': 7, 'title': 'Example'},
            'analysis': {'summary': 'A test analysis'},
            'version': 2,
            'claims': [{
                'claim_text': 'A supported claim',
                'category': 'result',
                'supporting_evidence_ids': [3],
                'confidence': 0.8,
                'verification_status': 'partially_supported',
            }],
        })

        self.assertEqual(response.status_code, 201)
        snapshot = response.get_json()
        self.assertEqual(snapshot['mode'], 'demo')
        self.assertEqual(snapshot['data']['version'], '2')
        self.assertEqual(snapshot['data']['claims'][0]['verification_status'], 'partially_supported')

        response = self.client.get('/api/project-snapshots?project_id=7')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.get_json()['data']), 1)

    def test_evidence_create_and_get_store_source_and_location_in_demo_mode(self):
        response = self.client.post('/api/evidence', json={
            'source': {
                'title': 'Example paper',
                'authors': ['A. Author'],
                'year': 2024,
                'doi': '10.1234/example',
                'url': 'https://example.test/paper',
                'abstract': 'An abstract',
                'source_provider': 'Example provider',
            },
            'quoted_text': 'The exact supporting quotation.',
            'page_or_section': 'page 4',
            'claim_type': 'result',
            'confidence': 0.9,
        })

        self.assertEqual(response.status_code, 201)
        evidence = response.get_json()['data']
        self.assertEqual(evidence['source']['title'], 'Example paper')
        self.assertEqual(evidence['page_or_section'], 'page 4')
        self.assertEqual(self.client.get('/api/evidence').get_json()['data'][0]['id'], evidence['id'])

    def test_invalid_payloads_use_consistent_json_error_shape(self):
        response = self.client.post('/api/evidence', json={
            'source': {'title': 'Paper'},
            'quoted_text': 'Quote',
            'page_or_section': 'p. 1',
            'claim_type': 'result',
            'confidence': 1.5,
        })

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.get_json()['error']['code'], 'validation_error')
        self.assertIn('message', response.get_json()['error'])

    def test_duplicate_citations_return_the_existing_evidence_record(self):
        body = {
            'source': {
                'title': 'Example paper',
                'authors': ['A. Author'],
                'year': 2024,
                'doi': '10.1234/example',
                'url': 'https://example.test/paper',
                'abstract': 'An abstract',
                'source_provider': 'Example provider',
            },
            'quoted_text': 'The exact supporting quotation.',
            'page_or_section': 'page 4',
            'claim_type': 'result',
            'confidence': 0.9,
        }

        first = self.client.post('/api/evidence', json=body)
        duplicate = self.client.post('/api/evidence', json=body)

        self.assertEqual(first.status_code, 201)
        self.assertEqual(duplicate.status_code, 200)
        self.assertTrue(duplicate.get_json()['duplicate_citation'])
        self.assertEqual(duplicate.get_json()['data']['id'], first.get_json()['data']['id'])


if __name__ == '__main__':
    unittest.main()
