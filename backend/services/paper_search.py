import requests


S2 = 'https://api.semanticscholar.org/graph/v1/paper/search'
OA = 'https://api.openalex.org/works'


def _integer(value):
    return value if type(value) is int and value >= 0 else None


def _unique(values):
    return list(dict.fromkeys(value for value in values if value))


def _doi_key(value):
    doi = (value or '').casefold().strip()
    for prefix in ('https://doi.org/', 'http://doi.org/', 'doi:'):
        if doi.startswith(prefix):
            doi = doi[len(prefix):]
    return doi.rstrip('/')


def _merge_records(records):
    unique = []
    by_key = {}
    for paper in records:
        key = _doi_key(paper.get('doi')) or (paper.get('title') or '').casefold().strip()
        if not key:
            continue
        existing = by_key.get(key)
        if existing is None:
            paper['providers'] = [paper['source']]
            paper['citation_counts_by_provider'] = {}
            if paper.get('citation_count') is not None:
                paper['citation_counts_by_provider'][paper['source']] = paper['citation_count']
            unique.append(paper)
            by_key[key] = paper
            continue

        existing['providers'] = _unique(existing['providers'] + [paper['source']])
        existing['provider_ids'].update(paper['provider_ids'])
        existing['reference_ids'] = _unique(
            existing['reference_ids'] + paper['reference_ids']
        )
        existing['author_ids'] = _unique(existing['author_ids'] + paper['author_ids'])
        existing['authors'] = _unique(existing['authors'] + paper['authors'])
        author_records = existing['author_records'] + paper['author_records']
        existing['author_records'] = list({
            (author.get('id') or author.get('name', '').casefold()): author
            for author in author_records
        }.values())
        existing['keywords'] = _unique(existing['keywords'] + paper['keywords'])
        if paper.get('reference_count') is not None:
            if existing.get('reference_count') is None:
                existing['reference_count'] = paper['reference_count']
            else:
                existing['reference_count'] = max(
                    existing['reference_count'], paper['reference_count']
                )
        if paper.get('citation_count') is not None:
            existing['citation_counts_by_provider'][paper['source']] = paper['citation_count']
            existing['citation_count'] = max(
                existing.get('citation_count') or 0,
                paper['citation_count'],
            )
    return unique


def search_papers(query, limit=15):
    limit = min(max(int(limit), 1), 100)
    records = []
    errors = {}
    try:
        response = requests.get(
            S2,
            params={
                'query': query,
                'limit': limit,
                'fields': (
                    'paperId,title,abstract,authors,year,url,externalIds,fieldsOfStudy,'
                    'citationCount,referenceCount'
                ),
            },
            timeout=18,
        )
        if response.status_code == 429:
            raise RuntimeError('Semantic Scholar rate limit reached')
        response.raise_for_status()
        for paper in response.json().get('data', []):
            authors = paper.get('authors') or []
            author_records = [
                {'name': author.get('name'), 'id': author.get('authorId')}
                for author in authors if author.get('name')
            ]
            paper_id = paper.get('paperId')
            citation_count = _integer(paper.get('citationCount'))
            records.append({
                'title': paper.get('title'),
                'abstract': paper.get('abstract'),
                'authors': [author.get('name') for author in authors if author.get('name')],
                'author_records': author_records,
                'author_ids': [author.get('authorId') for author in authors if author.get('authorId')],
                'year': paper.get('year'),
                'url': paper.get('url'),
                'doi': (paper.get('externalIds') or {}).get('DOI'),
                'keywords': paper.get('fieldsOfStudy') or [],
                'source': 'Semantic Scholar',
                'provider_ids': {'Semantic Scholar': paper_id} if paper_id else {},
                'reference_ids': [],
                'citation_count': citation_count,
                'reference_count': _integer(paper.get('referenceCount')),
            })
    except Exception as error:
        errors['semantic_scholar'] = str(error)
    else:
        errors['semantic_scholar'] = None

    try:
        response = requests.get(
            OA,
            params={
                'search': query,
                'per-page': limit,
                'select': (
                    'id,doi,title,publication_year,authorships,abstract_inverted_index,'
                    'primary_location,cited_by_count,referenced_works,keywords'
                ),
            },
            timeout=18,
        )
        response.raise_for_status()
        for paper in response.json().get('results', []):
            inverted_abstract = paper.get('abstract_inverted_index') or {}
            words = [''] * (max((max(positions) for positions in inverted_abstract.values()), default=-1) + 1)
            for word, positions in inverted_abstract.items():
                for position in positions:
                    words[position] = word
            location = paper.get('primary_location') or {}
            authorships = paper.get('authorships') or []
            author_records = [authorship.get('author') or {} for authorship in authorships]
            keywords = [
                keyword.get('display_name')
                for keyword in paper.get('keywords', [])
                if isinstance(keyword, dict) and keyword.get('display_name')
            ]
            paper_id = paper.get('id')
            citation_count = _integer(paper.get('cited_by_count'))
            records.append({
                'title': paper.get('title'),
                'abstract': ' '.join(words) if words else None,
                'authors': [author.get('display_name') for author in author_records if author.get('display_name')],
                'author_records': [
                    {'name': author.get('display_name'), 'id': author.get('id')}
                    for author in author_records if author.get('display_name')
                ],
                'author_ids': [author.get('id') for author in author_records if author.get('id')],
                'year': paper.get('publication_year'),
                'url': location.get('landing_page_url') or paper.get('doi'),
                'doi': paper.get('doi'),
                'keywords': keywords,
                'source': 'OpenAlex',
                'provider_ids': {'OpenAlex': paper_id} if paper_id else {},
                'reference_ids': paper.get('referenced_works') or [],
                'citation_count': citation_count,
                'reference_count': len(paper.get('referenced_works') or []),
            })
    except Exception as error:
        errors['openalex'] = str(error)
    else:
        errors['openalex'] = None

    return _merge_records(records), errors
