import unittest
from unittest.mock import patch

import mysql.connector

import app
from services.evaluation import (
    METRICS,
    calculate_evaluation,
    validate_evaluation_evidence,
)


class EvidenceEvaluationTests(unittest.TestCase):
    def setUp(self):
        app.app.config.update(TESTING=True)
        app._demo_evidence.clear()
        app._demo_verifications.clear()
        app._demo_evidence_reviews.clear()
        self.client = app.app.test_client()

    def test_metric_score_uses_only_accepted_verified_support_and_limitation_evidence(self):
        assignments = {
            'novelty': [
                {'evidence_id': 1, 'stance': 'supports'},
                {'evidence_id': 2, 'stance': 'limits'},
            ],
        }
        records = {
            1: {
                'source_id': 101,
                'confidence': 0.9,
                'verification_relevance': 0.9,
                'review_decision': 'accepted',
                'verification_status': 'verified',
            },
            2: {
                'source_id': 102,
                'confidence': 0.8,
                'verification_relevance': 0.75,
                'review_decision': 'accepted',
                'verification_status': 'verified',
            },
        }

        result = calculate_evaluation(assignments, records)

        self.assertEqual(result['evaluation']['novelty'], 57.4)
        self.assertAlmostEqual(result['score_confidence']['novelty'], 0.47)
        self.assertEqual(result['supporting_evidence']['novelty'], {
            'supports': [1],
            'limits': [2],
        })
        self.assertEqual(result['evaluation']['impact'], None)
        self.assertTrue(result['missing_evidence']['impact'])

    def test_unreviewed_unverified_or_single_source_data_never_produces_a_score(self):
        assignments = {
            'feasibility': [
                {'evidence_id': 3, 'stance': 'supports'},
                {'evidence_id': 4, 'stance': 'limits'},
            ],
        }
        records = {
            3: {
                'source_id': 201,
                'confidence': 0.9,
                'verification_relevance': 0.9,
                'review_decision': 'accepted',
                'verification_status': 'verified',
            },
            4: {
                'source_id': 201,
                'confidence': 0.8,
                'verification_relevance': 0.8,
                'review_decision': 'rejected',
                'verification_status': 'verified',
            },
        }

        result = calculate_evaluation(assignments, records)

        self.assertIsNone(result['evaluation']['feasibility'])
        self.assertIsNone(result['score_confidence']['feasibility'])
        self.assertTrue(any('accepted human review' in item for item in result['missing_evidence']['feasibility']))

    def test_validation_requires_known_metrics_and_valid_stances(self):
        valid, error = validate_evaluation_evidence({
            'impact': [{'evidence_id': 8, 'stance': 'supports'}],
        })
        self.assertIsNone(error)
        self.assertEqual(valid['impact'][0]['evidence_id'], 8)

        invalid, error = validate_evaluation_evidence({
            'impact': [{'evidence_id': 8, 'stance': 'neutral'}],
        })
        self.assertIsNone(invalid)
        self.assertIn('stance', error)

    def test_analysis_api_returns_null_metrics_without_evidence_instead_of_fixed_scores(self):
        with patch('app.analyze', return_value={
            'papers': [],
            'evaluation': {metric: 50 for metric in METRICS},
        }):
            with patch('app.db', side_effect=mysql.connector.Error('database unavailable')):
                response = self.client.post('/api/project/analyze', json={
                    'title': 'A project',
                    'description': 'A project description',
                })

        self.assertEqual(response.status_code, 200)
        result = response.get_json()
        self.assertEqual(result['evaluation'], {metric: None for metric in METRICS})
        self.assertEqual(result['score_confidence'], {metric: None for metric in METRICS})
        self.assertEqual(result['evaluation_explanations'], result['score_explanation'])
        self.assertIn('methodology', result)
        self.assertTrue(all(result['missing_evidence'][metric] for metric in METRICS))

    def test_analysis_api_scores_only_evidence_with_accepted_review_and_verified_claim(self):
        app._demo_evidence.extend([
            {
                'id': 11,
                'source_id': 301,
                'confidence': 0.9,
                'quoted_text': 'Evidence supporting a documented new method.',
            },
            {
                'id': 12,
                'source_id': 302,
                'confidence': 0.8,
                'quoted_text': 'Evidence describing a limitation of that method.',
            },
        ])
        app._demo_verifications.append({
            'status': 'verified',
            'evidence': [
                {'id': 11, 'relevance_score': 0.9},
                {'id': 12, 'relevance_score': 0.75},
            ],
        })
        app._demo_evidence_reviews.extend([
            {'evidence_id': 11, 'decision': 'accepted'},
            {'evidence_id': 12, 'decision': 'accepted'},
        ])
        with patch('app.analyze', return_value={'papers': []}):
            with patch('app.db', side_effect=mysql.connector.Error('database unavailable')):
                response = self.client.post('/api/project/analyze', json={
                    'title': 'A project',
                    'description': 'A project description',
                    'evaluation_evidence': {
                        'novelty': [
                            {'evidence_id': 11, 'stance': 'supports'},
                            {'evidence_id': 12, 'stance': 'limits'},
                        ],
                    },
                })

        self.assertEqual(response.status_code, 200)
        result = response.get_json()
        self.assertEqual(result['evaluation']['novelty'], 57.4)
        self.assertEqual(result['supporting_evidence']['novelty'], {
            'supports': [11],
            'limits': [12],
        })
        self.assertIsNone(result['evaluation']['innovation'])


if __name__ == '__main__':
    unittest.main()
