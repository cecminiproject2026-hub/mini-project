from io import BytesIO
import unittest
from unittest.mock import Mock, patch

import mysql.connector
import pymupdf

import app
from services.document_ingestion import (
    DocumentIngestionError,
    extract_document,
    validate_public_url,
)


class DocumentIngestionTests(unittest.TestCase):
    def setUp(self):
        app._demo_documents.clear()
        app._demo_document_id = 0
        self.client = app.app.test_client()
        self.database_unavailable = patch(
            'app.db', side_effect=mysql.connector.Error('database unavailable')
        )
        self.database_unavailable.start()
        self.addCleanup(self.database_unavailable.stop)

    def test_html_upload_extracts_metadata_sections_and_supports_search(self):
        html = b'''<!doctype html>
        <html><head><title>Research Paper</title>
        <meta name="citation_author" content="Ada Researcher">
        <meta name="citation_doi" content="10.1234/paper"></head>
        <body><h1>Abstract</h1><p>This is a sufficiently detailed abstract for testing extraction.</p>
        <h2>Methods</h2><p>The researchers evaluated the document ingestion method.</p></body></html>'''

        response = self.client.post(
            '/api/documents/upload',
            data={'file': (BytesIO(html), 'paper.html', 'text/html')},
            content_type='multipart/form-data',
        )

        self.assertEqual(response.status_code, 201)
        document = response.get_json()['data']
        self.assertEqual(document['status'], 'completed')
        self.assertEqual(document['title'], 'Research Paper')
        self.assertEqual(document['authors'], ['Ada Researcher'])
        self.assertEqual(document['doi'], '10.1234/paper')
        self.assertIn('sufficiently detailed abstract', document['abstract'])
        self.assertEqual(document['sections'][0]['section'], 'Abstract')
        self.assertIsNone(document['sections'][0]['page_number'])
        self.assertNotIn('Research Paper', document['full_text'])
        self.assertEqual(
            self.client.get('/api/documents?q=ingestion').get_json()['data'][0]['id'],
            document['id'],
        )
        status = self.client.get(f"/api/documents/{document['id']}").get_json()['data']
        self.assertEqual(status['status'], 'completed')

    def test_pdf_extracts_page_locations_and_removes_repeated_headers(self):
        pdf = pymupdf.open()
        for page_number in range(2):
            page = pdf.new_page()
            page.insert_text((72, 50), 'Repeated Research Header')
            page.insert_text((72, 100), f'Page {page_number + 1} has unique research findings.')
            page.insert_text((72, 780), 'Repeated Footer')
        pdf_bytes = pdf.tobytes()
        pdf.close()

        document = extract_document(pdf_bytes, 'research.pdf', 'application/pdf')

        self.assertEqual(document['content_type'], 'application/pdf')
        self.assertNotIn('Repeated Research Header', document['full_text'])
        self.assertNotIn('Repeated Footer', document['full_text'])
        self.assertTrue(any(section['page_number'] == 2 for section in document['sections']))

    def test_invalid_upload_creates_failed_demo_status_and_returns_json_error(self):
        response = self.client.post(
            '/api/documents/upload',
            data={'file': (BytesIO(b'not a pdf'), 'broken.pdf', 'application/pdf')},
            content_type='multipart/form-data',
        )

        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.get_json()['error']['code'], 'invalid_document')
        document_id = response.get_json()['error']['details']['document_id']
        status = self.client.get(f'/api/documents/{document_id}')
        self.assertEqual(status.get_json()['data']['status'], 'failed')

    @patch('app.fetch_public_document')
    def test_public_url_ingestion_uses_same_document_contract(self, fetch_document):
        fetch_document.return_value = (
            b'<html><title>Fetched paper</title><body><p>Fetched research text.</p></body></html>',
            'paper',
            'text/html',
            'https://example.com/paper',
        )

        response = self.client.post(
            '/api/documents/ingest-url',
            json={'url': 'https://example.com/paper'},
        )

        self.assertEqual(response.status_code, 201)
        document = response.get_json()['data']
        self.assertEqual(document['title'], 'Fetched paper')
        self.assertEqual(document['source_url'], 'https://example.com/paper')
        fetch_document.assert_called_once_with('https://example.com/paper')

    def test_only_public_standard_port_urls_are_allowed(self):
        with self.assertRaises(DocumentIngestionError):
            validate_public_url('http://127.0.0.1/private')
        with self.assertRaises(DocumentIngestionError):
            validate_public_url('http://example.com:8080/document.pdf')

    @patch('services.document_ingestion.socket.getaddrinfo')
    @patch('services.document_ingestion.requests.Session.get')
    def test_url_fetch_reports_http_errors(self, get, getaddrinfo):
        getaddrinfo.return_value = [(None, None, None, None, ('8.8.8.8', 443))]
        response = Mock()
        response.is_redirect = False
        response.status_code = 503
        get.return_value = response

        with self.assertRaises(DocumentIngestionError) as raised:
            from services.document_ingestion import fetch_public_document
            fetch_public_document('https://example.com/paper.pdf')

        self.assertEqual(raised.exception.status_code, 502)
        response.close.assert_called_once()


if __name__ == '__main__':
    unittest.main()
