import unittest
from unittest.mock import patch

import mysql.connector

import app
from services.recommendations import generate_recommendations


class EvidenceLinkedRecommendationTests(unittest.TestCase):
    def setUp(self):
        app.app.config.update(TESTING=True)
        app._demo_recommendations.clear()
        app._demo_recommendation_decisions.clear()
        app._demo_ids.update({
            'recommendation': 0,
            'recommendation_decision': 0,
        })
        self.client = app.app.test_client()
        self.database_unavailable = patch(
            'app.db', side_effect=mysql.connector.Error('database unavailable')
        )
        self.database_unavailable.start()
        self.addCleanup(self.database_unavailable.stop)

    def test_recommendations_keep_source_links_and_upgrade_status_from_accepted_evidence(self):
        limitations = [
            {
                'theme': 'Dataset size, diversity, or coverage',
                'matched_phrase': 'small dataset',
                'source_paper': {
                    'title': 'First dataset study',
                    'doi': '10.1234/first',
                    'source': 'OpenAlex',
                },
                'confidence': 0.6,
            },
            {
                'theme': 'Dataset size, diversity, or coverage',
                'matched_phrase': 'limited dataset',
                'source_paper': {
                    'title': 'Second dataset study',
                    'url': 'https://example.org/second',
                    'source': 'Semantic Scholar',
                },
                'confidence': 0.5,
            },
        ]
        evidence = [{
            'id': 42,
            'claim_type': 'limitation',
            'quoted_text': 'The study is limited by the small dataset.',
            'confidence': 0.9,
            'verification_relevance': 0.8,
            'verification_status': 'verified',
            'review_decision': 'accepted',
            'source': {
                'title': 'Verified dataset study',
                'doi': '10.1234/verified',
                'source_provider': 'local',
            },
        }]

        recommendations = generate_recommendations(limitations, [], evidence)

        self.assertEqual(len(recommendations), 1)
        recommendation = recommendations[0]
        self.assertEqual(recommendation['evidence_status'], 'evidence_supported')
        self.assertEqual(recommendation['supporting_evidence_ids'], [42])
        self.assertEqual(len(recommendation['source_papers']), 3)
        self.assertEqual(recommendation['difficulty'], 'Medium')
        self.assertTrue(recommendation['resources'])
        self.assertIn('lexical relevance', recommendation['confidence_methodology'])
        self.assertIn('verified claim', recommendation['rationale'])

    def test_unlinked_recommendations_and_rejected_evidence_are_not_returned(self):
        recommendations = generate_recommendations(
            [{'theme': 'dataset size', 'matched_phrase': 'small dataset'}],
            [],
            [{
                'id': 5,
                'claim_type': 'limitation',
                'quoted_text': 'The study has a small dataset.',
                'review_decision': 'rejected',
                'source': {'title': 'Rejected source'},
            }],
        )
        self.assertEqual(recommendations, [])

    def test_analysis_returns_persisted_recommendations_and_decision_history(self):
        analysis = {
            'limitations': [{
                'theme': 'Dataset size, diversity, or coverage',
                'matched_phrase': 'small dataset',
                'source_paper': {
                    'title': 'Cited study',
                    'doi': '10.1234/cited',
                    'source': 'OpenAlex',
                },
                'confidence': 0.55,
            }],
            'research_gaps': [],
            'innovations': [],
        }
        with patch('app.analyze', return_value=analysis):
            response = self.client.post('/api/project/analyze', json={
                'title': 'Study project',
                'description': 'A project with a research question.',
            })

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload['recommendation_persistence'], 'demo')
        self.assertEqual(payload['innovations'], payload['recommendations'])
        recommendation = payload['recommendations'][0]
        self.assertEqual(recommendation['evidence_status'], 'partially_verified')
        self.assertTrue(recommendation['source_papers'][0]['doi'])

        invalid = self.client.post(
            f"/api/recommendations/{recommendation['id']}/decision",
            json={'decision': 'accept', 'reason': '   '},
        )
        accepted = self.client.post(
            f"/api/recommendations/{recommendation['id']}/decision",
            json={'decision': 'accept', 'reason': 'The cited limitation is relevant.'},
        )
        rejected = self.client.post(
            f"/api/recommendations/{recommendation['id']}/decision",
            json={'decision': 'reject', 'reason': 'Not feasible for this project.'},
        )
        self.assertEqual(invalid.status_code, 400)
        self.assertEqual(accepted.status_code, 201)
        self.assertEqual(rejected.status_code, 201)
        history = self.client.get(
            f"/api/recommendations/{recommendation['id']}/decisions"
        )
        self.assertEqual(history.status_code, 200)
        self.assertEqual(
            [item['decision'] for item in history.get_json()['data']],
            ['accepted', 'rejected'],
        )

    def test_recommendation_evidence_ids_are_validated(self):
        response = self.client.post('/api/project/analyze', json={
            'title': 'Study project',
            'description': 'A project with a research question.',
            'recommendation_evidence_ids': [1, 1],
        })
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.get_json()['error']['code'], 'validation_error')


if __name__ == '__main__':
    unittest.main()
