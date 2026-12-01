import re

from services.claim_verification import citation_identity


_STATUS_ORDER = {
    'inferred': 0,
    'partially_verified': 1,
    'evidence_supported': 2,
}

_THEME_RECOMMENDATIONS = (
    {
        'matches': ('dataset', 'data coverage', 'sample size'),
        'problem': 'Dataset size, diversity, or coverage',
        'feature': 'Expand and document dataset coverage',
        'why': 'Evaluate performance on a larger, better-documented sample that represents the intended use conditions.',
        'difficulty': 'Medium',
        'resources': ['Relevant public datasets', 'Annotation and data-splitting tools', 'Dataset documentation template'],
    },
    {
        'matches': ('computational cost', 'latency', 'inference time', 'resource use'),
        'problem': 'Computational cost or inference latency',
        'feature': 'Profile and optimize runtime resources',
        'why': 'Measure latency and resource use on target hardware, then compare optimizations against an unchanged baseline.',
        'difficulty': 'Medium',
        'resources': ['Target hardware', 'Runtime profiler', 'Reproducible benchmark script'],
    },
    {
        'matches': ('lighting', 'low-light', 'illumination'),
        'problem': 'Robustness under varying lighting',
        'feature': 'Evaluate and improve variable-lighting robustness',
        'why': 'Test the system under controlled lighting changes and record which conditions cause failures.',
        'difficulty': 'Medium',
        'resources': ['Lighting-controlled test setup', 'Condition-labelled evaluation samples', 'Robustness metrics'],
    },
    {
        'matches': ('real-world', 'deployment', 'field validation', 'operating condition'),
        'problem': 'Limited validation in real operating conditions',
        'feature': 'Run a deployment-condition validation study',
        'why': 'Compare controlled-test results with observations from the intended operating environment.',
        'difficulty': 'High',
        'resources': ['Deployment access or a representative testbed', 'Field-test protocol', 'Safety and consent review where applicable'],
    },
    {
        'matches': ('privacy', 'personal data', 'sensitive data'),
        'problem': 'Privacy and data-handling constraints',
        'feature': 'Document and test privacy safeguards',
        'why': 'Specify what data is collected, where it is processed, and how retention and access are controlled.',
        'difficulty': 'Medium',
        'resources': ['Data-flow diagram', 'Privacy threat checklist', 'Retention and access policy'],
    },
    {
        'matches': ('bias', 'fairness', 'underrepresented'),
        'problem': 'Potential subgroup performance or representation gaps',
        'feature': 'Measure performance across relevant subgroups',
        'why': 'Report disaggregated results so aggregate performance does not hide subgroup failures.',
        'difficulty': 'Medium',
        'resources': ['Appropriately consented subgroup data', 'Disaggregated evaluation script', 'Bias review checklist'],
    },
)

_GENERIC_RECOMMENDATION = {
    'problem': 'Research gap requiring validation',
    'feature': 'Design a targeted study for the identified research gap',
    'difficulty': 'Medium',
    'resources': ['Cited source papers', 'Study protocol', 'Project-specific evaluation measures'],
}


def _normalize(value):
    return ' '.join(re.findall(r'[a-z0-9]+', (value or '').casefold()))


def _paper_reference(paper):
    if not isinstance(paper, dict) or not (paper.get('title') or '').strip():
        return None
    return {
        'title': paper['title'].strip(),
        'authors': paper.get('authors') or [],
        'year': paper.get('year'),
        'doi': paper.get('doi'),
        'url': paper.get('url'),
        'source_provider': paper.get('source') or paper.get('source_provider'),
    }


def _references(values):
    unique = []
    seen = set()
    for value in values or []:
        reference = _paper_reference(value)
        if reference is None:
            continue
        key = citation_identity(reference)
        if key in seen:
            continue
        seen.add(key)
        unique.append(reference)
    return unique


def _recommendation_template(theme):
    normalized_theme = (theme or '').casefold()
    for template in _THEME_RECOMMENDATIONS:
        if any(term in normalized_theme for term in template['matches']):
            return template
    return _GENERIC_RECOMMENDATION


def _source_confidence(source, base=0.3, cap=0.65):
    similarity = source.get('similarity_score')
    if not isinstance(similarity, (int, float)):
        return base
    return round(min(cap, base + 0.0035 * max(0.0, min(100.0, similarity))), 3)


def _recommendation(
    *,
    feature,
    why,
    problem,
    difficulty,
    resources,
    source_papers,
    evidence_ids,
    evidence_status,
    confidence,
    confidence_methodology,
    rationale,
):
    return {
        'id': None,
        'feature': feature,
        'why': why,
        'explanation': why,
        'problem': problem,
        'solved_problem': problem,
        'difficulty': difficulty,
        'resources': resources,
        'source_papers': source_papers,
        'supporting_evidence_ids': sorted(set(evidence_ids)),
        'evidence_status': evidence_status,
        'confidence': round(max(0.0, min(1.0, confidence)), 3),
        'confidence_methodology': confidence_methodology,
        'rationale': rationale,
        'decision': None,
    }


def _merge_recommendation(existing, incoming):
    existing['source_papers'] = _references(existing['source_papers'] + incoming['source_papers'])
    existing['supporting_evidence_ids'] = sorted(set(
        existing['supporting_evidence_ids'] + incoming['supporting_evidence_ids']
    ))
    existing['resources'] = list(dict.fromkeys(existing['resources'] + incoming['resources']))
    if incoming['confidence'] > existing['confidence']:
        existing['confidence'] = incoming['confidence']
        existing['confidence_methodology'] = incoming['confidence_methodology']
    if _STATUS_ORDER[incoming['evidence_status']] > _STATUS_ORDER[existing['evidence_status']]:
        existing['evidence_status'] = incoming['evidence_status']
    return existing


def _theme_from_evidence(evidence):
    text = ' '.join((
        evidence.get('claim_type') or '',
        evidence.get('quoted_text') or '',
    ))
    for template in _THEME_RECOMMENDATIONS:
        if any(term in text.casefold() for term in template['matches']):
            return template['problem']
    return 'Research limitation documented in source evidence'


def _from_evidence(evidence):
    if evidence.get('review_decision') == 'rejected':
        return None
    signal_text = ' '.join((
        evidence.get('claim_type') or '',
        evidence.get('quoted_text') or '',
    )).casefold()
    if not any(term in signal_text for term in (
        'limit', 'gap', 'risk', 'weakness', 'challenge', 'constraint',
        'lack', 'future work', 'small dataset', 'low-light',
    )):
        return None
    theme = _theme_from_evidence(evidence)
    template = _recommendation_template(theme)
    source = evidence.get('source') or {}
    source_papers = _references([source])
    evidence_id = evidence['id']
    verification_status = evidence.get('verification_status')
    review_decision = evidence.get('review_decision')
    if verification_status == 'verified' and review_decision == 'accepted':
        evidence_status = 'evidence_supported'
        rationale = 'Derived from evidence linked to a verified claim and accepted by a reviewer.'
    elif verification_status in {'verified', 'partially_supported'}:
        evidence_status = 'partially_verified'
        rationale = 'A stored verification links this source passage to the limitation; human acceptance is incomplete.'
    else:
        evidence_status = 'inferred'
        rationale = 'The recommendation is an interpretation of the supplied passage and is not yet verified.'
    extraction_confidence = float(evidence.get('confidence') or 0)
    verification_confidence = float(evidence.get('verification_relevance') or 0)
    confidence = extraction_confidence * verification_confidence if verification_confidence else extraction_confidence * 0.5
    quote = ' '.join((evidence.get('quoted_text') or '').split())
    return _recommendation(
        feature=template['feature'],
        why=f'{template["why"]} Source passage: "{quote[:400]}"',
        problem=theme,
        difficulty=template['difficulty'],
        resources=template['resources'],
        source_papers=source_papers,
        evidence_ids=[evidence_id],
        evidence_status=evidence_status,
        confidence=confidence,
        confidence_methodology=(
            'Evidence confidence multiplied by verified lexical relevance; when no relevance score '
            'is available, evidence confidence is multiplied by 0.5. This is not entailment confidence.'
        ),
        rationale=rationale,
    )


def generate_recommendations(limitations, research_gaps, evidence_records=None):
    """Generate only recommendations traceable to source-paper metadata or stored evidence IDs."""
    recommendations = []
    for evidence in evidence_records or []:
        recommendation = _from_evidence(evidence)
        if recommendation is not None:
            recommendations.append(recommendation)

    for limitation in limitations or []:
        source = _paper_reference(limitation.get('source_paper'))
        if source is None:
            continue
        template = _recommendation_template(limitation.get('theme'))
        recommendations.append(_recommendation(
            feature=template['feature'],
            why=(
                f'{template["why"]} The phrase “{limitation.get("matched_phrase") or limitation.get("theme")}” '
                'was detected in a retrieved abstract; verify the limitation in the full paper.'
            ),
            problem=limitation.get('theme') or template['problem'],
            difficulty=template['difficulty'],
            resources=template['resources'],
            source_papers=[source],
            evidence_ids=limitation.get('supporting_evidence_ids', []),
            evidence_status='partially_verified',
            confidence=limitation.get('confidence', _source_confidence(limitation)),
            confidence_methodology=(
                'Capped heuristic: min(0.65, 0.3 + 0.0035 * semantic similarity score).'
            ),
            rationale='An explicit limitation signal was found in the cited abstract, but full-text verification is pending.',
        ))

    for gap in research_gaps or []:
        source_papers = _references(gap.get('source_papers') or [])
        evidence_ids = gap.get('supporting_evidence_ids') or []
        if not source_papers and not evidence_ids:
            continue
        template = _recommendation_template(gap.get('title'))
        similarity_values = [
            paper.get('similarity_score')
            for paper in gap.get('source_papers', [])
            if isinstance(paper.get('similarity_score'), (int, float))
        ]
        confidence = round(
            min(0.5, 0.2 + 0.0025 * (sum(similarity_values) / len(similarity_values)))
            if similarity_values else 0.25,
            3,
        )
        recommendations.append(_recommendation(
            feature=template['feature'],
            why=gap.get('description') or 'Validate the proposed research gap against the cited source material.',
            problem=gap.get('title') or template['problem'],
            difficulty=template['difficulty'],
            resources=template['resources'],
            source_papers=source_papers,
            evidence_ids=evidence_ids,
            evidence_status='inferred',
            confidence=confidence,
            confidence_methodology=(
                'Capped heuristic: min(0.5, 0.2 + 0.0025 * mean linked-paper similarity score); '
                '0.25 when no similarity score is available.'
            ),
            rationale=gap.get('basis') or 'This research gap is an inference from the linked source material.',
        ))

    merged = {}
    for recommendation in recommendations:
        key = (_normalize(recommendation['feature']), _normalize(recommendation['problem']))
        if key in merged:
            _merge_recommendation(merged[key], recommendation)
        else:
            merged[key] = recommendation
    return list(merged.values())
