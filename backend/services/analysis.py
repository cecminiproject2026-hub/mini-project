import hashlib
import re

from services.embedding_service import embeddings, cosine
from services.paper_search import search_papers
from services.paper_review import extract_paper_review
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


def prepare_research_gaps(gaps):
    if not isinstance(gaps, list):
        return []
    for gap in gaps:
        if not isinstance(gap, dict):
            continue
        title = gap.get('title')
        title = title.strip() if isinstance(title, str) and title.strip() else 'Potential Research Gap'
        description = gap.get('description')
        description = description.strip() if isinstance(description, str) else ''
        gap['title'] = title
        gap['description'] = description
        if not isinstance(gap.get('gap_id'), str) or not re.fullmatch(
            r'gap-[a-f0-9]{24}', gap['gap_id']
        ):
            gap['gap_id'] = 'gap-' + hashlib.sha256(
                (title + '\n' + description).encode('utf-8')
            ).hexdigest()[:24]
        score = gap.get('confidence_score')
        if isinstance(score, bool) or not isinstance(score, (int, float)) or not 0 <= score <= 1:
            score = 0.3
            gap['confidence_score'] = score
        gap['confidence_level'] = (
            'low' if score < 0.4 else 'medium' if score < 0.6 else 'high'
        )
        for field in ('supporting_evidence_ids', 'contradicting_evidence_ids'):
            values = gap.get(field)
            gap[field] = [
                value for value in values
                if type(value) is int and value > 0
            ] if isinstance(values, list) else []
        gap.setdefault('excluded_evidence_ids', [])
        if gap['supporting_evidence_ids'] and gap['contradicting_evidence_ids']:
            gap['evidence_status'] = 'mixed'
        elif gap['contradicting_evidence_ids']:
            gap['evidence_status'] = 'contradictory'
        elif gap['supporting_evidence_ids']:
            gap['evidence_status'] = 'supporting'
        else:
            gap['evidence_status'] = 'absent'
        alternatives = gap.get('alternative_interpretations')
        if not isinstance(alternatives, list) or not alternatives:
            gap['alternative_interpretations'] = [
                'The apparent gap may reflect information missing from abstracts rather than absence of work in full papers.',
                'Related work may address the same problem using different terminology or in a neighboring research domain.',
            ]
        else:
            gap['alternative_interpretations'] = [
                item for item in alternatives if isinstance(item, str) and item.strip()
            ]
        gap['hypothesis_only'] = True
        gap['label'] = 'Hypothesis only'
        gap.setdefault(
            'confidence_methodology',
            'No independently reviewed evidence was assigned. Confidence is a heuristic starting score, not a probability.',
        )
    return gaps


def _comparison_field(fields, name, existing_value=None):
    extracted = fields[name]
    value = existing_value or extracted['value'] or 'Information unavailable'
    return value, {
        'status': extracted['status'] if not existing_value else 'Explicit',
        'confidence': extracted['confidence'] if not existing_value else 0.9,
        'source_location': extracted['source_location'],
    }


def _comparison_row(paper):
    extracted = extract_paper_review([{
        'section': 'Abstract',
        'text': paper.get('abstract') or '',
    }])['fields']
    methodology, methodology_evidence = _comparison_field(
        extracted, 'proposed_method', paper.get('methodology')
    )
    dataset, dataset_evidence = _comparison_field(extracted, 'dataset', paper.get('dataset'))
    metric, metric_evidence = _comparison_field(extracted, 'evaluation_metrics')
    result, result_evidence = _comparison_field(extracted, 'main_results')
    limitation, limitation_evidence = _comparison_field(
        extracted, 'limitations', paper.get('limitations')
    )
    return {
        'title': paper.get('title'),
        'year': paper.get('year'),
        'source': paper.get('source') or 'Unavailable',
        'url': paper.get('url'),
        'doi': paper.get('doi'),
        'methodology': methodology,
        'dataset': dataset,
        'metric': metric,
        'result': result,
        'limitations': limitation,
        'field_evidence': {
            'methodology': methodology_evidence,
            'dataset': dataset_evidence,
            'metric': metric_evidence,
            'result': result_evidence,
            'limitations': limitation_evidence,
        },
    }


def apply_research_gap_evidence(gaps, assignments, evidence_records):
    """Attach only accepted, verified evidence explicitly mapped to each gap."""
    for gap in gaps:
        supporting = []
        contradicting = []
        excluded = []
        for assignment in assignments:
            evidence_id = assignment['evidence_id']
            record = evidence_records.get(evidence_id)
            if (
                record is None or
                record.get('review_decision') != 'accepted' or
                record.get('verification_status') != 'verified'
            ):
                excluded.append(evidence_id)
                continue
            target = supporting if assignment['stance'] == 'supports' else contradicting
            target.append(evidence_id)

        support_sources = {
            evidence_records[evidence_id].get('source_id')
            for evidence_id in supporting
            if evidence_records[evidence_id].get('source_id') is not None
        }
        contradict_sources = {
            evidence_records[evidence_id].get('source_id')
            for evidence_id in contradicting
            if evidence_records[evidence_id].get('source_id') is not None
        }
        score = 0.3 + min(0.1 * len(support_sources), 0.25) - min(
            0.15 * len(contradict_sources), 0.3
        )
        score = round(max(0.05, min(0.65, score)), 2)
        if score < 0.4:
            level = 'low'
        elif score < 0.6:
            level = 'medium'
        else:
            level = 'high'

        if supporting and contradicting:
            evidence_status = 'mixed'
        elif contradicting:
            evidence_status = 'contradictory'
        elif supporting:
            evidence_status = 'supporting'
        else:
            evidence_status = 'absent'

        gap.update({
            'supporting_evidence_ids': supporting,
            'contradicting_evidence_ids': contradicting,
            'excluded_evidence_ids': excluded,
            'evidence_status': evidence_status,
            'confidence_score': score,
            'confidence_level': level,
            'confidence_methodology': (
                'Heuristic starting score 0.30; +0.10 per distinct accepted, verified supporting source '
                'and -0.15 per distinct accepted, verified contradictory source, bounded to 0.05-0.65. '
                'Evidence stance is explicitly assigned by the caller. This is not a probability.'
            ),
        })
    return gaps


def analyze(data):
    query = data['title'] + ' ' + data['description'] + ' ' + data.get('domain', '')
    papers, errors = search_papers(query)
    docs = [(paper.get('title') or '') + ' ' + (paper.get('abstract') or '') for paper in papers]
    vectors = embeddings([query] + docs)
    ranked = []
    for paper, vector in zip(papers, vectors[1:]):
        paper['similarity_score'] = round(max(0, min(1, cosine(vectors[0], vector))) * 100, 1)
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
        gap_title = 'Potential Research Gap'
        gap_description = (
            'Investigate whether the proposed system can improve robustness, resource efficiency, '
            'and evaluation across realistic conditions. This is a hypothesis to validate against '
            'the cited papers, not a confirmed novelty claim.'
        )
        gaps = [{
            'title': 'Potential Research Gap',
            'description': gap_description,
            'basis': 'AI-assisted synthesis of the project description and retrieved abstracts.',
            'source_papers': ranked[:6],
        }]
    gaps = prepare_research_gaps(gaps)

    innovations = generate_recommendations(limitation_signals, gaps)
    evaluation = calculate_evaluation({}, {})
    comparison = [_comparison_row(paper) for paper in ranked[:6]]
    return {
        'papers': ranked,
        'similarity_results': [
            {'title': paper['title'], 'score': paper['similarity_score'], 'url': paper.get('url')}
            for paper in ranked
        ],
        'comparison': comparison,
        'limitations': limitation_signals,
        'research_gaps': gaps,
        'innovations': innovations,
        **evaluation,
        'api_status': errors,
        'notice': 'Similarity is semantic similarity, not novelty. Analyses are AI-assisted prototypes.',
    }
