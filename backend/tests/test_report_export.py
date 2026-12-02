import json
import unittest
from datetime import datetime
from unittest.mock import patch

import app as backend_app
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


def sample_report(evidence=True):
    analysis = {
        'papers': [{
            'title': 'A study of safe systems',
            'authors': ['Ada Lovelace'],
            'year': 2025,
            'doi': '10.1234/example',
            'url': 'https://example.test/paper',
            'abstract': 'An abstract.',
            'source': 'OpenAlex',
        }],
        'evaluation': {'novelty': 72},
        'score_confidence': {'novelty': 0.8},
        'methodology': {'name': 'Evidence-weighted assessment', 'formula': 'score = evidence / total'},
        'innovations': [{'feature': 'Auditable decisions', 'confidence': 0.7}],
        'limitations': [{'theme': 'Sample size', 'description': 'Small sample.'}],
        'datasets': [{'title': 'Example corpus', 'url': 'https://example.test/dataset', 'license': 'CC-BY'}],
        'claims': [
            {'claim_text': 'Claim supported.', 'verification_status': 'verified', 'confidence': 0.9},
            {'claim_text': 'Claim rejected.', 'verification_status': 'rejected', 'confidence': 0.2},
        ],
    }
    if evidence:
        analysis['evidence'] = [{
            'id': 5,
            'quoted_text': 'The exact reported passage.',
            'page_or_section': 'Results, p. 4',
            'source': {
                'title': 'A study of safe systems',
                'authors': ['Ada Lovelace'],
                'year': 2025,
                'doi': '10.1234/example',
                'url': 'https://example.test/paper',
            },
        }]
    return build_report(
        {'id': 9, 'title': 'Auditable Research', 'description': 'A research project.', 'technologies': ['Python']},
        analysis,
        {
            'id': 12,
            'project_id': 9,
            'version': 3,
            'mode': 'live',
            'created_at': '2026-01-02T03:04:05Z',
            'source_status': {'openalex': {'status': 'available', 'results': 1}},
            'dataset_status': {'status': 'not_searched'},
        },
    )


class ReportCursor:
    def __init__(self, snapshot_data):
        self.snapshot_data = snapshot_data
        self.row = None

    def execute(self, query, _params=None):
        if 'FROM projects' in query:
            self.row = {
                'id': 9,
                'title': 'Auditable Research',
                'description': 'A research project.',
                'domain': 'Research',
                'technologies': ['Python'],
                'project_level': 'Graduate',
            }
        elif 'FROM project_analysis_snapshots' in query:
            self.row = {
                'id': 12,
                'project_id': 9,
                'version': 3,
                'mode': 'live',
                'snapshot_data': json.dumps(self.snapshot_data),
                'source_status': json.dumps({'openalex': {'status': 'available', 'results': 1}}),
                'dataset_status': json.dumps({'status': 'not_searched'}),
                'created_at': datetime(2026, 1, 2, 3, 4, 5),
            }

    def fetchone(self):
        return self.row

    def fetchall(self):
        return []

    def close(self):
        pass


class ReportConnection:
    def __init__(self, snapshot_data):
        self.test_cursor = ReportCursor(snapshot_data)

    def cursor(self, **_kwargs):
        return self.test_cursor

    def close(self):
        pass


class ReportExportTests(unittest.TestCase):
    def setUp(self):
        backend_app.app.config.update(TESTING=True)
        self.client = backend_app.app.test_client()

    def test_required_evidence_gate_requires_sources_and_exact_passage(self):
        report = sample_report(evidence=False)
        self.assertEqual(
            missing_export_requirements(report),
            ['At least one exact quotation linked to a titled source is required.'],
        )

    def test_export_serializers_include_snapshot_report_sections(self):
        report = sample_report()
        markdown = render_markdown(report)
        self.assertIn('**Snapshot:** v3', markdown)
        self.assertIn('The exact reported passage.', markdown)
        self.assertIn('Rejected', markdown)
        self.assertIn('Dataset Information', markdown)
        self.assertIn('@article{', render_bibtex(report))
        self.assertIn('TY  - JOUR', render_ris(report))
        self.assertEqual(render_zotero(report)[0]['DOI'], '10.1234/example')
        self.assertIn('window.print()', render_html(report))
        self.assertTrue(render_pdf(report).startswith(b'%PDF'))

    @patch('app.db')
    def test_preview_and_exports_use_selected_saved_snapshot(self, mock_db):
        report = sample_report()
        snapshot_data = {
            'project': {
                **report['project'],
                'title': 'Selected snapshot title',
                'description': 'Description stored in the selected snapshot.',
            },
            'analysis': {
                'papers': report['sources'],
                'evidence': report['evidence'],
                'evaluation': report['evaluation']['scores'],
                'score_confidence': report['confidence']['scores'],
                'methodology': report['methodology'],
                'innovations': report['innovation_recommendations'],
                'limitations': report['limitations'],
                'datasets': report['datasets']['results'],
                'dataset_status': report['datasets']['status'],
                'claims': report['claims']['verified'] + report['claims']['rejected'],
            },
        }
        mock_db.return_value = ReportConnection(snapshot_data)

        preview = self.client.get('/api/project/report/9?format=preview&snapshot_id=12')
        self.assertEqual(preview.status_code, 200)
        self.assertTrue(preview.json['export_allowed'])
        self.assertEqual(preview.json['data']['snapshot']['version'], 3)
        self.assertEqual(preview.json['data']['project']['title'], 'Selected snapshot title')

        exported = self.client.get('/api/project/report/9?format=json&snapshot_id=12')
        self.assertEqual(exported.status_code, 200)
        self.assertIn(b'The exact reported passage.', exported.data)

    @patch('app.db')
    def test_export_endpoint_refuses_missing_exact_evidence(self, mock_db):
        mock_db.return_value = ReportConnection({
            'project': sample_report(False)['project'],
            'analysis': {'papers': sample_report(False)['sources'], 'evidence': []},
        })
        preview = self.client.get('/api/project/report/9?format=preview')
        self.assertFalse(preview.json['export_allowed'])
        self.assertTrue(any('exact' in item for item in preview.json['missing_evidence']))

        response = self.client.get('/api/project/report/9?format=markdown')
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json['error']['code'], 'required_evidence_missing')


if __name__ == '__main__':
    unittest.main()
