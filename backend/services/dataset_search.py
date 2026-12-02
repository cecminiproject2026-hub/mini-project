import re

import numpy as np
import requests


DATASETS_API = 'https://huggingface.co/api/datasets'
DATASET_MODEL_NAME = 'sentence-transformers/all-MiniLM-L12-v2'
MIN_SIMILARITY = 0.25
_dataset_model = None
STOP_WORDS = {
    'a', 'ai', 'an', 'and', 'application', 'artificial', 'based', 'computer',
    'deep', 'for', 'from', 'in', 'intelligence', 'into', 'learning', 'machine',
    'network', 'neural', 'of', 'on', 'or', 'powered', 'project', 'real',
    'system', 'the', 'time', 'to', 'using', 'vision', 'with',
}
_FORMAT_EXTENSIONS = {
    'csv', 'tsv', 'json', 'jsonl', 'parquet', 'arrow', 'txt', 'text', 'zip',
    'tar', 'gz', 'png', 'jpg', 'jpeg', 'webp', 'wav', 'mp3', 'mp4',
}
_SENSITIVE_DATA_TERMS = {
    'biometric', 'face recognition', 'genomic', 'health record', 'medical record',
    'patient data', 'personal data', 'personally identifiable', 'pii',
}
_LICENSE_RULES = {
    'mit': ('permissive', 'allowed', 'allowed'),
    'apache-2.0': ('permissive', 'allowed', 'allowed'),
    'bsd-2-clause': ('permissive', 'allowed', 'allowed'),
    'bsd-3-clause': ('permissive', 'allowed', 'allowed'),
    'isc': ('permissive', 'allowed', 'allowed'),
    'cc0-1.0': ('public_domain', 'allowed', 'allowed'),
    'unlicense': ('public_domain', 'allowed', 'allowed'),
    'cc-by-4.0': ('attribution', 'allowed_with_conditions', 'allowed_with_conditions'),
    'cc-by-3.0': ('attribution', 'allowed_with_conditions', 'allowed_with_conditions'),
    'cc-by-sa-4.0': ('share_alike', 'allowed_with_conditions', 'allowed_with_conditions'),
    'cc-by-sa-3.0': ('share_alike', 'allowed_with_conditions', 'allowed_with_conditions'),
    'cc-by-nd-4.0': ('no_derivatives', 'allowed_with_conditions', 'allowed_with_conditions'),
}


def _query_terms(query):
    terms = list(dict.fromkeys(
        term for term in re.findall(r'[a-z0-9]+', query.lower()) if term not in STOP_WORDS
    ))
    if not terms:
        terms = list(dict.fromkeys(re.findall(r'[a-z0-9]+', query.lower())))
    return terms


def _search_phrases(query):
    terms = _query_terms(query)
    if len(terms) < 2:
        return terms
    return [' '.join(terms[index:index + 2]) for index in range(0, len(terms), 2)][:4]


def _license_metadata(raw_license):
    if not isinstance(raw_license, str) or not raw_license.strip():
        return 'unknown', 'unknown', 'unknown'
    normalized = raw_license.casefold().strip().replace('_', '-').replace(' ', '-')
    if normalized in _LICENSE_RULES:
        return _LICENSE_RULES[normalized]
    if normalized.startswith(('cc-by-nc-', 'cc-by-nc')):
        return 'noncommercial', 'not_allowed', 'allowed_with_conditions'
    if normalized.startswith(('gpl-', 'agpl-', 'lgpl-')) or normalized in {'gpl', 'agpl', 'lgpl'}:
        return 'copyleft', 'allowed_with_conditions', 'allowed_with_conditions'
    return 'unknown', 'unknown', 'unknown'


def _tag_values(tags, prefix):
    return list(dict.fromkeys(
        tag[len(prefix):].strip()
        for tag in tags
        if tag.casefold().startswith(prefix) and tag[len(prefix):].strip()
    ))


def _dataset_formats(card_data, tags, dataset):
    raw_formats = card_data.get('format') or card_data.get('formats')
    if isinstance(raw_formats, str):
        return [raw_formats.strip()], 'explicit'
    if isinstance(raw_formats, list):
        formats = [value.strip() for value in raw_formats if isinstance(value, str) and value.strip()]
        if formats:
            return list(dict.fromkeys(formats)), 'explicit'

    tagged_formats = _tag_values(tags, 'format:')
    if tagged_formats:
        return tagged_formats, 'explicit'

    inferred = []
    for sibling in dataset.get('siblings') or []:
        filename = sibling.get('rfilename') if isinstance(sibling, dict) else sibling
        if not isinstance(filename, str) or '.' not in filename:
            continue
        extension = filename.rsplit('.', 1)[-1].casefold()
        if extension in _FORMAT_EXTENSIONS:
            inferred.append(extension)
    if inferred:
        return list(dict.fromkeys(inferred)), 'inferred'
    return [], 'unknown'


def _risk_flags(card_data, tags, description, license_category, commercial_use, size_bytes):
    if license_category == 'unknown':
        licensing = {
            'level': 'high',
            'reason': 'License is missing or not recognized; usage rights must be verified before use.',
        }
    elif commercial_use == 'not_allowed':
        licensing = {
            'level': 'high',
            'reason': 'The listed license restricts commercial use; review its terms.',
        }
    elif commercial_use == 'allowed_with_conditions':
        licensing = {
            'level': 'medium',
            'reason': 'Commercial use may require attribution, share-alike, or other license conditions.',
        }
    else:
        licensing = {
            'level': 'low',
            'reason': 'A recognized permissive or public-domain license is listed; verify the dataset card and upstream rights.',
        }

    bias_metadata = any(
        card_data.get(key) for key in ('bias', 'biases', 'social_impact', 'ethical_considerations')
    )
    bias = {
        'level': 'review_required' if bias_metadata else 'unknown',
        'reason': (
            'The dataset card contains bias or social-impact metadata that requires human review.'
            if bias_metadata else
            'Bias and representativeness are not established by the available metadata.'
        ),
    }

    if size_bytes is None:
        size = {
            'level': 'unknown',
            'reason': 'Storage size is unavailable; download count is not a substitute for dataset size.',
        }
    elif size_bytes >= 100 * 1024 ** 3:
        size = {'level': 'high', 'reason': 'Reported storage size is at least 100 GiB.'}
    elif size_bytes >= 10 * 1024 ** 3:
        size = {'level': 'medium', 'reason': 'Reported storage size is at least 10 GiB.'}
    else:
        size = {'level': 'low', 'reason': 'Reported storage size is below 10 GiB.'}

    lower_text = ' '.join(tags) + ' ' + (description or '')
    sensitive_signal = next(
        (term for term in _SENSITIVE_DATA_TERMS if term in lower_text.casefold()),
        None,
    )
    privacy = {
        'level': 'review_required' if sensitive_signal else 'unknown',
        'reason': (
            f'Metadata mentions potentially sensitive data ({sensitive_signal}); check consent, privacy, and usage terms.'
            if sensitive_signal else
            'Privacy practices and personal-data status are not established by the available metadata.'
        ),
    }

    has_provenance = any(
        card_data.get(key)
        for key in ('source', 'provenance', 'citation', 'dataset_sources', 'curated_from')
    )
    provenance = {
        'level': 'review_required' if has_provenance else 'unknown',
        'reason': (
            'Provenance metadata is present but should be verified against the cited source.'
            if has_provenance else
            'Source provenance is not described in the available metadata.'
        ),
    }
    return {
        'licensing': licensing,
        'bias': bias,
        'size': size,
        'privacy': privacy,
        'provenance': provenance,
    }


def _dataset_result(dataset):
    if not isinstance(dataset, dict) or dataset.get('disabled'):
        return None

    dataset_id = dataset.get('id')
    if not isinstance(dataset_id, str) or not dataset_id.strip():
        return None

    card_data = dataset.get('cardData') or {}
    if not isinstance(card_data, dict):
        card_data = {}
    title = card_data.get('pretty_name') or dataset_id.rsplit('/', 1)[-1]
    if not isinstance(title, str):
        title = dataset_id.rsplit('/', 1)[-1]
    tags = [tag for tag in (dataset.get('tags') or []) if isinstance(tag, str)]
    raw_license = card_data.get('license')
    if not raw_license:
        license_tags = _tag_values(tags, 'license:')
        raw_license = license_tags[0] if len(license_tags) == 1 else ', '.join(license_tags) or None
    if isinstance(raw_license, list):
        licenses = list(dict.fromkeys(
            license.strip() for license in raw_license
            if isinstance(license, str) and license.strip()
        ))
        raw_license = licenses[0] if len(licenses) == 1 else ', '.join(licenses) or None
    elif not isinstance(raw_license, str):
        raw_license = None
    elif raw_license:
        raw_license = raw_license.strip() or None
    license_category, commercial_use, academic_use = _license_metadata(raw_license)

    gated = dataset.get('gated')
    if gated is False or isinstance(gated, str) and gated.casefold() == 'false':
        gating_status = 'ungated'
    elif gated is True or isinstance(gated, str) and gated.casefold() not in {'', 'false'}:
        gating_status = 'gated'
    else:
        gating_status = 'unknown'

    languages = card_data.get('language') or card_data.get('languages')
    if isinstance(languages, str):
        languages = [languages]
    elif not isinstance(languages, list):
        languages = _tag_values(tags, 'language:')
    languages = list(dict.fromkeys(
        language.strip() for language in languages
        if isinstance(language, str) and language.strip()
    ))

    formats, format_status = _dataset_formats(card_data, tags, dataset)
    size_bytes = next(
        (
            value for value in (
                dataset.get('usedStorage'),
                card_data.get('size_bytes'),
                card_data.get('size'),
            )
            if value is not None
        ),
        None,
    )
    if type(size_bytes) is not int or size_bytes < 0:
        size_bytes = None
    downloads = dataset.get('downloads')
    if type(downloads) is not int or downloads < 0:
        downloads = None
    update_frequency = card_data.get('update_frequency') or card_data.get('updateFrequency')
    update_frequency_status = 'explicit' if isinstance(update_frequency, str) and update_frequency.strip() else 'unknown'
    if update_frequency_status == 'unknown':
        update_frequency = None

    description = card_data.get('description')
    if not isinstance(description, str):
        description = None
    risk_flags = _risk_flags(
        card_data,
        tags,
        description,
        license_category,
        commercial_use,
        size_bytes,
    )
    metadata_warnings = []
    if license_category == 'unknown':
        metadata_warnings.append('License is missing or unrecognized; commercial and academic usage rights remain unknown.')
    if size_bytes is None:
        metadata_warnings.append('Storage size is unavailable; download count does not indicate dataset size.')
    if not languages:
        metadata_warnings.append('Language metadata is unavailable.')
    if not formats:
        metadata_warnings.append('Dataset format metadata is unavailable.')
    if update_frequency is None:
        metadata_warnings.append('Update frequency is unavailable; last-modified date alone does not establish a schedule.')
    if gating_status == 'unknown':
        metadata_warnings.append('Gating status is unspecified; confirm access conditions on the dataset card.')
    if risk_flags['bias']['level'] == 'unknown':
        metadata_warnings.append('Bias and representativeness information is unavailable.')
    if risk_flags['privacy']['level'] == 'unknown':
        metadata_warnings.append('Privacy and personal-data information is unavailable.')
    if risk_flags['provenance']['level'] == 'unknown':
        metadata_warnings.append('Dataset provenance information is unavailable.')

    return {
        'id': dataset_id,
        'title': title,
        'description': description,
        'license': raw_license,
        'license_category': license_category,
        'commercial_use': commercial_use,
        'academic_use': academic_use,
        'size_bytes': size_bytes,
        'downloads': downloads,
        'likes': dataset.get('likes'),
        'last_modified': dataset.get('lastModified'),
        'language': languages,
        'formats': formats,
        'format_status': format_status,
        'gating_status': gating_status,
        'update_frequency': {
            'value': update_frequency,
            'status': update_frequency_status,
        },
        'suitability': {
            'score': None,
            'status': 'not_scored',
            'explanation': 'Suitability is estimated from semantic relevance to the submitted project query.',
        },
        'metadata_warnings': metadata_warnings,
        'risk_flags': risk_flags,
        'tags': tags[:8],
        'url': f'https://huggingface.co/datasets/{dataset_id}',
        '_search_text': ' '.join([
            title,
            dataset_id.rsplit('/', 1)[-1],
            description or '',
            ' '.join(tags),
        ]),
    }


def _semantic_scores(query, documents):
    global _dataset_model
    if _dataset_model is None:
        from sentence_transformers import SentenceTransformer
        _dataset_model = SentenceTransformer(DATASET_MODEL_NAME)
    vectors = _dataset_model.encode([query, *documents], normalize_embeddings=True)
    return np.dot(vectors[1:], vectors[0]).tolist()


def _matches_filters(item, filters):
    if not filters:
        return True
    license_filter = filters.get('license')
    if license_filter and (item.get('license') or '').casefold() != license_filter.casefold():
        return False
    for key in ('license_category', 'commercial_use', 'academic_use', 'gating_status'):
        expected = filters.get(key)
        if expected and item.get(key) != expected:
            return False
    format_filter = filters.get('format')
    if format_filter and not any(format_filter.casefold() == value.casefold() for value in item['formats']):
        return False
    minimum = filters.get('min_suitability')
    if minimum is not None and (item['suitability']['score'] or 0) < minimum:
        return False
    risk_name = filters.get('risk')
    risk_level = filters.get('risk_level')
    if risk_name and risk_level and item['risk_flags'][risk_name]['level'] != risk_level:
        return False
    return True


def search_datasets(query, limit=12, include_gated=False, filters=None):
    phrases = _search_phrases(query)
    if not phrases:
        return []

    datasets_by_id = {}
    fetch_limit = min(max(limit * 5, 50), 100) if filters else max(limit, 24)
    for phrase in phrases:
        response = requests.get(
            DATASETS_API,
            params={
                'search': phrase,
                'limit': fetch_limit,
                'sort': 'downloads',
                'direction': '-1',
            },
            timeout=15,
        )
        response.raise_for_status()
        datasets = response.json()
        if not isinstance(datasets, list):
            raise ValueError('Dataset catalog returned an unexpected response.')
        for dataset in datasets:
            result = _dataset_result(dataset)
            if result and (include_gated or result['gating_status'] != 'gated'):
                datasets_by_id[result['id']] = result

    candidates = list(datasets_by_id.values())
    if not candidates:
        return []

    scores = _semantic_scores(query, [item['_search_text'] for item in candidates])
    results = []
    for item, score in zip(candidates, scores):
        if score < MIN_SIMILARITY:
            continue
        item['similarity_score'] = round(float(score) * 100, 1)
        item['suitability'] = {
            'score': item['similarity_score'],
            'status': 'heuristic_estimate',
            'explanation': (
                'Estimated from semantic similarity between the project query and dataset card text. '
                'This measures topical relevance only; verify task fit, representativeness, privacy, '
                'provenance, and license requirements separately.'
            ),
        }
        del item['_search_text']
        if _matches_filters(item, filters):
            results.append(item)
    results.sort(key=lambda item: (item['similarity_score'], item.get('downloads') or 0), reverse=True)
    results = results[:limit]
    return results
