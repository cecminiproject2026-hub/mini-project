import unittest
from unittest.mock import patch

import mysql.connector

import app
from services.paper_review import extract_paper_review


class PaperReviewExtractionTests(unittest.TestCase):
    def test_extracts_explicit_fields_with_section_and_page_locations(self):
        result = extract_paper_review([
            {
                'section': 'Methods',
                'page_number': 3,
                'text': 'We propose a convolutional neural network for disease detection.',
            },
            {
                'section': 'Dataset',
                'page_number': 4,
                'text': 'We evaluated the method on the PlantVillage dataset.',
            },
            {
                'section': 'Evaluation Metrics',
                'page_number': 5,
                'text': 'Performance was measured using accuracy and F1-score.',
            },
        ])

        self.assertEqual(result['fields']['proposed_method']['status'], 'Explicit')
        self.assertEqual(result['fields']['dataset']['status'], 'Explicit')
        metric = result['fields']['evaluation_metrics']
        self.assertEqual(metric['status'], 'Explicit')
        self.assertEqual(metric['source_location'][0]['page_number'], 5)
        self.assertIn('F1-score', metric['value'])
        self.assertEqual(len(result['fields']), 10)
        for field in result['fields'].values():
            self.assertIn(field['status'], {'Explicit', 'Inferred', 'Unavailable'})
            self.assertGreaterEqual(field['confidence'], 0)
            self.assertLessEqual(field['confidence'], 1)
            self.assertIn('source_location', field)

    def test_weak_signal_is_inferred_and_absent_information_is_unavailable(self):
        result = extract_paper_review([{
            'section': 'Introduction',
            'page_number': 1,
            'text': 'The research objective is to identify crop disease from leaf images.',
        }])

        objective = result['fields']['research_objective']
        self.assertEqual(objective['status'], 'Inferred')
        self.assertEqual(objective['confidence'], 0.6)
        self.assertEqual(objective['source_location'][0]['section'], 'Introduction')
        self.assertEqual(objective['source_location'][0]['page_number'], 1)
        self.assertEqual(result['fields']['future_work']['status'], 'Unavailable')
        self.assertIsNone(result['fields']['future_work']['value'])
        self.assertEqual(result['fields']['future_work']['source_location'], [])


class PaperReviewApiTests(unittest.TestCase):
    def setUp(self):
        app._demo_paper_reviews.clear()
        app._demo_ids['paper_review'] = 0
        self.client = app.app.test_client()
        self.database_unavailable = patch(
            'app.db', side_effect=mysql.connector.Error('database unavailable')
        )
        self.database_unavailable.start()
        self.addCleanup(self.database_unavailable.stop)

    def test_abstract_review_is_saved_and_retrievable_in_demo_mode(self):
        response = self.client.post('/api/paper-reviews', json={
            'title': 'Crop disease classification',
            'abstract': (
                'The objective of this study is to classify crop disease. '
                'We evaluated the proposed approach using accuracy.'
            ),
        })

        self.assertEqual(response.status_code, 201)
        review = response.get_json()['data']
        self.assertEqual(review['source_type'], 'abstract')
        self.assertEqual(review['fields']['research_objective']['status'], 'Explicit')
        location = review['fields']['research_objective']['source_location'][0]
        self.assertEqual(location['section'], 'Abstract')
        self.assertIsNone(location['page_number'])
        retrieved = self.client.get(f"/api/paper-reviews/{review['id']}")
        self.assertEqual(retrieved.status_code, 200)
        self.assertEqual(retrieved.get_json()['data']['id'], review['id'])
        self.assertEqual(retrieved.get_json()['mode'], 'demo')

    def test_review_can_use_an_ingested_demo_document(self):
        app._demo_documents['demo-8'] = {
            'id': 'demo-8',
            'title': 'Example paper',
            'filename': 'example.html',
            'status': 'completed',
            'abstract': None,
            'full_text': 'The study evaluated accuracy and F1-score.',
            'sections': [{
                'section': 'Results',
                'page_number': 2,
                'text': 'The study achieved an accuracy of 91%.',
            }],
        }

        response = self.client.post('/api/paper-reviews', json={
            'document_id': 'demo-8',
            'source_type': 'full_text',
        })

        self.assertEqual(response.status_code, 201)
        review = response.get_json()['data']
        self.assertEqual(review['document_id'], 'demo-8')
        self.assertEqual(review['fields']['main_results']['status'], 'Explicit')
        self.assertEqual(review['fields']['main_results']['source_location'][0]['page_number'], 2)

    def test_invalid_source_type_and_missing_abstract_are_rejected(self):
        invalid_type = self.client.post('/api/paper-reviews', json={
            'title': 'Example',
            'abstract': 'Some abstract text.',
            'source_type': [],
        })
        self.assertEqual(invalid_type.status_code, 400)

        missing_abstract = self.client.post('/api/paper-reviews', json={
            'title': 'Example',
            'source_type': 'abstract',
        })
        self.assertEqual(missing_abstract.status_code, 400)
        self.assertEqual(missing_abstract.get_json()['error']['code'], 'validation_error')


if __name__ == '__main__':
    unittest.main()
