import re
from difflib import SequenceMatcher

import requests

from config import Config
from services.paper_search import search_papers


_WORD_PATTERN = re.compile(r'[a-z0-9]{3,}')
_TOKEN_STOPWORDS = {
    'about', 'across', 'after', 'against', 'among', 'based', 'being', 'between',
    'could', 'from', 'have', 'into', 'more', 'over', 'should', 'their', 'there',
    'these', 'they', 'this', 'those', 'through', 'using', 'with', 'would',
}
_LIMITATIONS = [
    'Patent coverage and record freshness depend on the configured provider and its jurisdictions.',
    'Provider title, owner, filing-date, status, and URL fields may be missing or use provider-specific definitions.',
    'Text similarity is a retrieval aid, not a legal novelty, patentability, infringement, or freedom-to-operate opinion.',
]


def build_search_query(project):
    technologies = project.get('technologies') or []
    parts = [
        project['title'],
        project['description'],
        project.get('domain') or '',
        ' '.join(technologies),
    ]
    return ' '.join(part.strip() for part in parts if part and part.strip())


def _tokens(text):
    return {
        token for token in _WORD_PATTERN.findall((text or '').casefold())
        if token not in _TOKEN_STOPWORDS
    }


def _rank_result(query_tokens, item):
    document_tokens = _tokens(f"{item.get('title') or ''} {item.get('abstract') or ''}")
    matched_terms = sorted(query_tokens & document_tokens)
    score = len(matched_terms) / len(query_tokens) if query_tokens else 0
    item['similarity_score'] = round(score * 100, 1)
    item['matched_terms'] = matched_terms
    if matched_terms:
        item['similarity_explanation'] = (
            f"{item['similarity_score']}% of distinct query terms appear in the title or abstract "
            f"({', '.join(matched_terms[:12])}). This is lexical term coverage, not semantic or legal analysis."
        )
    else:
        item['similarity_explanation'] = (
            'No distinct query terms matched the title or abstract; this is lexical term coverage, '
            'not semantic or legal analysis.'
        )
    return item


def _patent_records(payload):
    if isinstance(payload, list):
        records = payload
    elif isinstance(payload, dict):
        records = payload.get('results', payload.get('patents', payload.get('data')))
    else:
        records = None
    if not isinstance(records, list) or any(not isinstance(record, dict) for record in records):
        raise ValueError('Provider response must contain a list of patent objects in results, patents, or data')
    return records


def _first(record, *keys):
    for key in keys:
        value = record.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _normalize_patent(record, provider):
    return {
        'result_type': 'patent',
        'source': provider,
        'title': _first(record, 'title', 'patent_title', 'invention_title'),
        'abstract': _first(record, 'abstract', 'abstract_text', 'description'),
        'owner': _first(record, 'owner', 'assignee', 'assignee_name', 'applicant'),
        'filing_date': _first(record, 'filing_date', 'application_date', 'filed_on'),
        'status': _first(record, 'status', 'patent_status', 'grant_status'),
        'url': _first(record, 'url', 'publication_url', 'patent_url'),
        'identifier': _first(record, 'identifier', 'publication_number', 'patent_number'),
        'doi': _first(record, 'doi'),
        'academic_matches': [],
    }


def _normalize_academic(paper):
    return {
        'result_type': 'academic',
        'source': paper.get('source') or 'Academic search',
        'title': paper.get('title'),
        'abstract': paper.get('abstract'),
        'owner': None,
        'filing_date': None,
        'status': None,
        'url': paper.get('url'),
        'identifier': None,
        'doi': paper.get('doi'),
        'year': paper.get('year'),
        'academic_matches': [],
    }


def _normalized_title(value):
    return ' '.join(_WORD_PATTERN.findall((value or '').casefold()))


def _same_work(patent, paper):
    patent_doi = (patent.get('doi') or '').casefold().strip()
    paper_doi = (paper.get('doi') or '').casefold().strip()
    if patent_doi and patent_doi == paper_doi:
        return True
    patent_title = _normalized_title(patent.get('title'))
    paper_title = _normalized_title(paper.get('title'))
    return bool(
        patent_title and paper_title and
        SequenceMatcher(None, patent_title, paper_title).ratio() >= 0.92
    )


def _provider_search(query, limit):
    endpoint = (Config.PATENT_PROVIDER_URL or '').strip()
    provider = (Config.PATENT_PROVIDER_NAME or '').strip() or 'Configured patent provider'
    if not endpoint:
        return [], {
            'provider': provider,
            'status': 'not_configured',
            'configured': False,
            'error': None,
            'retry_after': None,
        }

    headers = {'Accept': 'application/json'}
    api_key = (Config.PATENT_PROVIDER_API_KEY or '').strip()
    if api_key:
        headers['Authorization'] = f'Bearer {api_key}'
    try:
        response = requests.get(
            endpoint,
            params={'q': query, 'limit': limit},
            headers=headers,
            timeout=15,
        )
        if response.status_code == 429:
            return [], {
                'provider': provider,
                'status': 'rate_limited',
                'configured': True,
                'error': 'Patent provider rate limit reached',
                'retry_after': response.headers.get('Retry-After'),
            }
        response.raise_for_status()
        try:
            records = _patent_records(response.json())
        except (ValueError, requests.exceptions.JSONDecodeError):
            return [], {
                'provider': provider,
                'status': 'invalid_response',
                'configured': True,
                'error': 'Patent provider returned an unsupported JSON response',
                'retry_after': None,
            }
        return [_normalize_patent(record, provider) for record in records], {
            'provider': provider,
            'status': 'available',
            'configured': True,
            'error': None,
            'retry_after': None,
        }
    except requests.RequestException as error:
        status_code = getattr(getattr(error, 'response', None), 'status_code', None)
        rate_limited = status_code == 429
        return [], {
            'provider': provider,
            'status': 'rate_limited' if rate_limited else 'provider_error',
            'configured': True,
            'error': 'Patent provider rate limit reached' if rate_limited else str(error),
            'retry_after': (
                getattr(error.response, 'headers', {}).get('Retry-After')
                if rate_limited else None
            ),
        }


def search_patents(query, limit=15):
    return _provider_search(query, limit)


def search_novelty_sources(project, limit=15, academic_search=None):
    query = build_search_query(project)
    query_tokens = _tokens(query)
    patents, provider_status = search_patents(query, limit)

    academic_search = academic_search or search_papers
    papers, academic_status = academic_search(query, limit=limit)
    academic_results = [_normalize_academic(paper) for paper in papers]

    for patent in patents:
        matches = [paper for paper in academic_results if _same_work(patent, paper)]
        if matches:
            patent['academic_matches'] = [{
                'title': paper.get('title'),
                'source': paper.get('source'),
                'url': paper.get('url'),
                'doi': paper.get('doi'),
                'year': paper.get('year'),
            } for paper in matches]

    results = patents + [
        paper for paper in academic_results
        if not any(_same_work(patent, paper) for patent in patents)
    ]
    for result in results:
        _rank_result(query_tokens, result)
    results.sort(key=lambda result: result['similarity_score'], reverse=True)

    return {
        'label': 'Novelty-search aid',
        'query': query,
        'results': results,
        'counts': {
            'patents': len(patents),
            'academic': len(academic_results),
            'deduplicated_academic_matches': sum(
                len(patent['academic_matches']) for patent in patents
            ),
            'combined_results': len(results),
        },
        'provider_status': provider_status,
        'academic_status': academic_status,
        'limitations': _LIMITATIONS,
        'disclaimer': (
            'This novelty-search aid provides source discovery and lexical similarity ranking only. '
            'It does not determine legal novelty, patentability, infringement, or freedom to operate.'
        ),
    }
