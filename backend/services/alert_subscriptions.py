import hashlib
import json
import logging
import re
import smtplib
from email.message import EmailMessage
from urllib.parse import urlparse

import mysql.connector
from mysql.connector.errors import IntegrityError
from requests.exceptions import RequestException

from config import Config
from services.dataset_search import search_datasets
from services.novelty_search import search_patents
from services.paper_search import search_papers


logger = logging.getLogger(__name__)
SEARCH_PERIOD_MIN_HOURS = 1
SEARCH_PERIOD_MAX_HOURS = 720
MAX_EMAIL_ATTEMPTS = 3


class AlertSearchError(Exception):
    pass


def alert_provider_options():
    return [
        {
            'source_type': 'papers',
            'label': 'Research papers',
            'provider': 'Semantic Scholar and OpenAlex',
            'available': True,
        },
        {
            'source_type': 'datasets',
            'label': 'Datasets',
            'provider': 'Hugging Face Datasets',
            'available': True,
        },
        {
            'source_type': 'patents',
            'label': 'Patents',
            'provider': Config.PATENT_PROVIDER_NAME or 'Configured patent provider',
            'available': bool(Config.PATENT_PROVIDER_URL),
        },
        {
            'source_type': 'research_gaps',
            'label': 'Project research gaps',
            'provider': 'Project analysis snapshots',
            'available': True,
        },
    ]


def validate_alert_input(
    data,
    require_available=True,
    require_delivery_available=True,
):
    if not isinstance(data, dict):
        return None, 'Request body must be a JSON object.'
    query = data.get('query')
    if not isinstance(query, str) or not 3 <= len(query.strip()) <= 500:
        return None, 'query must contain 3 to 500 non-whitespace characters.'
    source_type = data.get('source_type')
    provider = next(
        (option for option in alert_provider_options() if option['source_type'] == source_type),
        None,
    )
    if provider is None:
        return None, 'source_type must be papers, datasets, patents, or research_gaps.'
    if require_available and not provider['available']:
        return None, 'The configured patent provider is unavailable.'
    period = data.get('search_period_hours', Config.ALERT_DEFAULT_SEARCH_PERIOD_HOURS)
    if type(period) is not int or not SEARCH_PERIOD_MIN_HOURS <= period <= SEARCH_PERIOD_MAX_HOURS:
        return None, f'search_period_hours must be an integer from {SEARCH_PERIOD_MIN_HOURS} to {SEARCH_PERIOD_MAX_HOURS}.'
    channel = data.get('delivery_channel', 'in_app')
    if not isinstance(channel, str) or channel not in {'in_app', 'email'}:
        return None, 'delivery_channel must be in_app or email.'
    if (
        require_delivery_available
        and channel == 'email'
        and not (Config.SMTP_HOST and Config.SMTP_FROM)
    ):
        return None, 'Email delivery is unavailable because SMTP is not configured.'
    status = data.get('status', 'active')
    if not isinstance(status, str) or status not in {'active', 'paused'}:
        return None, 'status must be active or paused.'
    return {
        'query': query.strip(),
        'source_type': source_type,
        'source_provider': provider['provider'],
        'search_period_hours': period,
        'delivery_channel': channel,
        'status': status,
    }, None


def search_alert_matches(alert, gap_snapshots=None):
    query = alert['query_text']
    source_type = alert['source_type']
    if source_type == 'papers':
        records, errors = search_papers(query, limit=25)
        statuses = {
            'Semantic Scholar': 'unavailable' if errors.get('semantic_scholar') else 'available',
            'OpenAlex': 'unavailable' if errors.get('openalex') else 'available',
        }
        if errors and all(errors.values()):
            raise AlertSearchError('Both academic paper providers failed: ' + '; '.join(
                f'{provider}: {error}' for provider, error in errors.items() if error
            ))
        return [
            _paper_notification(record)
            for record in records
            if isinstance(record, dict) and isinstance(record.get('title'), str) and record['title'].strip()
        ], statuses
    if source_type == 'datasets':
        try:
            records = search_datasets(query, limit=25)
        except (OSError, RuntimeError, ValueError, ImportError, RequestException) as error:
            raise AlertSearchError(f'Hugging Face dataset search failed: {error}') from error
        return [
            _dataset_notification(record)
            for record in records
            if isinstance(record, dict) and isinstance(record.get('title'), str) and record['title'].strip()
        ], {'Hugging Face Datasets': 'available'}
    if source_type == 'patents':
        records, status = search_patents(query, limit=25)
        provider = status.get('provider') or alert['source_provider']
        if status.get('status') != 'available':
            raise AlertSearchError(status.get('error') or 'The patent provider is unavailable.')
        return [
            _patent_notification(record, provider)
            for record in records
            if isinstance(record, dict) and isinstance(record.get('title'), str) and record['title'].strip()
        ], {provider: status.get('status', 'available')}
    if source_type == 'research_gaps':
        records = _match_research_gaps(query, gap_snapshots or [])
        return records, {'Project analysis snapshots': 'available'}
    raise AlertSearchError('Unsupported alert source type.')


def process_alert(connection, alert):
    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)
        gap_snapshots = []
        if alert['source_type'] == 'research_gaps':
            cursor.execute(
                'SELECT id, snapshot_data, created_at FROM project_analysis_snapshots '
                'WHERE project_id=%s AND mode=%s AND archived=FALSE AND created_at >= %s '
                'ORDER BY version DESC LIMIT 100',
                (alert['project_id'], 'live', alert['created_at']),
            )
            gap_snapshots = cursor.fetchall()
        try:
            matches, provider_status = search_alert_matches(alert, gap_snapshots)
            search_error = None
        except AlertSearchError as error:
            matches = []
            provider_status = {alert['source_provider']: 'unavailable'}
            search_error = str(error)

        retried = _retry_failed_emails(cursor, connection, alert)
        new_notifications = []
        duplicates = 0
        for item in matches:
            notification = _notification_record(alert, item)
            initial_status = 'pending' if alert['delivery_channel'] == 'email' else 'delivered'
            try:
                cursor.execute(
                    'INSERT INTO project_alert_notifications '
                    '(alert_id, project_id, user_id, dedupe_key, source_type, source_provider, external_id, '
                    'title, source_url, summary, published_at, payload, delivery_channel, delivery_status, delivered_at) '
                    'VALUES(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, '
                    'IF(%s=%s, UTC_TIMESTAMP(), NULL))',
                    (
                        alert['id'],
                        alert['project_id'],
                        alert['user_id'],
                        notification['dedupe_key'],
                        notification['source_type'],
                        notification['source_provider'],
                        notification['external_id'],
                        notification['title'],
                        notification['url'],
                        notification['summary'],
                        notification['published_at'],
                        json.dumps(notification['payload'], ensure_ascii=False),
                        alert['delivery_channel'],
                        initial_status,
                        alert['delivery_channel'],
                        'in_app',
                    ),
                )
            except IntegrityError:
                connection.rollback()
                duplicates += 1
                continue
            notification_id = cursor.lastrowid
            connection.commit()
            notification.update({
                'id': notification_id,
                'delivery_channel': alert['delivery_channel'],
                'delivery_status': initial_status,
            })
            if alert['delivery_channel'] == 'email':
                notification['delivery_status'] = _deliver_email(
                    cursor,
                    connection,
                    alert,
                    notification_id,
                    notification,
                )
            new_notifications.append(notification)

        status_data = {
            'status': 'error' if search_error else (
                'partial' if any(value != 'available' for value in provider_status.values()) else 'available'
            ),
            'providers': provider_status,
            'matched': len(matches),
            'new_notifications': len(new_notifications),
            'duplicates': duplicates,
            'email_retries': retried,
        }
        cursor.execute(
            'UPDATE project_alert_subscriptions SET last_checked_at=UTC_TIMESTAMP(), '
            'next_run_at=TIMESTAMPADD(HOUR, search_period_hours, UTC_TIMESTAMP()), '
            'last_search_status=%s, last_error=%s WHERE id=%s',
            (json.dumps(status_data), search_error, alert['id']),
        )
        connection.commit()
        return {
            **status_data,
            'error': search_error,
            'notifications': new_notifications,
        }
    finally:
        if cursor:
            cursor.close()


def run_due_alerts(connection_factory, limit=100):
    connection = connection_factory()
    cursor = None
    results = []
    try:
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            'SELECT a.*, u.email AS recipient_email, p.title AS project_title '
            'FROM project_alert_subscriptions a '
            'JOIN users u ON u.id=a.user_id '
            'JOIN projects p ON p.id=a.project_id '
            'WHERE a.status=%s AND (a.next_run_at IS NULL OR a.next_run_at <= UTC_TIMESTAMP()) '
            'ORDER BY a.next_run_at, a.id LIMIT %s',
            ('active', limit),
        )
        alerts = cursor.fetchall()
        for alert in alerts:
            cursor.execute(
                'UPDATE project_alert_subscriptions SET '
                'next_run_at=TIMESTAMPADD(HOUR, search_period_hours, UTC_TIMESTAMP()) '
                'WHERE id=%s AND status=%s AND (next_run_at IS NULL OR next_run_at <= UTC_TIMESTAMP())',
                (alert['id'], 'active'),
            )
            if cursor.rowcount != 1:
                continue
            connection.commit()
            try:
                result = process_alert(connection, alert)
                results.append({'alert_id': alert['id'], **result})
                if result.get('error'):
                    logger.warning(
                        'Alert %s search failed: %s',
                        alert['id'],
                        result['error'],
                    )
            except mysql.connector.Error:
                connection.rollback()
                logger.exception('Could not process alert %s', alert['id'])
                results.append({
                    'alert_id': alert['id'],
                    'status': 'error',
                    'error': 'Database operation failed while processing this alert.',
                })
        return results
    finally:
        if cursor:
            cursor.close()
        connection.close()


def _retry_failed_emails(cursor, connection, alert):
    cursor.execute(
        'SELECT id, source_type, source_provider, external_id, title, source_url, summary, published_at, payload '
        'FROM project_alert_notifications WHERE alert_id=%s AND delivery_channel=%s '
        'AND attempt_count < %s AND (delivery_status IN (%s, %s) OR '
        '(delivery_status=%s AND updated_at < DATE_SUB(UTC_TIMESTAMP(), INTERVAL 15 MINUTE))) '
        'ORDER BY created_at LIMIT 20',
        (alert['id'], 'email', MAX_EMAIL_ATTEMPTS, 'pending', 'failed', 'sending'),
    )
    failed = cursor.fetchall()
    for row in failed:
        payload = _json_object(row['payload'])
        notification = {
            'source_type': row['source_type'],
            'source_provider': row['source_provider'],
            'external_id': row['external_id'],
            'title': row['title'],
            'url': row['source_url'],
            'summary': row['summary'],
            'published_at': row['published_at'],
            'payload': payload,
        }
        _deliver_email(cursor, connection, alert, row['id'], notification)
    return len(failed)


def _deliver_email(cursor, connection, alert, notification_id, notification):
    cursor.execute(
        'UPDATE project_alert_notifications SET delivery_status=%s, attempt_count=attempt_count+1, '
        'delivery_error=NULL WHERE id=%s AND attempt_count < %s AND (delivery_status IN (%s, %s) OR '
        '(delivery_status=%s AND updated_at < DATE_SUB(UTC_TIMESTAMP(), INTERVAL 15 MINUTE)))',
        (
            'sending',
            notification_id,
            MAX_EMAIL_ATTEMPTS,
            'pending',
            'failed',
            'sending',
        ),
    )
    if cursor.rowcount != 1:
        return 'pending'
    connection.commit()
    delivery_error = None
    try:
        send_alert_email(
            {
                'SMTP_HOST': Config.SMTP_HOST,
                'SMTP_PORT': Config.SMTP_PORT,
                'SMTP_USERNAME': Config.SMTP_USERNAME,
                'SMTP_PASSWORD': Config.SMTP_PASSWORD,
                'SMTP_FROM': Config.SMTP_FROM,
                'SMTP_USE_STARTTLS': Config.SMTP_USE_STARTTLS,
                'SMTP_USE_SSL': Config.SMTP_USE_SSL,
            },
            alert['recipient_email'],
            alert['project_title'],
            alert['query_text'],
            notification,
        )
        delivery_status = 'sent'
    except (OSError, RuntimeError, ValueError, smtplib.SMTPException) as error:
        logger.warning('Alert email delivery failed for notification %s: %s', notification_id, error)
        delivery_status = 'failed'
        delivery_error = str(error)[:2000]
    cursor.execute(
        'UPDATE project_alert_notifications SET delivery_status=%s, delivery_error=%s, '
        'delivered_at=IF(%s=%s, UTC_TIMESTAMP(), delivered_at) WHERE id=%s',
        (delivery_status, delivery_error, delivery_status, 'sent', notification_id),
    )
    connection.commit()
    if delivery_error:
        notification['delivery_error'] = delivery_error
    return delivery_status


def send_alert_email(config, recipient, project_title, query, notification):
    if not config.get('SMTP_HOST') or not config.get('SMTP_FROM'):
        raise RuntimeError('SMTP_HOST and SMTP_FROM must be configured for alert email delivery.')
    message = EmailMessage()
    subject_title = notification['title'][:140].replace('\r', ' ').replace('\n', ' ')
    message['Subject'] = f'Project alert: {subject_title}'
    message['From'] = config['SMTP_FROM']
    message['To'] = recipient
    source_line = f"Source: {notification['source_provider']}"
    if notification.get('url'):
        source_line += f"\nSource URL: {notification['url']}"
    message.set_content(
        f'New {notification["source_type"]} match for "{project_title}".\n\n'
        f'Alert query: {query}\n'
        f'Title: {notification["title"]}\n'
        f'{source_line}\n\n'
        f'{notification.get("summary") or "No summary is available."}\n'
    )
    smtp_class = smtplib.SMTP_SSL if config.get('SMTP_USE_SSL', False) else smtplib.SMTP
    with smtp_class(config['SMTP_HOST'], config['SMTP_PORT'], timeout=15) as smtp:
        if config.get('SMTP_USE_STARTTLS', True) and not config.get('SMTP_USE_SSL', False):
            smtp.starttls()
        if config.get('SMTP_USERNAME'):
            smtp.login(config['SMTP_USERNAME'], config.get('SMTP_PASSWORD', ''))
        smtp.send_message(message)


def _paper_notification(record):
    providers = record.get('providers') or [record.get('source') or 'Academic search']
    provider = ' + '.join(str(item) for item in providers if item)
    provider_ids = record.get('provider_ids') or {}
    external_id = record.get('doi') or '|'.join(
        f'{key}:{value}' for key, value in sorted(provider_ids.items())
    ) or record.get('url') or record.get('title')
    return {
        'source_type': 'paper',
        'source_provider': (provider or 'Academic search')[:255],
        'external_id': str(external_id or '')[:1000],
        'title': record['title'].strip()[:1000],
        'url': _safe_source_url(record.get('url')),
        'summary': _bounded_text(record.get('abstract'), 50000),
        'published_at': _bounded_text(record.get('year'), 120),
        'payload': {
            'doi': record.get('doi'),
            'authors': [
                author[:300] for author in (record.get('authors') or [])
                if isinstance(author, str)
            ][:50],
            'year': record.get('year'),
            'providers': providers,
            'provider_ids': provider_ids,
        },
    }


def _dataset_notification(record):
    dataset_id = record.get('id')
    return {
        'source_type': 'dataset',
        'source_provider': 'Hugging Face Datasets',
        'external_id': str(dataset_id or record.get('url') or record.get('title') or '')[:1000],
        'title': record['title'].strip()[:1000],
        'url': _safe_source_url(record.get('url')),
        'summary': _bounded_text(record.get('description'), 50000),
        'published_at': _bounded_text(record.get('last_modified'), 120),
        'payload': {
            'license': record.get('license'),
            'license_category': record.get('license_category'),
            'size_bytes': record.get('size_bytes'),
            'downloads': record.get('downloads'),
            'gating_status': record.get('gating_status'),
            'suitability': record.get('suitability'),
        },
    }


def _patent_notification(record, provider):
    external_id = record.get('identifier') or record.get('doi') or record.get('url') or record.get('title')
    return {
        'source_type': 'patent',
        'source_provider': provider[:255],
        'external_id': str(external_id or '')[:1000],
        'title': record['title'].strip()[:1000],
        'url': _safe_source_url(record.get('url')),
        'summary': _bounded_text(record.get('abstract'), 50000),
        'published_at': _bounded_text(record.get('filing_date'), 120),
        'payload': {
            'owner': record.get('owner'),
            'status': record.get('status'),
            'filing_date': record.get('filing_date'),
            'identifier': record.get('identifier'),
        },
    }


def _match_research_gaps(query, snapshots):
    terms = set(re.findall(r'[a-z0-9]{3,}', query.casefold()))
    if not terms:
        return []
    matches = []
    for snapshot in snapshots:
        data = _json_object(snapshot.get('snapshot_data'))
        analysis = data.get('analysis') or {}
        gaps = analysis.get('research_gaps') or []
        created_at = snapshot.get('created_at')
        published_at = created_at.isoformat() if hasattr(created_at, 'isoformat') else str(created_at or '')
        for gap in gaps:
            if not isinstance(gap, dict):
                continue
            title = gap.get('title')
            description = gap.get('description')
            text = f'{title or ""} {description or ""}'.casefold()
            matched = {term for term in terms if term in text}
            if not matched or len(matched) / len(terms) < 0.25:
                continue
            gap_id = gap.get('gap_id') or hashlib.sha256(text.encode('utf-8')).hexdigest()
            matches.append({
                'source_type': 'research_gap',
                'source_provider': 'Project analysis snapshots',
                'external_id': str(gap_id)[:1000],
                'title': str(title or 'Potential research gap')[:1000],
                'url': None,
                'summary': _bounded_text(description, 50000),
                'published_at': published_at,
                'payload': {
                    'gap_id': gap_id,
                    'confidence_level': gap.get('confidence_level'),
                    'evidence_status': gap.get('evidence_status'),
                    'matched_terms': sorted(matched),
                },
            })
    return matches[:25]


def _notification_record(alert, item):
    external_id = item.get('external_id') or item.get('url') or item['title']
    identity = f"{item['source_type']}\0{str(external_id).casefold().strip()}"
    return {
        **item,
        'dedupe_key': hashlib.sha256(identity.encode('utf-8')).hexdigest(),
        'source_provider': item.get('source_provider') or alert['source_provider'],
        'payload': item.get('payload') if isinstance(item.get('payload'), dict) else {},
    }


def _json_object(value):
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            return {}
    return value if isinstance(value, dict) else {}


def _safe_source_url(value):
    if not isinstance(value, str) or len(value) > 2000:
        return None
    try:
        parsed = urlparse(value.strip())
    except ValueError:
        return None
    if parsed.scheme not in {'http', 'https'} or not parsed.hostname:
        return None
    return value.strip()


def _bounded_text(value, maximum):
    if value is None:
        return None
    if isinstance(value, (str, int, float)):
        return str(value)[:maximum]
    return None


