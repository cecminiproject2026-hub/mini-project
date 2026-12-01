import re
from urllib.parse import urlsplit, urlunsplit


_TOKEN_PATTERN = re.compile(r"[a-z0-9]+(?:['’-][a-z0-9]+)?", re.IGNORECASE)
_SENTENCE_PATTERN = re.compile(r'(?<=[.!?])\s+')
_STOP_WORDS = {
    'a', 'an', 'and', 'are', 'as', 'at', 'be', 'been', 'being', 'but', 'by',
    'can', 'could', 'did', 'do', 'does', 'for', 'from', 'had', 'has', 'have',
    'he', 'her', 'here', 'hers', 'him', 'his', 'how', 'i', 'if', 'in', 'into',
    'is', 'it', 'its', 'may', 'might', 'must', 'of', 'on', 'or', 'our', 'ours',
    'shall', 'she', 'should', 'that', 'the', 'their', 'theirs', 'them', 'then',
    'there', 'these', 'they', 'this', 'those', 'to', 'was', 'we', 'were', 'what',
    'when', 'where', 'which', 'who', 'will', 'with', 'would', 'you', 'your',
}

METHODOLOGY = {
    'name': 'lexical passage matching',
    'formula': '0.8 * key_term_coverage + 0.2 * exact_phrase_match',
    'verified_threshold': 0.75,
    'partially_supported_threshold': 0.30,
    'evidence_threshold': 0.20,
    'maximum_evidence': 5,
    'warning': (
        'Confidence measures lexical relevance, not factual truth or entailment. '
        'Automated labels require human review; unsupported means no matching passage '
        'was found in the indexed sources, not that the claim is false.'
    ),
}


def _terms(text):
    return {
        token.casefold()
        for token in _TOKEN_PATTERN.findall(text or '')
        if token.casefold() not in _STOP_WORDS
    }


def _normalize_text(text):
    return ' '.join((text or '').casefold().split())


def citation_identity(source):
    doi = (source.get('doi') or '').strip().casefold()
    doi = re.sub(r'^https?://(?:dx\.)?doi\.org/', '', doi)
    if doi:
        return ('doi', doi.rstrip('/'))
    url = (source.get('url') or '').strip()
    if url:
        try:
            parsed = urlsplit(url)
            canonical_url = urlunsplit((
                parsed.scheme.casefold(),
                parsed.netloc.casefold(),
                parsed.path.rstrip('/'),
                parsed.query,
                '',
            ))
        except ValueError:
            canonical_url = url.casefold()
        return ('url', canonical_url)
    title = _normalize_text(source.get('title'))
    authors = tuple(_normalize_text(author) for author in source.get('authors') or [])
    if title:
        return ('metadata', title, authors)
    return ('source', str(source.get('id') or 'unknown'))


def _split_passages(text):
    passages = []
    for sentence in _SENTENCE_PATTERN.split(text or ''):
        sentence = ' '.join(sentence.split())
        if not sentence:
            continue
        if len(sentence) <= 1200:
            passages.append(sentence)
            continue
        parts = re.split(r'(?<=[;:])\s+', sentence)
        for part in parts:
            part = ' '.join(part.split())
            if not part:
                continue
            while len(part) > 1200:
                boundary = part.rfind(' ', 0, 1200)
                if boundary < 1:
                    boundary = 1200
                passages.append(part[:boundary].strip())
                part = part[boundary:].strip()
            if part:
                passages.append(part)
    return passages


def _score_passage(claim_text, passage):
    claim_terms = _terms(claim_text)
    if not claim_terms:
        return 0.0, []
    passage_terms = _terms(passage)
    matched_terms = sorted(claim_terms.intersection(passage_terms))
    coverage = len(matched_terms) / len(claim_terms)
    exact_phrase_match = _normalize_text(claim_text) in _normalize_text(passage)
    score = 0.8 * coverage + (0.2 if exact_phrase_match else 0.0)
    return round(min(1.0, score), 4), matched_terms


def select_evidence(claim_text, passages, maximum=5):
    """Rank only supplied source passages; never generates or fabricates citation text."""
    ranked = []
    seen_passages = set()
    duplicate_citations = []

    def remember_duplicate(source):
        if len(duplicate_citations) < 50:
            duplicate_citations.append({
                'title': source.get('title'),
                'doi': source.get('doi'),
                'url': source.get('url'),
            })

    for passage in passages:
        quoted_text = passage.get('quoted_text') or ''
        citation_key = citation_identity(passage.get('source') or {})
        for text in _split_passages(quoted_text):
            passage_key = (citation_key, _normalize_text(text))
            if passage_key in seen_passages:
                remember_duplicate(passage.get('source') or {})
                continue
            seen_passages.add(passage_key)
            score, matched_terms = _score_passage(claim_text, text)
            if score < METHODOLOGY['evidence_threshold']:
                continue
            ranked.append({
                **passage,
                'quoted_text': text,
                'relevance_score': score,
                'confidence': score,
                'matched_terms': matched_terms,
                '_citation_key': citation_key,
            })
    ranked.sort(
        key=lambda item: (
            item['relevance_score'],
            len(item['matched_terms']),
            str(item.get('document_id') or ''),
        ),
        reverse=True,
    )
    selected = []
    seen_citations = set()
    for item in ranked:
        key = item.pop('_citation_key')
        if key in seen_citations:
            remember_duplicate(item.get('source') or {})
            continue
        seen_citations.add(key)
        selected.append(item)
        if len(selected) >= maximum:
            break
    return selected, duplicate_citations


def verification_result(claim_text, selected_evidence):
    confidence = selected_evidence[0]['relevance_score'] if selected_evidence else 0.0
    if not _terms(claim_text):
        status = 'unsupported'
        rationale = 'The claim contains no searchable content terms for passage matching.'
    elif confidence >= METHODOLOGY['verified_threshold']:
        status = 'verified'
        matched = ', '.join(selected_evidence[0]['matched_terms'])
        rationale = (
            f'The strongest stored passage matches {len(selected_evidence[0]["matched_terms"])} '
            f'claim terms ({matched}) with lexical relevance {confidence:.2f}. '
            'This is a relevance signal, not proof that the passage entails the claim.'
        )
    elif confidence >= METHODOLOGY['partially_supported_threshold']:
        status = 'partially_supported'
        matched = ', '.join(selected_evidence[0]['matched_terms'])
        rationale = (
            f'The strongest stored passage matches some claim terms ({matched}) '
            f'with lexical relevance {confidence:.2f}; the available passage does not '
            'meet the high-relevance threshold.'
        )
    else:
        status = 'unsupported'
        if selected_evidence:
            rationale = (
                f'The strongest passage has only weak lexical relevance ({confidence:.2f}), below the '
                f'partial-support threshold ({METHODOLOGY["partially_supported_threshold"]:.2f}). '
                'It is returned as a candidate, not as support. This does not mean the claim is false.'
            )
        else:
            rationale = (
                'No stored passage reached the evidence-candidate threshold. '
                'This indicates missing matching evidence in the indexed sources, not that the claim is false.'
            )
    return {
        'status': status,
        'confidence': confidence,
        'rationale': rationale,
        'methodology': METHODOLOGY,
    }
