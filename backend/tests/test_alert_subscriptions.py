import json
import unittest
from datetime import datetime
from unittest.mock import patch

from mysql.connector.errors import IntegrityError

from services.alert_subscriptions import (
    process_alert,
    run_due_alerts,
    search_alert_matches,
    validate_alert_input,
)


def alert_record(**overrides):
    alert = {
        'id': 12,
        'project_id': 41,
        'user_id': 8,
        'query_text': 'crop disease detection',
        'source_type': 'papers',
        'source_provider': 'Semantic Scholar and OpenAlex',
        'search_period_hours': 24,
        'delivery_channel': 'in_app',
        'status': 'active',
        'created_at': datetime(2026, 12, 1, 8, 0),
        'recipient_email': 'student@example.test',
        'project_title': 'Crop disease project',
    }
    alert.update(overrides)
    return alert


def paper_record():
    return {
        'title': 'Crop disease detection with compact neural networks',
        'abstract': 'A study of crop leaf disease classification.',
        'doi': '10.1234/example',
        'url': 'https://example.test/paper',
        'source': 'OpenAlex',
        'providers': ['OpenAlex', 'Semantic Scholar'],
        'provider_ids': {'OpenAlex': 'https://openalex.org/W123'},
        'authors': ['A. Researcher'],
        'year': 2026,
    }


class AlertCursor:
    def __init__(self, connection):
        self.connection = connection
        self.rowcount = 0
        self.lastrowid = None
        self.rows = []

    def execute(self, query, params=None):
        self.rowcount = 0
        if 'FROM project_alert_notifications WHERE alert_id=%s AND delivery_channel=%s' in query:
            self.rows = []
        elif query.startswith('INSERT INTO project_alert_notifications'):
            dedupe_key = params[3]
            if dedupe_key in self.connection.dedupe_keys:
                raise IntegrityError('duplicate alert notification', errno=1062)
            self.connection.dedupe_keys.add(dedupe_key)
            self.lastrowid = len(self.connection.dedupe_keys)
            self.rowcount = 1
        elif query.startswith('UPDATE project_alert_notifications'):
            self.connection.delivery_updates.append(params)
            self.rowcount = 1
        elif query.startswith('UPDATE project_alert_subscriptions SET last_checked_at'):
            self.connection.alert_updates.append(params)
            self.rowcount = 1
        elif query.startswith('UPDATE project_alert_subscriptions SET next_run_at=TIMESTAMPADD'):
            self.rowcount = 1
        elif query.startswith('SELECT a.*, u.email AS recipient_email'):
            self.rows = [alert_record()]

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        rows, self.rows = self.rows, []
        return rows

    def close(self):
        pass


class AlertConnection:
    def __init__(self):
        self.dedupe_keys = set()
        self.delivery_updates = []
        self.alert_updates = []
        self.commits = 0
        self.rollbacks = 0
        self.closed = False

    def cursor(self, **_kwargs):
        return AlertCursor(self)

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1

    def close(self):
        self.closed = True


class AlertSubscriptionTests(unittest.TestCase):
    def test_validation_records_source_provider_and_bounds_period(self):
        alert, error = validate_alert_input({
            'query': ' crop disease ',
            'source_type': 'papers',
            'search_period_hours': 48,
            'delivery_channel': 'in_app',
        })
        self.assertIsNone(error)
        self.assertEqual(alert['query'], 'crop disease')
        self.assertEqual(alert['source_provider'], 'Semantic Scholar and OpenAlex')
        invalid, error = validate_alert_input({
            'query': 'crop',
            'source_type': 'papers',
            'search_period_hours': 721,
        })
        self.assertIsNone(invalid)
        self.assertIn('search_period_hours', error)

    def test_validation_rejects_non_string_delivery_values(self):
        invalid, error = validate_alert_input({
            'query': 'crop disease',
            'source_type': 'papers',
            'delivery_channel': [],
        })
        self.assertIsNone(invalid)
        self.assertIn('delivery_channel', error)

    def test_existing_unavailable_sources_can_still_be_paused(self):
        with patch('services.alert_subscriptions.Config.PATENT_PROVIDER_URL', ''):
            alert, error = validate_alert_input(
                {
                    'query': 'crop disease',
                    'source_type': 'patents',
                    'delivery_channel': 'in_app',
                    'status': 'paused',
                },
                require_available=False,
            )
        self.assertIsNone(error)
        self.assertEqual(alert['status'], 'paused')

    @patch('services.alert_subscriptions.search_papers')
    def test_paper_matches_have_a_provider_independent_notification_shape(self, search):
        search.return_value = ([paper_record()], {'semantic_scholar': None, 'openalex': None})
        items, status = search_alert_matches(alert_record())
        self.assertEqual(status['OpenAlex'], 'available')
        self.assertEqual(items[0]['source_type'], 'paper')
        self.assertEqual(items[0]['external_id'], '10.1234/example')
        self.assertEqual(items[0]['source_provider'], 'OpenAlex + Semantic Scholar')
        self.assertIn('title', items[0])
        self.assertIn('payload', items[0])

    @patch('services.alert_subscriptions.search_datasets')
    def test_dataset_match_normalizes_license_and_catalog_id(self, search):
        search.return_value = [{
            'id': 'example/crop-leaves',
            'title': 'Crop leaf images',
            'description': 'Annotated images.',
            'url': 'https://huggingface.co/datasets/example/crop-leaves',
            'license': 'MIT',
            'license_category': 'permissive',
            'last_modified': '2026-11-30',
            'suitability': {'score': 82.4},
        }]
        items, _ = search_alert_matches(alert_record(source_type='datasets'))
        self.assertEqual(items[0]['source_type'], 'dataset')
        self.assertEqual(items[0]['external_id'], 'example/crop-leaves')
        self.assertEqual(items[0]['payload']['license'], 'MIT')

    def test_research_gap_matches_are_limited_to_matching_query_terms(self):
        snapshots = [{
            'id': 24,
            'created_at': datetime(2026, 12, 2, 8, 0),
            'snapshot_data': json.dumps({
                'analysis': {
                    'research_gaps': [
                        {
                            'gap_id': 'gap-a',
                            'title': 'Crop disease model robustness',
                            'description': 'Limited validation in changing field conditions.',
                        },
                        {
                            'gap_id': 'gap-b',
                            'title': 'Urban traffic forecasting',
                            'description': 'Forecast calibration.',
                        },
                    ],
                },
            }),
        }]
        items, _ = search_alert_matches(
            alert_record(source_type='research_gaps'),
            snapshots,
        )
        self.assertEqual([item['external_id'] for item in items], ['gap-a'])
        self.assertEqual(items[0]['source_type'], 'research_gap')

    @patch('services.alert_subscriptions.search_alert_matches')
    def test_notification_uniqueness_prevents_repeated_in_app_delivery(self, search):
        search.return_value = ([{
            'source_type': 'paper',
            'source_provider': 'OpenAlex',
            'external_id': '10.1234/example',
            'title': 'Crop disease detection',
            'url': 'https://example.test/paper',
            'summary': 'Summary',
            'published_at': '2026',
            'payload': {'doi': '10.1234/example'},
        }], {'OpenAlex': 'available'})
        connection = AlertConnection()
        first = process_alert(connection, alert_record())
        second = process_alert(connection, alert_record())
        self.assertEqual(first['new_notifications'], 1)
        self.assertEqual(first['notifications'][0]['delivery_status'], 'delivered')
        self.assertEqual(second['new_notifications'], 0)
        self.assertEqual(second['duplicates'], 1)
        self.assertEqual(connection.rollbacks, 1)

    @patch('services.alert_subscriptions.send_alert_email', side_effect=RuntimeError('SMTP unavailable'))
    @patch('services.alert_subscriptions.search_alert_matches')
    def test_failed_email_delivery_is_recorded_for_status_and_retry(self, search, send_email):
        search.return_value = ([{
            'source_type': 'paper',
            'source_provider': 'OpenAlex',
            'external_id': '10.1234/example',
            'title': 'Crop disease detection',
            'url': 'https://example.test/paper',
            'summary': 'Summary',
            'published_at': '2026',
            'payload': {},
        }], {'OpenAlex': 'available'})
        connection = AlertConnection()
        result = process_alert(connection, alert_record(delivery_channel='email'))
        self.assertEqual(result['notifications'][0]['delivery_status'], 'failed')
        self.assertIn('SMTP unavailable', result['notifications'][0]['delivery_error'])
        self.assertEqual(connection.delivery_updates[-1][0], 'failed')
        send_email.assert_called_once()

    @patch('services.alert_subscriptions.process_alert')
    def test_scheduler_claims_and_processes_due_alert_once(self, process):
        process.return_value = {'status': 'available', 'new_notifications': 1}
        connection = AlertConnection()
        cursor = AlertCursor(connection)
        cursor.rows = [alert_record()]
        connection.cursor = lambda **_kwargs: cursor
        results = run_due_alerts(lambda: connection)
        self.assertEqual(results[0]['alert_id'], 12)
        self.assertEqual(results[0]['new_notifications'], 1)
        process.assert_called_once_with(connection, alert_record())
        self.assertTrue(connection.closed)


if __name__ == '__main__':
    unittest.main()
