from collections import Counter, defaultdict
from itertools import combinations
import re
import statistics


_METHOD_TERMS = (
    'convolutional neural network', 'vision transformer', 'graph neural network',
    'recurrent neural network', 'support vector machine', 'random forest',
    'reinforcement learning', 'federated learning', 'transfer learning',
    'linear regression', 'logistic regression', 'naive bayes', 'deep learning',
    'machine learning', 'diffusion model', 'ensemble learning', 'decision tree',
    'transformer', 'cnn', 'svm', 'lstm', 'gru', 'bert', 'gpt', 'yolo', 'u-net',
    'unet', 'xgboost', 'k-means', 'gnn',
)
_TERM_PATTERN = re.compile(r'(?<!\w)(' + '|'.join(
    re.escape(term) for term in sorted(_METHOD_TERMS, key=len, reverse=True)
) + r')(?!\w)', re.IGNORECASE)
_NORMALIZE = re.compile(r'[^a-z0-9]+')
_MAX_AUTHORS_PER_PAPER = 30


def _year(value):
    return value if type(value) is int and 1000 <= value <= 2200 else None


def _count(value):
    return value if type(value) is int and value >= 0 else None


def _display_keywords(values):
    labels = []
    for value in values or []:
        if isinstance(value, str):
            label = value.strip()
        elif isinstance(value, dict):
            label = (value.get('display_name') or value.get('name') or '').strip()
        else:
            label = ''
        if label:
            labels.append(label)
    return list(dict.fromkeys(labels))


def _paper_key(paper, index):
    doi = (paper.get('doi') or '').casefold().strip()
    if doi:
        return f'doi:{doi}'
    provider_ids = paper.get('provider_ids')
    if isinstance(provider_ids, dict) and provider_ids:
        provider, identifier = next(iter(provider_ids.items()))
        return f'{provider.casefold()}:{identifier}'
    title = _NORMALIZE.sub(' ', (paper.get('title') or '').casefold()).strip()
    return f'title:{title}' if title else f'paper:{index + 1}'


def _terms_for_paper(paper):
    terms = {}
    for keyword in _display_keywords(paper.get('keywords')):
        normalized = keyword.casefold()
        terms[(normalized, 'keyword')] = keyword
    text = f"{paper.get('title') or ''} {paper.get('abstract') or ''}"
    for match in _TERM_PATTERN.finditer(text):
        label = match.group(0)
        terms[(label.casefold(), 'method')] = label
    return terms


def _paper_records(papers):
    records = []
    for index, paper in enumerate(papers):
        if not isinstance(paper, dict):
            continue
        records.append({
            'node_id': _paper_key(paper, index),
            'paper': paper,
            'year': _year(paper.get('year')),
            'citation_count': _count(paper.get('citation_count')),
            'reference_count': _count(paper.get('reference_count')),
        })
    return records


def _citation_network(records):
    nodes = []
    provider_id_map = {}
    for record in records:
        paper = record['paper']
        nodes.append({
            'id': record['node_id'],
            'title': paper.get('title'),
            'year': record['year'],
            'citation_count': record['citation_count'],
            'source': paper.get('source'),
            'url': paper.get('url'),
        })
        for identifier in (paper.get('provider_ids') or {}).values():
            if identifier:
                provider_id_map[str(identifier)] = record['node_id']

    edges = {}
    for record in records:
        paper = record['paper']
        for reference_id in paper.get('reference_ids') or []:
            target_id = provider_id_map.get(str(reference_id))
            if target_id and target_id != record['node_id']:
                edge_key = (record['node_id'], target_id)
                edges[edge_key] = {
                    'source': record['node_id'],
                    'target': target_id,
                    'relationship': 'cites',
                }

    available_references = sum(bool(record['paper'].get('reference_ids')) for record in records)
    return {
        'nodes': nodes,
        'edges': list(edges.values()),
        'status': (
            'available' if edges else
            'partial' if available_references else
            'unavailable'
        ),
        'papers_with_reference_data': available_references,
        'explanation': (
            'Edges are included only when a returned paper references another paper in this result set. '
            'An empty edge list does not mean the papers are unrelated.'
        ),
    }


def _author_collaboration(records):
    authors = {}
    collaborations = {}
    for record in records:
        paper = record['paper']
        names = paper.get('authors') or []
        identifiers = paper.get('author_ids') or []
        author_records = paper.get('author_records') or []
        if author_records:
            contributors = [
                (str(author.get('id') or '').strip(), str(author.get('name') or '').strip())
                for author in author_records if isinstance(author, dict)
            ]
        else:
            contributors = [
                (
                    str(identifiers[index]).strip() if index < len(identifiers) and identifiers[index] else '',
                    str(name).strip(),
                )
                for index, name in enumerate(names)
            ]
        unique_contributors = {}
        for identifier, name in contributors[:_MAX_AUTHORS_PER_PAPER]:
            if not name:
                continue
            author_id = identifier or f'name:{_NORMALIZE.sub(" ", name.casefold()).strip()}'
            unique_contributors[author_id] = name
            node = authors.setdefault(author_id, {
                'id': author_id,
                'name': name,
                'paper_ids': [],
            })
            if record['node_id'] not in node['paper_ids']:
                node['paper_ids'].append(record['node_id'])

        for left, right in combinations(sorted(unique_contributors), 2):
            key = (left, right)
            edge = collaborations.setdefault(key, {
                'source': left,
                'target': right,
                'shared_paper_ids': [],
            })
            if record['node_id'] not in edge['shared_paper_ids']:
                edge['shared_paper_ids'].append(record['node_id'])

    nodes = list(authors.values())
    edges = [
        {
            'source': edge['source'],
            'target': edge['target'],
            'shared_paper_count': len(edge['shared_paper_ids']),
            'shared_paper_ids': edge['shared_paper_ids'],
        }
        for edge in collaborations.values()
    ]
    return {
        'nodes': nodes,
        'edges': edges,
        'status': 'available' if edges else 'partial' if nodes else 'unavailable',
        'explanation': 'Author links reflect co-authorship recorded in the returned provider records.',
    }


def _foundational_candidates(records):
    eligible = [
        record for record in records
        if record['year'] is not None and record['citation_count'] is not None
    ]
    if not eligible:
        return [], 'unavailable'
    years = sorted(record['year'] for record in eligible)
    citation_counts = sorted(record['citation_count'] for record in eligible)
    median_year = statistics.median(years)
    upper_quartile_index = max(0, (3 * len(citation_counts) + 3) // 4 - 1)
    citation_threshold = citation_counts[upper_quartile_index]
    candidates = [
        record for record in eligible
        if record['year'] <= median_year and
        record['citation_count'] >= citation_threshold and
        record['citation_count'] > 0
    ]
    candidates.sort(key=lambda record: (-record['citation_count'], record['year']))
    return [{
        'id': record['node_id'],
        'title': record['paper'].get('title'),
        'year': record['year'],
        'citation_count': record['citation_count'],
        'source': record['paper'].get('source'),
        'url': record['paper'].get('url'),
        'basis': (
            'Candidate based on high citation count relative to this result set and publication '
            'year at or before its median; verify historically before treating as foundational.'
        ),
    } for record in candidates[:10]], 'heuristic' if candidates else 'partial'


def build_research_trends(query, papers, provider_errors):
    records = _paper_records(papers)
    year_counts = Counter(
        record['year'] for record in records if record['year'] is not None
    )
    term_papers = defaultdict(set)
    term_labels = {}
    for record in records:
        if record['year'] is None:
            continue
        for (normalized, category), label in _terms_for_paper(record['paper']).items():
            key = (record['year'], normalized, category)
            term_papers[key].add(record['node_id'])
            term_labels[key] = label

    term_frequencies = [
        {
            'year': year,
            'term': term_labels[key],
            'category': category,
            'count': len(paper_ids),
            'paper_ids': sorted(paper_ids),
        }
        for key, paper_ids in term_papers.items()
        for year, _normalized, category in [key]
    ]
    term_frequencies.sort(key=lambda item: (item['year'], item['category'], item['term'].casefold()))

    citation_records = [record for record in records if record['citation_count'] is not None]
    most_cited = sorted(
        citation_records,
        key=lambda record: (-record['citation_count'], record['year'] or 9999),
    )[:10]
    candidates, foundational_status = _foundational_candidates(records)
    citation_network = _citation_network(records)
    collaboration = _author_collaboration(records)
    years_available = sum(record['year'] is not None for record in records)
    keywords_available = sum(bool(_terms_for_paper(record['paper'])) for record in records)
    citations_available = len(citation_records)
    reference_metadata_available = sum(
        record['reference_count'] is not None or bool(record['paper'].get('reference_ids'))
        for record in records
    )

    return {
        'label': 'Research trend and citation analysis',
        'query': query,
        'publication_counts_by_year': [
            {'year': year, 'count': year_counts[year]}
            for year in sorted(year_counts)
        ],
        'method_keyword_frequencies_by_year': term_frequencies,
        'most_cited_papers': [{
            'id': record['node_id'],
            'title': record['paper'].get('title'),
            'year': record['year'],
            'citation_count': record['citation_count'],
            'citation_counts_by_provider': record['paper'].get('citation_counts_by_provider') or {},
            'source': record['paper'].get('source'),
            'url': record['paper'].get('url'),
        } for record in most_cited],
        'foundational_paper_candidates': candidates,
        'foundational_candidate_status': foundational_status,
        'author_collaboration': collaboration,
        'citation_network': citation_network,
        'provider_errors': provider_errors or {},
        'metadata_coverage': {
            'papers_returned': len(records),
            'publication_years': {
                'available': years_available,
                'status': 'available' if years_available == len(records) and records else (
                    'partial' if years_available else 'unavailable'
                ),
            },
            'citation_counts': {
                'available': citations_available,
                'status': 'available' if citations_available == len(records) and records else (
                    'partial' if citations_available else 'unavailable'
                ),
            },
            'keywords_or_methods': {
                'available': keywords_available,
                'status': 'available' if keywords_available == len(records) and records else (
                    'partial' if keywords_available else 'unavailable'
                ),
            },
            'reference_metadata': {
                'available': reference_metadata_available,
                'status': 'available' if reference_metadata_available == len(records) and records else (
                    'partial' if reference_metadata_available else 'unavailable'
                ),
            },
            'authors': {
                'available': len(collaboration['nodes']),
                'status': collaboration['status'],
            },
        },
        'limitations': [
            'Results describe only papers returned by the configured academic providers for this query.',
            'Citation counts and keyword coverage vary by provider and may be incomplete or not comparable.',
            'Citation-network edges are restricted to references between papers in this result set.',
            'Foundational-paper candidates are heuristic signals, not authoritative historical classifications.',
        ],
        'accuracy_notice': (
            'Trend and network coverage depends on provider metadata completeness; inspect metadata_coverage '
            'and provider_errors before drawing conclusions.'
        ),
    }
