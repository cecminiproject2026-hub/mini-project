import unittest
from unittest.mock import Mock, patch

import app
from services.dataset_search import _dataset_result
from services.dataset_search import search_datasets


class DatasetSearchTests(unittest.TestCase):
    @patch('services.dataset_search._semantic_scores', return_value=[0.83, 0.12])
    @patch('services.dataset_search.requests.get')
    def test_semantically_ranks_open_datasets_and_filters_irrelevant_results(self, get, _scores):
        response = Mock()
        response.json.return_value = [
            {'id': 'datasets/waste-segregation', 'downloads': 10, 'tags': ['image']},
            {'id': 'datasets/computer-vision-general', 'downloads': 1000, 'tags': ['image']},
            {'id': 'datasets/gated-waste-segregation', 'gated': True, 'tags': []},
        ]
        get.return_value = response

        datasets = search_datasets('waste segregation')

        self.assertEqual([dataset['id'] for dataset in datasets], ['datasets/waste-segregation'])
        self.assertEqual(datasets[0]['similarity_score'], 83.0)
        self.assertEqual(get.call_args.kwargs['params']['search'], 'waste segregation')

    @patch('services.dataset_search._semantic_scores', return_value=[0.8, 0.19])
    @patch('services.dataset_search.requests.get')
    def test_filters_low_semantic_similarity(self, get, _scores):
        response = Mock()
        response.json.return_value = [
            {'id': 'datasets/weather-forecasting', 'downloads': 1, 'tags': []},
            {'id': 'datasets/neural-network-demo', 'downloads': 5000, 'tags': []},
        ]
        get.return_value = response

        datasets = search_datasets('weather forecasting neural network')

        self.assertEqual([dataset['id'] for dataset in datasets], ['datasets/weather-forecasting'])

    def test_dataset_suitability_metadata_preserves_unknown_license_and_rights(self):
        unknown = _dataset_result({
            'id': 'datasets/unlicensed',
            'downloads': 40,
            'tags': ['language:en', 'format:parquet'],
            'cardData': {'description': 'A sample image dataset.'},
        })

        self.assertIsNone(unknown['license'])
        self.assertEqual(unknown['license_category'], 'unknown')
        self.assertEqual(unknown['commercial_use'], 'unknown')
        self.assertEqual(unknown['academic_use'], 'unknown')
        self.assertEqual(unknown['language'], ['en'])
        self.assertEqual(unknown['formats'], ['parquet'])
        self.assertEqual(unknown['format_status'], 'explicit')
        self.assertEqual(unknown['gating_status'], 'unknown')
        self.assertIn('License is missing or unrecognized', unknown['metadata_warnings'][0])
        self.assertEqual(unknown['risk_flags']['licensing']['level'], 'high')
        self.assertEqual(unknown['risk_flags']['privacy']['level'], 'unknown')

    def test_known_license_gating_size_privacy_and_bias_are_reported(self):
        result = _dataset_result({
            'id': 'datasets/medical-images',
            'gated': True,
            'usedStorage': 12 * 1024 ** 3,
            'tags': ['license:cc-by-nc-4.0'],
            'cardData': {
                'license': 'cc-by-nc-4.0',
                'language': ['en'],
                'format': 'parquet',
                'bias': 'Known demographic imbalance',
                'description': 'Contains patient data for medical image research.',
            },
        })

        self.assertEqual(result['license_category'], 'noncommercial')
        self.assertEqual(result['commercial_use'], 'not_allowed')
        self.assertEqual(result['academic_use'], 'allowed_with_conditions')
        self.assertEqual(result['gating_status'], 'gated')
        self.assertEqual(result['risk_flags']['licensing']['level'], 'high')
        self.assertEqual(result['risk_flags']['size']['level'], 'medium')
        self.assertEqual(result['risk_flags']['privacy']['level'], 'review_required')
        self.assertEqual(result['risk_flags']['bias']['level'], 'review_required')

    @patch('services.dataset_search._semantic_scores', return_value=[0.8, 0.9])
    @patch('services.dataset_search.requests.get')
    def test_filtered_search_can_include_gated_data_and_filter_by_use_and_suitability(self, get, _scores):
        response = Mock()
        response.json.return_value = [
            {
                'id': 'datasets/open',
                'cardData': {'license': 'mit'},
                'tags': [],
            },
            {
                'id': 'datasets/restricted',
                'gated': True,
                'cardData': {'license': 'cc-by-nc-4.0'},
                'tags': [],
            },
        ]
        get.return_value = response

        results = search_datasets(
            'crop disease',
            include_gated=True,
            filters={
                'commercial_use': 'not_allowed',
                'gating_status': 'gated',
                'min_suitability': 85,
            },
        )

        self.assertEqual([item['id'] for item in results], ['datasets/restricted'])
        self.assertEqual(results[0]['suitability']['score'], 90.0)

    @patch('services.dataset_search.search_datasets')
    def test_filtered_dataset_api_accepts_full_project_context(self, search):
        search.return_value = [{'id': 'datasets/example'}]
        client = app.app.test_client()

        response = client.post('/api/datasets/search', json={
            'title': 'Crop disease detection',
            'description': 'Classify plant leaf images',
            'domain': 'Agriculture',
            'technologies': ['computer vision'],
            'filters': {'license_category': 'permissive', 'min_suitability': 50},
        })

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()['datasets'][0]['id'], 'datasets/example')
        search.assert_called_once_with(
            'Crop disease detection Classify plant leaf images Agriculture computer vision',
            include_gated=False,
            filters={'license_category': 'permissive', 'min_suitability': 50.0},
        )


if __name__ == '__main__':
    unittest.main()
