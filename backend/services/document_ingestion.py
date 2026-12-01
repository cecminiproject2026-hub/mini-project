from html.parser import HTMLParser
import ipaddress
import re
import socket
from urllib.parse import urljoin, urlsplit

import pymupdf
import requests


MAX_DOCUMENT_BYTES = 10 * 1024 * 1024
MAX_PDF_PAGES = 500
REQUEST_TIMEOUT = (5, 20)
MAX_REDIRECTS = 3
_DOI_PATTERN = re.compile(r'\b10\.\d{4,9}/[-._;()/:A-Z0-9]+\b', re.IGNORECASE)


class DocumentIngestionError(ValueError):
    def __init__(self, message, status_code=422, code='invalid_document'):
        super().__init__(message)
        self.status_code = status_code
        self.code = code


def _clean_lines(text):
    lines = []
    for line in text.splitlines():
        line = re.sub(r'\s+', ' ', line).strip()
        if line:
            lines.append(line)
    return lines


def _remove_repeated_headers_and_footers(pages):
    if len(pages) < 2:
        return pages
    counts = {}
    for page in pages:
        for line in set(page[:2] + page[-2:]):
            counts[line] = counts.get(line, 0) + 1
    repeated = {
        line for line, count in counts.items()
        if count > 1 and count / len(pages) >= 0.6
    }
    return [[line for line in page if line not in repeated] for page in pages]


def _looks_like_heading(line):
    if len(line) > 120 or len(line.split()) > 14:
        return False
    if re.match(r'^\d+(?:\.\d+)*\.?\s+\S', line):
        return True
    return line.lower().rstrip(':') in {
        'abstract', 'introduction', 'background', 'related work',
        'literature review', 'method', 'methods', 'methodology',
        'materials and methods', 'results', 'discussion', 'conclusion',
        'conclusions', 'limitations', 'references', 'future work',
    }


def _sections_from_pages(pages):
    sections = []
    active_heading = 'Document'
    for page_number, lines in enumerate(pages, start=1):
        body = []
        for line in lines:
            if _looks_like_heading(line):
                if body:
                    sections.append({
                        'section': active_heading,
                        'page_number': page_number,
                        'text': ' '.join(body),
                    })
                    body = []
                active_heading = line.rstrip(':')
            else:
                body.append(line)
        if body:
            sections.append({
                'section': active_heading,
                'page_number': page_number,
                'text': ' '.join(body),
            })
    return sections


def _extract_abstract(full_text):
    match = re.search(
        r'(?is)(?:^|\n)\s*abstract\s*:?\s*(.{50,3000}?)(?=\n\s*(?:\d+(?:\.\d+)*\.?\s+)?'
        r'(?:introduction|keywords|1\s+introduction)\b|\Z)',
        full_text,
    )
    return re.sub(r'\s+', ' ', match.group(1)).strip() if match else None


def _extract_doi(text):
    match = _DOI_PATTERN.search(text)
    return match.group(0).rstrip('.,;)') if match else None


def _extract_pdf(data, filename):
    try:
        document = pymupdf.open(stream=data, filetype='pdf')
    except Exception as error:
        raise DocumentIngestionError('The uploaded file is not a readable PDF') from error
    with document:
        if document.is_encrypted:
            raise DocumentIngestionError('Password-protected PDFs are not supported')
        if document.page_count == 0:
            raise DocumentIngestionError('The PDF contains no pages')
        if document.page_count > MAX_PDF_PAGES:
            raise DocumentIngestionError(f'PDFs are limited to {MAX_PDF_PAGES} pages')
        pages = [_clean_lines(page.get_text('text')) for page in document]
        pages = _remove_repeated_headers_and_footers(pages)
        full_text = '\n'.join(' '.join(page) for page in pages).strip()
        if not full_text:
            raise DocumentIngestionError('No extractable text was found in the PDF')
        metadata = document.metadata or {}
    title = (metadata.get('title') or '').strip() or filename
    authors = [author.strip() for author in (metadata.get('author') or '').split(';') if author.strip()]
    doi = _extract_doi(full_text)
    return {
        'title': title,
        'authors': authors,
        'year': None,
        'doi': doi,
        'abstract': _extract_abstract(full_text),
        'full_text': full_text,
        'sections': _sections_from_pages(pages),
        'content_type': 'application/pdf',
    }


class _HTMLDocumentParser(HTMLParser):
    _IGNORED = {'script', 'style', 'noscript', 'svg', 'iframe'}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title = ''
        self.authors = []
        self.doi = None
        self._ignored_depth = 0
        self._in_title = False
        self._current_heading = 'Document'
        self._current_text = []
        self._heading_depth = 0
        self.sections = []
        self._title_parts = []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag in self._IGNORED:
            self._ignored_depth += 1
            return
        if self._ignored_depth:
            return
        if tag == 'meta':
            name = (attributes.get('name') or attributes.get('property') or '').lower()
            content = (attributes.get('content') or '').strip()
            if name in {'citation_title', 'og:title'} and content and not self.title:
                self.title = content
            elif name in {'citation_author', 'author'} and content:
                self.authors.append(content)
            elif name in {'citation_doi', 'dc.identifier', 'doi'} and content:
                self.doi = content
        if tag == 'title':
            self._in_title = True
        if tag in {'h1', 'h2', 'h3', 'h4'}:
            self._flush_section()
            self._current_heading = ''
            self._heading_depth = 1
        elif tag in {'p', 'li', 'blockquote'}:
            self._flush_text()

    def handle_endtag(self, tag):
        if tag in self._IGNORED:
            self._ignored_depth = max(0, self._ignored_depth - 1)
            return
        if self._ignored_depth:
            return
        if tag == 'title':
            self._in_title = False
            if not self.title:
                self.title = ' '.join(self._title_parts).strip()
        if tag in {'h1', 'h2', 'h3', 'h4'} and getattr(self, '_heading_depth', 0):
            self._current_heading = ' '.join(self._current_text).strip() or 'Section'
            self._current_text = []
            self._heading_depth = 0
        elif tag in {'p', 'li', 'blockquote'}:
            self._flush_text()

    def handle_data(self, data):
        if self._ignored_depth:
            return
        text = re.sub(r'\s+', ' ', data).strip()
        if not text:
            return
        if self._in_title:
            self._title_parts.append(text)
            return
        if getattr(self, '_heading_depth', 0):
            self._current_text.append(text)
        else:
            self._current_text.append(text)

    def _flush_text(self):
        text = ' '.join(self._current_text).strip()
        if text:
            if not self.sections:
                self.sections.append({'section': self._current_heading, 'page_number': None, 'text': text})
            elif self.sections[-1]['section'] == self._current_heading:
                self.sections[-1]['text'] += ' ' + text
            else:
                self.sections.append({'section': self._current_heading, 'page_number': None, 'text': text})
        self._current_text = []

    def _flush_section(self):
        self._flush_text()

    def close(self):
        super().close()
        self._flush_text()


def _extract_html(data, filename):
    try:
        source = data.decode('utf-8-sig')
    except UnicodeDecodeError as error:
        raise DocumentIngestionError('The HTML document must use UTF-8 encoding') from error
    parser = _HTMLDocumentParser()
    try:
        parser.feed(source)
        parser.close()
    except Exception as error:
        raise DocumentIngestionError('The HTML document could not be parsed') from error
    full_text = '\n'.join(section['text'] for section in parser.sections).strip()
    if not full_text:
        raise DocumentIngestionError('No readable text was found in the HTML document')
    title = parser.title or filename
    return {
        'title': title,
        'authors': list(dict.fromkeys(parser.authors)),
        'year': None,
        'doi': parser.doi or _extract_doi(full_text),
        'abstract': next(
            (section['text'] for section in parser.sections if section['section'].casefold() == 'abstract'),
            _extract_abstract(full_text),
        ),
        'full_text': full_text,
        'sections': parser.sections,
        'content_type': 'text/html',
    }


def extract_document(data, filename, content_type=None):
    if len(data) > MAX_DOCUMENT_BYTES:
        raise DocumentIngestionError('Documents are limited to 10 MB', 413, 'file_too_large')
    if data.startswith(b'%PDF-'):
        return _extract_pdf(data, filename)
    normalized_type = (content_type or '').split(';', 1)[0].strip().lower()
    if normalized_type in {'text/html', 'application/xhtml+xml'} or filename.lower().endswith(('.html', '.htm')):
        return _extract_html(data, filename)
    if normalized_type == 'application/pdf' or filename.lower().endswith('.pdf'):
        raise DocumentIngestionError('The uploaded file is not a valid PDF')
    raise DocumentIngestionError('Only PDF and HTML documents are supported', 415, 'unsupported_media_type')


def validate_public_url(url):
    if not isinstance(url, str) or len(url) > 2048:
        raise DocumentIngestionError('url must be a valid public HTTP or HTTPS URL', 400, 'invalid_url')
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError as error:
        raise DocumentIngestionError('url must be a valid public HTTP or HTTPS URL', 400, 'invalid_url') from error
    expected_port = 80 if parsed.scheme.lower() == 'http' else 443
    if (parsed.scheme.lower() not in {'http', 'https'} or not parsed.hostname or
            parsed.username or parsed.password or port not in {None, expected_port}):
        raise DocumentIngestionError('Only public HTTP and HTTPS URLs on standard ports are allowed', 400, 'invalid_url')
    hostname = parsed.hostname.rstrip('.').lower()
    if hostname == 'localhost' or hostname.endswith(('.localhost', '.local', '.internal')):
        raise DocumentIngestionError('Private and local network URLs are not allowed', 400, 'invalid_url')
    try:
        addresses = {ipaddress.ip_address(hostname)}
    except ValueError:
        try:
            addresses = {
                ipaddress.ip_address(result[4][0])
                for result in socket.getaddrinfo(hostname, port or expected_port)
            }
        except (OSError, ValueError) as error:
            raise DocumentIngestionError('The URL host could not be resolved', 400, 'invalid_url') from error
    if not addresses or any(not address.is_global for address in addresses):
        raise DocumentIngestionError('Private and local network URLs are not allowed', 400, 'invalid_url')
    return url


def fetch_public_document(url):
    session = requests.Session()
    session.trust_env = False
    current_url = url
    try:
        for _ in range(MAX_REDIRECTS + 1):
            validate_public_url(current_url)
            response = session.get(
                current_url,
                allow_redirects=False,
                stream=True,
                timeout=REQUEST_TIMEOUT,
                headers={'User-Agent': 'ResearchEvidencePlatform/1.0'},
            )
            if response.is_redirect:
                location = response.headers.get('Location')
                response.close()
                if not location:
                    raise DocumentIngestionError('The source returned an invalid redirect', 502, 'source_unavailable')
                current_url = urljoin(current_url, location)
                continue
            if response.status_code < 200 or response.status_code >= 300:
                response.close()
                raise DocumentIngestionError(
                    f'The source returned HTTP {response.status_code}', 502, 'source_unavailable'
                )
            chunks = []
            size = 0
            for chunk in response.iter_content(chunk_size=64 * 1024):
                if not chunk:
                    continue
                size += len(chunk)
                if size > MAX_DOCUMENT_BYTES:
                    raise DocumentIngestionError('Documents are limited to 10 MB', 413, 'file_too_large')
                chunks.append(chunk)
            content_type = response.headers.get('Content-Type', '').split(';', 1)[0].strip().lower()
            response.close()
            filename = urlsplit(current_url).path.rsplit('/', 1)[-1] or 'document'
            filename = filename[:255] or 'document'
            return b''.join(chunks), filename, content_type, current_url
        raise DocumentIngestionError('The source redirected too many times', 502, 'source_unavailable')
    except requests.RequestException as error:
        raise DocumentIngestionError('The source URL could not be retrieved', 502, 'source_unavailable') from error
    finally:
        session.close()
