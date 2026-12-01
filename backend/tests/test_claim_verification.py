import unittest
from unittest.mock import patch

import mysql.connector

import app


class ClaimVerificationTests(unittest.TestCase):
    def setUp(self):
        app._demo_documents.clear()
        app._demo_sources.clear()
        app._demo_evidence.clear()
        app._demo_verifications.clear()
        app._demo_evidence_reviews.clear()
        app._demo_ids.update({
            'snapshot': 0, 'source': 0, 'evidence': 0, 'claim': 0,
            'verification': 0, 'review': 0,
        })
        self.client = app.app.test_client()
        self.database_unavailable = patch(
            'app.db', side_effect=mysql.connector.Error('database unavailable')
        )
        self.database_unavailable.start()
        self.addCleanup(self.database_unavailable.stop)

    def add_document(self, document_id, text, doi='10.1234/shared'):
        app._demo_documents[document_id] = {
            'id': document_id,
            'title': f'Research source {document_id}',
            'filename': 'research.html',
            'source_url': f'https://example.org/{document_id}',
            'content_type': 'text/html',
            'authors': ['A. Researcher'],
            'year': 2024,
            'doi': doi,
            'abstract': None,
            'full_text': text,
            'status': 'completed',
            'error': None,
            'created_at': '2026-01-01T00:00:00+00:00',
            'updated_at': '2026-01-01T00:00:00+00:00',
            'sections': [{
                'section': 'Results',
                'page_number': 4,
                'text': text,
            }],
        }

    def test_verification_returns_stored_passage_location_and_real_citation(self):
        quote = 'The dataset contains 12000 labeled images.'
        self.add_document('demo-paper-1', quote)
        self.add_document('demo-paper-2', quote + ' The evaluation used a held-out test set.')

        response = self.client.post('/api/claims/verify', json={
            'claim_text': quote,
            'category': 'dataset',
        })

        self.assertEqual(response.status_code, 201)
        payload = response.get_json()
        self.assertEqual(payload['mode'], 'demo')
        verification = payload['data']
        self.assertEqual(verification['status'], 'verified')
        self.assertIn('lexical relevance', verification['rationale'])
        self.assertGreaterEqual(len(verification['duplicate_citations_removed']), 1)
        self.assertEqual(len(verification['evidence']), 1)
        evidence = verification['evidence'][0]
        self.assertEqual(evidence['quoted_text'], quote)
        self.assertEqual(evidence['page_or_section'], 'Page 4, section Results')
        self.assertEqual(evidence['source']['doi'], '10.1234/shared')
        self.assertIn(evidence['source']['url'], {
            'https://example.org/demo-paper-1',
            'https://example.org/demo-paper-2',
        })

        fetched = self.client.get(
            f"/api/claims/verifications/{verification['id']}"
        ).get_json()['data']
        self.assertEqual(fetched['evidence'][0]['id'], evidence['id'])

    def test_unsupported_claim_explains_missing_corpus_evidence_without_inventing_sources(self):
        self.add_document('demo-paper-1', 'A study discusses network routing performance.')

        response = self.client.post('/api/claims/verify', json={
            'claim_text': 'The moon contains blue glass crystals.',
        })

        verification = response.get_json()['data']
        self.assertEqual(verification['status'], 'unsupported')
        self.assertEqual(verification['evidence'], [])
        self.assertIn('not that the claim is false', verification['rationale'])

    def test_evidence_reviews_require_a_reason_and_are_retained_as_history(self):
        self.add_document('demo-paper-1', 'The model achieved 92 percent accuracy.')
        verification = self.client.post('/api/claims/verify', json={
            'claim_text': 'The model achieved 92 percent accuracy.',
        }).get_json()['data']
        evidence_id = verification['evidence'][0]['id']

        invalid = self.client.post(
            f'/api/evidence/{evidence_id}/review',
            json={'decision': 'accept', 'reason': '   '},
        )
        self.assertEqual(invalid.status_code, 400)

        accepted = self.client.post(
            f'/api/evidence/{evidence_id}/review',
            json={'decision': 'accept', 'reason': 'Passage directly supports the result.'},
        )
        rejected = self.client.post(
            f'/api/evidence/{evidence_id}/review',
            json={'decision': 'reject', 'reason': 'The excerpt lacks experimental context.'},
        )
        self.assertEqual(accepted.status_code, 201)
        self.assertEqual(rejected.status_code, 201)

        history = self.client.get(
            f'/api/evidence/{evidence_id}/reviews'
        ).get_json()['data']
        self.assertEqual([item['decision'] for item in history], ['accepted', 'rejected'])
        self.assertIn('experimental context', history[1]['reason'])

    def test_invalid_claim_and_review_decision_return_json_validation_errors(self):
        invalid_claim = self.client.post('/api/claims/verify', json={'claim_text': ' '})
        invalid_review = self.client.post(
            '/api/evidence/1/review',
            json={'decision': [], 'reason': 'Invalid decision'},
        )

        self.assertEqual(invalid_claim.status_code, 400)
        self.assertEqual(invalid_claim.get_json()['error']['code'], 'validation_error')
        self.assertEqual(invalid_review.status_code, 400)
        self.assertEqual(invalid_review.get_json()['error']['code'], 'validation_error')


if __name__ == '__main__':
    unittest.main()
