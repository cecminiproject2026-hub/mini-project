METRICS = (
    'novelty',
    'innovation',
    'feasibility',
    'research_potential',
    'impact',
)

MINIMUM_DISTINCT_SOURCES = 2
_VALID_STANCES = {'supports', 'limits'}
_MISSING_EVIDENCE_TEXT = (
    'Insufficient evidence: add at least one accepted, verified supporting passage and one '
    'accepted, verified limiting passage from at least two distinct sources.'
)

METHODOLOGY = {
    'name': 'accepted-evidence balance heuristic',
    'formula': '100 * supporting_weight / (supporting_weight + limiting_weight)',
    'evidence_weight': 'evidence confidence * verified passage lexical relevance',
    'stance_assignment': (
        'The caller maps each evidence ID to supports or limits for the named metric.'
    ),
    'minimum_distinct_sources': MINIMUM_DISTINCT_SOURCES,
    'required_stances': ['supports', 'limits'],
    'source_requirements': [
        'Each evidence record must have an accepted human review.',
        'Each evidence record must be linked to a verified claim result.',
    ],
    'confidence_formula': (
        'mean contributing evidence weight * min(1, distinct source count / 3)'
    ),
    'warning': (
        'Scores are heuristic evidence-balance indicators, not validated measurements of project quality. '
        'They are unavailable when supporting and limiting evidence is insufficient.'
    ),
}


def validate_evaluation_evidence(value):
    """Validate metric-to-evidence assignments supplied with project analysis."""
    if value is None:
        return {}, None
    if not isinstance(value, dict):
        return None, 'evaluation_evidence must be an object keyed by metric name'
    unknown_metrics = set(value) - set(METRICS)
    if unknown_metrics:
        return None, f'evaluation_evidence contains unknown metrics: {sorted(unknown_metrics)}'
    validated = {}
    for metric, assignments in value.items():
        if not isinstance(assignments, list) or len(assignments) > 20:
            return None, f'evaluation_evidence.{metric} must be an array of at most 20 items'
        seen_ids = set()
        validated[metric] = []
        for index, assignment in enumerate(assignments):
            if not isinstance(assignment, dict):
                return None, f'evaluation_evidence.{metric}[{index}] must be an object'
            evidence_id = assignment.get('evidence_id')
            if type(evidence_id) is not int or evidence_id < 1:
                return None, f'evaluation_evidence.{metric}[{index}].evidence_id must be a positive integer'
            if evidence_id in seen_ids:
                return None, f'evaluation_evidence.{metric} contains duplicate evidence ID {evidence_id}'
            seen_ids.add(evidence_id)
            stance = assignment.get('stance')
            if not isinstance(stance, str) or stance not in _VALID_STANCES:
                return None, f'evaluation_evidence.{metric}[{index}].stance must be supports or limits'
            validated[metric].append({'evidence_id': evidence_id, 'stance': stance})
    return validated, None


def _unavailable(metric, missing):
    metric_missing = missing[metric]
    return (
        None,
        None,
        {
            'supports': [],
            'limits': [],
        },
        [_MISSING_EVIDENCE_TEXT, *metric_missing],
        'Not scored. ' + ' '.join(metric_missing or [_MISSING_EVIDENCE_TEXT]),
    )


def calculate_evaluation(assignments, evidence_records):
    """Compute conservative evidence-balance scores; no score is emitted without sufficient evidence."""
    evaluation = {}
    score_confidence = {}
    supporting_evidence = {}
    missing_evidence = {}
    score_explanation = {}

    for metric in METRICS:
        metric_assignments = assignments.get(metric, [])
        metric_missing = []
        contributions = []
        by_source_and_stance = {}
        if not metric_assignments:
            metric_missing.append('No evidence IDs were assigned to this metric.')
        for assignment in metric_assignments:
            evidence_id = assignment['evidence_id']
            stance = assignment['stance']
            record = evidence_records.get(evidence_id)
            if record is None:
                metric_missing.append(f'Evidence ID {evidence_id} was not found.')
                continue
            if record.get('review_decision') != 'accepted':
                metric_missing.append(f'Evidence ID {evidence_id} has no accepted human review.')
                continue
            if record.get('verification_status') != 'verified':
                metric_missing.append(f'Evidence ID {evidence_id} is not linked to a verified claim.')
                continue
            weight = float(record.get('confidence') or 0) * float(record.get('verification_relevance') or 0)
            if weight <= 0:
                metric_missing.append(f'Evidence ID {evidence_id} has no usable confidence weight.')
                continue
            source_id = record.get('source_id')
            if source_id is None:
                metric_missing.append(f'Evidence ID {evidence_id} has no source record.')
                continue
            key = (source_id, stance)
            contribution = {
                'evidence_id': evidence_id,
                'source_id': source_id,
                'stance': stance,
                'weight': weight,
            }
            existing = by_source_and_stance.get(key)
            if existing is None or weight > existing['weight']:
                by_source_and_stance[key] = contribution

        contributions = list(by_source_and_stance.values())
        sources = {item['source_id'] for item in contributions}
        represented_stances = {item['stance'] for item in contributions}
        if len(sources) < MINIMUM_DISTINCT_SOURCES:
            metric_missing.append(
                f'At least {MINIMUM_DISTINCT_SOURCES} distinct sources are required; '
                f'{len(sources)} usable source(s) were found.'
            )
        for stance in sorted(_VALID_STANCES - represented_stances):
            metric_missing.append(f'No accepted, verified evidence was assigned to the "{stance}" stance.')

        missing_evidence[metric] = list(dict.fromkeys(metric_missing))
        if len(sources) < MINIMUM_DISTINCT_SOURCES or represented_stances != _VALID_STANCES:
            (
                evaluation[metric],
                score_confidence[metric],
                supporting_evidence[metric],
                missing_evidence[metric],
                score_explanation[metric],
            ) = _unavailable(metric, missing_evidence)
            continue

        supporting = [item for item in contributions if item['stance'] == 'supports']
        limiting = [item for item in contributions if item['stance'] == 'limits']
        support_weight = sum(item['weight'] for item in supporting)
        limiting_weight = sum(item['weight'] for item in limiting)
        total_weight = support_weight + limiting_weight
        if total_weight <= 0:
            metric_missing.append('Contributing evidence weights sum to zero.')
            (
                evaluation[metric],
                score_confidence[metric],
                supporting_evidence[metric],
                missing_evidence[metric],
                score_explanation[metric],
            ) = _unavailable(metric, metric_missing)
            continue

        score = round(100 * support_weight / total_weight, 1)
        confidence = round(
            (total_weight / len(contributions)) * min(1.0, len(sources) / 3),
            3,
        )
        used_support_ids = [item['evidence_id'] for item in supporting]
        used_limiting_ids = [item['evidence_id'] for item in limiting]
        evaluation[metric] = score
        score_confidence[metric] = confidence
        supporting_evidence[metric] = {
            'supports': used_support_ids,
            'limits': used_limiting_ids,
        }
        score_explanation[metric] = (
            f'{len(used_support_ids)} supporting and {len(used_limiting_ids)} limiting accepted, '
            f'verified evidence item(s) from {len(sources)} distinct sources yield a weighted '
            f'evidence-balance score of {score}/100. This is a heuristic, not a measure of truth or '
            'overall project quality.'
        )

    return {
        'evaluation': evaluation,
        'evaluation_explanations': score_explanation,
        'score_confidence': score_confidence,
        'score_explanation': score_explanation,
        'supporting_evidence': supporting_evidence,
        'missing_evidence': missing_evidence,
        'methodology': METHODOLOGY,
    }
