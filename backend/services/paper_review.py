import re


_FIELD_RULES = {
    'research_objective': {
        'sections': {'objective', 'research objective', 'aim', 'aims', 'purpose', 'research question'},
        'explicit': (
            r'\b(?:objective|aim|purpose|goal) of (?:this|the) (?:study|paper|work|research)\b',
            r'\bwe (?:aim|seek|investigate|study|address|answer)\b',
            r'\bthis (?:study|paper|work) (?:aims|seeks|investigates|examines|addresses|proposes)\b',
        ),
        'inferred': (
            r'\b(?:research objective|research question|study objective|problem addressed)\b',
        ),
    },
    'proposed_method': {
        'sections': {'method', 'methods', 'methodology', 'proposed method', 'approach', 'model', 'architecture'},
        'explicit': (
            r'\bwe (?:propose|develop|introduce|design|present) (?:a|an|the)?\s*[\w-]*(?:method|model|framework|approach|algorithm|system|architecture)\b',
            r'\b(?:proposed|developed|introduced) (?:method|model|framework|approach|algorithm|system|architecture)\b',
        ),
        'inferred': (
            r'\b(?:methodology|method|approach|algorithm|architecture|framework|model)\b',
        ),
    },
    'dataset': {
        'sections': {'dataset', 'datasets', 'data', 'data collection', 'experimental data'},
        'explicit': (
            r'\b(?:dataset|datasets|corpus|benchmark dataset|training set|test set)\b',
            r'\bdata (?:were|was) (?:collected|obtained|sampled)\b',
        ),
        'inferred': (
            r'\b(?:training data|testing data|validation data|samples were)\b',
        ),
    },
    'baseline_methods': {
        'sections': {'baseline', 'baselines', 'baseline methods', 'comparative analysis', 'comparison methods'},
        'explicit': (
            r'\b(?:baseline|baselines|compared against|comparison with|compared with|state-of-the-art methods?)\b',
        ),
        'inferred': (
            r'\b(?:benchmark method|existing methods?|competitor models?)\b',
        ),
    },
    'evaluation_metrics': {
        'sections': {'evaluation', 'evaluation metrics', 'metrics', 'performance metrics', 'evaluation methodology'},
        'explicit': (
            r'\b(?:accuracy|precision|recall|f1(?:[- ]score)?|auc|roc|mae|mse|rmse|bleu|rouge|'
            r'map|mrr|ndcg|iou|dice coefficient|wer|cer|psnr|ssim|latency|throughput)\b',
        ),
        'inferred': (
            r'\b(?:evaluation metric|performance measure|quantitative evaluation)\b',
        ),
    },
    'main_results': {
        'sections': {'result', 'results', 'findings', 'experimental results', 'key findings'},
        'explicit': (
            r'\b(?:results? show|results? demonstrate|we achieved|achieved an? |outperformed|'
            r'improved by|obtained an? |reached an? )\b',
            r'\b(?:accuracy|precision|recall|f1[- ]score|auc|rmse|bleu|rouge)\s*(?:of|=|:)\s*\d',
        ),
        'inferred': (
            r'\b(?:significant improvement|better performance|higher performance|lower error)\b',
        ),
    },
    'limitations': {
        'sections': {'limitation', 'limitations', 'threats to validity', 'study limitations'},
        'explicit': (
            r'\b(?:limitation|limitations|limited by|we cannot|does not address|threats to validity)\b',
        ),
        'inferred': (
            r'\b(?:small sample|restricted to|only evaluated on|future studies should)\b',
        ),
    },
    'reproducibility_information': {
        'sections': {'reproducibility', 'code availability', 'data availability', 'implementation details'},
        'explicit': (
            r'\b(?:code|source code|implementation|data|dataset|supplementary material)\s+'
            r'(?:is|are|was|were)?\s*(?:publicly )?(?:available|released|provided|open[- ]sourced)\b',
            r'\b(?:github\.com|gitlab\.com|zenodo\.org|doi\.org)\b',
            r'\b(?:random seed|hyperparameters|training configuration)\b',
        ),
        'inferred': (
            r'\b(?:reproducib|replicat|open[- ]source repository|code repository)\w*\b',
        ),
    },
    'required_resources': {
        'sections': {'resources', 'hardware', 'computational resources', 'compute requirements'},
        'explicit': (
            r'\b(?:requires?|using|trained on|running on)\b.{0,80}\b(?:gpu|cpu|tpu|memory|ram|'
            r'cloud|cluster|computing resources?|hardware|hours?)\b',
            r'\b(?:gpu|cpu|tpu|memory|ram|cloud|cluster|computing resources?|hardware)\b',
        ),
        'inferred': (
            r'\b(?:training time|inference time|computational cost|storage requirement)\b',
        ),
    },
    'future_work': {
        'sections': {'future work', 'future directions', 'future research'},
        'explicit': (
            r'\b(?:future work|future research|future studies|further investigation|'
            r'we plan to|we intend to|will investigate)\b',
        ),
        'inferred': (
            r'\b(?:should be explored|remain for future|next step is to)\b',
        ),
    },
}

_SENTENCE_SPLIT = re.compile(r'(?<=[.!?])\s+|\n+')
_WHITESPACE = re.compile(r'\s+')
_MAX_PASSAGES_PER_FIELD = 5
_MAX_QUOTE_LENGTH = 1200


def _sentences(section):
    text = _WHITESPACE.sub(' ', section.get('text') or section.get('content') or '').strip()
    return [sentence.strip() for sentence in _SENTENCE_SPLIT.split(text) if sentence.strip()]


def _section_name(section):
    return (
        section.get('section') or section.get('section_title') or 'Document'
    ).strip().casefold().rstrip(':')


def _compile_patterns(patterns):
    return [re.compile(pattern, re.IGNORECASE) for pattern in patterns]


def extract_paper_review(sections):
    normalized_sections = [
        {
            'section': section.get('section') or section.get('section_title') or 'Document',
            'page_number': section.get('page_number'),
            'sentences': _sentences(section),
        }
        for section in sections
        if isinstance(section, dict)
    ]

    fields = {}
    for field_name, rule in _FIELD_RULES.items():
        matching_sections = [
            section for section in normalized_sections
            if _section_name(section) in rule['sections'] and section['sentences']
        ]
        if matching_sections:
            selected = [
                (section, sentence)
                for section in matching_sections
                for sentence in section['sentences'][:_MAX_PASSAGES_PER_FIELD]
            ][: _MAX_PASSAGES_PER_FIELD]
            status = 'Explicit'
            confidence = 0.9
        else:
            explicit_patterns = _compile_patterns(rule['explicit'])
            inferred_patterns = _compile_patterns(rule['inferred'])
            explicit_matches = [
                (section, sentence)
                for section in normalized_sections
                for sentence in section['sentences']
                if any(pattern.search(sentence) for pattern in explicit_patterns)
            ]
            if explicit_matches:
                selected = explicit_matches[:_MAX_PASSAGES_PER_FIELD]
                status = 'Explicit'
                confidence = 0.85
            else:
                inferred_matches = [
                    (section, sentence)
                    for section in normalized_sections
                    for sentence in section['sentences']
                    if any(pattern.search(sentence) for pattern in inferred_patterns)
                ]
                if inferred_matches:
                    selected = inferred_matches[:_MAX_PASSAGES_PER_FIELD]
                    status = 'Inferred'
                    confidence = 0.6
                else:
                    selected = []
                    status = 'Unavailable'
                    confidence = 0.0

        source_locations = [
            {
                'section': section['section'],
                'page_number': section['page_number'],
                'quote': sentence[:_MAX_QUOTE_LENGTH],
            }
            for section, sentence in selected
        ]
        fields[field_name] = {
            'value': ' '.join(location['quote'] for location in source_locations) or None,
            'status': status,
            'confidence': confidence,
            'source_location': source_locations,
        }

    return {
        'fields': fields,
        'methodology': (
            'Extractive heuristic matching: passages are quoted from the supplied source. '
            'A field is Explicit when found in a matching section or direct statement, Inferred '
            'when only a weaker textual signal is found, and Unavailable when no matching passage '
            'is found. Confidence is a heuristic, not a probability of factual correctness.'
        ),
    }
