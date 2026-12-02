import unittest
from unittest.mock import patch

import app
from services.research_trends import build_research_trends


class ResearchTrendTests(unittest.TestCase):
    def test_builds_publication_keyword_citation_and_author_networks(self):
        papers = [
            {
                'title': 'Foundational vision transformer',
                'abstract': 'A transformer approach for crop classification.',
                'year': 2018,
                'citation_count': 100,
                'citation_counts_by_provider': {'OpenAlex': 100},
                'reference_count': 4,
                'reference_ids': ['oa:later'],
                'provider_ids': {'OpenAlex': 'oa:foundation'},
                'keywords': ['Computer Vision'],
                'authors': ['Alice', 'Bob'],
                'author_ids': ['a1', 'b1'],
                'source': 'OpenAlex',
                'url': 'https://example.test/first',
            },
            {
                'title': 'Crop disease classification',
                'abstract': 'This paper uses a convolutional neural network.',
                'year': 2021,
                'citation_count': 20,
                'citation_counts_by_provider': {'OpenAlex': 20},
                'reference_count': 2,
                'reference_ids': [],
                'provider_ids': {'OpenAlex': 'oa:later'},
                'keywords': ['Agriculture'],
                'authors': ['Bob', 'Carol'],
                'author_ids': ['b1', 'c1'],
                'source': 'OpenAlex',
                'url': 'https://example.test/second',
            },
        ]

        result = build_research_trends('crop disease', papers, {'openalex': None})

        self.assertEqual(result['publication_counts_by_year'], [
            {'year': 2018, 'count': 1},
            {'year': 2021, 'count': 1},
        ])
        self.assertTrue(any(
            item['term'].casefold() == 'computer vision' and item['year'] == 2018
            for item in result['method_keyword_frequencies_by_year']
        ))
        self.assertTrue(any(
            item['term'].casefold() == 'convolutional neural network' and item['year'] == 2021
            for item in result['method_keyword_frequencies_by_year']
        ))
        self.assertEqual(result['most_cited_papers'][0]['title'], 'Foundational vision transformer')
        self.assertEqual(result['foundational_paper_candidates'][0]['year'], 2018)
        self.assertEqual(result['citation_network']['status'], 'available')
        self.assertEqual(len(result['citation_network']['edges']), 1)
        self.assertTrue(any(
            edge['shared_paper_count'] == 1
            for edge in result['author_collaboration']['edges']
        ))
        self.assertEqual(result['metadata_coverage']['citation_counts']['status'], 'available')

    def test_missing_citation_and_year_metadata_is_reported_as_unavailable(self):
        result = build_research_trends(
            'unknown topic',
            [{'title': 'Unindexed paper', 'authors': [], 'keywords': []}],
            {'semantic_scholar': 'rate limit', 'openalex': 'timeout'},
        )

        self.assertEqual(result['publication_counts_by_year'], [])
        self.assertEqual(result['most_cited_papers'], [])
        self.assertEqual(result['foundational_paper_candidates'], [])
        self.assertEqual(result['metadata_coverage']['citation_counts']['status'], 'unavailable')
        self.assertEqual(result['metadata_coverage']['publication_years']['status'], 'unavailable')
        self.assertEqual(result['citation_network']['status'], 'unavailable')
        self.assertEqual(result['provider_errors']['semantic_scholar'], 'rate limit')

    @patch('services.paper_search.requests.get')
    def test_paper_search_merges_citation_and_reference_metadata_across_providers(self, get):
        semantic_response = type('Response', (), {
            'status_code': 200,
            'raise_for_status': lambda self: None,
            'json': lambda self: {'data': [{
                'paperId': 's2-1',
                'title': 'Shared paper',
                'abstract': 'A study using a transformer.',
                'authors': [{'name': 'Ada', 'authorId': 's2-a'}],
                'year': 2020,
                'url': 'https://example.test/shared',
                'externalIds': {'DOI': '10.1234/shared'},
                'fieldsOfStudy': ['Computer Science'],
                'citationCount': 40,
                'referenceCount': 12,
            }]},
        })()
        openalex_response = type('Response', (), {
            'status_code': 200,
            'raise_for_status': lambda self: None,
            'json': lambda self: {'results': [{
                'id': 'https://openalex.org/W1',
                'doi': 'https://doi.org/10.1234/shared',
                'title': 'Shared paper',
                'publication_year': 2020,
                'authorships': [{
                    'author': {'id': 'https://openalex.org/A1', 'display_name': 'Ada'},
                }],
                'abstract_inverted_index': {'A': [0], 'study': [1]},
                'primary_location': {'landing_page_url': 'https://example.test/shared'},
                'cited_by_count': 55,
                'referenced_works': ['https://openalex.org/W2'],
                'keywords': [{'display_name': 'Computer Science'}],
            }]},
        })()
        get.side_effect = [semantic_response, openalex_response]

        from services.paper_search import search_papers
        papers, errors = search_papers('shared paper')

        self.assertEqual(len(papers), 1)
        self.assertEqual(papers[0]['citation_count'], 55)
        self.assertEqual(papers[0]['citation_counts_by_provider'], {
            'Semantic Scholar': 40,
            'OpenAlex': 55,
        })
        self.assertEqual(papers[0]['providers'], ['Semantic Scholar', 'OpenAlex'])
        self.assertIn('https://openalex.org/W2', papers[0]['reference_ids'])
        self.assertEqual(errors, {'semantic_scholar': None, 'openalex': None})

    @patch('services.paper_search.search_papers')
    def test_trend_api_validates_query_and_returns_partial_provider_data(self, search):
        search.return_value = ([], {
            'semantic_scholar': 'rate limit',
            'openalex': None,
        })
        client = app.app.test_client()

        invalid = client.get('/api/research/trends')
        self.assertEqual(invalid.status_code, 400)

        response = client.get('/api/research/trends?q=vision')
        self.assertEqual(response.status_code, 200)
        data = response.get_json()['data']
        self.assertEqual(data['label'], 'Research trend and citation analysis')
        self.assertEqual(data['provider_errors']['semantic_scholar'], 'rate limit')
        search.assert_called_once_with('vision', limit=50)


if __name__ == '__main__':
    unittest.main()
