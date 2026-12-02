import copy
import json
import logging
import re
import secrets
import smtplib
from datetime import date, datetime, timedelta, timezone
import hashlib
from urllib.parse import urlparse

from authlib.integrations.flask_client import OAuth
from flask import Flask, g, jsonify, make_response, redirect, request, session, url_for
from flask_cors import CORS
import mysql.connector
from werkzeug.exceptions import RequestEntityTooLarge
from config import Config
from services.analysis import (
    analyze,
    apply_research_gap_evidence,
    prepare_research_gaps,
)
from services.claim_verification import (
    METHODOLOGY as CLAIM_VERIFICATION_METHODOLOGY,
    citation_identity,
    select_evidence,
    verification_result,
)
from services.document_ingestion import (
    DocumentIngestionError,
    MAX_DOCUMENT_BYTES,
    extract_document,
    fetch_public_document,
)
from services.evaluation import (
    calculate_evaluation,
    validate_evaluation_evidence,
)
from services.recommendations import generate_recommendations
from services.novelty_search import search_novelty_sources
from services.github_repositories import search_repositories
from services.paper_review import extract_paper_review
from services.report_export import (
    build_report,
    missing_export_requirements,
    render_bibtex,
    render_html,
    render_markdown,
    render_pdf,
    render_ris,
    render_zotero,
)
from services.collaboration import normalize_email, send_project_invite, token_digest
from services.experiment_plans import (
    build_milestone_roadmap,
    decode_plan_data,
    render_experiment_plan_markdown,
    validate_experiment_plan,
)
from services.workload_estimator import (
    EstimatorConfigurationError,
    estimate_workload,
)
from services.alert_subscriptions import (
    alert_provider_options,
    process_alert,
    validate_alert_input,
)
from services.project_feedback import (
    load_preferences,
    prepare_feedback,
    rank_items,
)

app = Flask(__name__)
app.config.from_object(Config)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE='Lax',
)
app.config['MAX_CONTENT_LENGTH'] = MAX_DOCUMENT_BYTES + 1024 * 1024
CORS(app, origins=Config.CORS_ORIGINS.split(','), supports_credentials=True)
logger = logging.getLogger(__name__)

oauth = OAuth(app)
if Config.OIDC_DISCOVERY_URL and Config.OIDC_CLIENT_ID and Config.OIDC_CLIENT_SECRET:
    oauth.register(
        name='oidc',
        client_id=Config.OIDC_CLIENT_ID,
        client_secret=Config.OIDC_CLIENT_SECRET,
        server_metadata_url=Config.OIDC_DISCOVERY_URL,
        client_kwargs={'scope': 'openid email profile'},
    )


def db():
    return mysql.connector.connect(**Config.MYSQL)


def _oidc_configured():
    secret_key = app.config.get('SECRET_KEY', '')
    discovery = urlparse(Config.OIDC_DISCOVERY_URL)
    callback = urlparse(Config.OIDC_REDIRECT_URI)
    local_hosts = {'localhost', '127.0.0.1', '::1'}

    def secure_oidc_url(parsed):
        return (
            parsed.scheme == 'https'
            or (parsed.scheme == 'http' and parsed.hostname in local_hosts)
        )

    return bool(
        Config.OIDC_DISCOVERY_URL
        and Config.OIDC_CLIENT_ID
        and Config.OIDC_CLIENT_SECRET
        and Config.OIDC_REDIRECT_URI
        and secure_oidc_url(discovery)
        and secure_oidc_url(callback)
        and len(secret_key) >= 32
        and secret_key not in {'dev-only-change-me', 'change-me', 'replace-with-at-least-32-random-characters'}
        and not secret_key.startswith('replace-with-')
    )


def _current_user():
    user_id = session.get('user_id')
    if not user_id:
        return None
    connection = db()
    cursor = connection.cursor(dictionary=True)
    try:
        cursor.execute(
            'SELECT id, email, display_name FROM users WHERE id=%s',
            (user_id,),
        )
        return cursor.fetchone()
    finally:
        cursor.close()
        connection.close()


def _project_membership(project_id, user_id):
    connection = db()
    cursor = connection.cursor(dictionary=True)
    try:
        cursor.execute(
            'SELECT pm.member_role AS role, p.sharing_enabled FROM projects p '
            'JOIN project_members pm ON pm.project_id=p.id '
            'WHERE p.id=%s AND pm.user_id=%s',
            (project_id, user_id),
        )
        return cursor.fetchone()
    finally:
        cursor.close()
        connection.close()


def _record_activity(cursor, project_id, actor_id, action, target_type=None, target_key=None, details=None):
    cursor.execute(
        'INSERT INTO project_activity(project_id, actor_id, action, target_type, target_key, details) '
        'VALUES(%s, %s, %s, %s, %s, %s)',
        (
            project_id,
            actor_id,
            action,
            target_type,
            target_key,
            _json_text(details or {}),
        ),
    )


def _initialize_project_owner(cursor, project_id):
    current_user = getattr(g, 'current_user', None)
    if not current_user:
        if app.testing:
            return
        raise RuntimeError('Authenticated project owner is required.')
    cursor.execute(
        'INSERT INTO project_members(project_id, user_id, member_role, added_by) VALUES(%s, %s, %s, %s)',
        (project_id, current_user['id'], 'owner', current_user['id']),
    )
    _record_activity(
        cursor, project_id, current_user['id'], 'project_created',
        'project', str(project_id), {},
    )


@app.before_request
def enforce_project_privacy():
    if app.testing or request.method == 'OPTIONS':
        return None

    try:
        current_user = _current_user()
    except mysql.connector.Error:
        logger.exception('Could not validate authenticated user')
        return _error('authentication_unavailable', 'Authentication could not be verified.', 503)
    g.current_user = current_user

    path = request.path
    dataset_project_id = None
    if path == '/api/datasets/search':
        dataset_body = request.get_json(silent=True) or {} if request.method == 'POST' else request.args
        if isinstance(dataset_body, dict) or hasattr(dataset_body, 'get'):
            dataset_project_id = dataset_body.get('project_id')
    sensitive_path = (
        path in {'/api/projects', '/api/project-snapshots', '/api/project/analyze', '/api/project/snapshots'}
        or path.startswith('/api/projects/')
        or path.startswith('/api/me/feedback')
        or path.startswith('/api/project/report/')
        or path.startswith('/api/recommendations/')
        or (path == '/api/datasets/search' and dataset_project_id is not None)
        or ('/api/research/gaps/' in path and path.endswith('/review'))
    )
    if sensitive_path and not current_user:
        return _error('authentication_required', 'Sign in to access project collaboration data.', 401)

    protected_project_id = None
    role_required = None
    if path == '/api/projects':
        protected_project_id = request.args.get('project_id')
    elif path == '/api/project-snapshots':
        body = request.get_json(silent=True) or {} if request.method != 'GET' else {}
        protected_project_id = request.args.get('project_id') or body.get('project_id')
        if protected_project_id is None:
            return _error('project_scope_required', 'A project_id is required to access snapshot history.', 400)
        if request.method != 'GET':
            role_required = {'owner', 'student'}
    elif path == '/api/project/analyze':
        body = request.get_json(silent=True) or {}
        protected_project_id = body.get('project_id')
        if protected_project_id is not None:
            role_required = {'owner', 'student'}
    elif path == '/api/project/snapshots':
        role_required = {'owner', 'student'}
    elif path.startswith('/api/projects/'):
        match = re.match(r'^/api/projects/(\d+)(?:/|$)', path)
        if match:
            protected_project_id = match.group(1)
            if '/hardware-scenarios' in path and request.method in {'POST', 'DELETE'}:
                role_required = {'owner', 'student', 'advisor'}
            elif '/hardware-estimates' in path and request.method == 'POST':
                role_required = {'owner', 'student', 'advisor'}
            elif '/alerts' in path and request.method in {'POST', 'PUT', 'PATCH', 'DELETE'}:
                role_required = {'owner', 'student', 'advisor'}
            elif (
                (
                    request.method == 'DELETE'
                    and '/repository-references' not in path
                    and '/feedback' not in path
                )
                or path.endswith('/archive')
            ):
                role_required = {'owner'}
            elif '/experiment-plans' in path and request.method in {'POST', 'PUT', 'DELETE'}:
                role_required = {'owner', 'student', 'advisor'}
            elif '/repository-references' in path and request.method in {'POST', 'DELETE'}:
                role_required = {'owner', 'student', 'advisor'}
            elif path.endswith('/restore') or (
                path.endswith('/comments') and request.method == 'POST'
            ):
                role_required = {'owner', 'student', 'advisor'}
    elif path == '/api/datasets/search':
        protected_project_id = dataset_project_id
    elif path.startswith('/api/project/report/'):
        match = re.match(r'^/api/project/report/(\d+)$', path)
        if match:
            protected_project_id = match.group(1)
    elif path.startswith('/api/recommendations/'):
        match = re.match(r'^/api/recommendations/(\d+)/(?:decision|decisions)$', path)
        if match:
            connection = None
            cursor = None
            try:
                connection = db()
                cursor = connection.cursor(dictionary=True)
                cursor.execute(
                    'SELECT project_id FROM project_recommendations WHERE id=%s',
                    (int(match.group(1)),),
                )
                recommendation = cursor.fetchone()
                if recommendation and recommendation.get('project_id') is not None:
                    protected_project_id = recommendation['project_id']
                    if request.method == 'POST':
                        role_required = {'owner', 'student', 'advisor'}
            except mysql.connector.Error:
                logger.exception('Could not resolve project recommendation access')
                return _error('authorization_unavailable', 'Recommendation access could not be checked.', 503)
            finally:
                if cursor:
                    cursor.close()
                if connection:
                    connection.close()
    elif '/api/research/gaps/' in path and path.endswith('/review'):
        body = request.get_json(silent=True) or {}
        snapshot_id = body.get('snapshot_id')
        if not snapshot_id:
            return _error('validation_error', 'snapshot_id is required for project review.', 400)
        if request.method == 'POST':
            role_required = {'owner', 'student', 'advisor'}
        connection = None
        cursor = None
        try:
            connection = db()
            cursor = connection.cursor(dictionary=True)
            cursor.execute(
                'SELECT project_id FROM project_analysis_snapshots WHERE id=%s',
                (snapshot_id,),
            )
            snapshot_row = cursor.fetchone()
            protected_project_id = snapshot_row['project_id'] if snapshot_row else -1
        except mysql.connector.Error:
            logger.exception('Could not resolve project snapshot for review authorization')
            return _error('authorization_unavailable', 'Project review access could not be checked.', 503)
        finally:
            if cursor:
                cursor.close()
            if connection:
                connection.close()

    needs_auth = (
        protected_project_id is not None
        or path in {'/api/projects', '/api/project-snapshots', '/api/project/analyze', '/api/project/snapshots'}
        or path.startswith('/api/projects/')
        or path.startswith('/api/me/feedback')
        or path.startswith('/api/project/report/')
        or path.startswith('/api/recommendations/')
    )
    if not needs_auth:
        return None
    if not current_user:
        return _error('authentication_required', 'Sign in to access project collaboration data.', 401)
    if request.method in {'POST', 'PUT', 'PATCH', 'DELETE'}:
        csrf_response = _check_csrf()
        if csrf_response is not None:
            return csrf_response
    if protected_project_id is not None:
        try:
            project_id = int(protected_project_id)
        except (TypeError, ValueError):
            return _error('validation_error', 'project_id must be a positive integer.', 400)
        try:
            membership = _project_membership(project_id, current_user['id'])
        except mysql.connector.Error:
            logger.exception('Could not verify project membership')
            return _error('authorization_unavailable', 'Project membership could not be checked.', 503)
        if not membership:
            return _error('not_found', 'Project not found.', 404)
        if role_required and membership['role'] not in role_required:
            return _error('forbidden', 'Your project role cannot perform this action.', 403)
        g.project_role = membership['role']
    return None


def _check_csrf():
    expected = session.get('csrf_token')
    supplied = request.headers.get('X-CSRF-Token')
    if not expected or not supplied or not secrets.compare_digest(expected, supplied):
        return _error('csrf_failed', 'Request security token is missing or invalid.', 403)
    return None


@app.after_request
def harden_response(response):
    response.headers.setdefault('Referrer-Policy', 'no-referrer')
    response.headers.setdefault('X-Content-Type-Options', 'nosniff')
    if (
        request.path.startswith('/api/auth/')
        or request.path.startswith('/api/projects')
        or request.path.startswith('/api/me/feedback')
        or request.path.startswith('/api/project/')
        or request.path.startswith('/api/project-snapshots')
        or request.path.startswith('/api/recommendations/')
        or request.path == '/api/datasets/search'
        or ('/api/research/gaps/' in request.path and request.path.endswith('/review'))
    ):
        response.headers['Cache-Control'] = 'no-store'
    return response


# Demo records are process-local and are used only when the MySQL connection fails.
_demo_snapshots = []
_demo_sources = {}
_demo_evidence = []
_demo_verifications = []
_demo_evidence_reviews = []
_demo_gap_reviews = []
_demo_recommendations = {}
_demo_recommendation_decisions = []
_demo_documents = {}
_demo_paper_reviews = {}
_demo_ids = {
    'snapshot': 0, 'source': 0, 'evidence': 0, 'claim': 0,
    'verification': 0, 'review': 0, 'recommendation': 0,
    'recommendation_decision': 0, 'paper_review': 0, 'gap_review': 0,
}
_demo_document_id = 0


def _error(code, message, status, details=None):
    error = {'code': code, 'message': message}
    if details is not None:
        error['details'] = details
    return jsonify({'error': error}), status


def _is_object(value):
    return isinstance(value, dict)


def _required_text(data, field, max_length=None):
    value = data.get(field)
    if not isinstance(value, str) or not value.strip():
        return None, f'{field} must be a non-empty string'
    value = value.strip()
    if max_length is not None and len(value) > max_length:
        return None, f'{field} must be {max_length} characters or fewer'
    return value, None


def _confidence(value, field='confidence'):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 1:
        return None, f'{field} must be a number between 0 and 1'
    return float(value), None


def _validate_claim(claim, index):
    prefix = f'claims[{index}]'
    if not _is_object(claim):
        return None, f'{prefix} must be an object'
    claim_text, error = _required_text(claim, 'claim_text')
    if error:
        return None, f'{prefix}.{error}'
    category, error = _required_text(claim, 'category', 120)
    if error:
        return None, f'{prefix}.{error}'
    evidence_ids = claim.get('supporting_evidence_ids', [])
    if (not isinstance(evidence_ids, list) or
            any(type(value) is not int or value < 1 for value in evidence_ids)):
        return None, f'{prefix}.supporting_evidence_ids must be an array of positive integer IDs'
    confidence, error = _confidence(claim.get('confidence'))
    if error:
        return None, f'{prefix}.{error}'
    status = claim.get('verification_status', 'unverified')
    valid_statuses = {'unverified', 'verified', 'partially_supported', 'unsupported', 'rejected'}
    if not isinstance(status, str) or status not in valid_statuses:
        return None, f'{prefix}.verification_status must be one of {sorted(valid_statuses)}'
    return {
        'claim_text': claim_text,
        'category': category,
        'supporting_evidence_ids': evidence_ids,
        'confidence': confidence,
        'verification_status': status,
    }, None


def _validate_snapshot(data):
    if not _is_object(data):
        return None, 'Request body must be a JSON object'
    project = data.get('project')
    analysis_data = data.get('analysis')
    if not _is_object(project) or not project:
        return None, 'project must be a non-empty object'
    if not _is_object(analysis_data):
        return None, 'analysis must be an object'
    version = data.get('version', '1')
    if isinstance(version, bool) or not isinstance(version, (str, int)) or not str(version).strip():
        return None, 'version must be a non-empty string or integer'
    if len(str(version)) > 64:
        return None, 'version must be 64 characters or fewer'
    project_id = project.get('id')
    if project_id is not None and (type(project_id) is not int or project_id < 1):
        return None, 'project.id must be a positive integer when provided'
    claims = data.get('claims', [])
    if not isinstance(claims, list):
        return None, 'claims must be an array'
    validated_claims = []
    for index, claim in enumerate(claims):
        validated, error = _validate_claim(claim, index)
        if error:
            return None, error
        validated_claims.append(validated)
    return {
        'project': project,
        'analysis': analysis_data,
        'version': str(version),
        'project_id': project_id,
        'claims': validated_claims,
    }, None


def _validate_source(source):
    if not _is_object(source):
        return None, 'source must be an object'
    title, error = _required_text(source, 'title')
    if error:
        return None, f'source.{error}'
    authors = source.get('authors', [])
    if not isinstance(authors, list) or any(not isinstance(author, str) for author in authors):
        return None, 'source.authors must be an array of strings'
    year = source.get('year')
    if year is not None and (type(year) is not int or year < 1000 or year > 3000):
        return None, 'source.year must be an integer between 1000 and 3000'
    for field in ('doi', 'url', 'abstract'):
        value = source.get(field)
        if value is not None and not isinstance(value, str):
            return None, f'source.{field} must be a string or null'
    provider, error = _required_text(source, 'source_provider', 80)
    if error:
        return None, f'source.{error}'
    return {
        'title': title,
        'authors': authors,
        'year': year,
        'doi': source.get('doi'),
        'url': source.get('url'),
        'abstract': source.get('abstract'),
        'source_provider': provider,
    }, None


def _validate_evidence(data):
    if not _is_object(data):
        return None, 'Request body must be a JSON object'
    source_id = data.get('source_id')
    source = None
    if source_id is not None:
        if type(source_id) is not int or source_id < 1:
            return None, 'source_id must be a positive integer'
        if data.get('source') is not None:
            return None, 'Provide either source_id or source, not both'
    else:
        source, error = _validate_source(data.get('source'))
        if error:
            return None, error
    quoted_text, error = _required_text(data, 'quoted_text')
    if error:
        return None, error
    location, error = _required_text(data, 'page_or_section')
    if error:
        return None, error
    claim_type, error = _required_text(data, 'claim_type', 120)
    if error:
        return None, error
    confidence, error = _confidence(data.get('confidence'))
    if error:
        return None, error
    return {
        'source_id': source_id,
        'source': source,
        'quoted_text': quoted_text,
        'page_or_section': location,
        'claim_type': claim_type,
        'confidence': confidence,
    }, None


def _next_demo_id(kind):
    _demo_ids[kind] += 1
    return _demo_ids[kind]


def _decode_json(value):
    if isinstance(value, str):
        return json.loads(value)
    return value


def _iso_timestamp(value):
    return value.isoformat() if hasattr(value, 'isoformat') else value


def _document_response(document, include_text=True):
    result = {
        'id': document['id'],
        'title': document.get('title'),
        'filename': document['filename'],
        'source_url': document.get('source_url'),
        'content_type': document.get('content_type'),
        'authors': document.get('authors', []),
        'year': document.get('year'),
        'doi': document.get('doi'),
        'abstract': document.get('abstract'),
        'status': document['status'],
        'error': document.get('error'),
        'created_at': document['created_at'],
        'updated_at': document['updated_at'],
        'sections': document.get('sections', []),
    }
    if include_text:
        result['full_text'] = document.get('full_text', '')
    return result


def _source_from_document(document):
    authors = document.get('authors') or []
    if isinstance(authors, str):
        authors = _decode_json(authors)
    return {
        'id': None,
        'title': document.get('title') or document.get('filename') or 'Untitled source',
        'authors': authors or [],
        'year': document.get('year'),
        'doi': document.get('doi'),
        'url': document.get('source_url'),
        'abstract': document.get('abstract'),
        'source_provider': 'document_ingestion',
    }


def _document_passages(document, sections):
    source = _source_from_document(document)
    passages = []
    for section in sections:
        section_name = (section.get('section') or section.get('section_title') or 'Document').strip()
        page_number = section.get('page_number')
        location = f'Page {page_number}, section {section_name}' if page_number else f'Section {section_name}'
        passages.append({
            'quoted_text': section.get('text') or section.get('content') or '',
            'page_or_section': location[:500],
            'claim_type': 'claim_support',
            'source': source,
            'document_id': document.get('id'),
        })
    return passages


def _demo_verification_passages():
    passages = []
    for document in _demo_documents.values():
        if document.get('status') != 'completed':
            continue
        sections = document.get('sections') or [{
            'section': 'Document',
            'page_number': None,
            'text': document.get('full_text', ''),
        }]
        passages.extend(_document_passages(document, sections))
    for evidence in _demo_evidence:
        passages.append({
            'quoted_text': evidence['quoted_text'],
            'page_or_section': evidence['page_or_section'],
            'claim_type': evidence['claim_type'],
            'source_id': evidence['source_id'],
            'source': evidence['source'],
            '_existing_evidence_id': evidence['id'],
        })
    return passages


def _mysql_verification_passages(cursor, claim_text):
    cursor.execute(
        'SELECT d.id AS document_id, d.title, d.filename, d.source_url, d.authors, d.year, d.doi, '
        'd.abstract, s.section_title, s.page_number, LEFT(s.content, 50000) AS content '
        'FROM document_sections s JOIN ingested_documents d ON d.id=s.document_id '
        'WHERE d.status=%s AND (MATCH(s.content) AGAINST(%s IN NATURAL LANGUAGE MODE) '
        'OR MATCH(d.full_text) AGAINST(%s IN NATURAL LANGUAGE MODE) OR d.title LIKE %s) '
        'ORDER BY d.created_at DESC LIMIT 100',
        ('completed', claim_text, claim_text, f'%{claim_text[:150]}%'),
    )
    passages = []
    for row in cursor.fetchall():
        sections = [{
            'section_title': row['section_title'],
            'page_number': row['page_number'],
            'content': row['content'],
        }]
        document = {
            'id': row['document_id'],
            'title': row['title'],
            'filename': row['filename'],
            'source_url': row['source_url'],
            'authors': row['authors'],
            'year': row['year'],
            'doi': row['doi'],
            'abstract': row['abstract'],
        }
        passages.extend(_document_passages(document, sections))
    cursor.execute(
        'SELECT e.id AS evidence_id, e.source_id, e.quoted_text, e.page_or_section, e.claim_type, '
        's.title, s.authors, s.year, s.doi, s.url, s.abstract, s.source_provider '
        'FROM evidence_records e JOIN evidence_sources s ON s.id=e.source_id '
        'ORDER BY e.created_at DESC LIMIT 200'
    )
    for row in cursor.fetchall():
        passages.append({
            'quoted_text': row['quoted_text'],
            'page_or_section': row['page_or_section'],
            'claim_type': row['claim_type'],
            'source_id': row['source_id'],
            'source': {
                'id': row['source_id'],
                'title': row['title'],
                'authors': _decode_json(row['authors']) or [],
                'year': row['year'],
                'doi': row['doi'],
                'url': row['url'],
                'abstract': row['abstract'],
                'source_provider': row['source_provider'],
            },
            '_existing_evidence_id': row['evidence_id'],
        })
    return passages


def _normalized_doi(value):
    value = (value or '').strip().casefold()
    for prefix in ('https://doi.org/', 'http://doi.org/', 'https://dx.doi.org/', 'http://dx.doi.org/'):
        if value.startswith(prefix):
            return value[len(prefix):]
    return value


def _normalized_quote(value):
    return ' '.join((value or '').casefold().split())


def _demo_evaluation_records(evidence_ids):
    latest_reviews = {}
    for review in reversed(_demo_evidence_reviews):
        latest_reviews.setdefault(review['evidence_id'], review['decision'])
    verified_evidence = {}
    for verification in reversed(_demo_verifications):
        if verification['status'] != 'verified':
            continue
        for evidence in verification['evidence']:
            verified_evidence.setdefault(
                evidence['id'], evidence.get('relevance_score', evidence.get('confidence', 0))
            )
    records = {}
    for evidence in _demo_evidence:
        if evidence['id'] not in evidence_ids:
            continue
        records[evidence['id']] = {
            'source_id': evidence['source_id'],
            'confidence': evidence.get('confidence', 0),
            'review_decision': latest_reviews.get(evidence['id']),
            'verification_status': 'verified' if evidence['id'] in verified_evidence else None,
            'verification_relevance': verified_evidence.get(evidence['id'], 0),
        }
    return records


def _load_evaluation_records(assignments):
    evidence_ids = sorted({
        item['evidence_id']
        for metric_items in assignments.values()
        for item in metric_items
    })
    if not evidence_ids:
        return {}
    placeholders = ', '.join(['%s'] * len(evidence_ids))
    try:
        connection = db()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            'SELECT e.id, e.source_id, e.confidence FROM evidence_records e '
            f'WHERE e.id IN ({placeholders})',
            tuple(evidence_ids),
        )
        records = {
            row['id']: {
                'source_id': row['source_id'],
                'confidence': float(row['confidence']),
                'review_decision': None,
                'verification_status': None,
                'verification_relevance': 0.0,
            }
            for row in cursor.fetchall()
        }
        if records:
            found_ids = sorted(records)
            found_placeholders = ', '.join(['%s'] * len(found_ids))
            cursor.execute(
                'SELECT evidence_id, decision FROM evidence_reviews '
                f'WHERE evidence_id IN ({found_placeholders}) ORDER BY created_at DESC, id DESC',
                tuple(found_ids),
            )
            for row in cursor.fetchall():
                records[row['evidence_id']]['review_decision'] = (
                    records[row['evidence_id']]['review_decision'] or row['decision']
                )
            cursor.execute(
                'SELECT ve.evidence_id, ve.relevance_score FROM verification_evidence ve '
                'JOIN claim_verifications cv ON cv.id=ve.verification_id '
                f'WHERE ve.evidence_id IN ({found_placeholders}) '
                'AND cv.verification_status=%s ORDER BY cv.created_at DESC, cv.id DESC',
                tuple(found_ids) + ('verified',),
            )
            for row in cursor.fetchall():
                record = records[row['evidence_id']]
                record['verification_status'] = 'verified'
                if record['verification_relevance'] == 0:
                    record['verification_relevance'] = float(row['relevance_score'])
        cursor.close()
        connection.close()
        return records
    except mysql.connector.Error:
        return _demo_evaluation_records(set(evidence_ids))


def _source_from_mysql_row(row):
    return {
        'id': row['id'],
        'title': row['title'],
        'authors': _decode_json(row['authors']) or [],
        'year': row['year'],
        'doi': row['doi'],
        'url': row['url'],
        'abstract': row['abstract'],
        'source_provider': row['source_provider'],
    }


def _mysql_get_or_create_source(cursor, candidate):
    source = candidate['source']
    if candidate.get('source_id') is not None:
        return source['id'], source
    doi = _normalized_doi(source.get('doi'))
    if doi:
        cursor.execute(
            'SELECT id, title, authors, year, doi, url, abstract, source_provider '
            'FROM evidence_sources WHERE LOWER(doi) IN (%s, %s, %s) LIMIT 1',
            (doi, f'https://doi.org/{doi}', f'http://doi.org/{doi}'),
        )
    elif source.get('url'):
        cursor.execute(
            'SELECT id, title, authors, year, doi, url, abstract, source_provider '
            'FROM evidence_sources WHERE url=%s LIMIT 1',
            (source['url'],),
        )
    else:
        cursor.execute(
            'SELECT id, title, authors, year, doi, url, abstract, source_provider '
            'FROM evidence_sources WHERE LOWER(title)=LOWER(%s) AND source_provider=%s '
            'AND doi IS NULL AND url IS NULL LIMIT 1',
            (source['title'], source['source_provider']),
        )
    existing = cursor.fetchone()
    if existing is not None:
        existing_source = _source_from_mysql_row(existing)
        return existing_source['id'], existing_source
    cursor.execute(
        'INSERT INTO evidence_sources(title, authors, year, doi, url, abstract, source_provider) '
        'VALUES(%s, %s, %s, %s, %s, %s, %s)',
        (source['title'], json.dumps(source.get('authors') or []), source.get('year'),
         source.get('doi'), source.get('url'), source.get('abstract'), source['source_provider']),
    )
    source_id = cursor.lastrowid
    return source_id, {**source, 'id': source_id}


def _mysql_get_or_create_evidence(cursor, candidate, source_id, source):
    existing_id = candidate.get('_existing_evidence_id')
    if existing_id is not None:
        return existing_id
    cursor.execute(
        'SELECT id, quoted_text FROM evidence_records WHERE source_id=%s ORDER BY id DESC LIMIT 300',
        (source_id,),
    )
    normalized_quote = _normalized_quote(candidate['quoted_text'])
    for row in cursor.fetchall():
        if _normalized_quote(row['quoted_text']) == normalized_quote:
            return row['id']
    cursor.execute(
        'INSERT INTO evidence_records(source_id, quoted_text, page_or_section, claim_type, confidence) '
        'VALUES(%s, %s, %s, %s, %s)',
        (source_id, candidate['quoted_text'], candidate['page_or_section'],
         candidate.get('claim_type', 'claim_support'), candidate['relevance_score']),
    )
    return cursor.lastrowid


def _write_mysql_verification(connection, cursor, claim_text, category, result, selected, duplicates):
    created_at = datetime.now(timezone.utc).isoformat()
    cursor.execute(
        'INSERT INTO claim_verifications(claim_text, category, verification_status, confidence, rationale, '
        'methodology, duplicate_citations_removed) VALUES(%s, %s, %s, %s, %s, %s, %s)',
        (claim_text, category, result['status'], result['confidence'], result['rationale'],
         json.dumps(result['methodology']), json.dumps(duplicates)),
    )
    verification_id = cursor.lastrowid
    response_evidence = []
    for candidate in selected:
        source_id, source = _mysql_get_or_create_source(cursor, candidate)
        evidence_id = _mysql_get_or_create_evidence(cursor, candidate, source_id, source)
        cursor.execute(
            'INSERT INTO verification_evidence(verification_id, evidence_id, relevance_score, matched_terms) '
            'VALUES(%s, %s, %s, %s)',
            (verification_id, evidence_id, candidate['relevance_score'], json.dumps(candidate['matched_terms'])),
        )
        response_evidence.append({
            'id': evidence_id,
            'source_id': source_id,
            'quoted_text': candidate['quoted_text'],
            'page_or_section': candidate['page_or_section'],
            'claim_type': candidate.get('claim_type', 'claim_support'),
            'confidence': candidate['relevance_score'],
            'relevance_score': candidate['relevance_score'],
            'matched_terms': candidate['matched_terms'],
            'source': source,
        })
    connection.commit()
    return {
        'id': verification_id,
        'claim_text': claim_text,
        'category': category,
        'status': result['status'],
        'confidence': result['confidence'],
        'rationale': result['rationale'],
        'methodology': result['methodology'],
        'evidence': response_evidence,
        'duplicate_citations_removed': duplicates,
        'created_at': created_at,
    }


def _demo_get_or_create_source(source):
    identity = citation_identity(source)
    for existing in _demo_sources.values():
        if citation_identity(existing) == identity:
            return existing['id'], existing
    source_record = dict(source)
    source_record['id'] = _next_demo_id('source')
    _demo_sources[source_record['id']] = source_record
    return source_record['id'], source_record


def _write_demo_verification(claim_text, category, result, selected, duplicates):
    response_evidence = []
    for candidate in selected:
        source_id, source = _demo_get_or_create_source(candidate['source'])
        evidence_id = candidate.get('_existing_evidence_id')
        matching_evidence = None
        if evidence_id is not None:
            matching_evidence = next(
                (item for item in _demo_evidence if item['id'] == evidence_id),
                None,
            )
        if matching_evidence is None:
            normalized_quote = _normalized_quote(candidate['quoted_text'])
            matching_evidence = next(
                (
                    item for item in _demo_evidence
                    if item['source_id'] == source_id and
                    _normalized_quote(item['quoted_text']) == normalized_quote
                ),
                None,
            )
        if matching_evidence is None:
            evidence_id = _next_demo_id('evidence')
            matching_evidence = {
                'id': evidence_id,
                'source_id': source_id,
                'quoted_text': candidate['quoted_text'],
                'page_or_section': candidate['page_or_section'],
                'claim_type': candidate.get('claim_type', 'claim_support'),
                'confidence': candidate['relevance_score'],
                'source': source,
                'created_at': datetime.now(timezone.utc).isoformat(),
            }
            _demo_evidence.append(matching_evidence)
        response_evidence.append({
            'id': matching_evidence['id'],
            'source_id': source_id,
            'quoted_text': candidate['quoted_text'],
            'page_or_section': candidate['page_or_section'],
            'claim_type': matching_evidence['claim_type'],
            'confidence': candidate['relevance_score'],
            'relevance_score': candidate['relevance_score'],
            'matched_terms': candidate['matched_terms'],
            'source': source,
        })
    verification = {
        'id': _next_demo_id('verification'),
        'claim_text': claim_text,
        'category': category,
        'status': result['status'],
        'confidence': result['confidence'],
        'rationale': result['rationale'],
        'methodology': result['methodology'],
        'evidence': response_evidence,
        'duplicate_citations_removed': duplicates,
        'created_at': datetime.now(timezone.utc).isoformat(),
    }
    _demo_verifications.append(verification)
    return verification


def _set_document_failed(document, message):
    document['status'] = 'failed'
    document['error'] = message
    document['updated_at'] = datetime.now(timezone.utc).isoformat()


def _store_document(data, filename, content_type, source_url=None):
    global _demo_document_id
    timestamp = datetime.now(timezone.utc).isoformat()
    document = {
        'id': None,
        'filename': filename,
        'source_url': source_url,
        'content_type': content_type,
        'status': 'processing',
        'error': None,
        'created_at': timestamp,
        'updated_at': timestamp,
        'sections': [],
    }
    mode = 'mysql'
    connection = None
    try:
        connection = db()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            'INSERT INTO ingested_documents(filename, source_url, content_type, status) '
            'VALUES(%s, %s, %s, %s)',
            (filename, source_url, content_type, 'processing'),
        )
        document['id'] = cursor.lastrowid
        connection.commit()
        cursor.close()
    except mysql.connector.Error:
        mode = 'demo'
        if connection is not None and connection.is_connected():
            connection.close()
        _demo_document_id += 1
        document['id'] = f'demo-{_demo_document_id}'
        _demo_documents[document['id']] = document
    else:
        connection.close()
    try:
        extracted = extract_document(data, filename, content_type)
    except DocumentIngestionError as error:
        _set_document_failed(document, str(error))
        if mode == 'mysql':
            try:
                connection = db()
                cursor = connection.cursor()
                cursor.execute(
                    'UPDATE ingested_documents SET status=%s, error_message=%s WHERE id=%s',
                    ('failed', document['error'], document['id']),
                )
                connection.commit()
                cursor.close()
                connection.close()
            except mysql.connector.Error:
                mode = 'demo'
                document['id'] = f'demo-{_demo_document_id + 1}'
                _demo_document_id += 1
                _demo_documents[document['id']] = document
        return document, mode, error
    document.update(extracted)
    document['status'] = 'completed'
    document['error'] = None
    document['updated_at'] = datetime.now(timezone.utc).isoformat()
    if mode == 'mysql':
        try:
            connection = db()
            cursor = connection.cursor()
            cursor.execute(
                'UPDATE ingested_documents SET title=%s, authors=%s, year=%s, doi=%s, abstract=%s, '
                'full_text=%s, content_type=%s, status=%s, error_message=NULL WHERE id=%s',
                (document['title'], json.dumps(document['authors']), document['year'], document['doi'],
                 document['abstract'], document['full_text'], document['content_type'], 'completed', document['id']),
            )
            for section in document['sections']:
                cursor.execute(
                    'INSERT INTO document_sections(document_id, section_title, page_number, content) '
                    'VALUES(%s, %s, %s, %s)',
                    (document['id'], section['section'], section['page_number'], section['text']),
                )
            connection.commit()
            cursor.close()
            connection.close()
        except mysql.connector.Error:
            mode = 'demo'
            _demo_document_id += 1
            document['id'] = f'demo-{_demo_document_id}'
            _demo_documents[document['id']] = document
    else:
        _demo_documents[document['id']] = document
    return document, mode, None


@app.errorhandler(RequestEntityTooLarge)
def request_too_large(_error):
    return _error_response('file_too_large', 'Request exceeds the upload size limit', 413)


def _error_response(code, message, status, details=None):
    return _error(code, message, status, details)


def _json_value(value):
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return value
    return value


def _json_text(value):
    return json.dumps(value, ensure_ascii=False, default=str)


def _serialize_datetime(value):
    return value.isoformat() if isinstance(value, (datetime, date)) else value


def _source_status(analysis, mode='live'):
    papers = analysis.get('papers') or []
    errors = analysis.get('api_status') or {}
    source_counts = {}
    for paper in papers:
        source = paper.get('source') or 'Unknown'
        source_counts[source] = source_counts.get(source, 0) + 1

    return {
        source: {
            'status': 'demo' if mode == 'demo' else (
                'unavailable' if errors.get(key) else ('available' if source_counts.get(source) else 'no_results')
            ),
            'results': source_counts.get(source, 0),
            'error': errors.get(key),
        }
        for key, source in [('semantic_scholar', 'Semantic Scholar'), ('openalex', 'OpenAlex')]
    }


def _dataset_status():
    return {
        'status': 'not_searched',
        'source': 'Hugging Face Datasets',
        'results': 0,
        'message': 'Dataset discovery is performed separately on the Datasets tab.',
    }


def _load_snapshot(cursor, project_id, snapshot_id):
    cursor.execute(
        'SELECT id, project_id, version, mode, snapshot_data, source_status, dataset_status, '
        'archived, created_at FROM project_analysis_snapshots WHERE project_id=%s AND id=%s',
        (project_id, snapshot_id),
    )
    row = cursor.fetchone()
    if not row:
        return None

    snapshot_data = _json_value(row['snapshot_data']) or {}
    analysis = snapshot_data.get('analysis') or {}
    analysis.update({
        'project_id': row['project_id'],
        'snapshot_id': row['id'],
        'snapshot_version': row['version'],
        'analysis_mode': row['mode'],
        'source_status': _json_value(row['source_status']) or {},
        'dataset_status': _json_value(row['dataset_status']) or {},
    })
    research_gaps = analysis.get('research_gaps')
    if not isinstance(research_gaps, list):
        research_gaps = []
    gap_ids = [
        gap.get('gap_id')
        for gap in research_gaps
        if isinstance(gap, dict) and gap.get('gap_id')
    ]
    if gap_ids:
        cursor.execute(
            'SELECT gap_id, decision, reason, created_at FROM research_gap_reviews '
            'WHERE snapshot_id=%s ORDER BY created_at DESC, id DESC',
            (row['id'],),
        )
        latest_reviews = {}
        for review in cursor.fetchall():
            latest_reviews.setdefault(review['gap_id'], review)
        for gap in research_gaps:
            review = latest_reviews.get(gap.get('gap_id'))
            if review:
                gap['review_status'] = review['decision']
                gap['review_reason'] = review['reason']
                gap['reviewed_at'] = _serialize_datetime(review['created_at'])
    return {
        'id': row['id'],
        'project_id': row['project_id'],
        'version': row['version'],
        'mode': row['mode'],
        'created_at': _serialize_datetime(row['created_at']),
        'archived': bool(row['archived']),
        'source_status': _json_value(row['source_status']) or {},
        'dataset_status': _json_value(row['dataset_status']) or {},
        'project': snapshot_data.get('project', {}),
        'analysis': analysis,
    }


def _snapshot_error(error, status=503):
    logger.exception('Snapshot database operation failed')
    return jsonify({'error': error}), status


@app.get('/api/health')
def health():
    return jsonify({'status': 'ok'})


@app.get('/api/auth/session')
def auth_session():
    if not session.get('csrf_token'):
        session['csrf_token'] = secrets.token_urlsafe(32)
    user = None
    try:
        user = _current_user()
    except mysql.connector.Error:
        logger.exception('Could not load current user session')
        return _error('authentication_unavailable', 'Authentication could not be verified.', 503)
    if session.get('user_id') and user is None:
        session.clear()
        session['csrf_token'] = secrets.token_urlsafe(32)
    return jsonify({
        'user': user,
        'csrf_token': session['csrf_token'],
        'authentication_configured': _oidc_configured(),
        'invitation_email_configured': bool(Config.SMTP_HOST and Config.SMTP_FROM),
    })


@app.route('/api/auth/login', methods=['GET', 'POST'])
def auth_login():
    if not _oidc_configured():
        return _error('authentication_not_configured', 'OIDC authentication is not configured.', 503)
    invite_token = request.values.get('invite_token')
    if invite_token:
        if len(invite_token) > 256:
            return _error('invalid_invitation', 'Invitation token is invalid or expired.', 400)
        connection = None
        cursor = None
        try:
            connection = db()
            cursor = connection.cursor(dictionary=True)
            cursor.execute(
                'SELECT id FROM project_invites WHERE token_hash=%s AND accepted_at IS NULL '
                'AND revoked_at IS NULL AND expires_at>UTC_TIMESTAMP()',
                (token_digest(invite_token),),
            )
            if not cursor.fetchone():
                return _error('invalid_invitation', 'Invitation token is invalid or expired.', 400)
            session['invite_token_hash'] = token_digest(invite_token)
        except mysql.connector.Error:
            logger.exception('Could not validate project invitation')
            return _error('invitation_unavailable', 'Invitation could not be validated.', 503)
        finally:
            if cursor:
                cursor.close()
            if connection:
                connection.close()

    return oauth.create_client('oidc').authorize_redirect(Config.OIDC_REDIRECT_URI)


@app.get('/api/auth/callback')
def auth_callback():
    if not _oidc_configured():
        return _error('authentication_not_configured', 'OIDC authentication is not configured.', 503)
    try:
        client = oauth.create_client('oidc')
        token = client.authorize_access_token()
        claims = token.get('userinfo') or client.userinfo()
    except Exception:
        logger.exception('OIDC sign-in failed')
        return _error('authentication_failed', 'Identity provider sign-in failed.', 401)

    if hasattr(claims, 'to_dict'):
        claims = claims.to_dict()
    if not isinstance(claims, dict):
        return _error('authentication_failed', 'Identity provider returned invalid identity claims.', 401)
    issuer = claims.get('iss') or (client.server_metadata or {}).get('issuer')
    subject = claims.get('sub')
    email = normalize_email(claims.get('email'))
    email_verified = claims.get('email_verified') is True or str(claims.get('email_verified')).lower() == 'true'
    if (
        not isinstance(issuer, str) or not issuer.strip() or len(issuer) > 500
        or not isinstance(subject, str) or not subject or len(subject) > 255
        or not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', email) or len(email) > 320
        or not email_verified
    ):
        return _error('verified_email_required', 'A verified email and OIDC subject are required.', 403)

    display_name = claims.get('name') or claims.get('preferred_username') or email
    if not isinstance(display_name, str):
        display_name = email
    connection = None
    cursor = None
    try:
        connection = db()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            'SELECT id FROM users WHERE oidc_issuer=%s AND oidc_subject=%s FOR UPDATE',
            (issuer, subject),
        )
        user = cursor.fetchone()
        if user is None:
            cursor.execute('SELECT id FROM users WHERE email=%s FOR UPDATE', (email,))
            existing_email = cursor.fetchone()
            if existing_email:
                cursor.execute(
                    'UPDATE users SET oidc_issuer=%s, oidc_subject=%s, display_name=%s WHERE id=%s',
                    (issuer, subject, display_name[:255], existing_email['id']),
                )
                user = existing_email
            else:
                cursor.execute(
                    'INSERT INTO users(oidc_issuer, oidc_subject, email, display_name) '
                    'VALUES(%s, %s, %s, %s)',
                    (issuer, subject, email, display_name[:255]),
                )
                user = {'id': cursor.lastrowid}
        else:
            cursor.execute(
                'UPDATE users SET email=%s, display_name=%s WHERE id=%s',
                (email, display_name[:255], user['id']),
            )

        invite_hash = session.get('invite_token_hash')
        if invite_hash:
            cursor.execute(
                'SELECT i.id, i.project_id, i.email, i.invite_role AS role, i.invited_by, p.sharing_enabled '
                'FROM project_invites i JOIN projects p ON p.id=i.project_id '
                'WHERE i.token_hash=%s AND i.accepted_at IS NULL AND i.revoked_at IS NULL '
                'AND i.expires_at>UTC_TIMESTAMP() FOR UPDATE',
                (invite_hash,),
            )
            invite = cursor.fetchone()
            if invite and not invite['sharing_enabled']:
                connection.rollback()
                return _error('sharing_disabled', 'The project owner disabled new invitations.', 403)
            if invite and not invite['sharing_enabled']:
                connection.rollback()
                return _error('sharing_disabled', 'The project owner disabled new invitations.', 403)
            if invite and normalize_email(invite['email']) == email:
                cursor.execute(
                    'INSERT INTO project_members(project_id, user_id, member_role, added_by) '
                    'VALUES(%s, %s, %s, %s) ON DUPLICATE KEY UPDATE '
                    "member_role=CASE WHEN member_role='owner' THEN member_role "
                    "WHEN VALUES(member_role)='advisor' THEN 'advisor' ELSE member_role END",
                    (invite['project_id'], user['id'], invite['role'], invite['invited_by']),
                )
                cursor.execute(
                    'UPDATE project_invites SET accepted_at=UTC_TIMESTAMP() WHERE id=%s',
                    (invite['id'],),
                )
                _record_activity(
                    cursor, invite['project_id'], user['id'], 'invitation_accepted',
                    'member', str(user['id']), {'email': email, 'role': invite['role']},
                )
            elif invite:
                connection.rollback()
                return _error(
                    'invitation_email_mismatch',
                    'Sign in using the email address that received this invitation.',
                    403,
                )
        connection.commit()
        session.clear()
        session['user_id'] = user['id']
        session['csrf_token'] = secrets.token_urlsafe(32)
        return redirect(Config.FRONTEND_URL)
    except mysql.connector.Error:
        if connection:
            connection.rollback()
        logger.exception('Could not persist OIDC user identity')
        return _error('authentication_unavailable', 'User identity could not be saved.', 503)
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


@app.post('/api/auth/logout')
def auth_logout():
    csrf_response = _check_csrf()
    if csrf_response is not None:
        return csrf_response
    session.clear()
    return jsonify({'logged_out': True})


@app.get('/api/project-snapshots')
def get_project_snapshots():
    """Returns {data: [{id, project_id, project, analysis, timestamp, version, claims}], mode}."""
    project_id = request.args.get('project_id')
    if project_id is not None:
        if not project_id.isdigit() or int(project_id) < 1:
            return _error('validation_error', 'project_id must be a positive integer', 400)
        project_id = int(project_id)
    try:
        conn = db()
        cursor = conn.cursor(dictionary=True)
        query = 'SELECT id, project_id, project_data, analysis_data, created_at, version FROM project_snapshots'
        params = ()
        if project_id is not None:
            query += ' WHERE project_id=%s'
            params = (project_id,)
        query += ' ORDER BY created_at DESC, id DESC'
        cursor.execute(query, params)
        rows = cursor.fetchall()
        for row in rows:
            row['project'] = _decode_json(row.pop('project_data'))
            row['analysis'] = _decode_json(row.pop('analysis_data'))
            row['timestamp'] = _iso_timestamp(row.pop('created_at'))
            claim_cursor = conn.cursor(dictionary=True)
            claim_cursor.execute(
                'SELECT id, claim_text, category, supporting_evidence_ids, confidence, verification_status '
                'FROM analysis_claims WHERE snapshot_id=%s ORDER BY id',
                (row['id'],),
            )
            row['claims'] = claim_cursor.fetchall()
            for claim in row['claims']:
                claim['supporting_evidence_ids'] = _decode_json(claim['supporting_evidence_ids'])
            claim_cursor.close()
        cursor.close()
        conn.close()
        return jsonify({'data': rows, 'mode': 'mysql'})
    except mysql.connector.Error:
        rows = [
            item for item in _demo_snapshots
            if project_id is None or item['project'].get('id') == project_id
        ]
        return jsonify({'data': rows, 'mode': 'demo'})


@app.post('/api/project-snapshots')
def create_project_snapshot():
    """Accepts {project, analysis, version?, claims?}; returns {data: {id, project_id, project, analysis, timestamp, version, claims}, mode}."""
    payload, error = _validate_snapshot(request.get_json(silent=True))
    if error:
        return _error('validation_error', error, 400)
    timestamp = datetime.now(timezone.utc).isoformat()
    try:
        conn = db()
        cursor = conn.cursor()
        if payload['project_id'] is not None:
            cursor.execute('SELECT id FROM projects WHERE id=%s', (payload['project_id'],))
            if cursor.fetchone() is None:
                cursor.close()
                conn.close()
                return _error('not_found', 'Project not found', 404)
        cursor.execute(
            'INSERT INTO project_snapshots(project_id, project_data, analysis_data, version) '
            'VALUES(%s, %s, %s, %s)',
            (payload['project_id'], json.dumps(payload['project']), json.dumps(payload['analysis']), payload['version']),
        )
        snapshot_id = cursor.lastrowid
        for claim in payload['claims']:
            cursor.execute(
                'INSERT INTO analysis_claims(snapshot_id, claim_text, category, supporting_evidence_ids, '
                'confidence, verification_status) VALUES(%s, %s, %s, %s, %s, %s)',
                (snapshot_id, claim['claim_text'], claim['category'],
                 json.dumps(claim['supporting_evidence_ids']), claim['confidence'], claim['verification_status']),
            )
            claim['id'] = cursor.lastrowid
        if payload['project_id'] is not None and getattr(g, 'current_user', None):
            _record_activity(
                cursor, payload['project_id'], g.current_user['id'],
                'legacy_snapshot_created', 'snapshot', str(snapshot_id),
                {'version': payload['version']},
            )
        conn.commit()
        cursor.close()
        conn.close()
        response_data = {
            'id': snapshot_id,
            'project_id': payload['project_id'],
            'project': payload['project'],
            'analysis': payload['analysis'],
            'timestamp': timestamp,
            'version': payload['version'],
            'claims': payload['claims'],
        }
        return jsonify({'data': response_data, 'mode': 'mysql'}), 201
    except mysql.connector.Error:
        demo_claims = [
            {'id': _next_demo_id('claim'), **claim}
            for claim in payload['claims']
        ]
        response_data = {
            'id': _next_demo_id('snapshot'),
            'project_id': payload['project_id'],
            'project': payload['project'],
            'analysis': payload['analysis'],
            'timestamp': timestamp,
            'version': payload['version'],
            'claims': demo_claims,
        }
        _demo_snapshots.append(response_data)
        return jsonify({'data': response_data, 'mode': 'demo'}), 201


@app.get('/api/evidence')
def get_evidence():
    """Returns {data: [{id, source_id, quoted_text, page_or_section, claim_type, confidence, created_at, source}], mode}."""
    source_id = request.args.get('source_id')
    if source_id is not None:
        if not source_id.isdigit() or int(source_id) < 1:
            return _error('validation_error', 'source_id must be a positive integer', 400)
        source_id = int(source_id)
    try:
        conn = db()
        cursor = conn.cursor(dictionary=True)
        query = (
            'SELECT e.id, e.source_id, e.quoted_text, e.page_or_section, e.claim_type, e.confidence, '
            'e.created_at, s.title, s.authors, s.year, s.doi, s.url, s.abstract, s.source_provider '
            'FROM evidence_records e JOIN evidence_sources s ON s.id=e.source_id'
        )
        params = ()
        if source_id is not None:
            query += ' WHERE e.source_id=%s'
            params = (source_id,)
        query += ' ORDER BY e.created_at DESC, e.id DESC'
        cursor.execute(query, params)
        rows = cursor.fetchall()
        for row in rows:
            row['created_at'] = _iso_timestamp(row['created_at'])
            row['source'] = {
                'id': row['source_id'],
                'title': row.pop('title'),
                'authors': _decode_json(row.pop('authors')),
                'year': row.pop('year'),
                'doi': row.pop('doi'),
                'url': row.pop('url'),
                'abstract': row.pop('abstract'),
                'source_provider': row.pop('source_provider'),
            }
        cursor.close()
        conn.close()
        return jsonify({'data': rows, 'mode': 'mysql'})
    except mysql.connector.Error:
        rows = [
            item for item in _demo_evidence
            if source_id is None or item['source_id'] == source_id
        ]
        return jsonify({'data': rows, 'mode': 'demo'})


@app.post('/api/evidence')
def create_evidence():
    """Accepts source_id or inline source and evidence fields; returns {data: evidence, mode}."""
    payload, error = _validate_evidence(request.get_json(silent=True))
    if error:
        return _error('validation_error', error, 400)
    created_at = datetime.now(timezone.utc).isoformat()
    try:
        conn = db()
        cursor = conn.cursor(dictionary=True)
        source_id = payload['source_id']
        if payload['source'] is not None:
            source_id, source = _mysql_get_or_create_source(
                cursor, {'source': payload['source']}
            )
        else:
            cursor.execute(
                'SELECT id, title, authors, year, doi, url, abstract, source_provider '
                'FROM evidence_sources WHERE id=%s',
                (source_id,),
            )
            source = cursor.fetchone()
            if source is None:
                cursor.close()
                conn.close()
                return _error('not_found', 'Source not found', 404)
            source['authors'] = _decode_json(source['authors'])
        cursor.execute(
            'SELECT id, quoted_text, page_or_section, claim_type, confidence, created_at '
            'FROM evidence_records WHERE source_id=%s ORDER BY id DESC LIMIT 300',
            (source_id,),
        )
        for existing in cursor.fetchall():
            if _normalized_quote(existing['quoted_text']) == _normalized_quote(payload['quoted_text']):
                conn.rollback()
                cursor.close()
                conn.close()
                return jsonify({
                    'data': {
                        'id': existing['id'],
                        'source_id': source_id,
                        'quoted_text': existing['quoted_text'],
                        'page_or_section': existing['page_or_section'],
                        'claim_type': existing['claim_type'],
                        'confidence': float(existing['confidence']),
                        'source': source,
                        'created_at': _iso_timestamp(existing['created_at']),
                    },
                    'mode': 'mysql',
                    'duplicate_citation': True,
                }), 200
        cursor.execute(
            'INSERT INTO evidence_records(source_id, quoted_text, page_or_section, claim_type, confidence) '
            'VALUES(%s, %s, %s, %s, %s)',
            (source_id, payload['quoted_text'], payload['page_or_section'], payload['claim_type'], payload['confidence']),
        )
        evidence_id = cursor.lastrowid
        conn.commit()
        cursor.close()
        conn.close()
        evidence = {
            'id': evidence_id,
            'source_id': source_id,
            'quoted_text': payload['quoted_text'],
            'page_or_section': payload['page_or_section'],
            'claim_type': payload['claim_type'],
            'confidence': payload['confidence'],
            'source': source,
            'created_at': created_at,
        }
        return jsonify({'data': evidence, 'mode': 'mysql', 'duplicate_citation': False}), 201
    except mysql.connector.Error:
        if payload['source'] is not None:
            source_id, source = _demo_get_or_create_source(payload['source'])
        else:
            source = _demo_sources.get(payload['source_id'])
            if source is None:
                return _error('not_found', 'Source not found', 404)
            source_id = payload['source_id']
        normalized_quote = _normalized_quote(payload['quoted_text'])
        existing = next(
            (
                item for item in _demo_evidence
                if item['source_id'] == source_id and
                _normalized_quote(item['quoted_text']) == normalized_quote
            ),
            None,
        )
        if existing is not None:
            return jsonify({
                'data': existing,
                'mode': 'demo',
                'duplicate_citation': True,
            }), 200
        evidence = {
            'id': _next_demo_id('evidence'),
            'source_id': source_id,
            'quoted_text': payload['quoted_text'],
            'page_or_section': payload['page_or_section'],
            'claim_type': payload['claim_type'],
            'confidence': payload['confidence'],
            'source': source,
            'created_at': created_at,
        }
        _demo_evidence.append(evidence)
        return jsonify({'data': evidence, 'mode': 'demo', 'duplicate_citation': False}), 201


@app.post('/api/claims/verify')
def verify_claim():
    """Accepts {claim_text, category?, maximum_evidence?}; returns status, rationale, methodology and cited passages."""
    body = request.get_json(silent=True)
    if not _is_object(body):
        return _error('validation_error', 'Request body must be a JSON object', 400)
    claim_text, error = _required_text(body, 'claim_text', 5000)
    if error:
        return _error('validation_error', error, 400)
    category = body.get('category', 'research_claim')
    if not isinstance(category, str) or not category.strip() or len(category) > 120:
        return _error('validation_error', 'category must be a non-empty string of 120 characters or fewer', 400)
    maximum = body.get('maximum_evidence', CLAIM_VERIFICATION_METHODOLOGY['maximum_evidence'])
    if type(maximum) is not int or not 1 <= maximum <= 10:
        return _error('validation_error', 'maximum_evidence must be an integer from 1 to 10', 400)
    category = category.strip()
    connection = None
    try:
        connection = db()
        cursor = connection.cursor(dictionary=True)
        passages = _mysql_verification_passages(cursor, claim_text)
        selected, duplicates = select_evidence(claim_text, passages, maximum)
        result = verification_result(claim_text, selected)
        verification = _write_mysql_verification(
            connection, cursor, claim_text, category, result, selected, duplicates
        )
        cursor.close()
        connection.close()
        return jsonify({'data': verification, 'mode': 'mysql'}), 201
    except mysql.connector.Error:
        if connection is not None:
            try:
                connection.rollback()
                connection.close()
            except mysql.connector.Error:
                pass
        passages = _demo_verification_passages()
        selected, duplicates = select_evidence(claim_text, passages, maximum)
        result = verification_result(claim_text, selected)
        verification = _write_demo_verification(
            claim_text, category, result, selected, duplicates
        )
        return jsonify({'data': verification, 'mode': 'demo'}), 201


@app.get('/api/claims/verifications/<int:verification_id>')
def get_claim_verification(verification_id):
    """Returns a stored verification and its location-bearing evidence passages."""
    try:
        connection = db()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            'SELECT id, claim_text, category, verification_status, confidence, rationale, methodology, '
            'duplicate_citations_removed, created_at FROM claim_verifications WHERE id=%s',
            (verification_id,),
        )
        verification = cursor.fetchone()
        if verification is None:
            cursor.close()
            connection.close()
            return _error('not_found', 'Claim verification not found', 404)
        cursor.execute(
            'SELECT e.id, e.source_id, e.quoted_text, e.page_or_section, e.claim_type, e.confidence, '
            've.relevance_score, ve.matched_terms, s.title, s.authors, s.year, s.doi, s.url, s.abstract, '
            's.source_provider FROM verification_evidence ve '
            'JOIN evidence_records e ON e.id=ve.evidence_id '
            'JOIN evidence_sources s ON s.id=e.source_id '
            'WHERE ve.verification_id=%s ORDER BY ve.relevance_score DESC, e.id',
            (verification_id,),
        )
        evidence = []
        for row in cursor.fetchall():
            evidence.append({
                'id': row['id'],
                'source_id': row['source_id'],
                'quoted_text': row['quoted_text'],
                'page_or_section': row['page_or_section'],
                'claim_type': row['claim_type'],
                'confidence': float(row['confidence']),
                'relevance_score': float(row['relevance_score']),
                'matched_terms': _decode_json(row['matched_terms']) or [],
                'source': {
                    'id': row['source_id'],
                    'title': row['title'],
                    'authors': _decode_json(row['authors']) or [],
                    'year': row['year'],
                    'doi': row['doi'],
                    'url': row['url'],
                    'abstract': row['abstract'],
                    'source_provider': row['source_provider'],
                },
            })
        verification['status'] = verification.pop('verification_status')
        verification['confidence'] = float(verification['confidence'])
        verification['methodology'] = _decode_json(verification['methodology'])
        verification['duplicate_citations_removed'] = _decode_json(
            verification['duplicate_citations_removed']
        ) or []
        verification['created_at'] = _iso_timestamp(verification['created_at'])
        verification['evidence'] = evidence
        cursor.close()
        connection.close()
        return jsonify({'data': verification, 'mode': 'mysql'})
    except mysql.connector.Error:
        verification = next(
            (item for item in _demo_verifications if item['id'] == verification_id),
            None,
        )
        if verification is None:
            return _error('not_found', 'Claim verification not found', 404)
        return jsonify({'data': verification, 'mode': 'demo'})


@app.post('/api/evidence/<int:evidence_id>/review')
def review_evidence(evidence_id):
    """Accepts {decision: "accept"|"reject", reason}; appends a review event."""
    body = request.get_json(silent=True)
    if not _is_object(body):
        return _error('validation_error', 'Request body must be a JSON object', 400)
    decision = body.get('decision')
    if not isinstance(decision, str) or decision not in {'accept', 'reject'}:
        return _error('validation_error', 'decision must be "accept" or "reject"', 400)
    reason, error = _required_text(body, 'reason', 2000)
    if error:
        return _error('validation_error', error, 400)
    stored_decision = 'accepted' if decision == 'accept' else 'rejected'
    created_at = datetime.now(timezone.utc).isoformat()
    try:
        connection = db()
        cursor = connection.cursor()
        cursor.execute('SELECT id FROM evidence_records WHERE id=%s', (evidence_id,))
        if cursor.fetchone() is None:
            cursor.close()
            connection.close()
            return _error('not_found', 'Evidence record not found', 404)
        cursor.execute(
            'INSERT INTO evidence_reviews(evidence_id, decision, reason) VALUES(%s, %s, %s)',
            (evidence_id, stored_decision, reason),
        )
        review_id = cursor.lastrowid
        connection.commit()
        cursor.close()
        connection.close()
        review = {
            'id': review_id,
            'evidence_id': evidence_id,
            'decision': stored_decision,
            'reason': reason,
            'created_at': created_at,
        }
        return jsonify({'data': review, 'mode': 'mysql'}), 201
    except mysql.connector.Error:
        if not any(item['id'] == evidence_id for item in _demo_evidence):
            return _error('not_found', 'Evidence record not found', 404)
        review = {
            'id': _next_demo_id('review'),
            'evidence_id': evidence_id,
            'decision': stored_decision,
            'reason': reason,
            'created_at': created_at,
        }
        _demo_evidence_reviews.append(review)
        return jsonify({'data': review, 'mode': 'demo'}), 201


@app.get('/api/evidence/<int:evidence_id>/reviews')
def get_evidence_reviews(evidence_id):
    """Returns the append-only accept/reject review history for an evidence record."""
    try:
        connection = db()
        cursor = connection.cursor(dictionary=True)
        cursor.execute('SELECT id FROM evidence_records WHERE id=%s', (evidence_id,))
        if cursor.fetchone() is None:
            cursor.close()
            connection.close()
            return _error('not_found', 'Evidence record not found', 404)
        cursor.execute(
            'SELECT id, evidence_id, decision, reason, created_at FROM evidence_reviews '
            'WHERE evidence_id=%s ORDER BY created_at, id',
            (evidence_id,),
        )
        reviews = cursor.fetchall()
        for review in reviews:
            review['created_at'] = _iso_timestamp(review['created_at'])
        cursor.close()
        connection.close()
        return jsonify({'data': reviews, 'mode': 'mysql'})
    except mysql.connector.Error:
        if not any(item['id'] == evidence_id for item in _demo_evidence):
            return _error('not_found', 'Evidence record not found', 404)
        reviews = [item for item in _demo_evidence_reviews if item['evidence_id'] == evidence_id]
        return jsonify({'data': reviews, 'mode': 'demo'})


def _validate_review_sections(value):
    if not isinstance(value, list) or not value or len(value) > 1000:
        return None, 'sections must be a non-empty array of at most 1000 sections'
    sections = []
    total_characters = 0
    for index, section in enumerate(value):
        if not _is_object(section):
            return None, f'sections[{index}] must be an object'
        title = section.get('section', section.get('section_title', 'Document'))
        text = section.get('text', section.get('content'))
        page_number = section.get('page_number')
        if not isinstance(title, str) or not title.strip() or len(title) > 500:
            return None, f'sections[{index}].section must be a non-empty string of 500 characters or fewer'
        if not isinstance(text, str) or not text.strip():
            return None, f'sections[{index}].text must be a non-empty string'
        if page_number is not None and (type(page_number) is not int or page_number < 1):
            return None, f'sections[{index}].page_number must be a positive integer or null'
        total_characters += len(text)
        if total_characters > MAX_DOCUMENT_BYTES:
            return None, 'Combined section text exceeds the document size limit'
        sections.append({
            'section': title.strip(),
            'page_number': page_number,
            'text': text.strip(),
        })
    return sections, None


def _paper_review_response(record):
    return {
        'id': record['id'],
        'document_id': record.get('document_id'),
        'title': record['title'],
        'source_type': record['source_type'],
        'fields': record['review_data']['fields'],
        'methodology': record['review_data']['methodology'],
        'created_at': record['created_at'],
    }


@app.post('/api/paper-reviews')
def create_paper_review():
    """Extracts a location-bearing structured review from an ingested document or supplied text."""
    body = request.get_json(silent=True)
    if not _is_object(body):
        return _error('validation_error', 'Request body must be a JSON object', 400)

    source_type = body.get('source_type')
    if source_type is not None and (
        not isinstance(source_type, str) or source_type not in {'abstract', 'full_text'}
    ):
        return _error('validation_error', 'source_type must be "abstract" or "full_text"', 400)

    document_id = body.get('document_id')
    title = body.get('title')
    sections = None
    persistence_mode = 'mysql'
    if document_id is not None:
        if isinstance(document_id, bool) or not isinstance(document_id, (int, str)):
            return _error('validation_error', 'document_id must be a positive integer or demo document ID', 400)
        document_id = str(document_id)
        if document_id.startswith('demo-'):
            document = _demo_documents.get(document_id)
            if document is None:
                return _error('not_found', 'Document not found', 404)
            persistence_mode = 'demo'
        elif document_id.isdigit() and int(document_id) > 0:
            connection = None
            cursor = None
            try:
                connection = db()
                cursor = connection.cursor(dictionary=True)
                cursor.execute(
                    'SELECT id, title, filename, abstract, full_text, status '
                    'FROM ingested_documents WHERE id=%s',
                    (int(document_id),),
                )
                document = cursor.fetchone()
                if document is None:
                    return _error('not_found', 'Document not found', 404)
                cursor.execute(
                    'SELECT section_title AS section, page_number, content AS text '
                    'FROM document_sections WHERE document_id=%s ORDER BY page_number, id',
                    (int(document_id),),
                )
                document['sections'] = cursor.fetchall()
            except mysql.connector.Error:
                logger.exception('Could not load document for paper review')
                return _error('database_unavailable', 'Document could not be loaded for review', 503)
            finally:
                if cursor:
                    cursor.close()
                if connection:
                    connection.close()
        else:
            return _error('validation_error', 'document_id must be a positive integer or demo document ID', 400)

        if document.get('status') != 'completed':
            return _error('document_not_ready', 'Document must finish ingestion before review', 409)
        if title is None:
            title = document.get('title') or document.get('filename')
        if source_type is None:
            source_type = 'abstract' if not document.get('full_text') else 'full_text'
        if source_type == 'abstract':
            abstract = document.get('abstract')
            if not isinstance(abstract, str) or not abstract.strip():
                return _error('validation_error', 'The document has no abstract to review', 422)
            sections = [{'section': 'Abstract', 'page_number': None, 'text': abstract}]
        else:
            sections = document.get('sections') or [{
                'section': 'Document',
                'page_number': None,
                'text': document.get('full_text') or '',
            }]
    else:
        title, error = _required_text(body, 'title', 1000)
        if error:
            return _error('validation_error', error, 400)
        if source_type is None:
            source_type = 'full_text' if body.get('full_text') else 'abstract'
        if source_type == 'abstract':
            text, error = _required_text(body, 'abstract', MAX_DOCUMENT_BYTES)
            if error:
                return _error('validation_error', error, 400)
            sections = [{'section': 'Abstract', 'page_number': None, 'text': text}]
        elif 'sections' in body:
            sections, error = _validate_review_sections(body['sections'])
            if error:
                return _error('validation_error', error, 400)
        else:
            text, error = _required_text(body, 'full_text', MAX_DOCUMENT_BYTES)
            if error:
                return _error('validation_error', error, 400)
            sections = [{'section': 'Document', 'page_number': None, 'text': text}]

    if not isinstance(title, str) or not title.strip():
        return _error('validation_error', 'title must be a non-empty string', 400)
    title = title.strip()
    review_data = extract_paper_review(sections)
    created_at = datetime.now(timezone.utc).isoformat()
    source_content = '\n'.join(section.get('text', '') for section in sections)
    content_hash = hashlib.sha256(
        f'{source_type}\n{title}\n{source_content}'.encode('utf-8')
    ).hexdigest()

    record = {
        'id': None,
        'document_id': document_id,
        'title': title,
        'source_type': source_type,
        'content_hash': content_hash,
        'review_data': review_data,
        'created_at': created_at,
    }
    if persistence_mode == 'demo':
        record['id'] = f'demo-review-{_next_demo_id("paper_review")}'
        _demo_paper_reviews[record['id']] = record
    else:
        connection = None
        cursor = None
        try:
            connection = db()
            cursor = connection.cursor()
            cursor.execute(
                'INSERT INTO paper_reviews(document_id, title, source_type, content_hash, review_data) '
                'VALUES(%s, %s, %s, %s, %s)',
                (
                    int(document_id) if document_id else None,
                    title,
                    source_type,
                    content_hash,
                    json.dumps(review_data, ensure_ascii=False),
                ),
            )
            record['id'] = cursor.lastrowid
            connection.commit()
        except mysql.connector.Error:
            if connection:
                connection.rollback()
            logger.exception('Could not persist paper review; using demo storage')
            record['id'] = f'demo-review-{_next_demo_id("paper_review")}'
            _demo_paper_reviews[record['id']] = record
            persistence_mode = 'demo'
        finally:
            if cursor:
                cursor.close()
            if connection:
                connection.close()

    return jsonify({'data': _paper_review_response(record), 'mode': persistence_mode}), 201


@app.get('/api/paper-reviews/<review_id>')
def get_paper_review(review_id):
    """Returns a saved structured paper review."""
    if review_id.startswith('demo-review-'):
        record = _demo_paper_reviews.get(review_id)
        if record is None:
            return _error('not_found', 'Paper review not found', 404)
        return jsonify({'data': _paper_review_response(record), 'mode': 'demo'})
    if not review_id.isdigit() or int(review_id) < 1:
        return _error('validation_error', 'review_id must be a positive integer or demo review ID', 400)
    connection = None
    cursor = None
    try:
        connection = db()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            'SELECT id, document_id, title, source_type, review_data, created_at '
            'FROM paper_reviews WHERE id=%s',
            (int(review_id),),
        )
        record = cursor.fetchone()
        if record is None:
            return _error('not_found', 'Paper review not found', 404)
        record['review_data'] = _decode_json(record['review_data'])
        record['created_at'] = _iso_timestamp(record['created_at'])
        return jsonify({'data': _paper_review_response(record), 'mode': 'mysql'})
    except mysql.connector.Error:
        logger.exception('Could not load paper review')
        return _error('database_unavailable', 'Paper review could not be loaded', 503)
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


@app.post('/api/documents/upload')
def upload_document():
    """Uploads one PDF or HTML file; returns {data: document, mode}."""
    uploaded_file = request.files.get('file')
    if uploaded_file is None:
        return _error('validation_error', 'file is required', 400)
    if not uploaded_file.filename:
        return _error('validation_error', 'file must have a filename', 400)
    from werkzeug.utils import secure_filename
    filename = secure_filename(uploaded_file.filename)[:255]
    if not filename:
        return _error('validation_error', 'file must have a valid filename', 400)
    content = uploaded_file.stream.read(MAX_DOCUMENT_BYTES + 1)
    if len(content) > MAX_DOCUMENT_BYTES:
        return _error('file_too_large', 'Documents are limited to 10 MB', 413)
    document, mode, error = _store_document(
        content, filename, uploaded_file.mimetype, source_url=None
    )
    if error:
        return _error(error.code, str(error), error.status_code, {'document_id': document['id']} if document else None)
    return jsonify({'data': _document_response(document), 'mode': mode}), 201


@app.post('/api/documents/ingest-url')
def ingest_document_url():
    """Fetches a public HTML or PDF URL; returns {data: document, mode}."""
    body = request.get_json(silent=True)
    if not _is_object(body):
        return _error('validation_error', 'Request body must be a JSON object', 400)
    url, error = _required_text(body, 'url', 2048)
    if error:
        return _error('validation_error', error, 400)
    try:
        content, filename, content_type, final_url = fetch_public_document(url)
    except DocumentIngestionError as fetch_error:
        return _error(fetch_error.code, str(fetch_error), fetch_error.status_code)
    document, mode, ingestion_error = _store_document(
        content, filename, content_type, source_url=final_url
    )
    if ingestion_error:
        return _error(
            ingestion_error.code,
            str(ingestion_error),
            ingestion_error.status_code,
            {'document_id': document['id']} if document else None,
        )
    return jsonify({'data': _document_response(document), 'mode': mode}), 201


@app.get('/api/documents')
def list_documents():
    """Lists document metadata; q optionally searches extracted full text."""
    query = request.args.get('q', '').strip()
    if len(query) > 200:
        return _error('validation_error', 'q must be 200 characters or fewer', 400)
    try:
        connection = db()
        cursor = connection.cursor(dictionary=True)
        sql = (
            'SELECT id, title, filename, source_url, content_type, authors, year, doi, abstract, '
            'status, error_message, created_at, updated_at FROM ingested_documents'
        )
        params = ()
        if query:
            sql += (
                ' WHERE status=%s AND (MATCH(full_text) AGAINST(%s IN NATURAL LANGUAGE MODE) '
                'OR title LIKE %s)'
            )
            params = ('completed', query, f'%{query}%')
        sql += ' ORDER BY created_at DESC, id DESC LIMIT 50'
        cursor.execute(sql, params)
        rows = cursor.fetchall()
        for row in rows:
            row['authors'] = _decode_json(row['authors']) if row['authors'] else []
            row['created_at'] = _iso_timestamp(row['created_at'])
            row['updated_at'] = _iso_timestamp(row['updated_at'])
            row['error'] = row.pop('error_message')
        cursor.close()
        connection.close()
        return jsonify({'data': rows, 'mode': 'mysql'})
    except mysql.connector.Error:
        rows = list(_demo_documents.values())
        if query:
            lowered_query = query.casefold()
            rows = [
                document for document in rows
                if document['status'] == 'completed' and (
                    lowered_query in (document.get('full_text') or '').casefold() or
                    lowered_query in (document.get('title') or '').casefold()
                )
            ]
        rows.sort(key=lambda document: document['created_at'], reverse=True)
        return jsonify({
            'data': [_document_response(document, include_text=False) for document in rows[:50]],
            'mode': 'demo',
        })


@app.get('/api/documents/<document_id>')
def get_document_status(document_id):
    """Returns extraction status and document details for a numeric or demo document ID."""
    if document_id.startswith('demo-'):
        document = _demo_documents.get(document_id)
        if document is None:
            return _error('not_found', 'Document not found', 404)
        return jsonify({'data': _document_response(document), 'mode': 'demo'})
    if not document_id.isdigit() or int(document_id) < 1:
        return _error('validation_error', 'document_id must be a positive integer or demo ID', 400)
    try:
        connection = db()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            'SELECT id, title, filename, source_url, content_type, authors, year, doi, abstract, full_text, '
            'status, error_message, created_at, updated_at FROM ingested_documents WHERE id=%s',
            (int(document_id),),
        )
        document = cursor.fetchone()
        if document is None:
            cursor.close()
            connection.close()
            return _error('not_found', 'Document not found', 404)
        cursor.execute(
            'SELECT section_title AS section, page_number, content AS text FROM document_sections '
            'WHERE document_id=%s ORDER BY page_number, id',
            (int(document_id),),
        )
        document['sections'] = cursor.fetchall()
        for section in document['sections']:
            section['page_number'] = int(section['page_number']) if section['page_number'] is not None else None
        document['authors'] = _decode_json(document['authors']) if document['authors'] else []
        document['error'] = document.pop('error_message')
        document['created_at'] = _iso_timestamp(document['created_at'])
        document['updated_at'] = _iso_timestamp(document['updated_at'])
        cursor.close()
        connection.close()
        return jsonify({'data': document, 'mode': 'mysql'})
    except mysql.connector.Error:
        document = _demo_documents.get(f'demo-{document_id}')
        if document is None:
            return _error('not_found', 'Document not found', 404)
        return jsonify({'data': _document_response(document), 'mode': 'demo'})


def _validate_recommendation_evidence_ids(value):
    if value is None:
        return [], None
    if (
        not isinstance(value, list) or len(value) > 50 or
        any(type(item) is not int or item < 1 for item in value)
    ):
        return None, 'recommendation_evidence_ids must be an array of at most 50 positive integer IDs'
    if len(set(value)) != len(value):
        return None, 'recommendation_evidence_ids must not contain duplicate IDs'
    return value, None


def _validate_research_gap_evidence(value):
    if value is None:
        return [], None
    if not isinstance(value, list) or len(value) > 50:
        return None, 'research_gap_evidence must be an array of at most 50 items'
    assignments = []
    seen_ids = set()
    for index, item in enumerate(value):
        if not _is_object(item):
            return None, f'research_gap_evidence[{index}] must be an object'
        evidence_id = item.get('evidence_id')
        if type(evidence_id) is not int or evidence_id < 1:
            return None, f'research_gap_evidence[{index}].evidence_id must be a positive integer'
        if evidence_id in seen_ids:
            return None, f'research_gap_evidence contains duplicate evidence ID {evidence_id}'
        stance = item.get('stance')
        if not isinstance(stance, str) or stance not in {'supports', 'contradicts'}:
            return None, f'research_gap_evidence[{index}].stance must be supports or contradicts'
        seen_ids.add(evidence_id)
        assignments.append({'evidence_id': evidence_id, 'stance': stance})
    return assignments, None


def _demo_recommendation_evidence(evidence_ids):
    latest_reviews = {}
    for review in reversed(_demo_evidence_reviews):
        latest_reviews.setdefault(review['evidence_id'], review['decision'])
    latest_verifications = {}
    for verification in reversed(_demo_verifications):
        for item in verification.get('evidence', []):
            latest_verifications.setdefault(item['id'], {
                'status': verification['status'],
                'relevance': item.get('relevance_score', item.get('confidence', 0)),
            })
    records = []
    for evidence in _demo_evidence:
        if evidence['id'] not in evidence_ids:
            continue
        source = evidence.get('source') or _demo_sources.get(evidence['source_id']) or {}
        verification = latest_verifications.get(evidence['id'], {})
        records.append({
            'id': evidence['id'],
            'source_id': evidence['source_id'],
            'quoted_text': evidence['quoted_text'],
            'claim_type': evidence['claim_type'],
            'confidence': evidence.get('confidence', 0),
            'source': source,
            'review_decision': latest_reviews.get(evidence['id']),
            'verification_status': verification.get('status'),
            'verification_relevance': verification.get('relevance', 0),
        })
    return records


def _load_recommendation_evidence(evidence_ids):
    if not evidence_ids:
        return []
    placeholders = ', '.join(['%s'] * len(evidence_ids))
    try:
        connection = db()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            'SELECT e.id, e.source_id, e.quoted_text, e.claim_type, e.confidence, '
            's.title, s.authors, s.year, s.doi, s.url, s.source_provider '
            'FROM evidence_records e JOIN evidence_sources s ON s.id=e.source_id '
            f'WHERE e.id IN ({placeholders})',
            tuple(evidence_ids),
        )
        records = {
            row['id']: {
                'id': row['id'],
                'source_id': row['source_id'],
                'quoted_text': row['quoted_text'],
                'claim_type': row['claim_type'],
                'confidence': float(row['confidence']),
                'source': {
                    'id': row['source_id'],
                    'title': row['title'],
                    'authors': _decode_json(row['authors']) or [],
                    'year': row['year'],
                    'doi': row['doi'],
                    'url': row['url'],
                    'source_provider': row['source_provider'],
                },
                'review_decision': None,
                'verification_status': None,
                'verification_relevance': 0.0,
            }
            for row in cursor.fetchall()
        }
        found_ids = sorted(records)
        if found_ids:
            found_placeholders = ', '.join(['%s'] * len(found_ids))
            cursor.execute(
                'SELECT evidence_id, decision FROM evidence_reviews '
                f'WHERE evidence_id IN ({found_placeholders}) ORDER BY created_at DESC, id DESC',
                tuple(found_ids),
            )
            for row in cursor.fetchall():
                records[row['evidence_id']]['review_decision'] = (
                    records[row['evidence_id']]['review_decision'] or row['decision']
                )
            cursor.execute(
                'SELECT ve.evidence_id, ve.relevance_score, cv.verification_status '
                'FROM verification_evidence ve JOIN claim_verifications cv '
                'ON cv.id=ve.verification_id '
                f'WHERE ve.evidence_id IN ({found_placeholders}) '
                'ORDER BY cv.created_at DESC, cv.id DESC, ve.id DESC',
                tuple(found_ids),
            )
            for row in cursor.fetchall():
                record = records[row['evidence_id']]
                if record['verification_status'] is None:
                    record['verification_status'] = row['verification_status']
                    record['verification_relevance'] = float(row['relevance_score'])
        cursor.close()
        connection.close()
        return [records[evidence_id] for evidence_id in evidence_ids if evidence_id in records]
    except mysql.connector.Error:
        return _demo_recommendation_evidence(set(evidence_ids))


def _recommendation_fingerprint(recommendation):
    sources = sorted(
        json.dumps(citation_identity(source), sort_keys=True)
        for source in recommendation.get('source_papers', [])
    )
    identity = {
        'feature': ' '.join(recommendation['feature'].casefold().split()),
        'problem': ' '.join(recommendation['problem'].casefold().split()),
        'sources': sources,
        'evidence_ids': sorted(recommendation.get('supporting_evidence_ids', [])),
    }
    return hashlib.sha256(json.dumps(identity, sort_keys=True).encode('utf-8')).hexdigest()


def _persist_recommendations(recommendations, project_id, project_title):
    if not recommendations:
        return 'none'
    connection = None
    try:
        connection = db()
        cursor = connection.cursor()
        for recommendation in recommendations:
            fingerprint = _recommendation_fingerprint(recommendation)
            cursor.execute(
                'SELECT id FROM project_recommendations '
                'WHERE project_id <=> %s AND recommendation_fingerprint=%s LIMIT 1',
                (project_id, fingerprint),
            )
            existing = cursor.fetchone()
            if existing is not None:
                recommendation['id'] = existing[0]
                recommendation['project_id'] = project_id
                continue
            cursor.execute(
                'INSERT INTO project_recommendations('
                'project_id, recommendation_fingerprint, feature, explanation, problem, difficulty, '
                'resources, source_papers, supporting_evidence_ids, evidence_status, confidence, '
                'confidence_methodology, rationale'
                ') VALUES(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)',
                (
                    project_id,
                    fingerprint,
                    recommendation['feature'],
                    recommendation['explanation'],
                    recommendation['problem'],
                    recommendation['difficulty'],
                    json.dumps(recommendation['resources']),
                    json.dumps(recommendation['source_papers']),
                    json.dumps(recommendation['supporting_evidence_ids']),
                    recommendation['evidence_status'],
                    recommendation['confidence'],
                    recommendation['confidence_methodology'],
                    recommendation['rationale'],
                ),
            )
            recommendation['id'] = cursor.lastrowid
            recommendation['project_id'] = project_id
        connection.commit()
        cursor.close()
        connection.close()
        return 'mysql'
    except mysql.connector.Error:
        if connection is not None:
            connection.close()
        project_key = str(project_id) if project_id is not None else (project_title or '').casefold().strip()
        for recommendation in recommendations:
            fingerprint = _recommendation_fingerprint(recommendation)
            key = (project_key, fingerprint)
            if key not in _demo_recommendations:
                _demo_ids['recommendation'] += 1
                stored = dict(recommendation)
                stored.update({
                    'id': f'demo-rec-{_demo_ids["recommendation"]}',
                    'project_id': project_id,
                    'created_at': datetime.now(timezone.utc).isoformat(),
                })
                _demo_recommendations[key] = stored
            recommendation['id'] = _demo_recommendations[key]['id']
            recommendation['project_id'] = project_id
        return 'demo'


def _recommendation_record(recommendation_id):
    if recommendation_id.startswith('demo-rec-'):
        return next(
            (item for item in _demo_recommendations.values() if item['id'] == recommendation_id),
            None,
        )
    if not recommendation_id.isdigit() or int(recommendation_id) < 1:
        return None
    return int(recommendation_id)


@app.post('/api/recommendations/<recommendation_id>/decision')
def decide_recommendation(recommendation_id):
    """Accepts {decision, reason}; returns {data: {id, recommendation_id, decision, reason, created_at}, mode}."""
    body = request.get_json(silent=True)
    if not _is_object(body):
        return _error('validation_error', 'Request body must be a JSON object', 400)
    decision = body.get('decision')
    if not isinstance(decision, str) or decision not in {'accept', 'reject'}:
        return _error('validation_error', 'decision must be "accept" or "reject"', 400)
    reason, error = _required_text(body, 'reason', 2000)
    if error:
        return _error('validation_error', error, 400)
    recommendation = _recommendation_record(recommendation_id)
    if recommendation is None:
        return _error('not_found', 'Recommendation not found', 404)
    stored_decision = 'accepted' if decision == 'accept' else 'rejected'
    created_at = datetime.now(timezone.utc).isoformat()
    if isinstance(recommendation, dict):
        decision_record = {
            'id': _next_demo_id('recommendation_decision'),
            'recommendation_id': recommendation_id,
            'decision': stored_decision,
            'reason': reason,
            'created_at': created_at,
        }
        _demo_recommendation_decisions.append(decision_record)
        return jsonify({'data': decision_record, 'mode': 'demo'}), 201
    try:
        connection = db()
        cursor = connection.cursor(dictionary=True)
        cursor.execute('SELECT id, project_id FROM project_recommendations WHERE id=%s', (recommendation,))
        recommendation_row = cursor.fetchone()
        if recommendation_row is None:
            cursor.close()
            connection.close()
            return _error('not_found', 'Recommendation not found', 404)
        cursor.execute(
            'INSERT INTO recommendation_decisions(recommendation_id, decision, reason) '
            'VALUES(%s, %s, %s)',
            (recommendation, stored_decision, reason),
        )
        if recommendation_row.get('project_id') and getattr(g, 'current_user', None):
            _record_activity(
                cursor, recommendation_row['project_id'], g.current_user['id'],
                f'recommendation_{stored_decision}', 'recommendation', str(recommendation),
                {'reason': reason},
            )
        decision_record = {
            'id': cursor.lastrowid,
            'recommendation_id': recommendation,
            'decision': stored_decision,
            'reason': reason,
            'created_at': created_at,
        }
        connection.commit()
        cursor.close()
        connection.close()
        return jsonify({'data': decision_record, 'mode': 'mysql'}), 201
    except mysql.connector.Error:
        return _error('not_found', 'Recommendation not found', 404)


@app.get('/api/recommendations/<recommendation_id>/decisions')
def get_recommendation_decisions(recommendation_id):
    """Returns {data: [{id, recommendation_id, decision, reason, created_at}], mode}."""
    recommendation = _recommendation_record(recommendation_id)
    if recommendation is None:
        return _error('not_found', 'Recommendation not found', 404)
    if isinstance(recommendation, dict):
        decisions = [
            item for item in _demo_recommendation_decisions
            if item['recommendation_id'] == recommendation_id
        ]
        return jsonify({'data': decisions, 'mode': 'demo'})
    try:
        connection = db()
        cursor = connection.cursor(dictionary=True)
        cursor.execute('SELECT id FROM project_recommendations WHERE id=%s', (recommendation,))
        if cursor.fetchone() is None:
            cursor.close()
            connection.close()
            return _error('not_found', 'Recommendation not found', 404)
        cursor.execute(
            'SELECT id, recommendation_id, decision, reason, created_at '
            'FROM recommendation_decisions WHERE recommendation_id=%s ORDER BY created_at, id',
            (recommendation,),
        )
        decisions = cursor.fetchall()
        for item in decisions:
            item['created_at'] = _iso_timestamp(item['created_at'])
        cursor.close()
        connection.close()
        return jsonify({'data': decisions, 'mode': 'mysql'})
    except mysql.connector.Error:
        return _error('not_found', 'Recommendation not found', 404)


@app.get('/api/projects')
def list_projects():
    connection = None
    cursor = None
    try:
        connection = db()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            'SELECT p.id, p.title, p.description, p.domain, p.technologies, p.project_level, '
            'p.created_at, s.id AS latest_snapshot_id, s.version AS latest_snapshot_version, '
            's.mode AS latest_snapshot_mode '
            'FROM projects p JOIN project_members pm ON pm.project_id=p.id AND pm.user_id=%s '
            'LEFT JOIN project_analysis_snapshots s ON s.project_id=p.id '
            'AND s.version=(SELECT MAX(latest.version) FROM project_analysis_snapshots latest '
            'WHERE latest.project_id=p.id) ORDER BY p.created_at DESC, p.id DESC',
            (getattr(g, 'current_user', {}).get('id'),),
        )
        projects = []
        for row in cursor.fetchall():
            projects.append({
                'id': row['id'],
                'title': row['title'],
                'description': row['description'],
                'domain': row['domain'],
                'technologies': _json_value(row['technologies']) or [],
                'project_level': row['project_level'],
                'created_at': _serialize_datetime(row['created_at']),
                'latest_snapshot_id': row['latest_snapshot_id'],
                'latest_snapshot_version': row['latest_snapshot_version'],
                'latest_snapshot_mode': row['latest_snapshot_mode'],
            })
        return jsonify({'projects': projects})
    except Exception:
        return _snapshot_error('Could not load projects.')
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


@app.get('/api/projects/<int:project_id>')
def get_project(project_id):
    connection = None
    cursor = None
    try:
        connection = db()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            'SELECT id, title, description, domain, technologies, project_level, created_at '
            'FROM projects WHERE id=%s',
            (project_id,),
        )
        row = cursor.fetchone()
        if not row:
            return _error('not_found', 'Project not found', 404)
        project = {
            'id': row['id'],
            'title': row['title'],
            'description': row['description'],
            'domain': row['domain'],
            'technologies': _json_value(row['technologies']) or [],
            'project_level': row['project_level'],
            'created_at': _serialize_datetime(row['created_at']),
        }
        cursor.execute(
            'SELECT id FROM project_analysis_snapshots WHERE project_id=%s ORDER BY version DESC LIMIT 1',
            (project_id,),
        )
        latest = cursor.fetchone()
        latest_snapshot = _load_snapshot(cursor, project_id, latest['id']) if latest else None
        return jsonify({'project': project, 'latest_snapshot': latest_snapshot})
    except Exception:
        return _snapshot_error('Could not load project.')
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


def _repository_reference_response(row):
    repository = _json_value(row['repository_data']) or {}
    repository.update({
        'reference_id': row['id'],
        'project_id': row['project_id'],
        'saved_at': _serialize_datetime(row['created_at']),
    })
    return repository


def _validate_repository_reference(value):
    if not _is_object(value):
        return None, 'repository must be a JSON object'
    repository_id = value.get('id')
    if type(repository_id) is not int or not 1 <= repository_id < 2**63:
        return None, 'repository.id must be a positive integer'
    full_name = value.get('full_name')
    if (
        not isinstance(full_name, str) or len(full_name) > 200 or
        not re.fullmatch(
            r'[A-Za-z0-9](?:[A-Za-z0-9_.-]{0,98}[A-Za-z0-9])?/'
            r'[A-Za-z0-9](?:[A-Za-z0-9_.-]{0,98}[A-Za-z0-9])?',
            full_name,
        )
    ):
        return None, 'repository.full_name must be a GitHub owner/name'
    repository_url = f'https://github.com/{full_name}'
    api_url = f'https://api.github.com/repos/{full_name}'
    snapshot = {
        'id': repository_id,
        'full_name': full_name,
        'name': full_name.rsplit('/', 1)[-1],
        'owner': full_name.split('/', 1)[0],
        'url': repository_url,
        'source_urls': {
            'repository': repository_url,
            'api': api_url,
            'releases': f'{repository_url}/releases',
            'issues': f'{repository_url}/issues',
        },
    }
    description = value.get('description')
    if description is not None and (not isinstance(description, str) or len(description) > 5000):
        return None, 'repository.description must be a string of 5000 characters or fewer'
    snapshot['description'] = description
    for field in ('stars', 'forks'):
        count = value.get(field, 0)
        if type(count) is not int or count < 0:
            return None, f'repository.{field} must be a non-negative integer'
        snapshot[field] = count
    language = value.get('language')
    if language is not None and (not isinstance(language, str) or len(language) > 120):
        return None, 'repository.language must be a string of 120 characters or fewer'
    snapshot['language'] = language
    topics = value.get('topics', [])
    if (
        not isinstance(topics, list) or len(topics) > 50 or
        any(not isinstance(item, str) or len(item) > 120 for item in topics)
    ):
        return None, 'repository.topics must be a list of up to 50 strings'
    snapshot['topics'] = topics
    license_data = value.get('license', {})
    if not _is_object(license_data):
        return None, 'repository.license must be an object'
    license_snapshot = {}
    for field in ('name', 'spdx_id', 'risk', 'warning'):
        item = license_data.get(field)
        if item is not None and (not isinstance(item, str) or len(item) > 500):
            return None, f'repository.license.{field} must be a string of 500 characters or fewer'
        license_snapshot[field] = item
    snapshot['license'] = license_snapshot
    license_warning = value.get('license_warning')
    if license_warning is not None and (not isinstance(license_warning, str) or len(license_warning) > 500):
        return None, 'repository.license_warning must be a string of 500 characters or fewer'
    snapshot['license_warning'] = license_warning

    activity = value.get('activity', {})
    if not _is_object(activity):
        return None, 'repository.activity must be an object'
    open_count = activity.get('open_issues_count', 0)
    if type(open_count) is not int or open_count < 0:
        return None, 'repository.activity.open_issues_count must be a non-negative integer'
    archived = activity.get('archived', False)
    if not isinstance(archived, bool):
        return None, 'repository.activity.archived must be true or false'
    snapshot['activity'] = {
        'created_at': activity.get('created_at') if isinstance(activity.get('created_at'), str) else None,
        'updated_at': activity.get('updated_at') if isinstance(activity.get('updated_at'), str) else None,
        'last_push_at': activity.get('last_push_at') if isinstance(activity.get('last_push_at'), str) else None,
        'archived': archived,
        'open_issues_count': open_count,
    }
    release = value.get('release')
    if release is not None and not _is_object(release):
        return None, 'repository.release must be an object or null'
    if release:
        for field in ('name', 'tag_name', 'published_at', 'url'):
            item = release.get(field)
            if item is not None and (not isinstance(item, str) or len(item) > 1000):
                return None, f'repository.release.{field} must be a string of 1000 characters or fewer'
        if not isinstance(release.get('prerelease', False), bool):
            return None, 'repository.release.prerelease must be true or false'
        snapshot['release'] = {
            field: release.get(field)
            for field in ('name', 'tag_name', 'published_at', 'url', 'prerelease')
        }
    else:
        snapshot['release'] = None
    issues = value.get('issues', {})
    if not _is_object(issues):
        return None, 'repository.issues must be an object'
    issue_count = issues.get('open_count', 0)
    if type(issue_count) is not int or issue_count < 0:
        return None, 'repository.issues.open_count must be a non-negative integer'
    recent_issues = issues.get('recent', [])
    if not isinstance(recent_issues, list) or len(recent_issues) > 10:
        return None, 'repository.issues.recent must be a list of at most 10 issues'
    normalized_issues = []
    for issue in recent_issues:
        if not _is_object(issue):
            return None, 'repository.issues.recent entries must be objects'
        normalized_issue = {}
        for field in ('title', 'url', 'updated_at'):
            item = issue.get(field)
            if item is not None and (not isinstance(item, str) or len(item) > 1000):
                return None, f'repository.issues.recent.{field} must be a string of 1000 characters or fewer'
            normalized_issue[field] = item
        comments = issue.get('comments', 0)
        if type(comments) is not int or comments < 0:
            return None, 'repository.issues.recent.comments must be a non-negative integer'
        normalized_issue['comments'] = comments
        normalized_issues.append(normalized_issue)
    snapshot['issues'] = {
        'open_count': issue_count,
        'recent': normalized_issues,
    }
    comparison = value.get('implementation_comparison', {})
    if not _is_object(comparison):
        return None, 'repository.implementation_comparison must be an object'
    score = comparison.get('similarity_score', 0)
    if isinstance(score, bool) or not isinstance(score, (int, float)) or not 0 <= score <= 100:
        return None, 'repository.implementation_comparison.similarity_score must be from 0 to 100'
    for field in ('project_technologies', 'repository_stack', 'reused_technologies', 'matching_terms'):
        values = comparison.get(field, [])
        if (
            not isinstance(values, list) or len(values) > 100 or
            any(not isinstance(item, str) or len(item) > 200 for item in values)
        ):
            return None, f'repository.implementation_comparison.{field} must be a list of strings'
    summary = comparison.get('summary', '')
    if not isinstance(summary, str) or len(summary) > 1000:
        return None, 'repository.implementation_comparison.summary must be a string of 1000 characters or fewer'
    snapshot['implementation_comparison'] = {
        'project_technologies': comparison.get('project_technologies', []),
        'repository_stack': comparison.get('repository_stack', []),
        'reused_technologies': comparison.get('reused_technologies', []),
        'similarity_score': score,
        'matching_terms': comparison.get('matching_terms', []),
        'summary': summary,
    }
    risk = value.get('maintenance_risk', {})
    if not _is_object(risk):
        return None, 'repository.maintenance_risk must be an object'
    risk_level = risk.get('level', 'unknown')
    risk_reasons = risk.get('reasons', [])
    if not isinstance(risk_level, str) or risk_level not in {'high', 'medium', 'low', 'unknown'}:
        return None, 'repository.maintenance_risk.level is invalid'
    if (
        not isinstance(risk_reasons, list) or len(risk_reasons) > 20 or
        any(not isinstance(item, str) or len(item) > 500 for item in risk_reasons)
    ):
        return None, 'repository.maintenance_risk.reasons must be a list of strings'
    snapshot['maintenance_risk'] = {
        'level': risk_level,
        'reasons': risk_reasons,
    }
    metadata_status = value.get('metadata_status', {})
    if not _is_object(metadata_status) or any(
        key not in {'release', 'issues'} or not isinstance(item, str) or item not in {
            'available', 'not_found', 'not_loaded', 'rate_limited', 'unavailable',
        }
        for key, item in metadata_status.items()
    ):
        return None, 'repository.metadata_status is invalid'
    snapshot['metadata_status'] = metadata_status
    try:
        serialized = _json_text(snapshot)
    except (TypeError, ValueError):
        return None, 'repository contains unsupported metadata'
    if len(serialized) > 50000:
        return None, 'repository metadata must be 50 KB or smaller'
    return snapshot, None


@app.post('/api/github/repositories/search')
def github_repository_search():
    body = request.get_json(silent=True)
    if not _is_object(body):
        return _error('validation_error', 'Request body must be a JSON object', 400)
    title, error = _required_text(body, 'title', 500)
    if error:
        return _error('validation_error', error, 400)
    description = body.get('description', '')
    domain = body.get('domain', '')
    technologies = body.get('technologies', [])
    query = body.get('q')
    limit = body.get('limit', 5)
    if not isinstance(description, str) or len(description) > 5000:
        return _error('validation_error', 'description must be a string of 5000 characters or fewer', 400)
    if not isinstance(domain, str) or len(domain) > 200:
        return _error('validation_error', 'domain must be a string of 200 characters or fewer', 400)
    if (
        not isinstance(technologies, list) or len(technologies) > 100 or
        any(not isinstance(item, str) or not item.strip() or len(item) > 120 for item in technologies)
    ):
        return _error('validation_error', 'technologies must be a list of up to 100 non-empty strings', 400)
    if query is not None and (not isinstance(query, str) or len(query) > 220):
        return _error('validation_error', 'q must be a string of 220 characters or fewer', 400)
    if type(limit) is not int or not 1 <= limit <= 10:
        return _error('validation_error', 'limit must be an integer from 1 to 10', 400)

    project = {
        'title': title,
        'description': description,
        'domain': domain.strip(),
        'technologies': [item.strip() for item in technologies],
    }
    result = search_repositories(project, query=query, limit=limit)
    return jsonify({'data': result})


@app.get('/api/projects/<int:project_id>/repository-references')
def list_repository_references(project_id):
    connection = None
    cursor = None
    try:
        connection = db()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            'SELECT id, project_id, repository_data, created_at '
            'FROM project_repository_references WHERE project_id=%s ORDER BY created_at DESC, id DESC',
            (project_id,),
        )
        references = [_repository_reference_response(row) for row in cursor.fetchall()]
        return jsonify({'references': references})
    except mysql.connector.Error:
        logger.exception('Could not load saved GitHub repositories')
        return _error('repository_references_unavailable', 'Saved repository references could not be loaded.', 503)
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


@app.post('/api/projects/<int:project_id>/repository-references')
def save_repository_reference(project_id):
    body = request.get_json(silent=True)
    if not _is_object(body):
        return _error('validation_error', 'Request body must be a JSON object', 400)
    repository, error = _validate_repository_reference(body.get('repository'))
    if error:
        return _error('validation_error', error, 400)

    connection = None
    cursor = None
    try:
        connection = db()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            'SELECT id, project_id, repository_data, created_at FROM project_repository_references '
            'WHERE project_id=%s AND github_repo_id=%s',
            (project_id, repository['id']),
        )
        existing = cursor.fetchone()
        if existing:
            return jsonify({'reference': _repository_reference_response(existing), 'saved': True})
        cursor.execute(
            'INSERT INTO project_repository_references(project_id, github_repo_id, repository_data, saved_by) '
            'VALUES(%s, %s, %s, %s)',
            (
                project_id,
                repository['id'],
                _json_text(repository),
                getattr(g, 'current_user', {}).get('id'),
            ),
        )
        reference_id = cursor.lastrowid
        connection.commit()
        repository.update({
            'reference_id': reference_id,
            'project_id': project_id,
            'saved_at': datetime.now(timezone.utc).isoformat(),
        })
        return jsonify({'reference': repository, 'saved': True}), 201
    except mysql.connector.Error:
        if connection:
            connection.rollback()
        logger.exception('Could not save GitHub repository reference')
        return _error('repository_reference_save_failed', 'Repository reference could not be saved.', 503)
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


@app.delete('/api/projects/<int:project_id>/repository-references/<int:reference_id>')
def delete_repository_reference(project_id, reference_id):
    connection = None
    cursor = None
    try:
        connection = db()
        cursor = connection.cursor()
        cursor.execute(
            'DELETE FROM project_repository_references WHERE id=%s AND project_id=%s',
            (reference_id, project_id),
        )
        if cursor.rowcount == 0:
            return _error('not_found', 'Saved repository reference not found.', 404)
        connection.commit()
        return jsonify({'deleted': True})
    except mysql.connector.Error:
        if connection:
            connection.rollback()
        logger.exception('Could not delete saved GitHub repository reference')
        return _error('repository_reference_delete_failed', 'Repository reference could not be deleted.', 503)
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


def _feedback_actor_id():
    current_user = getattr(g, 'current_user', None)
    return current_user.get('id') if isinstance(current_user, dict) else None


@app.get('/api/projects/<int:project_id>/feedback')
def get_project_feedback(project_id):
    user_id = _feedback_actor_id()
    if user_id is None:
        return _error('authentication_required', 'Sign in to view your feedback history.', 401)
    connection = None
    cursor = None
    try:
        connection = db()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            'SELECT item_type, decision, COUNT(*) AS total '
            'FROM project_feedback_history WHERE project_id=%s AND user_id=%s '
            'GROUP BY item_type, decision',
            (project_id, user_id),
        )
        summary = {
            'total': 0,
            'accepted': 0,
            'rejected': 0,
            'by_type': {
                item_type: {'accepted': 0, 'rejected': 0}
                for item_type in ('paper', 'dataset', 'innovation')
            },
        }
        for row in cursor.fetchall():
            count = int(row['total'])
            summary['total'] += count
            summary[row['decision']] += count
            summary['by_type'][row['item_type']][row['decision']] = count
        cursor.execute(
            'SELECT COUNT(*) AS total FROM project_feedback_preferences WHERE user_id=%s',
            (user_id,),
        )
        summary['active_preferences'] = int(cursor.fetchone()['total'])
        cursor.execute(
            'SELECT id, item_type, item_title, source_url, decision, reason, created_at '
            'FROM project_feedback_history WHERE project_id=%s AND user_id=%s '
            'ORDER BY created_at DESC, id DESC LIMIT 100',
            (project_id, user_id),
        )
        history = [{
            **row,
            'created_at': _serialize_datetime(row['created_at']),
        } for row in cursor.fetchall()]
        return jsonify({'project_id': project_id, 'summary': summary, 'history': history})
    except mysql.connector.Error:
        logger.exception('Could not load project feedback history')
        return _error('feedback_unavailable', 'Feedback history could not be loaded.', 503)
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


@app.post('/api/projects/<int:project_id>/feedback')
def create_project_feedback(project_id):
    user_id = _feedback_actor_id()
    if user_id is None:
        return _error('authentication_required', 'Sign in to save ranking feedback.', 401)
    body = request.get_json(silent=True)
    if not _is_object(body):
        return _error('validation_error', 'Request body must be a JSON object.', 400)
    try:
        feedback = prepare_feedback(
            body.get('item_type'),
            body.get('item'),
            body.get('decision'),
            body.get('reason', ''),
        )
    except ValueError as error:
        return _error('validation_error', str(error), 400)

    connection = None
    cursor = None
    try:
        connection = db()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            'INSERT INTO project_feedback_history '
            '(project_id, user_id, item_type, item_key, item_title, source_url, item_snapshot, decision, reason) '
            'VALUES(%s, %s, %s, %s, %s, %s, %s, %s, %s)',
            (
                project_id,
                user_id,
                feedback['item_type'],
                feedback['item_key'],
                feedback['item_title'],
                feedback['source_url'],
                _json_text(feedback['item_snapshot']),
                feedback['decision'],
                feedback['reason'],
            ),
        )
        history_id = cursor.lastrowid
        cursor.execute(
            'INSERT INTO project_feedback_preferences '
            '(user_id, item_type, item_key, item_title, decision, preference_terms) '
            'VALUES(%s, %s, %s, %s, %s, %s) '
            'ON DUPLICATE KEY UPDATE item_title=VALUES(item_title), decision=VALUES(decision), '
            'preference_terms=VALUES(preference_terms), updated_at=UTC_TIMESTAMP()',
            (
                user_id,
                feedback['item_type'],
                feedback['item_key'],
                feedback['item_title'],
                feedback['decision'],
                _json_text(feedback['preference_terms']),
            ),
        )
        connection.commit()
        return jsonify({
            'feedback': {
                'id': history_id,
                'item_type': feedback['item_type'],
                'item_key': feedback['item_key'],
                'item_title': feedback['item_title'],
                'decision': feedback['decision'],
                'reason': feedback['reason'],
                'created_at': datetime.now(timezone.utc).isoformat(),
            },
            'message': 'Feedback saved for future project rankings. Existing evidence and results remain visible.',
        }), 201
    except mysql.connector.Error:
        if connection:
            connection.rollback()
        logger.exception('Could not save project ranking feedback')
        return _error('feedback_save_failed', 'Ranking feedback could not be saved.', 503)
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


@app.delete('/api/me/feedback/preferences')
def reset_user_feedback_preferences():
    user_id = _feedback_actor_id()
    if user_id is None:
        return _error('authentication_required', 'Sign in to reset your ranking preferences.', 401)
    connection = None
    cursor = None
    try:
        connection = db()
        cursor = connection.cursor()
        cursor.execute('DELETE FROM project_feedback_preferences WHERE user_id=%s', (user_id,))
        deleted = cursor.rowcount
        connection.commit()
        return jsonify({
            'deleted_preferences': deleted,
            'message': 'Your ranking preferences across projects were reset; feedback history was retained.',
        })
    except mysql.connector.Error:
        if connection:
            connection.rollback()
        logger.exception('Could not reset project ranking preferences')
        return _error('feedback_reset_failed', 'Ranking preferences could not be reset.', 503)
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


@app.delete('/api/me/feedback')
def delete_user_feedback():
    user_id = _feedback_actor_id()
    if user_id is None:
        return _error('authentication_required', 'Sign in to delete your project feedback.', 401)
    connection = None
    cursor = None
    try:
        connection = db()
        cursor = connection.cursor()
        cursor.execute('DELETE FROM project_feedback_preferences WHERE user_id=%s', (user_id,))
        deleted_preferences = cursor.rowcount
        cursor.execute('DELETE FROM project_feedback_history WHERE user_id=%s', (user_id,))
        deleted_history = cursor.rowcount
        connection.commit()
        return jsonify({
            'deleted_history': deleted_history,
            'deleted_preferences': deleted_preferences,
            'message': 'Your feedback history and ranking preferences across projects were deleted.',
        })
    except mysql.connector.Error:
        if connection:
            connection.rollback()
        logger.exception('Could not delete project feedback')
        return _error('feedback_delete_failed', 'Project feedback could not be deleted.', 503)
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


def _experiment_plan_response(row):
    return {
        'id': row['id'],
        'project_id': row['project_id'],
        'plan': decode_plan_data(row['plan_data']),
        'created_at': _serialize_datetime(row['created_at']),
        'updated_at': _serialize_datetime(row['updated_at']),
    }


def _hardware_scenario_response(row):
    scenario = row['scenario_data']
    if isinstance(scenario, str):
        scenario = json.loads(scenario)
    if not isinstance(scenario, dict):
        raise ValueError('Saved hardware scenario data is invalid.')
    return {
        'id': row['id'],
        'project_id': row['project_id'],
        'name': row['scenario_name'],
        'inputs': scenario['inputs'],
        'estimate': scenario['estimate'],
        'created_at': _serialize_datetime(row['created_at']),
    }


@app.post('/api/projects/<int:project_id>/hardware-estimates/preview')
def preview_hardware_estimate(project_id):
    body = request.get_json(silent=True)
    if not _is_object(body):
        return _error('validation_error', 'Request body must be a JSON object.', 400)
    try:
        return jsonify({'project_id': project_id, 'estimate': estimate_workload(body)})
    except ValueError as error:
        return _error('validation_error', str(error), 400)
    except EstimatorConfigurationError:
        logger.exception('Could not load hardware estimator configuration')
        return _error(
            'estimator_configuration_unavailable',
            'Hardware estimates are unavailable because the reference configuration is invalid.',
            503,
        )


@app.get('/api/projects/<int:project_id>/hardware-scenarios')
def list_hardware_scenarios(project_id):
    connection = None
    cursor = None
    try:
        connection = db()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            'SELECT id, project_id, scenario_name, scenario_data, created_at '
            'FROM project_hardware_scenarios WHERE project_id=%s ORDER BY created_at DESC, id DESC LIMIT 100',
            (project_id,),
        )
        return jsonify({
            'project_id': project_id,
            'scenarios': [_hardware_scenario_response(row) for row in cursor.fetchall()],
        })
    except mysql.connector.Error:
        logger.exception('Could not load hardware scenarios')
        return _error('hardware_scenarios_unavailable', 'Saved hardware scenarios could not be loaded.', 503)
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


@app.post('/api/projects/<int:project_id>/hardware-scenarios')
def save_hardware_scenario(project_id):
    body = request.get_json(silent=True)
    if not _is_object(body):
        return _error('validation_error', 'Request body must be a JSON object.', 400)
    scenario_name, error = _required_text(body, 'name', 200)
    if error:
        return _error('validation_error', error, 400)
    try:
        estimate = estimate_workload(body.get('inputs'))
    except ValueError as error:
        return _error('validation_error', str(error), 400)
    except EstimatorConfigurationError:
        logger.exception('Could not load hardware estimator configuration')
        return _error(
            'estimator_configuration_unavailable',
            'Hardware scenarios cannot be saved because the reference configuration is invalid.',
            503,
        )
    scenario_data = {'inputs': estimate['inputs'], 'estimate': estimate}
    connection = None
    cursor = None
    try:
        connection = db()
        cursor = connection.cursor(dictionary=True)
        actor = getattr(g, 'current_user', None) or {}
        cursor.execute(
            'INSERT INTO project_hardware_scenarios(project_id, scenario_name, scenario_data, created_by) '
            'VALUES(%s, %s, %s, %s)',
            (project_id, scenario_name.strip(), _json_text(scenario_data), actor.get('id')),
        )
        scenario_id = cursor.lastrowid
        cursor.execute(
            'SELECT id, project_id, scenario_name, scenario_data, created_at '
            'FROM project_hardware_scenarios WHERE id=%s AND project_id=%s',
            (scenario_id, project_id),
        )
        row = cursor.fetchone()
        connection.commit()
        return jsonify({'scenario': _hardware_scenario_response(row)}), 201
    except mysql.connector.Error:
        if connection:
            connection.rollback()
        logger.exception('Could not save hardware scenario')
        return _error('hardware_scenario_save_failed', 'Hardware scenario could not be saved.', 503)
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


@app.delete('/api/projects/<int:project_id>/hardware-scenarios/<int:scenario_id>')
def delete_hardware_scenario(project_id, scenario_id):
    connection = None
    cursor = None
    try:
        connection = db()
        cursor = connection.cursor()
        cursor.execute(
            'DELETE FROM project_hardware_scenarios WHERE id=%s AND project_id=%s',
            (scenario_id, project_id),
        )
        if cursor.rowcount == 0:
            return _error('not_found', 'Saved hardware scenario not found.', 404)
        connection.commit()
        return jsonify({'deleted': True})
    except mysql.connector.Error:
        if connection:
            connection.rollback()
        logger.exception('Could not delete hardware scenario')
        return _error('hardware_scenario_delete_failed', 'Hardware scenario could not be deleted.', 503)
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


def _project_alert_response(row):
    return {
        'id': row['id'],
        'project_id': row['project_id'],
        'query': row['query_text'],
        'source_type': row['source_type'],
        'source_provider': row['source_provider'],
        'search_period_hours': row['search_period_hours'],
        'delivery_channel': row['delivery_channel'],
        'status': row['status'],
        'last_checked_at': _serialize_datetime(row['last_checked_at']),
        'next_run_at': _serialize_datetime(row['next_run_at']),
        'last_search_status': _json_value(row['last_search_status']) or {},
        'last_error': row['last_error'],
        'created_at': _serialize_datetime(row['created_at']),
        'updated_at': _serialize_datetime(row['updated_at']),
    }


def _project_alert_notification_response(row):
    return {
        'id': row['id'],
        'alert_id': row['alert_id'],
        'alert_query': row['query_text'],
        'source_type': row['source_type'],
        'source_provider': row['source_provider'],
        'external_id': row['external_id'],
        'title': row['title'],
        'url': row['source_url'],
        'summary': row['summary'],
        'published_at': row['published_at'],
        'payload': _json_value(row['payload']) or {},
        'delivery_channel': row['delivery_channel'],
        'delivery_status': row['delivery_status'],
        'delivery_error': row['delivery_error'],
        'attempt_count': row['attempt_count'],
        'read_at': _serialize_datetime(row['read_at']),
        'created_at': _serialize_datetime(row['created_at']),
        'delivered_at': _serialize_datetime(row['delivered_at']),
    }


@app.get('/api/projects/<int:project_id>/alerts/providers')
def project_alert_providers(project_id):
    return jsonify({
        'providers': alert_provider_options(),
        'delivery_channels': [
            {'id': 'in_app', 'label': 'In-app notification', 'available': True},
            {
                'id': 'email',
                'label': 'Email',
                'available': bool(Config.SMTP_HOST and Config.SMTP_FROM),
            },
        ],
    })


@app.get('/api/projects/<int:project_id>/alerts')
def list_project_alerts(project_id):
    connection = None
    cursor = None
    try:
        connection = db()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            'SELECT id, project_id, query_text, source_type, source_provider, search_period_hours, '
            'delivery_channel, status, last_checked_at, next_run_at, last_search_status, last_error, '
            'created_at, updated_at FROM project_alert_subscriptions '
            'WHERE project_id=%s AND user_id=%s ORDER BY created_at DESC, id DESC',
            (project_id, g.current_user['id']),
        )
        return jsonify({'alerts': [_project_alert_response(row) for row in cursor.fetchall()]})
    except mysql.connector.Error:
        logger.exception('Could not load project alert subscriptions')
        return _error('alerts_unavailable', 'Alert subscriptions could not be loaded.', 503)
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


@app.post('/api/projects/<int:project_id>/alerts')
def create_project_alert(project_id):
    body = request.get_json(silent=True)
    alert, error = validate_alert_input(body)
    if error:
        return _error('validation_error', error, 400)
    connection = None
    cursor = None
    try:
        connection = db()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            'INSERT INTO project_alert_subscriptions '
            '(project_id, user_id, query_text, source_type, source_provider, search_period_hours, '
            'delivery_channel, status, next_run_at) '
            'VALUES(%s, %s, %s, %s, %s, %s, %s, %s, '
            'IF(%s=%s, UTC_TIMESTAMP(), NULL))',
            (
                project_id,
                g.current_user['id'],
                alert['query'],
                alert['source_type'],
                alert['source_provider'],
                alert['search_period_hours'],
                alert['delivery_channel'],
                alert['status'],
                alert['status'],
                'active',
            ),
        )
        alert_id = cursor.lastrowid
        cursor.execute(
            'SELECT id, project_id, query_text, source_type, source_provider, search_period_hours, '
            'delivery_channel, status, last_checked_at, next_run_at, last_search_status, last_error, '
            'created_at, updated_at FROM project_alert_subscriptions WHERE id=%s AND project_id=%s',
            (alert_id, project_id),
        )
        row = cursor.fetchone()
        connection.commit()
        return jsonify({'alert': _project_alert_response(row)}), 201
    except mysql.connector.Error:
        if connection:
            connection.rollback()
        logger.exception('Could not create project alert subscription')
        return _error('alert_create_failed', 'Alert subscription could not be created.', 503)
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


@app.put('/api/projects/<int:project_id>/alerts/<int:alert_id>')
def update_project_alert(project_id, alert_id):
    body = request.get_json(silent=True)
    if not _is_object(body):
        return _error('validation_error', 'Request body must be a JSON object.', 400)
    connection = None
    cursor = None
    try:
        connection = db()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            'SELECT query_text, source_type, search_period_hours, delivery_channel, status '
            'FROM project_alert_subscriptions WHERE id=%s AND project_id=%s AND user_id=%s',
            (alert_id, project_id, g.current_user['id']),
        )
        existing = cursor.fetchone()
        if not existing:
            return _error('not_found', 'Alert subscription not found.', 404)
        candidate = {
            'query': body.get('query', existing['query_text']),
            'source_type': body.get('source_type', existing['source_type']),
            'search_period_hours': body.get('search_period_hours', existing['search_period_hours']),
            'delivery_channel': body.get('delivery_channel', existing['delivery_channel']),
            'status': body.get('status', existing['status']),
        }
        alert, error = validate_alert_input(
            candidate,
            require_available=candidate['source_type'] != existing['source_type'],
            require_delivery_available=(
                candidate['delivery_channel'] != existing['delivery_channel']
                and candidate['delivery_channel'] == 'email'
            ),
        )
        if error:
            return _error('validation_error', error, 400)
        cursor.execute(
            'UPDATE project_alert_subscriptions SET query_text=%s, source_type=%s, source_provider=%s, '
            'search_period_hours=%s, delivery_channel=%s, status=%s, '
            'next_run_at=IF(%s=%s, UTC_TIMESTAMP(), NULL) '
            'WHERE id=%s AND project_id=%s AND user_id=%s',
            (
                alert['query'],
                alert['source_type'],
                alert['source_provider'],
                alert['search_period_hours'],
                alert['delivery_channel'],
                alert['status'],
                alert['status'],
                'active',
                alert_id,
                project_id,
                g.current_user['id'],
            ),
        )
        cursor.execute(
            'SELECT id, project_id, query_text, source_type, source_provider, search_period_hours, '
            'delivery_channel, status, last_checked_at, next_run_at, last_search_status, last_error, '
            'created_at, updated_at FROM project_alert_subscriptions WHERE id=%s AND project_id=%s '
            'AND user_id=%s',
            (alert_id, project_id, g.current_user['id']),
        )
        row = cursor.fetchone()
        connection.commit()
        return jsonify({'alert': _project_alert_response(row)})
    except mysql.connector.Error:
        if connection:
            connection.rollback()
        logger.exception('Could not update project alert subscription')
        return _error('alert_update_failed', 'Alert subscription could not be updated.', 503)
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


@app.delete('/api/projects/<int:project_id>/alerts/<int:alert_id>')
def delete_project_alert(project_id, alert_id):
    connection = None
    cursor = None
    try:
        connection = db()
        cursor = connection.cursor()
        cursor.execute(
            'DELETE FROM project_alert_subscriptions WHERE id=%s AND project_id=%s AND user_id=%s',
            (alert_id, project_id, g.current_user['id']),
        )
        if cursor.rowcount == 0:
            return _error('not_found', 'Alert subscription not found.', 404)
        connection.commit()
        return jsonify({'deleted': True})
    except mysql.connector.Error:
        if connection:
            connection.rollback()
        logger.exception('Could not delete project alert subscription')
        return _error('alert_delete_failed', 'Alert subscription could not be deleted.', 503)
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


@app.post('/api/projects/<int:project_id>/alerts/<int:alert_id>/test')
def test_project_alert(project_id, alert_id):
    connection = None
    cursor = None
    try:
        connection = db()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            'SELECT a.*, u.email AS recipient_email, p.title AS project_title '
            'FROM project_alert_subscriptions a JOIN users u ON u.id=a.user_id '
            'JOIN projects p ON p.id=a.project_id '
            'WHERE a.id=%s AND a.project_id=%s AND a.user_id=%s',
            (alert_id, project_id, g.current_user['id']),
        )
        alert = cursor.fetchone()
        if not alert:
            return _error('not_found', 'Alert subscription not found.', 404)
        result = process_alert(connection, alert)
        return jsonify({'result': result})
    except mysql.connector.Error:
        if connection:
            connection.rollback()
        logger.exception('Could not test project alert')
        return _error('alert_test_failed', 'Alert test could not be completed.', 503)
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


@app.get('/api/projects/<int:project_id>/alerts/notifications')
def list_project_alert_notifications(project_id):
    alert_id = request.args.get('alert_id')
    if alert_id is not None:
        try:
            alert_id = int(alert_id)
        except ValueError:
            return _error('validation_error', 'alert_id must be a positive integer.', 400)
        if alert_id < 1:
            return _error('validation_error', 'alert_id must be a positive integer.', 400)
    try:
        limit = int(request.args.get('limit', '50'))
    except ValueError:
        return _error('validation_error', 'limit must be an integer from 1 to 100.', 400)
    if not 1 <= limit <= 100:
        return _error('validation_error', 'limit must be an integer from 1 to 100.', 400)
    connection = None
    cursor = None
    try:
        connection = db()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            'SELECT n.id, n.alert_id, a.query_text, n.source_type, n.source_provider, n.external_id, '
            'n.title, n.source_url, n.summary, n.published_at, n.payload, n.delivery_channel, '
            'n.delivery_status, n.delivery_error, n.attempt_count, n.read_at, n.created_at, n.delivered_at '
            'FROM project_alert_notifications n JOIN project_alert_subscriptions a ON a.id=n.alert_id '
            'WHERE n.project_id=%s AND n.user_id=%s AND (%s IS NULL OR n.alert_id=%s) '
            'ORDER BY n.created_at DESC, n.id DESC LIMIT %s',
            (project_id, g.current_user['id'], alert_id, alert_id, limit),
        )
        return jsonify({
            'notifications': [
                _project_alert_notification_response(row)
                for row in cursor.fetchall()
            ],
        })
    except mysql.connector.Error:
        logger.exception('Could not load project alert notifications')
        return _error('alert_notifications_unavailable', 'Notification records could not be loaded.', 503)
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


@app.post('/api/projects/<int:project_id>/experiment-plans/template')
def create_experiment_plan_template(project_id):
    body = request.get_json(silent=True)
    if not _is_object(body) or not _is_object(body.get('project')):
        return _error('validation_error', 'project must be a JSON object', 400)
    project_data = body['project']
    title, error = _required_text(project_data, 'title', 500)
    if error:
        return _error('validation_error', error, 400)
    project_level = project_data.get('project_level') or 'Major Project'
    if not isinstance(project_level, str) or len(project_level) > 80:
        return _error('validation_error', 'project_level must be a string of 80 characters or fewer', 400)
    technologies = project_data.get('technologies', [])
    if (
        not isinstance(technologies, list) or len(technologies) > 100 or
        any(not isinstance(item, str) or not item.strip() or len(item) > 120 for item in technologies)
    ):
        return _error('validation_error', 'technologies must be a list of up to 100 non-empty strings', 400)
    recommendations = body.get('recommendations', [])
    if not isinstance(recommendations, list) or len(recommendations) > 50:
        return _error('validation_error', 'recommendations must be a list of at most 50 items', 400)
    normalized_recommendations = []
    for index, recommendation in enumerate(recommendations):
        if not _is_object(recommendation):
            return _error('validation_error', f'recommendations[{index}] must be an object', 400)
        recommendation_id = (
            recommendation.get('id')
            if recommendation.get('id') is not None
            else recommendation.get('feature')
        )
        if (
            not isinstance(recommendation_id, (int, str)) or
            isinstance(recommendation_id, bool) or not str(recommendation_id).strip()
        ):
            return _error('validation_error', f'recommendations[{index}].id is invalid', 400)
        feature, error = _required_text(recommendation, 'feature', 500)
        if error:
            return _error('validation_error', f'recommendations[{index}].{error}', 400)
        evidence_ids = recommendation.get('supporting_evidence_ids', [])
        if (
            not isinstance(evidence_ids, list) or len(evidence_ids) > 200 or
            any(type(evidence_id) is not int or evidence_id < 1 for evidence_id in evidence_ids)
        ):
            return _error(
                'validation_error',
                f'recommendations[{index}].supporting_evidence_ids must contain positive integer IDs',
                400,
            )
        normalized_recommendations.append({
            'id': str(recommendation_id),
            'feature': feature,
            'supporting_evidence_ids': list(dict.fromkeys(evidence_ids)),
        })
    roadmap = build_milestone_roadmap({
        'title': title,
        'project_level': project_level.strip(),
        'technologies': [technology.strip() for technology in technologies],
    }, normalized_recommendations)
    return jsonify({'roadmap': roadmap})


@app.get('/api/projects/<int:project_id>/experiment-plans')
def list_experiment_plans(project_id):
    connection = None
    cursor = None
    try:
        connection = db()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            'SELECT id, project_id, plan_data, created_at, updated_at '
            'FROM project_experiment_plans WHERE project_id=%s ORDER BY updated_at DESC, id DESC',
            (project_id,),
        )
        return jsonify({'plans': [_experiment_plan_response(row) for row in cursor.fetchall()]})
    except mysql.connector.Error:
        logger.exception('Could not load experiment plans')
        return _error('experiment_plans_unavailable', 'Experiment plans could not be loaded.', 503)
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


@app.post('/api/projects/<int:project_id>/experiment-plans')
def create_experiment_plan(project_id):
    body = request.get_json(silent=True)
    if not _is_object(body):
        return _error('validation_error', 'Request body must be a JSON object.', 400)
    plan, error = validate_experiment_plan(body.get('plan'))
    if error:
        return _error('validation_error', error, 400)
    connection = None
    cursor = None
    try:
        connection = db()
        cursor = connection.cursor(dictionary=True)
        actor_id = getattr(g, 'current_user', None)
        actor_id = actor_id['id'] if actor_id else None
        cursor.execute(
            'INSERT INTO project_experiment_plans(project_id, plan_data, created_by, updated_by) '
            'VALUES(%s, %s, %s, %s)',
            (project_id, json.dumps(plan), actor_id, actor_id),
        )
        plan_id = cursor.lastrowid
        if actor_id:
            _record_activity(
                cursor, project_id, actor_id, 'experiment_plan_created',
                'experiment_plan', str(plan_id), {'title': plan['title']},
            )
        cursor.execute(
            'SELECT id, project_id, plan_data, created_at, updated_at '
            'FROM project_experiment_plans WHERE id=%s AND project_id=%s',
            (plan_id, project_id),
        )
        row = cursor.fetchone()
        connection.commit()
        return jsonify({'data': _experiment_plan_response(row)}), 201
    except mysql.connector.Error:
        if connection:
            connection.rollback()
        logger.exception('Could not save experiment plan')
        return _error('experiment_plan_save_failed', 'Experiment plan could not be saved.', 503)
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


@app.get('/api/projects/<int:project_id>/experiment-plans/<int:plan_id>')
def get_experiment_plan(project_id, plan_id):
    connection = None
    cursor = None
    try:
        connection = db()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            'SELECT id, project_id, plan_data, created_at, updated_at '
            'FROM project_experiment_plans WHERE id=%s AND project_id=%s',
            (plan_id, project_id),
        )
        row = cursor.fetchone()
        if not row:
            return _error('not_found', 'Experiment plan not found.', 404)
        return jsonify({'data': _experiment_plan_response(row)})
    except mysql.connector.Error:
        logger.exception('Could not load experiment plan')
        return _error('experiment_plans_unavailable', 'Experiment plan could not be loaded.', 503)
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


@app.put('/api/projects/<int:project_id>/experiment-plans/<int:plan_id>')
def update_experiment_plan(project_id, plan_id):
    body = request.get_json(silent=True)
    if not _is_object(body):
        return _error('validation_error', 'Request body must be a JSON object.', 400)
    plan, error = validate_experiment_plan(body.get('plan'))
    if error:
        return _error('validation_error', error, 400)
    connection = None
    cursor = None
    try:
        connection = db()
        cursor = connection.cursor(dictionary=True)
        actor_id = getattr(g, 'current_user', None)
        actor_id = actor_id['id'] if actor_id else None
        cursor.execute(
            'UPDATE project_experiment_plans SET plan_data=%s, updated_by=%s '
            'WHERE id=%s AND project_id=%s',
            (json.dumps(plan), actor_id, plan_id, project_id),
        )
        if cursor.rowcount == 0:
            cursor.execute(
                'SELECT id FROM project_experiment_plans WHERE id=%s AND project_id=%s',
                (plan_id, project_id),
            )
            if not cursor.fetchone():
                return _error('not_found', 'Experiment plan not found.', 404)
        if actor_id:
            _record_activity(
                cursor, project_id, actor_id, 'experiment_plan_updated',
                'experiment_plan', str(plan_id), {'title': plan['title']},
            )
        cursor.execute(
            'SELECT id, project_id, plan_data, created_at, updated_at '
            'FROM project_experiment_plans WHERE id=%s AND project_id=%s',
            (plan_id, project_id),
        )
        row = cursor.fetchone()
        connection.commit()
        return jsonify({'data': _experiment_plan_response(row)})
    except mysql.connector.Error:
        if connection:
            connection.rollback()
        logger.exception('Could not update experiment plan')
        return _error('experiment_plan_save_failed', 'Experiment plan could not be saved.', 503)
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


@app.get('/api/projects/<int:project_id>/experiment-plans/<int:plan_id>/export')
def export_experiment_plan(project_id, plan_id):
    connection = None
    cursor = None
    try:
        connection = db()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            'SELECT id, project_id, plan_data, created_at, updated_at '
            'FROM project_experiment_plans WHERE id=%s AND project_id=%s',
            (plan_id, project_id),
        )
        row = cursor.fetchone()
        if not row:
            return _error('not_found', 'Experiment plan not found.', 404)
        stored = _experiment_plan_response(row)
        export_format = request.args.get('format', 'json').lower()
        if export_format == 'json':
            response = make_response(jsonify({
                'project_id': project_id,
                'plan_id': plan_id,
                'created_at': stored['created_at'],
                'updated_at': stored['updated_at'],
                'plan': stored['plan'],
            }))
            response.headers['Content-Disposition'] = f'attachment; filename="experiment-plan-{plan_id}.json"'
            return response
        if export_format == 'markdown':
            response = make_response(render_experiment_plan_markdown(stored['plan'], project_id, plan_id))
            response.mimetype = 'text/markdown'
            response.headers['Content-Disposition'] = f'attachment; filename="experiment-plan-{plan_id}.md"'
            return response
        return _error('validation_error', 'format must be json or markdown.', 400)
    except mysql.connector.Error:
        logger.exception('Could not export experiment plan')
        return _error('experiment_plans_unavailable', 'Experiment plan could not be exported.', 503)
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


@app.post('/api/project/analyze')
def project_analyze():
    data = request.get_json(silent=True)
    if not _is_object(data):
        return _error('validation_error', 'Request body must be a JSON object', 400)
    title, error = _required_text(data, 'title', 500)
    if error:
        return _error('validation_error', error, 400)
    description, error = _required_text(data, 'description')
    if error:
        return _error('validation_error', error, 400)
    metric_evidence, error = validate_evaluation_evidence(data.get('evaluation_evidence'))
    if error:
        return _error('validation_error', error, 400)
    recommendation_evidence_ids, error = _validate_recommendation_evidence_ids(
        data.get('recommendation_evidence_ids')
    )
    if error:
        return _error('validation_error', error, 400)
    research_gap_evidence, error = _validate_research_gap_evidence(
        data.get('research_gap_evidence')
    )
    if error:
        return _error('validation_error', error, 400)
    if 'technologies' in data and not isinstance(data['technologies'], list):
        return _error('validation_error', 'technologies must be a list', 400)

    project_data = {
        'title': title,
        'description': description,
        'domain': data.get('domain'),
        'technologies': data.get('technologies') or [],
        'project_level': data.get('project_level'),
    }
    if len(project_data['technologies']) > 100:
        return _error('validation_error', 'technologies must contain 100 items or fewer', 400)

    project_id = data.get('project_id')
    if project_id is not None:
        try:
            if isinstance(project_id, bool):
                raise ValueError
            project_id = int(project_id)
            if project_id < 1:
                raise ValueError
        except (TypeError, ValueError):
            return _error('validation_error', 'project_id must be a positive integer', 400)

    try:
        analysis = analyze(project_data)
    except Exception:
        logger.exception('Project analysis failed')
        return _error('analysis_failed', 'Project analysis failed. Please try again.', 502)

    evidence_records = _load_evaluation_records(metric_evidence)
    recommendation_evidence = _load_recommendation_evidence(recommendation_evidence_ids)
    gap_evidence_records = _load_evaluation_records({
        'research_gap': research_gap_evidence,
    })
    apply_research_gap_evidence(
        analysis.get('research_gaps', []),
        research_gap_evidence,
        gap_evidence_records,
    )
    analysis['innovations'] = generate_recommendations(
        analysis.get('limitations', []),
        analysis.get('research_gaps', []),
        recommendation_evidence,
    )
    analysis['recommendations'] = analysis['innovations']
    analysis.update(calculate_evaluation(metric_evidence, evidence_records))
    analysis['project'] = project_data

    source_status = _source_status(analysis)
    dataset_status = _dataset_status()
    analysis['project'] = project_data
    user_id = _feedback_actor_id()
    analysis['personalized_ranking_status'] = {
        'status': 'not_personalized',
        'message': 'No signed-in user preferences were applied; original rankings and evidence are unchanged.',
    }
    connection = None
    cursor = None
    try:
        connection = db()
        cursor = connection.cursor(dictionary=True)
        if project_id is None:
            cursor.execute(
                'INSERT INTO projects(title, description, domain, technologies, project_level, owner_user_id) '
                'VALUES(%s, %s, %s, %s, %s, %s)',
                (
                    project_data['title'],
                    project_data['description'],
                    project_data['domain'],
                    _json_text(project_data['technologies']),
                    project_data['project_level'],
                    getattr(g, 'current_user', {}).get('id'),
                ),
            )
            project_id = cursor.lastrowid
            _initialize_project_owner(cursor, project_id)
        else:
            cursor.execute('SELECT id FROM projects WHERE id=%s FOR UPDATE', (project_id,))
            if not cursor.fetchone():
                connection.rollback()
                return jsonify({'error': 'Project not found'}), 404
            cursor.execute(
                'UPDATE projects SET title=%s, description=%s, domain=%s, technologies=%s, project_level=%s '
                'WHERE id=%s',
                (
                    project_data['title'],
                    project_data['description'],
                    project_data['domain'],
                    _json_text(project_data['technologies']),
                    project_data['project_level'],
                    project_id,
                ),
            )

        cursor.execute(
            'SELECT COALESCE(MAX(version), 0) + 1 AS next_version '
            'FROM project_analysis_snapshots WHERE project_id=%s',
            (project_id,),
        )
        version = cursor.fetchone()['next_version']
        analysis['project_id'] = project_id
        snapshot_analysis = copy.deepcopy(analysis)
        snapshot_analysis.pop('personalized_ranking_status', None)
        if user_id is not None:
            paper_preferences = load_preferences(cursor, user_id, 'paper')
            innovation_preferences = load_preferences(cursor, user_id, 'innovation')
            ranked_papers = rank_items(analysis.get('papers', []), 'paper', paper_preferences)
            ranked_innovations = rank_items(
                analysis.get('innovations', []),
                'innovation',
                innovation_preferences,
            )
            analysis['papers'] = ranked_papers
            analysis['innovations'] = ranked_innovations
            analysis['recommendations'] = analysis['innovations']
            analysis['personalized_ranking_status'] = {
                'status': 'applied',
                'message': 'Your saved preferences were considered; any adjustment affects ordering only. Source scores and evidence are unchanged.',
            }
        analysis['analysis_mode'] = 'live'
        analysis['source_status'] = source_status
        analysis['dataset_status'] = dataset_status
        snapshot_analysis['analysis_mode'] = 'live'
        snapshot_analysis['source_status'] = source_status
        snapshot_analysis['dataset_status'] = dataset_status
        snapshot_data = {'project': project_data, 'analysis': snapshot_analysis}
        cursor.execute(
            'INSERT INTO project_analysis_snapshots '
            '(project_id, version, mode, snapshot_data, source_status, dataset_status) '
            'VALUES(%s, %s, %s, %s, %s, %s)',
            (
                project_id,
                version,
                'live',
                _json_text(snapshot_data),
                _json_text(source_status),
                _json_text(dataset_status),
            ),
        )
        snapshot_id = cursor.lastrowid
        if getattr(g, 'current_user', None):
            _record_activity(
                cursor, project_id, g.current_user['id'], 'analysis_snapshot_created',
                'snapshot', str(snapshot_id), {'version': version, 'mode': 'live'},
            )
        connection.commit()
        analysis.update({
            'snapshot_id': snapshot_id,
            'snapshot_version': version,
            'snapshot_created_at': datetime.now(timezone.utc).isoformat(),
        })
        analysis['recommendation_persistence'] = _persist_recommendations(
            analysis['innovations'],
            project_id,
            title,
        )
        return jsonify(analysis)
    except mysql.connector.Error:
        if connection:
            connection.rollback()
        if user_id is not None and analysis['personalized_ranking_status']['status'] != 'applied':
            analysis['personalized_ranking_status'] = {
                'status': 'unavailable',
                'message': 'Your feedback preferences could not be loaded; the original ranking is shown.',
            }
        analysis['persistence'] = 'Database unavailable; analysis returned without saving.'
        analysis['recommendation_persistence'] = _persist_recommendations(
            analysis['innovations'],
            project_id,
            title,
        )
        return jsonify(analysis)
    except Exception:
        if connection:
            connection.rollback()
        logger.exception('Analysis succeeded but snapshot persistence failed')
        return jsonify({
            'error': 'Analysis could not be saved as a snapshot. Check database availability and try again.'
        }), 503
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


@app.post('/api/project/snapshots')
def create_demo_snapshot():
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return jsonify({'error': 'Request body must be a JSON object'}), 400
    project_data = data.get('project')
    analysis = data.get('analysis')
    if not isinstance(project_data, dict) or not isinstance(analysis, dict):
        return jsonify({'error': 'A project and complete analysis are required'}), 400
    if not isinstance(analysis.get('papers', []), list):
        return jsonify({'error': 'Analysis papers must be a list'}), 400
    title = project_data.get('title')
    description = project_data.get('description')
    technologies = project_data.get('technologies') or []
    if not isinstance(title, str) or not title.strip() or not isinstance(description, str) or not description.strip():
        return jsonify({'error': 'Title and description are required'}), 400
    if not isinstance(technologies, list):
        return jsonify({'error': 'Technologies must be a list'}), 400

    project_data = {
        'title': title.strip(),
        'description': description.strip(),
        'domain': project_data.get('domain'),
        'technologies': technologies,
        'project_level': project_data.get('project_level'),
    }
    analysis['research_gaps'] = prepare_research_gaps(
        analysis.get('research_gaps', [])
    )
    source_status = _source_status(analysis, mode='demo')
    dataset_status = {
        'status': 'not_searched',
        'source': 'Hugging Face Datasets',
        'results': 0,
        'message': 'Sample analysis preview; no dataset search was performed.',
    }
    connection = None
    cursor = None
    try:
        connection = db()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            'INSERT INTO projects(title, description, domain, technologies, project_level, owner_user_id) '
            'VALUES(%s, %s, %s, %s, %s, %s)',
            (
                project_data['title'],
                project_data['description'],
                project_data['domain'],
                _json_text(project_data['technologies']),
                project_data['project_level'],
                getattr(g, 'current_user', {}).get('id'),
            ),
        )
        project_id = cursor.lastrowid
        _initialize_project_owner(cursor, project_id)
        cursor.execute(
            'SELECT COALESCE(MAX(version), 0) + 1 AS next_version '
            'FROM project_analysis_snapshots WHERE project_id=%s',
            (project_id,),
        )
        version = cursor.fetchone()['next_version']
        analysis.update({
            'project': project_data,
            'project_id': project_id,
            'analysis_mode': 'demo',
            'source_status': source_status,
            'dataset_status': dataset_status,
        })
        cursor.execute(
            'INSERT INTO project_analysis_snapshots '
            '(project_id, version, mode, snapshot_data, source_status, dataset_status) '
            'VALUES(%s, %s, %s, %s, %s, %s)',
            (
                project_id,
                version,
                'demo',
                _json_text({'project': project_data, 'analysis': analysis}),
                _json_text(source_status),
                _json_text(dataset_status),
            ),
        )
        snapshot_id = cursor.lastrowid
        if getattr(g, 'current_user', None):
            _record_activity(
                cursor, project_id, g.current_user['id'], 'analysis_snapshot_created',
                'snapshot', str(snapshot_id), {'version': version, 'mode': 'demo'},
            )
        connection.commit()
        analysis.update({'snapshot_id': snapshot_id, 'snapshot_version': version})
        return jsonify(analysis)
    except Exception:
        if connection:
            connection.rollback()
        logger.exception('Demo snapshot persistence failed')
        return jsonify({'error': 'Demo preview is available, but its snapshot could not be saved.'}), 503
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


@app.get('/api/projects/<int:project_id>/snapshots')
def list_snapshots(project_id):
    connection = None
    cursor = None
    try:
        connection = db()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            'SELECT id, project_id, version, mode, source_status, dataset_status, archived, created_at '
            'FROM project_analysis_snapshots WHERE project_id=%s ORDER BY version DESC',
            (project_id,),
        )
        snapshots = []
        for row in cursor.fetchall():
            snapshots.append({
                'id': row['id'],
                'project_id': row['project_id'],
                'version': row['version'],
                'mode': row['mode'],
                'source_status': _json_value(row['source_status']) or {},
                'dataset_status': _json_value(row['dataset_status']) or {},
                'archived': bool(row['archived']),
                'created_at': _serialize_datetime(row['created_at']),
            })
        return jsonify({'snapshots': snapshots})
    except Exception:
        return _snapshot_error('Could not load snapshot history.')
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


@app.get('/api/projects/<int:project_id>/snapshots/compare')
def compare_snapshots(project_id):
    left_id = request.args.get('left')
    right_id = request.args.get('right')
    try:
        left_id, right_id = int(left_id), int(right_id)
        if left_id == right_id:
            raise ValueError
    except (TypeError, ValueError):
        return jsonify({'error': 'Provide two different snapshot IDs as left and right'}), 400

    connection = None
    cursor = None
    try:
        connection = db()
        cursor = connection.cursor(dictionary=True)
        left = _load_snapshot(cursor, project_id, left_id)
        right = _load_snapshot(cursor, project_id, right_id)
        if not left or not right:
            return jsonify({'error': 'One or both snapshots were not found for this project'}), 404
        return jsonify({'left': left, 'right': right})
    except Exception:
        return _snapshot_error('Could not compare snapshots.')
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


@app.get('/api/projects/<int:project_id>/snapshots/<int:snapshot_id>')
def get_snapshot(project_id, snapshot_id):
    connection = None
    cursor = None
    try:
        connection = db()
        cursor = connection.cursor(dictionary=True)
        snapshot = _load_snapshot(cursor, project_id, snapshot_id)
        if not snapshot:
            return jsonify({'error': 'Snapshot not found'}), 404
        return jsonify({'snapshot': snapshot})
    except Exception:
        return _snapshot_error('Could not load snapshot.')
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


@app.post('/api/projects/<int:project_id>/snapshots/<int:snapshot_id>/restore')
def restore_snapshot(project_id, snapshot_id):
    return get_snapshot(project_id, snapshot_id)


@app.post('/api/projects/<int:project_id>/snapshots/<int:snapshot_id>/archive')
def archive_snapshot(project_id, snapshot_id):
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict) or not isinstance(data.get('archived'), bool):
        return jsonify({'error': 'archived must be true or false'}), 400

    connection = None
    cursor = None
    try:
        connection = db()
        cursor = connection.cursor()
        cursor.execute(
            'UPDATE project_analysis_snapshots SET archived=%s WHERE project_id=%s AND id=%s',
            (data['archived'], project_id, snapshot_id),
        )
        if cursor.rowcount == 0:
            connection.rollback()
            return jsonify({'error': 'Snapshot not found'}), 404
        if getattr(g, 'current_user', None):
            _record_activity(
                cursor, project_id, g.current_user['id'],
                'snapshot_archived' if data['archived'] else 'snapshot_unarchived',
                'snapshot', str(snapshot_id), {'archived': data['archived']},
            )
        connection.commit()
        return jsonify({'archived': data['archived']})
    except Exception:
        if connection:
            connection.rollback()
        return _snapshot_error('Could not update snapshot archive status.')
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


@app.delete('/api/projects/<int:project_id>/snapshots/<int:snapshot_id>')
def delete_snapshot(project_id, snapshot_id):
    connection = None
    cursor = None
    try:
        connection = db()
        cursor = connection.cursor()
        cursor.execute(
            'DELETE FROM project_analysis_snapshots WHERE project_id=%s AND id=%s',
            (project_id, snapshot_id),
        )
        if cursor.rowcount == 0:
            connection.rollback()
            return jsonify({'error': 'Snapshot not found'}), 404
        if getattr(g, 'current_user', None):
            _record_activity(
                cursor, project_id, g.current_user['id'], 'snapshot_deleted',
                'snapshot', str(snapshot_id), {},
            )
        connection.commit()
        return jsonify({'deleted': True})
    except Exception:
        if connection:
            connection.rollback()
        return _snapshot_error('Could not delete snapshot.')
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


@app.get('/api/projects/<int:project_id>/snapshots/<int:snapshot_id>/export')
def export_snapshot(project_id, snapshot_id):
    connection = None
    cursor = None
    try:
        connection = db()
        cursor = connection.cursor(dictionary=True)
        snapshot = _load_snapshot(cursor, project_id, snapshot_id)
        if not snapshot:
            return jsonify({'error': 'Snapshot not found'}), 404
        response = make_response(json.dumps(snapshot, ensure_ascii=False, indent=2, default=str))
        response.headers['Content-Type'] = 'application/json; charset=utf-8'
        response.headers['Content-Disposition'] = f'attachment; filename=project-{project_id}-snapshot-v{snapshot["version"]}.json'
        return response
    except Exception:
        return _snapshot_error('Could not export snapshot.')
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


@app.get('/api/research/search')
def search():
    from services.paper_search import search_papers

    query = request.args.get('q', '').strip()
    if not query:
        return jsonify({'error': 'q is required'}), 400
    papers, errors = search_papers(query)
    return jsonify({'papers': papers, 'errors': errors})


@app.get('/api/research/trends')
def research_trends():
    """Returns frontend-ready publication, keyword, citation, and collaboration trends."""
    from services.paper_search import search_papers
    from services.research_trends import build_research_trends

    query = request.args.get('q', '').strip()
    if not query:
        return _error('validation_error', 'q is required', 400)
    if len(query) > 200:
        return _error('validation_error', 'q must be 200 characters or fewer', 400)
    try:
        papers, errors = search_papers(query, limit=50)
        trends = build_research_trends(query, papers, errors)
    except Exception:
        logger.exception('Research trend analysis failed')
        return _error('trend_analysis_failed', 'Research trends could not be calculated', 502)
    return jsonify({'data': trends})


@app.post('/api/novelty/search')
def novelty_search():
    """Searches academic and configured patent sources as a novelty-search aid."""
    data = request.get_json(silent=True)
    if not _is_object(data):
        return _error('validation_error', 'Request body must be a JSON object', 400)
    title, error = _required_text(data, 'title', 500)
    if error:
        return _error('validation_error', error, 400)
    description, error = _required_text(data, 'description', 5000)
    if error:
        return _error('validation_error', error, 400)
    domain = data.get('domain', '')
    if not isinstance(domain, str) or len(domain) > 200:
        return _error('validation_error', 'domain must be a string of 200 characters or fewer', 400)
    technologies = data.get('technologies', [])
    if (
        not isinstance(technologies, list) or len(technologies) > 100 or
        any(not isinstance(item, str) or not item.strip() or len(item) > 120 for item in technologies)
    ):
        return _error(
            'validation_error',
            'technologies must be a list of up to 100 non-empty strings, each 120 characters or fewer',
            400,
        )
    try:
        result = search_novelty_sources({
            'title': title,
            'description': description,
            'domain': domain.strip(),
            'technologies': [item.strip() for item in technologies],
        })
    except Exception:
        logger.exception('Novelty search failed')
        return _error('novelty_search_failed', 'Novelty search could not be completed', 502)
    return jsonify({'data': result})


def _validate_dataset_filters(filters):
    if not _is_object(filters):
        return None, 'filters must be a JSON object'
    allowed = {
        'license', 'license_category', 'commercial_use', 'academic_use',
        'gating_status', 'format', 'min_suitability', 'risk', 'risk_level',
    }
    if set(filters) - allowed:
        return None, f'Unsupported dataset filters: {", ".join(sorted(set(filters) - allowed))}'
    normalized = {}
    for key in ('license', 'format'):
        value = filters.get(key)
        if value is not None:
            if not isinstance(value, str) or not value.strip() or len(value) > 120:
                return None, f'{key} must be a non-empty string of 120 characters or fewer'
            normalized[key] = value.strip()
    choices = {
        'license_category': {
            'unknown', 'permissive', 'public_domain', 'attribution', 'share_alike',
            'no_derivatives', 'noncommercial', 'copyleft',
        },
        'commercial_use': {'allowed', 'allowed_with_conditions', 'not_allowed', 'unknown'},
        'academic_use': {'allowed', 'allowed_with_conditions', 'not_allowed', 'unknown'},
        'gating_status': {'gated', 'ungated', 'unknown'},
        'risk': {'licensing', 'bias', 'size', 'privacy', 'provenance'},
        'risk_level': {'low', 'medium', 'high', 'unknown', 'review_required'},
    }
    for key, allowed_values in choices.items():
        value = filters.get(key)
        if value is not None:
            if not isinstance(value, str) or value not in allowed_values:
                return None, f'{key} must be one of {", ".join(sorted(allowed_values))}'
            normalized[key] = value
    minimum = filters.get('min_suitability')
    if minimum is not None:
        if isinstance(minimum, bool) or not isinstance(minimum, (int, float)) or not 0 <= minimum <= 100:
            return None, 'min_suitability must be a number from 0 to 100'
        normalized['min_suitability'] = float(minimum)
    if bool(normalized.get('risk')) != bool(normalized.get('risk_level')):
        return None, 'risk and risk_level must be provided together'
    return normalized, None


@app.route('/api/datasets/search', methods=['GET', 'POST'])
def dataset_search():
    from requests.exceptions import RequestException
    from services.dataset_search import DATASET_MODEL_NAME, search_datasets

    project_id = None
    if request.method == 'POST':
        body = request.get_json(silent=True)
        if not _is_object(body):
            return _error('validation_error', 'Request body must be a JSON object', 400)
        project_id = body.get('project_id')
        query_parts = []
        for field, max_length in (('q', 200), ('title', 500), ('description', 5000), ('domain', 200)):
            value = body.get(field)
            if value is not None:
                if not isinstance(value, str) or len(value) > max_length:
                    return _error('validation_error', f'{field} must be a string of {max_length} characters or fewer', 400)
                if value.strip():
                    query_parts.append(value.strip())
        technologies = body.get('technologies', [])
        if (
            not isinstance(technologies, list) or len(technologies) > 100 or
            any(not isinstance(item, str) or not item.strip() or len(item) > 120 for item in technologies)
        ):
            return _error('validation_error', 'technologies must be a list of up to 100 non-empty strings', 400)
        query_parts.extend(item.strip() for item in technologies)
        query = ' '.join(query_parts)
        filters = body.get('filters', {})
        include_gated = body.get('include_gated', False)
        if not isinstance(include_gated, bool):
            return _error('validation_error', 'include_gated must be true or false', 400)
    else:
        project_id = request.args.get('project_id')
        query_parts = []
        for field, max_length in (('q', 200), ('description', 5000), ('domain', 200)):
            value = request.args.get(field, '').strip()
            if len(value) > max_length:
                return _error('validation_error', f'{field} must be {max_length} characters or fewer', 400)
            if value:
                query_parts.append(value)
        technologies = request.args.get('technologies', '')
        if len(technologies) > 2000:
            return _error('validation_error', 'technologies must be 2000 characters or fewer', 400)
        query_parts.extend(item.strip() for item in technologies.split(',') if item.strip())
        query = ' '.join(query_parts)
        filters = {
            key: request.args.get(key)
            for key in (
                'license', 'license_category', 'commercial_use', 'academic_use',
                'gating_status', 'format', 'min_suitability', 'risk', 'risk_level',
            )
            if request.args.get(key) is not None
        }
        if filters.get('min_suitability') is not None:
            try:
                filters['min_suitability'] = float(filters['min_suitability'])
            except ValueError:
                return _error('validation_error', 'min_suitability must be a number from 0 to 100', 400)
        include_gated_value = request.args.get('include_gated', 'false').casefold()
        if include_gated_value not in {'true', 'false'}:
            return _error('validation_error', 'include_gated must be true or false', 400)
        include_gated = include_gated_value == 'true'

    if project_id is not None:
        try:
            if isinstance(project_id, bool):
                raise ValueError
            project_id = int(project_id)
            if project_id < 1:
                raise ValueError
        except (TypeError, ValueError):
            return _error('validation_error', 'project_id must be a positive integer', 400)

    if not query:
        return _error('validation_error', 'q or project description fields are required', 400)
    if len(query) > 7000:
        return _error('validation_error', 'Combined project search text must be 7000 characters or fewer', 400)
    filters, filter_error = _validate_dataset_filters(filters)
    if filter_error:
        return _error('validation_error', filter_error, 400)
    if filters.get('gating_status') == 'gated':
        include_gated = True
    try:
        datasets = search_datasets(query, include_gated=include_gated, filters=filters)
    except (RequestException, ValueError, OSError, RuntimeError, ImportError) as error:
        return jsonify({'error': f'Dataset search failed: {error}'}), 502
    personalized_ranking_status = {
        'status': 'not_personalized',
        'message': 'No project feedback preferences were applied; the original order is retained.',
    }
    if project_id is not None:
        user_id = _feedback_actor_id()
        if user_id is None:
            return _error('authentication_required', 'Sign in to use project ranking preferences.', 401)
        connection = None
        cursor = None
        try:
            connection = db()
            cursor = connection.cursor(dictionary=True)
            preferences = load_preferences(cursor, user_id, 'dataset')
            datasets = rank_items(datasets, 'dataset', preferences)
            personalized_ranking_status = {
                'status': 'applied',
                'message': 'Your saved preferences were considered; any adjustment affects ordering only. Source scores and evidence are unchanged.',
            }
        except mysql.connector.Error:
            logger.exception('Could not apply project dataset preferences')
            return _error('feedback_unavailable', 'Personalized dataset ranking is unavailable.', 503)
        except ValueError:
            logger.exception('Dataset records could not be ranked without discarding results')
            return _error('ranking_failed', 'Dataset results could not be safely ranked.', 502)
        finally:
            if cursor:
                cursor.close()
            if connection:
                connection.close()
    return jsonify({
        'datasets': datasets,
        'source': 'Hugging Face Datasets',
        'model': DATASET_MODEL_NAME,
        'query': query,
        'filters': filters,
        'include_gated': include_gated,
        'personalized_ranking_status': personalized_ranking_status,
    })


@app.post('/api/research/compare')
@app.post('/api/research/similarity')
def compare():
    return project_analyze()


@app.post('/api/research/gaps')
@app.post('/api/project/innovations')
@app.post('/api/project/evaluate')
def derived():
    return project_analyze()


@app.post('/api/research/gaps/<string:gap_id>/review')
def review_research_gap(gap_id):
    if not re.fullmatch(r'gap-[a-f0-9]{24}', gap_id):
        return _error('validation_error', 'gap_id is invalid', 400)
    body = request.get_json(silent=True)
    if not _is_object(body):
        return _error('validation_error', 'Request body must be a JSON object', 400)
    snapshot_id = body.get('snapshot_id')
    if type(snapshot_id) is not int or snapshot_id < 1:
        return _error('validation_error', 'snapshot_id must be a positive integer', 400)
    decision = body.get('decision')
    if not isinstance(decision, str) or decision not in {'confirm', 'reject'}:
        return _error('validation_error', 'decision must be confirm or reject', 400)
    reason, error = _required_text(body, 'reason', 2000)
    if error:
        return _error('validation_error', error, 400)

    stored_decision = 'confirmed' if decision == 'confirm' else 'rejected'
    created_at = datetime.now(timezone.utc).isoformat()
    connection = None
    cursor = None
    try:
        connection = db()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            'SELECT id, snapshot_data FROM project_analysis_snapshots WHERE id=%s',
            (snapshot_id,),
        )
        snapshot = cursor.fetchone()
        if not snapshot:
            return _error('not_found', 'Snapshot not found', 404)
        snapshot_data = _json_value(snapshot['snapshot_data']) or {}
        analysis = snapshot_data.get('analysis') or {}
        snapshot_gaps = analysis.get('research_gaps')
        if not isinstance(snapshot_gaps, list) or not any(
            isinstance(gap, dict) and gap.get('gap_id') == gap_id
            for gap in snapshot_gaps
        ):
            return _error('not_found', 'Research gap not found in this snapshot', 404)
        cursor.execute(
            'INSERT INTO research_gap_reviews(snapshot_id, gap_id, decision, reason) '
            'VALUES(%s, %s, %s, %s)',
            (snapshot_id, gap_id, stored_decision, reason),
        )
        review_id = cursor.lastrowid
        connection.commit()
        review = {
            'id': review_id,
            'snapshot_id': snapshot_id,
            'gap_id': gap_id,
            'decision': stored_decision,
            'reason': reason,
            'created_at': created_at,
        }
        return jsonify({'data': review, 'mode': 'mysql'}), 201
    except mysql.connector.Error:
        if connection is not None:
            connection.rollback()
            logger.exception('Could not persist research-gap review')
            return _error('review_failed', 'Could not save the research-gap review.', 503)
        snapshot = next(
            (item for item in _demo_snapshots if item.get('id') == snapshot_id),
            None,
        )
        if snapshot is None:
            return _error(
                'database_unavailable',
                'Database is unavailable and this snapshot is not in the demo store.',
                503,
            )
        snapshot_gaps = (snapshot.get('analysis') or {}).get('research_gaps')
        if not isinstance(snapshot_gaps, list) or not any(
            isinstance(gap, dict) and gap.get('gap_id') == gap_id
            for gap in snapshot_gaps
        ):
            return _error('not_found', 'Research gap snapshot not found', 404)
        review = {
            'id': _next_demo_id('gap_review'),
            'snapshot_id': snapshot_id,
            'gap_id': gap_id,
            'decision': stored_decision,
            'reason': reason,
            'created_at': created_at,
        }
        _demo_gap_reviews.append(review)
        for gap in snapshot_gaps:
            if gap.get('gap_id') == gap_id:
                gap['review_status'] = stored_decision
                gap['review_reason'] = reason
                gap['reviewed_at'] = created_at
        return jsonify({'data': review, 'mode': 'demo'}), 201
    except Exception:
        if connection:
            connection.rollback()
        logger.exception('Could not review research gap')
        return _error('review_failed', 'Could not save the research-gap review.', 503)
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


@app.get('/api/project/report/<int:project_id>')
def report(project_id):
    export_format = request.args.get('format', 'pdf').lower()
    if export_format not in {'preview', 'json', 'html', 'pdf', 'markdown', 'bibtex', 'ris', 'zotero'}:
        return _error('validation_error', 'Unsupported report format', 400)
    requested_snapshot = request.args.get('snapshot_id')
    if requested_snapshot is not None and (
        not requested_snapshot.isdigit() or int(requested_snapshot) < 1
    ):
        return _error('validation_error', 'snapshot_id must be a positive integer', 400)

    connection = None
    cursor = None
    mode = 'mysql'
    snapshot = None
    report_data = None
    try:
        connection = db()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            'SELECT id, title, description, domain, technologies, project_level '
            'FROM projects WHERE id=%s',
            (project_id,),
        )
        project = cursor.fetchone()
        if project is None:
            return _error('not_found', 'Project not found', 404)

        if requested_snapshot:
            cursor.execute(
                'SELECT id, project_id, version, mode, snapshot_data, source_status, dataset_status, created_at '
                'FROM project_analysis_snapshots WHERE project_id=%s AND id=%s',
                (project_id, int(requested_snapshot)),
            )
        else:
            cursor.execute(
                'SELECT id, project_id, version, mode, snapshot_data, source_status, dataset_status, created_at '
                'FROM project_analysis_snapshots WHERE project_id=%s '
                'ORDER BY version DESC, id DESC LIMIT 1',
                (project_id,),
            )
        snapshot = cursor.fetchone()
        if snapshot is None:
            return _error('not_found', 'No analysis snapshot was found for this project', 404)

        snapshot_data = _json_value(snapshot.get('snapshot_data')) or {}
        analysis = snapshot_data.get('analysis') or {}
        project_data = snapshot_data.get('project') or {}
        project.update({
            key: value for key, value in project_data.items()
            if value is not None
        })
        if isinstance(project.get('technologies'), str):
            project['technologies'] = _json_value(project['technologies']) or []

        evidence_ids = set()

        def collect_evidence_ids(value):
            if isinstance(value, dict):
                for key, item in value.items():
                    if key == 'evidence_id' and isinstance(item, (int, str)) and str(item).isdigit():
                        evidence_ids.add(int(item))
                    elif key.endswith('_evidence_ids') or (
                        key in {'supports', 'limits'} and isinstance(item, list)
                    ):
                        if not isinstance(item, list):
                            continue
                        evidence_ids.update(
                            int(record_id) for record_id in item
                            if isinstance(record_id, (int, str)) and str(record_id).isdigit()
                        )
                    else:
                        collect_evidence_ids(item)
            elif isinstance(value, list):
                for item in value:
                    collect_evidence_ids(item)

        collect_evidence_ids(analysis)
        evidence_records = [
            item for item in analysis.get('evidence', [])
            if isinstance(item, dict) and item.get('quoted_text')
        ] if isinstance(analysis.get('evidence'), list) else []
        report_claims = list(analysis.get('claims') or [])

        if evidence_ids:
            placeholders = ','.join(['%s'] * len(evidence_ids))
            ids = tuple(sorted(evidence_ids))
            cursor.execute(
                'SELECT e.id, e.quoted_text, e.page_or_section, e.claim_type, e.confidence, '
                's.title AS source_title, s.authors AS source_authors, s.year AS source_year, '
                's.doi AS source_doi, s.url AS source_url, s.abstract AS source_abstract, '
                's.source_provider FROM evidence_records e '
                'JOIN evidence_sources s ON s.id=e.source_id '
                f'WHERE e.id IN ({placeholders})',
                ids,
            )
            stored_evidence = cursor.fetchall()
            cursor.execute(
                'SELECT review.evidence_id, review.decision FROM evidence_reviews review '
                'JOIN (SELECT evidence_id, MAX(id) AS latest_id FROM evidence_reviews '
                f'WHERE evidence_id IN ({placeholders}) GROUP BY evidence_id) latest '
                'ON latest.latest_id=review.id',
                ids,
            )
            reviews = {row['evidence_id']: row['decision'] for row in cursor.fetchall()}
            for record in stored_evidence:
                evidence_records.append({
                    'id': record['id'],
                    'quoted_text': record['quoted_text'],
                    'page_or_section': record['page_or_section'],
                    'claim_type': record['claim_type'],
                    'confidence': float(record['confidence']) if record['confidence'] is not None else None,
                    'review_decision': reviews.get(record['id']),
                    'source': {
                        'title': record['source_title'],
                        'authors': _json_value(record['source_authors']) or [],
                        'year': record['source_year'],
                        'doi': record['source_doi'],
                        'url': record['source_url'],
                        'abstract': record['source_abstract'],
                        'source_provider': record['source_provider'],
                    },
                })
            cursor.execute(
                'SELECT cv.id, cv.claim_text, cv.category, cv.verification_status, cv.confidence, '
                'cv.rationale, ve.evidence_id FROM claim_verifications cv '
                'JOIN verification_evidence ve ON ve.verification_id=cv.id '
                f'WHERE ve.evidence_id IN ({placeholders}) ORDER BY cv.id',
                ids,
            )
            verification_rows = cursor.fetchall()
            grouped_claims = {}
            for row in verification_rows:
                claim = grouped_claims.setdefault(row['id'], {
                    'id': row['id'],
                    'claim_text': row['claim_text'],
                    'category': row['category'],
                    'verification_status': row['verification_status'],
                    'confidence': float(row['confidence']) if row['confidence'] is not None else None,
                    'rationale': row['rationale'],
                    'supporting_evidence_ids': [],
                })
                claim['supporting_evidence_ids'].append(row['evidence_id'])
            report_claims.extend(grouped_claims.values())

        snapshot = {
            'id': snapshot['id'],
            'project_id': snapshot['project_id'],
            'version': snapshot['version'],
            'mode': snapshot['mode'],
            'created_at': _serialize_datetime(snapshot['created_at']),
            'source_status': _json_value(snapshot['source_status']) or {},
            'dataset_status': _json_value(snapshot['dataset_status']) or {},
        }
        report_data = build_report(project, analysis, snapshot, evidence_records, report_claims)
    except mysql.connector.Error:
        logger.exception('Could not load project snapshot for report')
        demo_snapshot = next(
            (
                item for item in reversed(_demo_snapshots)
                if item.get('project_id') == project_id
                and (requested_snapshot is None or item.get('id') == int(requested_snapshot))
            ),
            None,
        )
        if demo_snapshot is None:
            return _error('database_unavailable', 'Report snapshot could not be loaded', 503)
        mode = 'demo'
        snapshot = {
            'id': demo_snapshot.get('id'),
            'project_id': project_id,
            'version': demo_snapshot.get('version'),
            'mode': demo_snapshot.get('mode', 'demo'),
            'created_at': demo_snapshot.get('timestamp'),
            'source_status': demo_snapshot.get('source_status') or {},
            'dataset_status': demo_snapshot.get('dataset_status') or {},
        }
        report_data = build_report(
            demo_snapshot.get('project') or {},
            demo_snapshot.get('analysis') or {},
            snapshot,
            (demo_snapshot.get('analysis') or {}).get('evidence') or [],
            demo_snapshot.get('claims'),
        )
    except Exception:
        logger.exception('Could not assemble project snapshot report')
        return _error('report_failed', 'The snapshot report could not be generated.', 503)
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()

    missing = missing_export_requirements(report_data)
    if export_format == 'preview':
        return jsonify({
            'data': report_data,
            'export_allowed': not missing,
            'missing_evidence': missing,
            'mode': mode,
        })
    if missing:
        return _error(
            'required_evidence_missing',
            'Report export is blocked until required project and evidence fields are available.',
            422,
            {'missing_evidence': missing},
        )

    extensions = {
        'json': ('json', 'application/json; charset=utf-8'),
        'html': ('html', 'text/html; charset=utf-8'),
        'pdf': ('pdf', 'application/pdf'),
        'markdown': ('md', 'text/markdown; charset=utf-8'),
        'bibtex': ('bib', 'application/x-bibtex; charset=utf-8'),
        'ris': ('ris', 'application/x-research-info-systems; charset=utf-8'),
        'zotero': ('json', 'application/vnd.citationstyles.csl+json; charset=utf-8'),
    }
    if export_format == 'json':
        content = json.dumps(report_data, ensure_ascii=False, indent=2)
    elif export_format == 'html':
        content = render_html(report_data)
    elif export_format == 'pdf':
        content = render_pdf(report_data)
    elif export_format == 'markdown':
        content = render_markdown(report_data)
    elif export_format == 'bibtex':
        content = render_bibtex(report_data)
    elif export_format == 'ris':
        content = render_ris(report_data)
    else:
        content = json.dumps(render_zotero(report_data), ensure_ascii=False, indent=2)
    extension, content_type = extensions[export_format]
    response = make_response(content)
    response.headers['Content-Type'] = content_type
    disposition = 'inline' if export_format == 'html' else 'attachment'
    response.headers['Content-Disposition'] = (
        f'{disposition}; filename="project-{project_id}-snapshot-v{report_data["snapshot"].get("version") or 0}-report.{extension}"'
    )
    return response


@app.get('/api/projects/<int:project_id>/collaboration')
def get_collaboration(project_id):
    connection = None
    cursor = None
    try:
        connection = db()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            'SELECT pm.id AS membership_id, u.id AS user_id, u.email, u.display_name, '
            'pm.member_role AS role, pm.created_at FROM project_members pm JOIN users u ON u.id=pm.user_id '
            "WHERE pm.project_id=%s ORDER BY FIELD(pm.member_role, 'owner', 'advisor', 'student', 'viewer'), u.email",
            (project_id,),
        )
        members = cursor.fetchall()
        for member in members:
            member['created_at'] = _serialize_datetime(member['created_at'])
        cursor.execute(
            'SELECT id, email, invite_role AS role, expires_at, created_at FROM project_invites '
            'WHERE project_id=%s AND accepted_at IS NULL AND revoked_at IS NULL '
            'AND expires_at>UTC_TIMESTAMP() ORDER BY created_at DESC',
            (project_id,),
        )
        invites = cursor.fetchall()
        for invite in invites:
            invite['expires_at'] = _serialize_datetime(invite['expires_at'])
            invite['created_at'] = _serialize_datetime(invite['created_at'])
        cursor.execute('SELECT sharing_enabled FROM projects WHERE id=%s', (project_id,))
        project = cursor.fetchone()
        return jsonify({
            'members': members,
            'invites': invites,
            'sharing_enabled': bool(project['sharing_enabled']),
            'current_role': getattr(g, 'project_role', None),
        })
    except mysql.connector.Error:
        logger.exception('Could not load project collaboration settings')
        return _error('collaboration_unavailable', 'Collaboration settings could not be loaded.', 503)
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


@app.patch('/api/projects/<int:project_id>/collaboration/sharing')
def update_project_sharing(project_id):
    if g.project_role != 'owner':
        return _error('forbidden', 'Only the project owner can change sharing settings.', 403)
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or type(body.get('sharing_enabled')) is not bool:
        return _error('validation_error', 'sharing_enabled must be true or false.', 400)
    connection = None
    cursor = None
    try:
        connection = db()
        cursor = connection.cursor()
        cursor.execute(
            'UPDATE projects SET sharing_enabled=%s WHERE id=%s',
            (body['sharing_enabled'], project_id),
        )
        if not body['sharing_enabled']:
            cursor.execute(
                'UPDATE project_invites SET revoked_at=UTC_TIMESTAMP() WHERE project_id=%s '
                'AND accepted_at IS NULL AND revoked_at IS NULL',
                (project_id,),
            )
        _record_activity(
            cursor, project_id, g.current_user['id'], 'sharing_updated', 'project',
            str(project_id), {'sharing_enabled': body['sharing_enabled']},
        )
        connection.commit()
        return jsonify({'sharing_enabled': body['sharing_enabled']})
    except mysql.connector.Error:
        if connection:
            connection.rollback()
        logger.exception('Could not update project sharing settings')
        return _error('sharing_update_failed', 'Project sharing settings were not changed.', 503)
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


@app.post('/api/projects/<int:project_id>/invites')
def create_project_invite(project_id):
    if g.project_role != 'owner':
        return _error('forbidden', 'Only the project owner can invite project members.', 403)
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return _error('validation_error', 'Request body must be an object.', 400)
    email = normalize_email(body.get('email'))
    role = body.get('role')
    if not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', email) or len(email) > 320:
        return _error('validation_error', 'A valid invitation email is required.', 400)
    if role not in {'advisor', 'student', 'viewer'}:
        return _error('validation_error', 'role must be advisor, student, or viewer.', 400)
    if not (Config.SMTP_HOST and Config.SMTP_FROM):
        return _error('email_not_configured', 'SMTP email delivery is not configured.', 503)

    raw_token = secrets.token_urlsafe(32)
    connection = None
    cursor = None
    try:
        connection = db()
        cursor = connection.cursor(dictionary=True)
        cursor.execute('SELECT title, sharing_enabled FROM projects WHERE id=%s FOR UPDATE', (project_id,))
        project = cursor.fetchone()
        if not project or not project['sharing_enabled']:
            connection.rollback()
            return _error('sharing_disabled', 'Project invitations are disabled.', 409)
        cursor.execute(
            'SELECT id, display_name FROM users WHERE id=%s',
            (g.current_user['id'],),
        )
        inviter = cursor.fetchone()
        cursor.execute(
            'UPDATE project_invites SET revoked_at=UTC_TIMESTAMP() WHERE project_id=%s '
            'AND email=%s AND accepted_at IS NULL AND revoked_at IS NULL',
            (project_id, email),
        )
        cursor.execute(
            'INSERT INTO project_invites(project_id, email, invite_role, token_hash, invited_by, expires_at) '
            'VALUES(%s, %s, %s, %s, %s, UTC_TIMESTAMP() + INTERVAL 7 DAY)',
            (project_id, email, role, token_digest(raw_token), g.current_user['id']),
        )
        invite_id = cursor.lastrowid
        _record_activity(
            cursor, project_id, g.current_user['id'], 'invitation_sent', 'member',
            email, {'role': role},
        )
        send_project_invite(
            app.config, email, project['title'], inviter['display_name'], role, raw_token,
        )
        connection.commit()
        return jsonify({'id': invite_id, 'email': email, 'role': role, 'expires_in_days': 7}), 201
    except (OSError, RuntimeError, smtplib.SMTPException) as error:
        if connection:
            connection.rollback()
        logger.exception('Project invitation email could not be delivered')
        return _error('invitation_delivery_failed', str(error), 503)
    except mysql.connector.Error:
        if connection:
            connection.rollback()
        logger.exception('Could not create project invitation')
        return _error('invitation_failed', 'Project invitation could not be created.', 503)
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


@app.delete('/api/projects/<int:project_id>/invites/<int:invite_id>')
def revoke_project_invite(project_id, invite_id):
    if g.project_role != 'owner':
        return _error('forbidden', 'Only the project owner can revoke invitations.', 403)
    connection = None
    cursor = None
    try:
        connection = db()
        cursor = connection.cursor()
        cursor.execute(
            'UPDATE project_invites SET revoked_at=UTC_TIMESTAMP() WHERE id=%s AND project_id=%s '
            'AND accepted_at IS NULL AND revoked_at IS NULL',
            (invite_id, project_id),
        )
        if cursor.rowcount == 0:
            connection.rollback()
            return _error('not_found', 'Invitation not found.', 404)
        _record_activity(
            cursor, project_id, g.current_user['id'], 'invitation_revoked',
            'invitation', str(invite_id), {},
        )
        connection.commit()
        return jsonify({'revoked': True})
    except mysql.connector.Error:
        if connection:
            connection.rollback()
        logger.exception('Could not revoke project invitation')
        return _error('invitation_revoke_failed', 'Invitation could not be revoked.', 503)
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


@app.patch('/api/projects/<int:project_id>/members/<int:member_id>')
def update_project_member(project_id, member_id):
    if g.project_role != 'owner':
        return _error('forbidden', 'Only the project owner can change member roles.', 403)
    body = request.get_json(silent=True)
    role = body.get('role') if isinstance(body, dict) else None
    if role not in {'advisor', 'student', 'viewer'}:
        return _error('validation_error', 'role must be advisor, student, or viewer.', 400)
    connection = None
    cursor = None
    try:
        connection = db()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            'SELECT user_id, member_role AS role FROM project_members WHERE id=%s AND project_id=%s FOR UPDATE',
            (member_id, project_id),
        )
        member = cursor.fetchone()
        if not member or member['role'] == 'owner':
            connection.rollback()
            return _error('not_found', 'Non-owner project member not found.', 404)
        cursor.execute('UPDATE project_members SET member_role=%s WHERE id=%s', (role, member_id))
        _record_activity(
            cursor, project_id, g.current_user['id'], 'member_role_changed', 'member',
            str(member['user_id']), {'from': member['role'], 'to': role},
        )
        connection.commit()
        return jsonify({'member_id': member_id, 'role': role})
    except mysql.connector.Error:
        if connection:
            connection.rollback()
        logger.exception('Could not update project member role')
        return _error('member_update_failed', 'Project member role was not changed.', 503)
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


@app.delete('/api/projects/<int:project_id>/members/<int:member_id>')
def remove_project_member(project_id, member_id):
    if g.project_role != 'owner':
        return _error('forbidden', 'Only the project owner can remove project members.', 403)
    connection = None
    cursor = None
    try:
        connection = db()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            'SELECT user_id, member_role AS role FROM project_members WHERE id=%s AND project_id=%s FOR UPDATE',
            (member_id, project_id),
        )
        member = cursor.fetchone()
        if not member or member['role'] == 'owner':
            connection.rollback()
            return _error('not_found', 'Non-owner project member not found.', 404)
        cursor.execute('DELETE FROM project_members WHERE id=%s', (member_id,))
        _record_activity(
            cursor, project_id, g.current_user['id'], 'member_removed', 'member',
            str(member['user_id']), {},
        )
        connection.commit()
        return jsonify({'removed': True})
    except mysql.connector.Error:
        if connection:
            connection.rollback()
        logger.exception('Could not remove project member')
        return _error('member_remove_failed', 'Project member was not removed.', 503)
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


@app.get('/api/projects/<int:project_id>/comments')
def list_project_comments(project_id):
    connection = None
    cursor = None
    try:
        connection = db()
        cursor = connection.cursor(dictionary=True)
        query = (
            'SELECT c.id, c.target_type, c.target_key, c.body, c.resolved_at, c.created_at, '
            'c.updated_at, c.author_id, author.display_name AS author_name, '
            'c.resolved_by, resolver.display_name AS resolver_name '
            'FROM project_comments c JOIN users author ON author.id=c.author_id '
            'LEFT JOIN users resolver ON resolver.id=c.resolved_by WHERE c.project_id=%s'
        )
        params = [project_id]
        target_type = request.args.get('target_type')
        target_key = request.args.get('target_key')
        resolved = request.args.get('resolved')
        if target_type in {'claim', 'paper', 'dataset', 'recommendation'}:
            query += ' AND c.target_type=%s'
            params.append(target_type)
        if target_key:
            query += ' AND c.target_key=%s'
            params.append(target_key)
        if resolved == 'false':
            query += ' AND c.resolved_at IS NULL'
        elif resolved == 'true':
            query += ' AND c.resolved_at IS NOT NULL'
        query += ' ORDER BY c.created_at DESC, c.id DESC LIMIT 300'
        cursor.execute(query, tuple(params))
        comments = cursor.fetchall()
        for comment in comments:
            comment['resolved'] = comment['resolved_at'] is not None
            comment['created_at'] = _serialize_datetime(comment['created_at'])
            comment['updated_at'] = _serialize_datetime(comment['updated_at'])
            comment['resolved_at'] = _serialize_datetime(comment['resolved_at'])
        return jsonify({'comments': comments})
    except mysql.connector.Error:
        logger.exception('Could not load project comments')
        return _error('comments_unavailable', 'Project comments could not be loaded.', 503)
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


@app.post('/api/projects/<int:project_id>/comments')
def create_project_comment(project_id):
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return _error('validation_error', 'Request body must be an object.', 400)
    target_type = body.get('target_type')
    target_key, error = _required_text(body, 'target_key', 500)
    if error or target_type not in {'claim', 'paper', 'dataset', 'recommendation'}:
        return _error('validation_error', error or 'Invalid comment target_type.', 400)
    content, error = _required_text(body, 'body', 4000)
    if error:
        return _error('validation_error', error, 400)
    connection = None
    cursor = None
    try:
        connection = db()
        cursor = connection.cursor()
        cursor.execute(
            'INSERT INTO project_comments(project_id, author_id, target_type, target_key, body) '
            'VALUES(%s, %s, %s, %s, %s)',
            (project_id, g.current_user['id'], target_type, target_key, content),
        )
        comment_id = cursor.lastrowid
        _record_activity(
            cursor, project_id, g.current_user['id'], 'comment_created',
            target_type, target_key, {'comment_id': comment_id},
        )
        connection.commit()
        return jsonify({'id': comment_id, 'target_type': target_type, 'target_key': target_key, 'body': content}), 201
    except mysql.connector.Error:
        if connection:
            connection.rollback()
        logger.exception('Could not create project comment')
        return _error('comment_create_failed', 'Project comment could not be saved.', 503)
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


@app.post('/api/projects/<int:project_id>/comments/<int:comment_id>/resolve')
def resolve_project_comment(project_id, comment_id):
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or type(body.get('resolved')) is not bool:
        return _error('validation_error', 'resolved must be true or false.', 400)
    connection = None
    cursor = None
    try:
        connection = db()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            'SELECT author_id, target_type, target_key, resolved_at FROM project_comments '
            'WHERE id=%s AND project_id=%s FOR UPDATE',
            (comment_id, project_id),
        )
        comment = cursor.fetchone()
        if not comment:
            connection.rollback()
            return _error('not_found', 'Comment not found.', 404)
        if (
            g.project_role == 'viewer'
            or (g.project_role == 'student' and comment['author_id'] != g.current_user['id'])
        ):
            connection.rollback()
            return _error('forbidden', 'You cannot resolve this comment.', 403)
        if body['resolved']:
            cursor.execute(
                'UPDATE project_comments SET resolved_at=UTC_TIMESTAMP(), resolved_by=%s WHERE id=%s',
                (g.current_user['id'], comment_id),
            )
        else:
            cursor.execute(
                'UPDATE project_comments SET resolved_at=NULL, resolved_by=NULL WHERE id=%s',
                (comment_id,),
            )
        _record_activity(
            cursor, project_id, g.current_user['id'],
            'comment_resolved' if body['resolved'] else 'comment_reopened',
            comment['target_type'], comment['target_key'], {'comment_id': comment_id},
        )
        connection.commit()
        return jsonify({'id': comment_id, 'resolved': body['resolved']})
    except mysql.connector.Error:
        if connection:
            connection.rollback()
        logger.exception('Could not update comment resolution')
        return _error('comment_update_failed', 'Comment state was not changed.', 503)
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


@app.get('/api/projects/<int:project_id>/approvals')
def list_project_approvals(project_id):
    connection = None
    cursor = None
    try:
        connection = db()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            'SELECT a.id, a.target_type, a.target_key, a.decision, a.reason, a.actor_id, '
            'u.display_name AS actor_name, a.created_at FROM project_approvals a '
            'JOIN users u ON u.id=a.actor_id WHERE a.project_id=%s '
            'ORDER BY a.created_at DESC, a.id DESC LIMIT 200',
            (project_id,),
        )
        approvals = cursor.fetchall()
        for approval in approvals:
            approval['created_at'] = _serialize_datetime(approval['created_at'])
        return jsonify({'approvals': approvals})
    except mysql.connector.Error:
        logger.exception('Could not load project approvals')
        return _error('approvals_unavailable', 'Project approvals could not be loaded.', 503)
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


@app.post('/api/projects/<int:project_id>/approvals')
def create_project_approval(project_id):
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return _error('validation_error', 'Request body must be an object.', 400)
    target_type = body.get('target_type', 'project')
    target_key = body.get('target_key') or ''
    decision = body.get('decision')
    reason = body.get('reason') or ''
    if target_type not in {'project', 'claim', 'paper', 'dataset', 'recommendation'}:
        return _error('validation_error', 'Invalid approval target_type.', 400)
    if not isinstance(target_key, str) or len(target_key) > 500:
        return _error('validation_error', 'target_key must be 500 characters or fewer.', 400)
    if decision not in {'submitted', 'approved', 'rejected'}:
        return _error('validation_error', 'decision must be submitted, approved, or rejected.', 400)
    if not isinstance(reason, str) or len(reason) > 4000:
        return _error('validation_error', 'reason must be 4000 characters or fewer.', 400)
    if decision == 'submitted' and g.project_role not in {'owner', 'student'}:
        return _error('forbidden', 'Only project students or owners can submit work for approval.', 403)
    if decision in {'approved', 'rejected'} and g.project_role not in {'owner', 'advisor'}:
        return _error('forbidden', 'Only advisors or the project owner can decide approvals.', 403)

    connection = None
    cursor = None
    try:
        connection = db()
        cursor = connection.cursor()
        cursor.execute(
            'INSERT INTO project_approvals(project_id, target_type, target_key, decision, reason, actor_id) '
            'VALUES(%s, %s, %s, %s, %s, %s)',
            (project_id, target_type, target_key, decision, reason.strip(), g.current_user['id']),
        )
        approval_id = cursor.lastrowid
        _record_activity(
            cursor, project_id, g.current_user['id'], f'approval_{decision}',
            target_type, target_key, {'approval_id': approval_id, 'reason': reason.strip()},
        )
        connection.commit()
        return jsonify({
            'id': approval_id, 'target_type': target_type,
            'target_key': target_key, 'decision': decision, 'reason': reason.strip(),
        }), 201
    except mysql.connector.Error:
        if connection:
            connection.rollback()
        logger.exception('Could not record project approval')
        return _error('approval_create_failed', 'Approval decision could not be saved.', 503)
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


@app.get('/api/projects/<int:project_id>/activity')
def list_project_activity(project_id):
    try:
        limit = min(max(int(request.args.get('limit', '50')), 1), 100)
    except ValueError:
        return _error('validation_error', 'limit must be an integer from 1 to 100.', 400)
    connection = None
    cursor = None
    try:
        connection = db()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            'SELECT a.id, a.action, a.target_type, a.target_key, a.details, a.created_at, '
            'a.actor_id, u.display_name AS actor_name FROM project_activity a '
            'LEFT JOIN users u ON u.id=a.actor_id WHERE a.project_id=%s '
            'ORDER BY a.created_at DESC, a.id DESC LIMIT %s',
            (project_id, limit),
        )
        activity = cursor.fetchall()
        for item in activity:
            item['details'] = _json_value(item['details']) or {}
            item['created_at'] = _serialize_datetime(item['created_at'])
        return jsonify({'activity': activity})
    except mysql.connector.Error:
        logger.exception('Could not load project activity history')
        return _error('activity_unavailable', 'Project activity history could not be loaded.', 503)
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


if __name__ == '__main__':
    app.run(debug=True, port=5000)
