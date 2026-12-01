from datetime import datetime, timezone
import io
import json

from flask import Flask, request, jsonify, make_response
from flask_cors import CORS
import mysql.connector
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas
from werkzeug.exceptions import RequestEntityTooLarge
from config import Config
from services.analysis import analyze
from services.document_ingestion import (
    DocumentIngestionError,
    MAX_DOCUMENT_BYTES,
    extract_document,
    fetch_public_document,
)

app = Flask(__name__)
app.config.from_object(Config)
app.config['MAX_CONTENT_LENGTH'] = MAX_DOCUMENT_BYTES + 1024 * 1024
CORS(app, origins=Config.CORS_ORIGINS.split(','))


def db():
    return mysql.connector.connect(**Config.MYSQL)


# Demo records are process-local and are used only when the MySQL connection fails.
_demo_snapshots = []
_demo_sources = {}
_demo_evidence = []
_demo_documents = {}
_demo_ids = {'snapshot': 0, 'source': 0, 'evidence': 0, 'claim': 0}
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
        cursor = connection.cursor()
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


@app.get('/api/health')
def health():
    return jsonify({'status': 'ok'})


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
            source = payload['source']
            cursor.execute(
                'INSERT INTO evidence_sources(title, authors, year, doi, url, abstract, source_provider) '
                'VALUES(%s, %s, %s, %s, %s, %s, %s)',
                (source['title'], json.dumps(source['authors']), source['year'], source['doi'],
                 source['url'], source['abstract'], source['source_provider']),
            )
            source_id = cursor.lastrowid
            source['id'] = source_id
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
        return jsonify({'data': evidence, 'mode': 'mysql'}), 201
    except mysql.connector.Error:
        if payload['source'] is not None:
            source = dict(payload['source'])
            source['id'] = _next_demo_id('source')
            _demo_sources[source['id']] = source
            source_id = source['id']
        else:
            source = _demo_sources.get(payload['source_id'])
            if source is None:
                return _error('not_found', 'Source not found', 404)
            source_id = payload['source_id']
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
        return jsonify({'data': evidence, 'mode': 'demo'}), 201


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


@app.post('/api/project/analyze')
def project_analyze():
    d = request.get_json(silent=True) or {}
    if not d.get('title', '').strip() or not d.get('description', '').strip():
        return jsonify({'error': 'Title and description are required'}), 400
    result = analyze(d)
    result['project'] = {k: d.get(k) for k in ['title', 'description', 'domain', 'technologies', 'project_level']}
    try:
        conn = db()
        cur = conn.cursor()
        cur.execute(
            'INSERT INTO projects(title,description,domain,technologies,project_level) VALUES(%s,%s,%s,%s,%s)',
            (d['title'], d['description'], d.get('domain'), json.dumps(d.get('technologies', [])), d.get('project_level')),
        )
        result['project_id'] = cur.lastrowid
        conn.commit()
        cur.close()
        conn.close()
    except Exception:
        result['persistence'] = 'Database unavailable; analysis returned without saving.'
    return jsonify(result)
@app.get('/api/research/search')
def search():
 from services.paper_search import search_papers
 q=request.args.get('q','').strip()
 if not q:return jsonify({'error':'q is required'}),400
 papers,errors=search_papers(q); return jsonify({'papers':papers,'errors':errors})
@app.get('/api/datasets/search')
def dataset_search():
 from requests.exceptions import RequestException
 from services.dataset_search import DATASET_MODEL_NAME, search_datasets
 q=request.args.get('q','').strip()
 if not q:return jsonify({'error':'q is required'}),400
 if len(q)>200:return jsonify({'error':'q must be 200 characters or fewer'}),400
 try:
  datasets=search_datasets(q)
 except (RequestException, ValueError, OSError, RuntimeError, ImportError) as e:
  return jsonify({'error':f'Dataset search failed: {e}'}),502
 return jsonify({'datasets':datasets,'source':'Hugging Face Datasets','model':DATASET_MODEL_NAME})
@app.post('/api/research/compare')
@app.post('/api/research/similarity')
def compare(): return project_analyze()
@app.post('/api/research/gaps')
@app.post('/api/project/innovations')
@app.post('/api/project/evaluate')
def derived(): return project_analyze()
@app.get('/api/project/report/<int:pid>')
def report(pid):
 # printable HTML/PDF generated from saved project is intentionally safe if DB is not configured
 try:
  conn=db(); cur=conn.cursor(dictionary=True); cur.execute('SELECT * FROM projects WHERE id=%s',(pid,)); p=cur.fetchone(); cur.close(); conn.close()
 except Exception: p=None
 if not p:return jsonify({'error':'Project not found or database unavailable'}),404
 buf=io.BytesIO(); c=canvas.Canvas(buf,pagesize=letter); y=750
 for line in ['AI-Powered Student Project Research & Innovation Platform','Project: '+p['title'],'Description: '+p['description'],'','This saved-project summary does not include an analysis snapshot. Run analysis again to generate a complete report.']:
  c.drawString(50,y,line[:105]); y-=24
 c.save(); buf.seek(0); resp=make_response(buf.read()); resp.headers['Content-Type']='application/pdf'; resp.headers['Content-Disposition']=f'attachment; filename=project-{pid}-report.pdf'; return resp
if __name__=='__main__': app.run(debug=True,port=5000)
