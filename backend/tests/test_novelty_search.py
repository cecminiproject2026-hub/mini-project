import unittest
from unittest.mock import Mock, patch

import app
from services.novelty_search import search_novelty_sources


class NoveltySearchTests(unittest.TestCase):
    def setUp(self):
        self.project = {
            'title': 'Vision Crop Disease Detection',
            'description': 'Detect crop disease from leaf images',
            'domain': 'Agriculture',
            'technologies': ['computer vision', 'deep learning'],
        }

    @patch('services.novelty_search._provider_search')
    def test_builds_full_query_ranks_results_and_deduplicates_academic_match(self, provider_search):
        provider_search.return_value = ([{
            'result_type': 'patent',
            'source': 'Patent provider',
            'title': 'Vision Crop Disease Detection',
            'abstract': 'Detect crop disease from leaf images',
            'owner': 'Example owner',
            'filing_date': '2024-01-02',
            'status': 'pending',
            'url': 'https://example.test/patent',
            'identifier': 'US123',
            'doi': None,
            'academic_matches': [],
        }], {'status': 'available', 'configured': True})
        academic_search = Mock(return_value=([{
            'title': 'Vision Crop Disease Detection',
            'abstract': 'Detect crop disease from leaf images',
            'source': 'OpenAlex',
            'url': 'https://example.test/paper',
            'doi': None,
            'year': 2024,
        }], {'openalex': None}))

        result = search_novelty_sources(self.project, academic_search=academic_search)

        self.assertIn('Agriculture', result['query'])
        self.assertIn('deep learning', result['query'])
        self.assertEqual(len(result['results']), 1)
        patent = result['results'][0]
        self.assertEqual(patent['result_type'], 'patent')
        self.assertEqual(patent['owner'], 'Example owner')
        self.assertEqual(patent['filing_date'], '2024-01-02')
        self.assertEqual(patent['status'], 'pending')
        self.assertEqual(patent['academic_matches'][0]['source'], 'OpenAlex')
        self.assertGreater(patent['similarity_score'], 0)
        self.assertIn('lexical term coverage', patent['similarity_explanation'])
        self.assertEqual(result['counts']['deduplicated_academic_matches'], 1)
        self.assertEqual(result['label'], 'Novelty-search aid')

    @patch('services.novelty_search.requests.get')
    def test_configured_provider_uses_query_and_bearer_auth(self, get):
        response = Mock()
        response.status_code = 200
        response.json.return_value = {'results': [{
            'patent_title': 'Example patent',
            'assignee': 'Example owner',
            'application_date': '2023-02-01',
            'publication_number': 'US-1',
        }]}
        get.return_value = response
        with patch('services.novelty_search.Config.PATENT_PROVIDER_URL', 'https://provider.test/search'), \
                patch('services.novelty_search.Config.PATENT_PROVIDER_NAME', 'Example'), \
                patch('services.novelty_search.Config.PATENT_PROVIDER_API_KEY', 'test-key'):
            from services.novelty_search import _provider_search
            records, status = _provider_search('crop disease', 10)

        self.assertEqual(status['status'], 'available')
        self.assertEqual(records[0]['title'], 'Example patent')
        self.assertEqual(records[0]['owner'], 'Example owner')
        self.assertEqual(records[0]['filing_date'], '2023-02-01')
        self.assertEqual(get.call_args.kwargs['params'], {'q': 'crop disease', 'limit': 10})
        self.assertEqual(get.call_args.kwargs['headers']['Authorization'], 'Bearer test-key')

    @patch('services.novelty_search.requests.get')
    def test_provider_rate_limits_are_reported_with_retry_after(self, get):
        response = Mock()
        response.status_code = 429
        response.headers = {'Retry-After': '30'}
        get.return_value = response
        with patch('services.novelty_search.Config.PATENT_PROVIDER_URL', 'https://provider.test/search'):
            from services.novelty_search import _provider_search
            records, status = _provider_search('crop disease', 10)

        self.assertEqual(records, [])
        self.assertEqual(status['status'], 'rate_limited')
        self.assertEqual(status['retry_after'], '30')

    @patch('app.search_novelty_sources')
    def test_novelty_api_validates_and_forwards_project_fields(self, search):
        search.return_value = {'label': 'Novelty-search aid', 'results': []}
        client = app.app.test_client()

        response = client.post('/api/novelty/search', json=self.project)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()['data']['label'], 'Novelty-search aid')
        search.assert_called_once_with(self.project)

        invalid = client.post('/api/novelty/search', json={
            'title': 'Project',
            'description': 'Description',
            'technologies': 'not a list',
        })
        self.assertEqual(invalid.status_code, 400)
        self.assertEqual(invalid.get_json()['error']['code'], 'validation_error')
        search.assert_called_once()


if __name__ == '__main__':
    unittest.main()
