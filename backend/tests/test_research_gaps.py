import unittest
from unittest.mock import patch

import mysql.connector

import app
from services.analysis import analyze, apply_research_gap_evidence


class GapReviewCursor:
    def __init__(self, snapshot_data):
        self.snapshot_data = snapshot_data
        self.statements = []
        self.lastrowid = 74

    def execute(self, query, params=None):
        self.statements.append((query, params))

    def fetchone(self):
        return {'id': 31, 'snapshot_data': self.snapshot_data}

    def fetchall(self):
        return []

    def close(self):
        pass


class GapReviewConnection:
    def __init__(self, snapshot_data):
        self.test_cursor = GapReviewCursor(snapshot_data)
        self.committed = False

    def cursor(self, **_kwargs):
        return self.test_cursor

    def commit(self):
        self.committed = True

    def rollback(self):
        pass

    def close(self):
        pass


class ResearchGapTests(unittest.TestCase):
    def setUp(self):
        app.app.config.update(TESTING=True)
        app._demo_snapshots.clear()
        app._demo_gap_reviews.clear()
        app._demo_ids['gap_review'] = 0
        self.client = app.app.test_client()

    def test_comparison_extracts_side_by_side_fields_with_source_confidence(self):
        paper = {
            'title': 'A paper',
            'abstract': (
                'We propose a transformer model. It uses the public VisionSet dataset. '
                'The results show 92% accuracy. Limitations include a small sample size.'
            ),
            'source': 'OpenAlex',
            'url': 'https://example.org/paper',
        }
        with (
            patch('services.analysis.search_papers', return_value=([paper], {})),
            patch('services.analysis.embeddings', return_value=[[1.0], [1.0]]),
            patch('services.analysis.cosine', return_value=0.8),
        ):
            result = analyze({
                'title': 'Project',
                'description': 'A research project',
            })

        comparison = result['comparison'][0]
        self.assertIn('transformer model', comparison['methodology'])
        self.assertIn('VisionSet', comparison['dataset'])
        self.assertIn('accuracy', comparison['metric'])
        self.assertIn('results show', comparison['result'])
        self.assertIn('small sample', comparison['limitations'])
        self.assertEqual(comparison['source'], 'OpenAlex')
        self.assertEqual(comparison['field_evidence']['result']['status'], 'Explicit')
        self.assertEqual(comparison['field_evidence']['result']['source_location'][0]['section'], 'Abstract')

    def test_gap_evidence_distinguishes_absent_and_contradictory_evidence(self):
        gaps = [{'confidence_score': 0.3}]
        evidence = {
            1: {'source_id': 10, 'review_decision': 'accepted', 'verification_status': 'verified'},
            2: {'source_id': 20, 'review_decision': 'accepted', 'verification_status': 'verified'},
            3: {'source_id': 30, 'review_decision': 'rejected', 'verification_status': 'verified'},
        }
        result = apply_research_gap_evidence(gaps, [
            {'evidence_id': 1, 'stance': 'supports'},
            {'evidence_id': 2, 'stance': 'contradicts'},
            {'evidence_id': 3, 'stance': 'supports'},
        ], evidence)[0]

        self.assertEqual(result['evidence_status'], 'mixed')
        self.assertEqual(result['supporting_evidence_ids'], [1])
        self.assertEqual(result['contradicting_evidence_ids'], [2])
        self.assertEqual(result['excluded_evidence_ids'], [3])
        self.assertEqual(result['confidence_score'], 0.25)
        self.assertEqual(result['confidence_level'], 'low')

        absent = apply_research_gap_evidence([{}], [], {})[0]
        self.assertEqual(absent['evidence_status'], 'absent')
        self.assertEqual(absent['supporting_evidence_ids'], [])

    def test_analysis_attaches_reviewed_gap_evidence_and_rejects_bad_stance(self):
        gap = {'gap_id': 'gap-' + 'a' * 24}
        analysis = {'research_gaps': [gap], 'limitations': [], 'papers': []}
        evidence_records = {
            9: {
                'source_id': 91,
                'review_decision': 'accepted',
                'verification_status': 'verified',
            }
        }
        with (
            patch('app.analyze', return_value=analysis),
            patch('app._load_evaluation_records', side_effect=[{}, evidence_records]),
            patch('app.db', side_effect=mysql.connector.Error('database unavailable')),
        ):
            response = self.client.post('/api/project/analyze', json={
                'title': 'Gap project',
                'description': 'A project description',
                'research_gap_evidence': [{'evidence_id': 9, 'stance': 'supports'}],
            })

        self.assertEqual(response.status_code, 200)
        result_gap = response.get_json()['research_gaps'][0]
        self.assertEqual(result_gap['supporting_evidence_ids'], [9])
        self.assertEqual(result_gap['evidence_status'], 'supporting')

        invalid = self.client.post('/api/project/analyze', json={
            'title': 'Gap project',
            'description': 'A project description',
            'research_gap_evidence': [{'evidence_id': 9, 'stance': 'maybe'}],
        })
        self.assertEqual(invalid.status_code, 400)

    def test_gap_review_endpoint_validates_and_records_confirm_or_reject(self):
        gap_id = 'gap-' + 'b' * 24
        app._demo_snapshots.append({
            'id': 31,
            'analysis': {'research_gaps': [{'gap_id': gap_id}]},
        })
        with patch('app.db', side_effect=mysql.connector.Error('database unavailable')):
            invalid = self.client.post(
                f'/api/research/gaps/{gap_id}/review',
                json={'snapshot_id': 31, 'decision': 'confirm', 'reason': '  '},
            )
            confirmed = self.client.post(
                f'/api/research/gaps/{gap_id}/review',
                json={'snapshot_id': 31, 'decision': 'confirm', 'reason': 'Evidence supports the gap.'},
            )
            rejected = self.client.post(
                f'/api/research/gaps/{gap_id}/review',
                json={'snapshot_id': 31, 'decision': 'reject', 'reason': 'A cited study already addresses it.'},
            )

        self.assertEqual(invalid.status_code, 400)
        self.assertEqual(confirmed.status_code, 201)
        self.assertEqual(confirmed.get_json()['data']['decision'], 'confirmed')
        self.assertEqual(rejected.get_json()['data']['decision'], 'rejected')
        self.assertEqual(
            app._demo_snapshots[0]['analysis']['research_gaps'][0]['review_status'],
            'rejected',
        )

    def test_gap_review_persists_only_for_a_gap_in_the_requested_snapshot(self):
        gap_id = 'gap-' + 'c' * 24
        connection = GapReviewConnection({
            'analysis': {'research_gaps': [{'gap_id': gap_id}]},
        })
        with patch('app.db', return_value=connection):
            response = self.client.post(
                f'/api/research/gaps/{gap_id}/review',
                json={
                    'snapshot_id': 31,
                    'decision': 'confirm',
                    'reason': 'Reviewed against the linked evidence.',
                },
            )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.get_json()['mode'], 'mysql')
        self.assertTrue(connection.committed)
        insert = connection.test_cursor.statements[-1]
        self.assertIn('INSERT INTO research_gap_reviews', insert[0])
        self.assertEqual(insert[1], (31, gap_id, 'confirmed', 'Reviewed against the linked evidence.'))

        mismatch_connection = GapReviewConnection({'analysis': {'research_gaps': []}})
        with patch('app.db', return_value=mismatch_connection):
            not_found = self.client.post(
                f'/api/research/gaps/{gap_id}/review',
                json={'snapshot_id': 31, 'decision': 'reject', 'reason': 'No matching gap.'},
            )
        self.assertEqual(not_found.status_code, 404)


if __name__ == '__main__':
    unittest.main()
