from datetime import datetime, timezone
import re
from urllib.parse import quote

import requests

from config import Config


_API_ROOT = 'https://api.github.com'
_STOPWORDS = {
    'and', 'are', 'for', 'from', 'into', 'that', 'the', 'their', 'this',
    'using', 'with', 'your',
}
_RESTRICTIVE_LICENSE_PREFIXES = ('AGPL-', 'GPL-', 'LGPL-')
_RESTRICTIVE_LICENSES = {'SSPL-1.0', 'CC-BY-NC-4.0'}


def _tokens(value):
    return {
        token for token in re.findall(r'[a-z0-9][a-z0-9+#.-]{1,}', (value or '').casefold())
        if token not in _STOPWORDS
    }


def build_repository_query(project):
    parts = [project.get('title'), project.get('domain')]
    parts.extend((project.get('technologies') or [])[:8])
    query = ' '.join(part.strip() for part in parts if isinstance(part, str) and part.strip())
    return query[:220]


def _rate_limit_status(response):
    headers = response.headers
    remaining = headers.get('X-RateLimit-Remaining')
    reset = headers.get('X-RateLimit-Reset')
    retry_after = headers.get('Retry-After')
    limited = response.status_code == 429 or (
        response.status_code == 403 and (
            remaining == '0' or retry_after is not None
        )
    )
    if retry_after is None and limited and reset:
        try:
            retry_after = str(max(0, int(reset) - int(datetime.now(timezone.utc).timestamp())))
        except ValueError:
            retry_after = None
    return {
        'status': 'rate_limited' if limited else 'available',
        'limit': headers.get('X-RateLimit-Limit'),
        'remaining': remaining,
        'reset_at': reset,
        'retry_after': retry_after,
    }


def _github_get(path, params=None):
    headers = {
        'Accept': 'application/vnd.github+json',
        'User-Agent': 'ResearchLab-Repository-Comparison',
        'X-GitHub-Api-Version': '2022-11-28',
    }
    token = (Config.GITHUB_TOKEN or '').strip()
    if token:
        headers['Authorization'] = f'Bearer {token}'
    try:
        response = requests.get(
            f'{_API_ROOT}{path}',
            params=params,
            headers=headers,
            timeout=10,
        )
    except requests.RequestException:
        return None, {'status': 'unavailable', 'error': 'GitHub API request failed'}

    rate = _rate_limit_status(response)
    if rate['status'] == 'rate_limited':
        return None, {**rate, 'error': 'GitHub API rate limit reached'}
    if response.status_code == 404:
        return None, {**rate, 'status': 'not_found'}
    if not response.ok:
        return None, {
            'status': 'unavailable',
            'error': f'GitHub API returned HTTP {response.status_code}',
            **rate,
        }
    try:
        return response.json(), rate
    except requests.exceptions.JSONDecodeError:
        return None, {
            'status': 'unavailable',
            'error': 'GitHub API returned an invalid JSON response',
            **rate,
        }


def _license_metadata(license_data):
    if not isinstance(license_data, dict):
        license_data = {}
    spdx_id = license_data.get('spdx_id')
    name = license_data.get('name')
    if not spdx_id or spdx_id == 'NOASSERTION':
        return {
            'name': name,
            'spdx_id': spdx_id,
            'risk': 'unknown',
            'warning': 'License metadata is unknown. Verify the license before reusing this repository.',
        }
    restrictive = (
        spdx_id.startswith(_RESTRICTIVE_LICENSE_PREFIXES)
        or spdx_id in _RESTRICTIVE_LICENSES
    )
    return {
        'name': name,
        'spdx_id': spdx_id,
        'risk': 'review_required' if restrictive else 'identified',
        'warning': (
            f'{spdx_id} has terms that may constrain reuse; review its obligations before adopting code.'
            if restrictive else None
        ),
    }


def _maintenance_risk(repository, release, now=None, release_status='not_loaded'):
    now = now or datetime.now(timezone.utc)
    reasons = []
    pushed = _parse_date(repository.get('pushed_at'))
    release_date = _parse_date(release.get('published_at')) if release else None
    if repository.get('archived') or repository.get('disabled'):
        reasons.append('Repository is archived or disabled.')
    if pushed is None:
        reasons.append('Recent activity date is unavailable.')
    else:
        days_since_push = (now - pushed).days
        if days_since_push >= 730:
            reasons.append(f'No push activity for about {days_since_push // 30} months.')
        elif days_since_push >= 365:
            reasons.append(f'No push activity for about {days_since_push // 30} months.')
    if release_status == 'not_found':
        reasons.append('No published release was found.')
    elif release_status in {'unavailable', 'rate_limited', 'not_loaded'}:
        reasons.append('Release metadata could not be confirmed.')
    elif release_date is not None and (now - release_date).days >= 730:
        reasons.append('Latest published release is over two years old.')

    archived = repository.get('archived') or repository.get('disabled')
    stale = pushed is not None and (now - pushed).days >= 730
    stale_release = release_date is not None and (now - release_date).days >= 730
    if archived or stale:
        level = 'high'
    elif pushed is None:
        level = 'unknown'
    elif (now - pushed).days >= 365 or stale_release:
        level = 'medium'
    else:
        level = 'low'
    return {'level': level, 'reasons': reasons or ['Recent repository activity is visible.']}


def _parse_date(value):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _technology_key(value):
    return re.sub(r'[^a-z0-9+#]+', '', (value or '').casefold())


def _repository_record(raw, project, project_tokens):
    license_data = _license_metadata(raw.get('license'))
    topics = raw.get('topics') if isinstance(raw.get('topics'), list) else []
    technologies = project.get('technologies') or []
    repo_signals = [raw.get('language'), *topics]
    signal_keys = {_technology_key(item) for item in repo_signals if item}
    reused = [
        item for item in technologies
        if _technology_key(item) in signal_keys
    ]
    comparison_text = ' '.join(
        str(value or '') for value in (raw.get('name'), raw.get('description'), *topics, raw.get('language'))
    )
    matching_terms = sorted(project_tokens & _tokens(comparison_text))
    similarity = round(100 * len(matching_terms) / len(project_tokens), 1) if project_tokens else 0
    return {
        'id': raw.get('id'),
        'full_name': raw.get('full_name'),
        'name': raw.get('name'),
        'owner': (raw.get('owner') or {}).get('login'),
        'url': raw.get('html_url'),
        'source_urls': {
            'repository': raw.get('html_url'),
            'api': raw.get('url'),
            'releases': f"{raw.get('url', '').rstrip('/')}/releases",
            'issues': f"{raw.get('url', '').rstrip('/')}/issues",
        },
        'description': raw.get('description'),
        'stars': raw.get('stargazers_count', 0),
        'forks': raw.get('forks_count', 0),
        'license': license_data,
        'language': raw.get('language'),
        'topics': topics,
        'activity': {
            'created_at': raw.get('created_at'),
            'updated_at': raw.get('updated_at'),
            'last_push_at': raw.get('pushed_at'),
            'archived': bool(raw.get('archived')),
            'open_issues_count': raw.get('open_issues_count', 0),
        },
        'release': None,
        'metadata_status': {'release': 'not_loaded', 'issues': 'not_loaded'},
        'issues': {'open_count': raw.get('open_issues_count', 0), 'recent': []},
        'implementation_comparison': {
            'project_technologies': technologies,
            'repository_stack': [item for item in repo_signals if item],
            'reused_technologies': reused,
            'similarity_score': similarity,
            'matching_terms': matching_terms,
            'summary': (
                'Shared implementation signals: ' + ', '.join(reused)
                if reused else 'No exact technology match was found in the repository language or topics.'
            ),
        },
        'maintenance_risk': _maintenance_risk(raw, None),
        'license_warning': license_data['warning'],
    }


def search_repositories(project, query=None, limit=5):
    query = (query or build_repository_query(project)).strip()
    if not query:
        return {
            'query': query,
            'repositories': [],
            'provider_status': {'status': 'not_searched', 'message': 'Add a project title or technology to search.'},
            'disclaimer': _DISCLAIMER,
        }

    payload, status = _github_get(
        '/search/repositories',
        params={'q': query, 'sort': 'updated', 'order': 'desc', 'per_page': limit},
    )
    if not isinstance(payload, dict) or not isinstance(payload.get('items'), list):
        provider_status = {
            **status,
            'message': status.get('error', 'GitHub returned an unsupported search response.'),
        }
        return {
            'query': query,
            'repositories': [],
            'provider_status': provider_status,
            'disclaimer': _DISCLAIMER,
        }

    project_tokens = _tokens(' '.join([
        project.get('title') or '',
        project.get('description') or '',
        project.get('domain') or '',
        ' '.join(project.get('technologies') or []),
    ]))
    repositories = [
        _repository_record(item, project, project_tokens)
        for item in payload['items'] if isinstance(item, dict)
    ]
    provider_status = {**status, 'status': 'available', 'total_count': payload.get('total_count', 0)}
    for repository, raw in zip(repositories, [item for item in payload['items'] if isinstance(item, dict)]):
        owner = raw.get('owner') or {}
        owner_name = owner.get('login')
        repo_name = raw.get('name')
        if not owner_name or not repo_name:
            repository['maintenance_risk'] = _maintenance_risk(raw, None)
            continue
        path = f'/repos/{quote(owner_name, safe="")}/{quote(repo_name, safe="")}'
        release_payload, release_status = _github_get(f'{path}/releases/latest')
        repository['metadata_status']['release'] = release_status['status']
        if isinstance(release_payload, dict):
            repository['release'] = {
                'name': release_payload.get('name'),
                'tag_name': release_payload.get('tag_name'),
                'published_at': release_payload.get('published_at'),
                'url': release_payload.get('html_url'),
                'prerelease': bool(release_payload.get('prerelease')),
            }
        if release_status.get('status') == 'rate_limited':
            provider_status = {**release_status, 'message': release_status['error'], 'partial_results': True}
            repository['maintenance_risk'] = _maintenance_risk(
                raw, repository['release'], release_status=release_status['status']
            )
            break
        if release_status.get('status') == 'unavailable':
            provider_status = {
                **release_status,
                'message': release_status.get('error', 'Some GitHub repository metadata is unavailable.'),
                'partial_results': True,
            }

        issues_payload, issues_status = _github_get(
            f'{path}/issues',
            params={'state': 'open', 'sort': 'updated', 'direction': 'desc', 'per_page': 5},
        )
        repository['metadata_status']['issues'] = issues_status['status']
        if isinstance(issues_payload, list):
            recent = [
                {
                    'title': issue.get('title'),
                    'url': issue.get('html_url'),
                    'updated_at': issue.get('updated_at'),
                    'comments': issue.get('comments', 0),
                }
                for issue in issues_payload
                if isinstance(issue, dict) and 'pull_request' not in issue
            ][:3]
            repository['issues'] = {
                'open_count': raw.get('open_issues_count', 0),
                'recent': recent,
            }
        if issues_status.get('status') == 'rate_limited':
            provider_status = {**issues_status, 'message': issues_status['error'], 'partial_results': True}
            repository['maintenance_risk'] = _maintenance_risk(
                raw, repository['release'], release_status=release_status['status']
            )
            break
        if issues_status.get('status') == 'unavailable':
            provider_status = {
                **issues_status,
                'message': issues_status.get('error', 'Some GitHub repository metadata is unavailable.'),
                'partial_results': True,
            }
        repository['maintenance_risk'] = _maintenance_risk(
            raw, repository['release'], release_status=release_status['status']
        )

    return {
        'query': query,
        'repositories': repositories,
        'provider_status': provider_status,
        'disclaimer': _DISCLAIMER,
    }


_DISCLAIMER = (
    'Repository similarity compares public project and implementation metadata only. '
    'It is not an academic novelty, prior-art, or patentability assessment.'
)
