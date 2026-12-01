from services.embedding_service import embeddings, cosine
from services.paper_search import search_papers
from services.evaluation import calculate_evaluation
from services.recommendations import generate_recommendations


_LIMITATION_PHRASES = (
    ('small dataset', 'dataset size'),
    ('limited dataset', 'dataset diversity or size'),
    ('computational cost', 'computational cost'),
    ('low-light', 'lighting robustness'),
    ('real-world', 'real-world validation'),
    ('limited sample', 'sample size'),
    ('future work', 'unaddressed future work'),
)


def _paper_reference(paper):
    return {
        'title': paper.get('title'),
        'authors': paper.get('authors') or [],
        'year': paper.get('year'),
        'doi': paper.get('doi'),
        'url': paper.get('url'),
        'source': paper.get('source'),
    }


def analyze(data):
    query = data['title'] + ' ' + data['description'] + ' ' + data.get('domain', '')
    papers, errors = search_papers(query)
    docs = [(paper.get('title') or '') + ' ' + (paper.get('abstract') or '') for paper in papers]
    vectors = embeddings([query] + docs)
    ranked = []
    for paper, vector in zip(papers, vectors[1:]):
        paper['similarity_score'] = round(max(0, min(1, cosine(vectors[0], vector))) * 100, 1)
        paper['methodology'] = None
        paper['dataset'] = None
        paper['limitations'] = None
        ranked.append(paper)
    ranked.sort(key=lambda paper: paper['similarity_score'], reverse=True)

    limitation_signals = []
    for paper in ranked:
        abstract = (paper.get('abstract') or '').casefold()
        for phrase, theme in _LIMITATION_PHRASES:
            if phrase in abstract:
                limitation_signals.append({
                    'theme': theme,
                    'type': 'AI-identified possible limitation',
                    'matched_phrase': phrase,
                    'source_paper': _paper_reference(paper),
                    'confidence': round(min(0.65, 0.3 + 0.0035 * paper['similarity_score']), 3),
                    'evidence': 'Phrase detected in the cited abstract; verify it in the full text.',
                })

    gaps = []
    if ranked:
        gaps = [{
            'title': 'Potential Research Gap',
            'description': (
                'Investigate whether the proposed system can improve robustness, resource efficiency, '
                'and evaluation across realistic conditions. This is a hypothesis to validate against '
                'the cited papers, not a confirmed novelty claim.'
            ),
            'basis': 'AI-assisted synthesis of the project description and retrieved abstracts.',
            'source_papers': ranked[:6],
        }]

    innovations = generate_recommendations(limitation_signals, gaps)
    evaluation = calculate_evaluation({}, {})
    return {
        'papers': ranked,
        'similarity_results': [
            {'title': paper['title'], 'score': paper['similarity_score'], 'url': paper.get('url')}
            for paper in ranked
        ],
        'comparison': [
            {key: paper.get(key) or 'Information unavailable' for key in
             ['title', 'year', 'source', 'methodology', 'dataset', 'limitations', 'url']}
            for paper in ranked[:6]
        ],
        'limitations': limitation_signals,
        'research_gaps': gaps,
        'innovations': innovations,
        **evaluation,
        'api_status': errors,
        'notice': 'Similarity is semantic similarity, not novelty. Analyses are AI-assisted prototypes.',
    }
