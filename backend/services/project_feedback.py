import hashlib
import json
import math
import re
from urllib.parse import urlparse


ITEM_TYPES = {'paper', 'dataset', 'innovation'}
DECISIONS = {'accepted', 'rejected'}
MAX_REASON_LENGTH = 2000
_STOP_WORDS = {
    'about', 'after', 'against', 'among', 'also', 'based', 'been', 'before',
    'being', 'between', 'both', 'could', 'each', 'from', 'have', 'into',
    'more', 'most', 'other', 'over', 'same', 'some', 'such', 'than', 'that',
    'their', 'them', 'then', 'there', 'these', 'they', 'this', 'those',
    'through', 'under', 'using', 'very', 'were', 'what', 'when', 'where',
    'which', 'while', 'with', 'would', 'your',
}


def _clean_text(value, maximum):
    return value.strip()[:maximum] if isinstance(value, str) else ''


def _safe_url(value):
    url = _clean_text(value, 2000)
    try:
        parsed = urlparse(url)
    except ValueError:
        return None
    if (
        parsed.scheme not in {'http', 'https'}
        or not parsed.netloc
        or parsed.username is not None
        or parsed.password is not None
    ):
        return None
    return url


def _tokens(item_type, item):
    fields = {
        'paper': ('title', 'abstract', 'source', 'source_provider'),
        'dataset': ('title', 'description', 'id', 'license'),
        'innovation': ('feature', 'problem', 'why', 'difficulty'),
    }[item_type]
    text = ' '.join(
        item[key] for key in fields if isinstance(item.get(key), str)
    )
    return sorted({
        token[:80] for token in re.findall(r'[a-z0-9]{3,}', text.casefold())
        if token not in _STOP_WORDS
    })[:100]


def _item_identity(item_type, item):
    if item_type == 'paper':
        doi = _clean_text(item.get('doi') or item.get('DOI'), 255).casefold()
        doi = re.sub(r'^https?://(?:dx\.)?doi\.org/', '', doi)
        if doi:
            return f'doi:{doi}'
        url = _safe_url(item.get('url'))
        if url:
            return f'url:{url.casefold()}'
        return 'paper:' + '|'.join((
            _clean_text(item.get('title'), 500).casefold(),
            _clean_text(str(item.get('year') or ''), 20),
        ))
    if item_type == 'dataset':
        dataset_id = _clean_text(item.get('id'), 500).casefold()
        if dataset_id:
            return f'dataset:{dataset_id}'
        url = _safe_url(item.get('url'))
        if url:
            return f'url:{url.casefold()}'
        return f'dataset-title:{_clean_text(item.get("title"), 500).casefold()}'

    evidence_ids = item.get('supporting_evidence_ids') or []
    evidence = ','.join(sorted(str(value) for value in evidence_ids)[:50])
    return 'innovation:' + '|'.join((
        _clean_text(item.get('feature') or item.get('title'), 500).casefold(),
        _clean_text(item.get('problem'), 500).casefold(),
        evidence,
    ))


def prepare_feedback(item_type, item, decision, reason=''):
    if not isinstance(item_type, str) or item_type not in ITEM_TYPES:
        raise ValueError('item_type must be paper, dataset, or innovation.')
    if not isinstance(decision, str) or decision not in DECISIONS:
        raise ValueError('decision must be accepted or rejected.')
    if not isinstance(item, dict):
        raise ValueError('item must be an object.')
    title = _clean_text(item.get('title') or item.get('feature'), 500)
    if not title:
        raise ValueError('item must have a title or feature.')
    if not isinstance(reason, str) or len(reason) > MAX_REASON_LENGTH:
        raise ValueError(f'reason must be text no longer than {MAX_REASON_LENGTH} characters.')

    source_url = _safe_url(item.get('url'))
    source_provider = _clean_text(item.get('source') or item.get('source_provider'), 120)
    snapshot = {
        'title': title,
        'url': source_url,
        'source_provider': source_provider or None,
    }
    if item_type == 'paper':
        snapshot['doi'] = _clean_text(item.get('doi') or item.get('DOI'), 255) or None
        snapshot['year'] = _clean_text(str(item.get('year') or ''), 20) or None
        score = item.get('similarity_score', item.get('score'))
        if isinstance(score, (int, float)) and not isinstance(score, bool) and math.isfinite(score):
            snapshot['similarity_score'] = max(0, min(100, float(score)))
    elif item_type == 'dataset':
        snapshot['dataset_id'] = _clean_text(item.get('id'), 500) or None
        snapshot['license'] = _clean_text(item.get('license'), 120) or None
    else:
        evidence_ids = item.get('supporting_evidence_ids') or []
        if isinstance(evidence_ids, list):
            snapshot['supporting_evidence_ids'] = [
                value for value in evidence_ids[:50]
                if isinstance(value, (str, int)) and not isinstance(value, bool)
            ]
        snapshot['evidence_status'] = _clean_text(item.get('evidence_status'), 40) or None
        confidence = item.get('confidence')
        if (
            isinstance(confidence, (int, float))
            and not isinstance(confidence, bool)
            and math.isfinite(confidence)
        ):
            snapshot['confidence'] = max(0, min(1, float(confidence)))

    identity = _item_identity(item_type, item)
    item_key = hashlib.sha256(f'{item_type}:{identity}'.encode('utf-8')).hexdigest()
    return {
        'item_type': item_type,
        'item_key': item_key,
        'item_title': title,
        'source_url': source_url,
        'item_snapshot': snapshot,
        'preference_terms': _tokens(item_type, item),
        'decision': decision,
        'reason': reason.strip(),
    }


def _decoded_terms(value):
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError):
            return set()
    if not isinstance(value, list):
        return set()
    return {term for term in value if isinstance(term, str)}


def _base_ranking_value(item, index, item_count):
    for key in ('similarity_score', 'score'):
        value = item.get(key)
        if (
            isinstance(value, (int, float))
            and not isinstance(value, bool)
            and math.isfinite(value)
        ):
            return max(0.0, min(100.0, float(value)))
    return float(item_count - index)


def _feedback_adjustment(item_key, item_terms, preferences):
    exact_decision = None
    positive_similarity = 0.0
    negative_similarity = 0.0
    positive_title = None
    negative_title = None
    for preference in preferences:
        decision = preference.get('decision')
        if decision not in DECISIONS:
            continue
        if preference.get('item_key') == item_key:
            exact_decision = decision
            continue
        preference_terms = _decoded_terms(preference.get('preference_terms'))
        union = item_terms | preference_terms
        similarity = len(item_terms & preference_terms) / len(union) if union else 0
        if similarity < 0.25:
            continue
        if decision == 'accepted' and similarity > positive_similarity:
            positive_similarity = similarity
            positive_title = preference.get('item_title')
        elif decision == 'rejected' and similarity > negative_similarity:
            negative_similarity = similarity
            negative_title = preference.get('item_title')

    adjustment = 0.0
    explanations = []
    if exact_decision == 'accepted':
        adjustment += 5.0
        explanations.append('Raised because you previously accepted this item.')
    elif exact_decision == 'rejected':
        adjustment -= 5.0
        explanations.append('Lowered because you previously rejected this item.')
    related_adjustment = max(-3.0, min(3.0, 3 * (positive_similarity - negative_similarity)))
    adjustment += related_adjustment
    if related_adjustment > 0:
        explanations.append(
            f'Raised because it shares terms with accepted feedback'
            f'{f" on {positive_title}" if positive_title else ""}.'
        )
    elif related_adjustment < 0:
        explanations.append(
            f'Lowered because it shares terms with rejected feedback'
            f'{f" on {negative_title}" if negative_title else ""}.'
        )
    if not explanations:
        explanations.append('No matching feedback; the original order is unchanged.')
    return max(-8.0, min(8.0, adjustment)), exact_decision, ' '.join(explanations)


def rank_items(items, item_type, preferences):
    if not isinstance(item_type, str) or item_type not in ITEM_TYPES:
        raise ValueError('item_type must be paper, dataset, or innovation.')
    if not isinstance(items, list):
        raise ValueError('items must be a list.')
    if any(not isinstance(item, dict) for item in items):
        raise ValueError('items must contain only objects; ranking will not discard records.')

    ranked = []
    for index, original in enumerate(items):
        identity = _item_identity(item_type, original)
        item_key = hashlib.sha256(f'{item_type}:{identity}'.encode('utf-8')).hexdigest()
        adjustment, current_decision, explanation = _feedback_adjustment(
            item_key,
            set(_tokens(item_type, original)),
            preferences,
        )
        base_value = _base_ranking_value(original, index, len(items))
        item = dict(original)
        item['feedback_ranking'] = {
            'adjustment': round(adjustment, 2),
            'current_decision': current_decision,
            'explanation': explanation,
        }
        ranked.append((base_value + adjustment, index, item))
    ranked.sort(key=lambda result: (-result[0], result[1]))
    ordered = []
    for position, (_, _, item) in enumerate(ranked, start=1):
        item['feedback_ranking']['position'] = position
        ordered.append(item)
    return ordered


def load_preferences(cursor, user_id, item_type):
    cursor.execute(
        'SELECT item_key, item_title, decision, preference_terms '
        'FROM project_feedback_preferences WHERE user_id=%s AND item_type=%s',
        (user_id, item_type),
    )
    return cursor.fetchall()
