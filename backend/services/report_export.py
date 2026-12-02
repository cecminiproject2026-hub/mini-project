import html
import re
from urllib.parse import urlparse


def _clean(value):
    if value is None:
        return ''
    if isinstance(value, (dict, list)):
        return str(value)
    return str(value).strip()


def _source_key(source):
    doi = _clean(source.get('doi')).casefold()
    if doi:
        return ('doi', doi.removeprefix('https://doi.org/').removeprefix('http://doi.org/'))
    url = _clean(source.get('url')).casefold()
    if url:
        return ('url', url)
    return ('title', _clean(source.get('title')).casefold())


def _claim_lists(analysis, evidence):
    claims = []
    for key in ('claims', 'claim_verifications'):
        values = analysis.get(key) or []
        if isinstance(values, list):
            claims.extend(value for value in values if isinstance(value, dict))
    for key, status in (('verified_claims', 'verified'), ('rejected_claims', 'rejected')):
        values = analysis.get(key) or []
        if isinstance(values, list):
            claims.extend(
                {**value, 'verification_status': value.get('verification_status') or status}
                for value in values if isinstance(value, dict)
            )

    unique_claims = []
    seen = set()
    for claim in claims:
        text = _clean(claim.get('claim_text') or claim.get('text'))
        if not text:
            continue
        key = (text.casefold(), _clean(claim.get('category')).casefold())
        if key in seen:
            continue
        seen.add(key)
        unique_claims.append({
            **claim,
            'claim_text': text,
            'verification_status': claim.get('verification_status') or claim.get('status') or 'unverified',
        })

    rejected_evidence = [
        item for item in evidence
        if item.get('review_decision') in {'rejected', 'reject'}
    ]
    return {
        'verified': [
            claim for claim in unique_claims
            if claim['verification_status'] == 'verified' and claim.get('review_decision') not in {'rejected', 'reject'}
        ],
        'rejected': [
            claim for claim in unique_claims
            if claim['verification_status'] in {'rejected', 'reject'}
            or claim.get('review_decision') in {'rejected', 'reject'}
        ],
        'other': [
            claim for claim in unique_claims
            if claim['verification_status'] not in {'verified', 'rejected', 'reject'}
        ],
        'rejected_evidence': rejected_evidence,
    }


def build_report(project, analysis, snapshot, evidence=None, claims=None):
    project = project if isinstance(project, dict) else {}
    analysis = analysis if isinstance(analysis, dict) else {}
    evidence = evidence if isinstance(evidence, list) else analysis.get('evidence', [])
    evidence = [item for item in evidence if isinstance(item, dict) and _clean(item.get('quoted_text'))]
    evidence = [dict(item) for item in evidence]
    if claims is not None:
        analysis = {**analysis, 'claims': claims}

    source_candidates = []
    for source in analysis.get('papers') or []:
        if isinstance(source, dict) and _clean(source.get('title')):
            source_candidates.append({
                **source,
                'source_provider': source.get('source_provider') or source.get('source'),
            })
    for item in evidence:
        source = item.get('source')
        if isinstance(source, dict) and _clean(source.get('title')):
            source_candidates.append(source)

    sources = []
    seen_sources = set()
    for source in source_candidates:
        key = _source_key(source)
        if key in seen_sources:
            continue
        seen_sources.add(key)
        sources.append({
            'title': _clean(source.get('title')) or 'Untitled source',
            'authors': source.get('authors') or [],
            'year': source.get('year'),
            'doi': source.get('doi'),
            'url': source.get('url'),
            'abstract': source.get('abstract'),
            'source_provider': source.get('source_provider') or source.get('source'),
            'similarity_score': source.get('similarity_score') or source.get('score'),
        })

    claim_groups = _claim_lists(analysis, evidence)
    innovations = analysis.get('innovations') or analysis.get('recommendations') or []
    limitations = analysis.get('limitations') or []
    datasets = analysis.get('datasets') or analysis.get('dataset_results') or []
    dataset_status = analysis.get('dataset_status') or snapshot.get('dataset_status') or {
        'status': 'not_recorded',
        'message': 'Dataset search details were not included in this snapshot.',
    }

    description = _clean(project.get('description'))
    title = _clean(project.get('title')) or 'Untitled project'
    summary_parts = [description]
    summary_parts.append(
        f'The snapshot includes {len(sources)} cited source(s) and {len(evidence)} exact evidence passage(s).'
    )
    if innovations:
        summary_parts.append(f'{len(innovations)} innovation recommendation(s) are recorded.')
    if limitations:
        summary_parts.append(f'{len(limitations)} limitation signal(s) are recorded.')

    return {
        'project': {
            'id': project.get('id') or snapshot.get('project_id'),
            'title': title,
            'description': description,
            'domain': project.get('domain'),
            'project_level': project.get('project_level'),
            'technologies': project.get('technologies') or [],
        },
        'snapshot': {
            'id': snapshot.get('id') or snapshot.get('snapshot_id'),
            'project_id': snapshot.get('project_id'),
            'version': snapshot.get('version') or snapshot.get('snapshot_version'),
            'mode': snapshot.get('mode') or snapshot.get('analysis_mode'),
            'created_at': snapshot.get('created_at') or snapshot.get('snapshot_created_at'),
            'source_status': snapshot.get('source_status') or {},
            'dataset_status': snapshot.get('dataset_status') or {},
        },
        'executive_summary': ' '.join(part for part in summary_parts if part),
        'sources': sources,
        'evidence': evidence,
        'claims': claim_groups,
        'methodology': analysis.get('methodology') or {},
        'confidence': {
            'scores': analysis.get('score_confidence') or {},
            'claims': {
                claim.get('claim_text'): claim.get('confidence')
                for group in ('verified', 'rejected', 'other')
                for claim in claim_groups[group]
                if claim.get('confidence') is not None
            },
            'recommendations': [
                {
                    'feature': item.get('feature'),
                    'confidence': item.get('confidence'),
                    'evidence_status': item.get('evidence_status'),
                }
                for item in innovations if isinstance(item, dict)
            ],
        },
        'evaluation': {
            'scores': analysis.get('evaluation') or {},
            'explanations': analysis.get('score_explanation') or analysis.get('evaluation_explanations') or {},
            'supporting_evidence': analysis.get('supporting_evidence') or {},
            'missing_evidence': analysis.get('missing_evidence') or {},
        },
        'datasets': {
            'status': dataset_status,
            'results': datasets if isinstance(datasets, list) else [],
        },
        'innovation_recommendations': innovations,
        'limitations': limitations,
        'research_gaps': analysis.get('research_gaps') or [],
        'provider_status': analysis.get('api_status') or {},
        'notice': analysis.get('notice') or '',
    }


def missing_export_requirements(report):
    missing = []
    if not report.get('project', {}).get('title') or not report.get('project', {}).get('description'):
        missing.append('A project title and description are required.')
    if not report.get('sources'):
        missing.append('At least one cited source with a title is required.')
    if not any(
        _clean(item.get('quoted_text'))
        and isinstance(item.get('source'), dict)
        and _clean(item['source'].get('title'))
        for item in report.get('evidence', [])
    ):
        missing.append('At least one exact quotation linked to a titled source is required.')
    return missing


def _format_authors(authors):
    if isinstance(authors, str):
        return authors
    return ', '.join(
        author if isinstance(author, str) else ' '.join(
            _clean(author.get(key)) for key in ('given', 'family') if _clean(author.get(key))
        )
        for author in authors or []
    )


def _authors_list(authors):
    if isinstance(authors, str):
        return [authors] if authors.strip() else []
    return authors if isinstance(authors, list) else []


def _safe_http_url(value):
    url = _clean(value)
    if urlparse(url).scheme.lower() in {'http', 'https'}:
        return url
    return ''


def _claim_text(claims):
    claims = claims or []
    if not claims:
        return '_None recorded._'
    lines = []
    for claim in claims:
        confidence = claim.get('confidence')
        confidence_text = f" · confidence {float(confidence):.0%}" if isinstance(confidence, (int, float)) else ''
        lines.append(
            f"- **{claim.get('claim_text', 'Claim')}** "
            f"({claim.get('verification_status', 'unverified')}{confidence_text})"
        )
        if claim.get('rationale'):
            lines.append(f"  - {claim['rationale']}")
    return '\n'.join(lines)


def render_markdown(report):
    project = report['project']
    snapshot = report['snapshot']
    score_lines = []
    scores = report['evaluation']['scores']
    for metric, value in scores.items():
        confidence = report['confidence']['scores'].get(metric)
        confidence_text = f" · confidence {float(confidence):.0%}" if isinstance(confidence, (int, float)) else ''
        score_lines.append(f"- **{metric.replace('_', ' ').title()}:** {value if value is not None else 'Not scored'}{confidence_text}")

    source_lines = [
        f"- {source['title']} ({source.get('year') or 'n.d.'})"
        f"{' · ' + _format_authors(source.get('authors')) if source.get('authors') else ''}"
        f"{' · DOI: ' + source['doi'] if source.get('doi') else ''}"
        f"{' · ' + source['url'] if source.get('url') else ''}"
        for source in report['sources']
    ]
    evidence_lines = []
    for item in report['evidence']:
        source = item.get('source') or {}
        evidence_lines.append(
            f"- “{item['quoted_text']}” — {source.get('title') or 'Unknown source'}; "
            f"{item.get('page_or_section') or 'location unavailable'} "
            f"(DOI: {source.get('doi') or 'unavailable'}; URL: {source.get('url') or 'unavailable'})"
        )

    methodology = report.get('methodology') or {}
    datasets = report['datasets']
    source_status_lines = []
    for name, value in report['snapshot'].get('source_status', {}).items():
        status = value.get('status', 'unknown') if isinstance(value, dict) else value
        result_count = value.get('results') if isinstance(value, dict) else None
        suffix = f' · {result_count} results' if result_count is not None else ''
        source_status_lines.append(f"- **{name.replace('_', ' ').title()}:** {status}{suffix}")
    methodology_formula = f"\n**Formula:** {methodology['formula']}" if methodology.get('formula') else ''
    methodology_name = f"\n**Method:** {methodology.get('name')}" if methodology.get('name') else ''
    return f"""# {project['title']} — Analysis Report

**Domain:** {project.get('domain') or 'Not specified'} · **Level:** {project.get('project_level') or 'Not specified'}  
**Snapshot:** v{snapshot.get('version') or 'n/a'} · {snapshot.get('created_at') or 'Date unavailable'} · {snapshot.get('mode') or 'unknown'}  
**Technologies:** {', '.join(project.get('technologies') or []) or 'Not specified'}

## Executive Summary
{report['executive_summary']}

## Project Description
{project.get('description') or 'Not provided.'}

## Source Status
{chr(10).join(source_status_lines) or '_Provider status was not recorded._'}

## Sources
{chr(10).join(source_lines) or '_No sources recorded._'}

## Evidence
{chr(10).join(evidence_lines) or '_No exact source-linked passages recorded._'}

## Claims
### Verified
{_claim_text(report['claims']['verified'])}

### Rejected
{_claim_text(report['claims']['rejected'])}

### Other verification states
{_claim_text(report['claims']['other'])}

### Rejected evidence passages
{chr(10).join(f"- “{item.get('quoted_text', '')}” — {(item.get('source') or {}).get('title', 'Unknown source')}" for item in report['claims']['rejected_evidence']) or '_None recorded._'}

## Methodology
{methodology.get('warning') or 'No methodology details were recorded.'}
{methodology_formula}
{methodology_name}

## Confidence and Evaluation
{chr(10).join(score_lines) or '_No evaluation scores recorded._'}

## Dataset Information
**Status:** {datasets['status'].get('status', 'unknown') if isinstance(datasets['status'], dict) else datasets['status']}
{datasets['status'].get('message', '') if isinstance(datasets['status'], dict) else ''}
{chr(10).join(f"- {item.get('title') or item.get('id') or 'Dataset'} · {item.get('url') or 'URL unavailable'} · license: {item.get('license') or 'unknown'}" for item in datasets['results']) or '_No dataset results recorded._'}

## Innovation Recommendations
{chr(10).join(f"- **{item.get('feature', 'Recommendation')}** ({item.get('difficulty') or 'difficulty unavailable'}): {item.get('why') or item.get('explanation') or ''} · status: {item.get('evidence_status') or 'unverified'} · confidence: {item.get('confidence') if item.get('confidence') is not None else 'unavailable'}" for item in report['innovation_recommendations'] if isinstance(item, dict)) or '_None recorded._'}

## Limitations
{chr(10).join(f"- **{item.get('theme') or item.get('title') or 'Limitation'}:** {item.get('evidence') or item.get('description') or item.get('matched_phrase') or 'Details unavailable.'}" for item in report['limitations'] if isinstance(item, dict)) or '_None recorded._'}

## Research Gaps
{chr(10).join(f"- **{item.get('title') or 'Research gap'}:** {item.get('description') or ''}" for item in report['research_gaps'] if isinstance(item, dict)) or '_None recorded._'}

---
{report.get('notice') or 'Generated from the selected project analysis snapshot. Verify source claims against the cited originals.'}
"""


def _html_list(values, render_item):
    return '<ul>' + ''.join(f'<li>{render_item(value)}</li>' for value in values) + '</ul>' if values else '<p>None recorded.</p>'


def render_html(report):
    project = report['project']
    snapshot = report['snapshot']
    source_items = _html_list(report['sources'], lambda item:
        f"<strong>{html.escape(item['title'])}</strong> · {html.escape(_format_authors(item.get('authors')))} "
        f"({html.escape(str(item.get('year') or 'n.d.'))}) · DOI: {html.escape(str(item.get('doi') or 'unavailable'))} · "
        f"<a href=\"{html.escape(_safe_http_url(item.get('url')) or '#', quote=True)}\">{html.escape(str(item.get('url') or 'URL unavailable'))}</a>")
    source_status_items = _html_list(
        list(report['snapshot'].get('source_status', {}).items()),
        lambda item: f"<strong>{html.escape(item[0].replace('_', ' ').title())}:</strong> "
        f"{html.escape(str(item[1].get('status', 'unknown') if isinstance(item[1], dict) else item[1]))}"
        f"{' · ' + html.escape(str(item[1].get('results'))) + ' results' if isinstance(item[1], dict) and item[1].get('results') is not None else ''}",
    )
    evidence_items = _html_list(report['evidence'], lambda item:
        f"<blockquote>{html.escape(item['quoted_text'])}</blockquote><small>{html.escape(str((item.get('source') or {}).get('title') or 'Unknown source'))} · "
        f"{html.escape(str(item.get('page_or_section') or 'Location unavailable'))} · "
        f"DOI: {html.escape(str((item.get('source') or {}).get('doi') or 'unavailable'))} · "
        f"URL: {html.escape(str((item.get('source') or {}).get('url') or 'unavailable'))}</small>")
    score_items = _html_list(list(report['evaluation']['scores'].items()), lambda pair:
        f"<strong>{html.escape(pair[0].replace('_', ' ').title())}:</strong> {html.escape(str(pair[1] if pair[1] is not None else 'Not scored'))} · "
        f"confidence {html.escape(str(report['confidence']['scores'].get(pair[0], 'unavailable')))}")
    claim_items = ''.join(
        f"<h3>{heading}</h3>{_html_list(report['claims'][key], lambda item: html.escape(item['claim_text']) + ' — ' + html.escape(str(item.get('rationale') or item.get('verification_status') or '')))}"
        for key, heading in (('verified', 'Verified claims'), ('rejected', 'Rejected claims'), ('other', 'Other verification states'))
    )
    dataset_status = report['datasets']['status']
    dataset_state = dataset_status.get('status', 'unknown') if isinstance(dataset_status, dict) else dataset_status
    dataset_items = _html_list(report['datasets']['results'], lambda item:
        f"{html.escape(str(item.get('title') or item.get('id') or 'Dataset'))} · {html.escape(str(item.get('license') or 'License unknown'))} · "
        f"<a href=\"{html.escape(_safe_http_url(item.get('url')) or '#', quote=True)}\">View</a>")
    recommendation_items = _html_list(report['innovation_recommendations'], lambda item:
        f"<strong>{html.escape(str(item.get('feature') or 'Recommendation'))}</strong> ({html.escape(str(item.get('difficulty') or 'N/A'))}) — "
        f"{html.escape(str(item.get('why') or item.get('explanation') or ''))}; confidence {html.escape(str(item.get('confidence', 'unavailable')))}")
    limitation_items = _html_list(report['limitations'], lambda item:
        f"<strong>{html.escape(str(item.get('theme') or item.get('title') or 'Limitation'))}</strong> — "
        f"{html.escape(str(item.get('evidence') or item.get('description') or item.get('matched_phrase') or 'Details unavailable'))}")
    methodology = report.get('methodology') or {}

    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(project['title'])} — Analysis Report</title>
<style>
body{{font:16px/1.6 system-ui,sans-serif;max-width:900px;margin:2rem auto;padding:0 1.25rem;color:#172033}}
h1,h2{{line-height:1.2}}h2{{margin-top:2rem;border-bottom:1px solid #dbe2ea;padding-bottom:.4rem}}
blockquote{{border-left:3px solid #6366f1;margin:1rem 0;padding:.5rem 1rem;background:#f8fafc}}
small,.meta{{color:#64748b}}a{{color:#4f46e5;overflow-wrap:anywhere}}li{{margin:.45rem 0}}
.toolbar{{position:sticky;top:0;background:#fff;padding:.7rem 0}}button{{padding:.6rem 1rem;border:0;border-radius:.5rem;background:#4f46e5;color:#fff;font-weight:700;cursor:pointer}}
@media print{{body{{margin:0 auto}}.toolbar{{display:none}}h2{{break-after:avoid}}blockquote,li{{break-inside:avoid}}}}
</style></head><body>
<div class="toolbar"><button onclick="window.print()">Print / Save as PDF</button></div>
<p class="meta">ResearchLab Analysis · Snapshot v{html.escape(str(snapshot.get('version') or 'n/a'))} · {html.escape(str(snapshot.get('created_at') or 'Date unavailable'))} · {html.escape(str(snapshot.get('mode') or 'unknown'))}</p>
<h1>{html.escape(project['title'])}</h1>
<p class="meta">{html.escape(str(project.get('domain') or 'Domain not specified'))} · {html.escape(str(project.get('project_level') or 'Level not specified'))}</p>
<h2>Executive Summary</h2><p>{html.escape(report['executive_summary'])}</p>
<h2>Project Description</h2><p>{html.escape(project.get('description') or 'Not provided.')}</p>
<h2>Source Status</h2>{source_status_items}
<h2>Sources</h2>{source_items}
<h2>Evidence</h2>{evidence_items}
<h2>Claims</h2>{claim_items}
<h2>Methodology</h2><p>{html.escape(str(methodology.get('warning') or 'No methodology details recorded.'))}</p>
<p>{html.escape(str(methodology.get('name') or ''))} {html.escape(str(methodology.get('formula') or ''))}</p>
<h2>Confidence and Evaluation</h2>{score_items}
<h2>Dataset Information</h2><p>Status: {html.escape(str(dataset_state))}</p>{dataset_items}
<h2>Innovation Recommendations</h2>{recommendation_items}
<h2>Limitations</h2>{limitation_items}
<h2>Research Gaps</h2>{_html_list(report['research_gaps'], lambda item: '<strong>' + html.escape(str(item.get('title') or 'Research gap')) + '</strong> — ' + html.escape(str(item.get('description') or '')))}
<hr><p class="meta">{html.escape(report.get('notice') or 'Verify source claims against the cited originals.')}</p>
</body></html>"""


def _bibtex_escape(value):
    return _clean(value).replace('\\', r'\textbackslash{}').replace('{', r'\{').replace('}', r'\}').replace('&', r'\&').replace('%', r'\%').replace('#', r'\#').replace('_', r'\_')


def render_bibtex(report):
    entries = []
    for index, source in enumerate(report['sources'], start=1):
        authors = _authors_list(source.get('authors'))
        lead = authors[0] if authors else ''
        lead = lead if isinstance(lead, str) else lead.get('family', '')
        key_name = re.sub(r'[^A-Za-z0-9]+', '', lead.split()[-1] if lead else 'source') or 'source'
        year = str(source.get('year') or 'nd')
        title_key = re.sub(r'[^A-Za-z0-9]+', '', source.get('title', '').split()[0] if source.get('title') else 'work') or 'work'
        fields = [('title', source.get('title')), ('author', _format_authors(authors)),
                  ('year', source.get('year')), ('doi', source.get('doi')), ('url', source.get('url'))]
        rendered_fields = ',\n'.join(
            f'  {field} = {{{_bibtex_escape(value)}}}'
            for field, value in fields if value
        )
        entries.append(f'@article{{{key_name}{year}{title_key}{index},\n{rendered_fields}\n}}')
    return '\n\n'.join(entries) + ('\n' if entries else '')


def render_ris(report):
    records = []
    for source in report['sources']:
        lines = ['TY  - JOUR', f"TI  - {_clean(source.get('title')).replace(chr(10), ' ').replace(chr(13), ' ')}"]
        lines.extend(
            f'AU  - {_format_authors([author]).replace(chr(10), " ").replace(chr(13), " ")}'
            for author in _authors_list(source.get('authors'))
        )
        if source.get('year'):
            lines.append(f"PY  - {source['year']}")
        if source.get('doi'):
            lines.append(f"DO  - {_clean(source['doi'])}")
        if source.get('url'):
            lines.append(f"UR  - {_clean(source['url'])}")
        if source.get('abstract'):
            lines.append(f"AB  - {_clean(source['abstract']).replace(chr(10), ' ').replace(chr(13), ' ')}")
        lines.extend(['ER  -', ''])
        records.extend(lines)
    return '\n'.join(records)


def render_zotero(report):
    items = []
    for index, source in enumerate(report['sources'], start=1):
        authors = []
        for author in _authors_list(source.get('authors')):
            if isinstance(author, dict):
                authors.append({'family': _clean(author.get('family')), 'given': _clean(author.get('given'))})
            else:
                parts = _clean(author).split()
                authors.append({
                    'family': parts[-1] if parts else '',
                    'given': ' '.join(parts[:-1]),
                })
        item = {
            'id': index,
            'type': 'article-journal',
            'title': source.get('title'),
            'author': authors,
            'issued': {'date-parts': [[source['year']]]} if source.get('year') else None,
            'DOI': source.get('doi'),
            'URL': source.get('url'),
            'abstract': source.get('abstract'),
            'publisher': source.get('source_provider'),
        }
        items.append({key: value for key, value in item.items() if value is not None})
    return items


def render_pdf(report):
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_LEFT
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import inch
    from reportlab.platypus import (
        Paragraph,
        SimpleDocTemplate,
        Spacer,
    )
    from xml.sax.saxutils import escape
    import io

    buffer = io.BytesIO()
    document = SimpleDocTemplate(
        buffer,
        pagesize=letter,
        rightMargin=0.65 * inch,
        leftMargin=0.65 * inch,
        topMargin=0.65 * inch,
        bottomMargin=0.65 * inch,
        title=report['project']['title'],
        author='ResearchLab',
    )
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name='ReportTitle', parent=styles['Title'], alignment=TA_LEFT, textColor=colors.HexColor('#312e81')))
    styles.add(ParagraphStyle(name='ReportBody', parent=styles['BodyText'], leading=14, spaceAfter=6))
    story = [
        Paragraph(escape(report['project']['title']), styles['ReportTitle']),
        Paragraph(
            escape(f"Snapshot v{report['snapshot'].get('version') or 'n/a'} · {report['snapshot'].get('created_at') or 'Date unavailable'} · {report['snapshot'].get('mode') or 'unknown'}"),
            styles['Italic'],
        ),
        Spacer(1, 10),
    ]

    def section(title, content):
        story.append(Paragraph(escape(title), styles['Heading2']))
        if isinstance(content, str):
            story.append(Paragraph(escape(content) or 'Not recorded.', styles['ReportBody']))
        elif content:
            for value in content:
                story.append(Paragraph(escape(str(value)), styles['ReportBody']))
        else:
            story.append(Paragraph('None recorded.', styles['ReportBody']))

    section('Executive Summary', report['executive_summary'])
    section('Project Description', report['project'].get('description'))
    section('Source Status', [
        f"{name.replace('_', ' ').title()}: {value.get('status', 'unknown') if isinstance(value, dict) else value}"
        f"{' · ' + str(value.get('results')) + ' results' if isinstance(value, dict) and value.get('results') is not None else ''}"
        for name, value in report['snapshot'].get('source_status', {}).items()
    ])
    section('Sources', [
        f"{source['title']} ({source.get('year') or 'n.d.'}) · DOI: {source.get('doi') or 'unavailable'} · URL: {source.get('url') or 'unavailable'}"
        for source in report['sources']
    ])
    section('Evidence', [
        f"“{item['quoted_text']}” — {(item.get('source') or {}).get('title') or 'Unknown source'}; "
        f"{item.get('page_or_section') or 'location unavailable'}; "
        f"DOI: {(item.get('source') or {}).get('doi') or 'unavailable'}; "
        f"URL: {(item.get('source') or {}).get('url') or 'unavailable'}"
        for item in report['evidence']
    ])
    for key, heading in (('verified', 'Verified Claims'), ('rejected', 'Rejected Claims'), ('other', 'Other Claims')):
        section(heading, [
            f"{item['claim_text']} — {item.get('verification_status') or 'unverified'} · confidence {item.get('confidence', 'unavailable')}"
            for item in report['claims'][key]
        ])
    methodology = report['methodology']
    section('Methodology', ' · '.join(
        value for value in (methodology.get('warning'), methodology.get('name'), methodology.get('formula'))
        if value
    ) or 'Not recorded.')
    section('Confidence and Evaluation', [
        f"{metric.replace('_', ' ').title()}: {value if value is not None else 'Not scored'} · confidence {report['confidence']['scores'].get(metric, 'unavailable')}"
        for metric, value in report['evaluation']['scores'].items()
    ])
    section('Dataset Information', [
        f"Status: {report['datasets']['status'].get('status', 'unknown') if isinstance(report['datasets']['status'], dict) else report['datasets']['status']}",
        *[
            f"{item.get('title') or item.get('id') or 'Dataset'} · license: {item.get('license') or 'unknown'} · URL: {item.get('url') or 'unavailable'}"
            for item in report['datasets']['results']
        ],
    ])
    section('Innovation Recommendations', [
        f"{item.get('feature')}: {item.get('why') or item.get('explanation') or ''} · status {item.get('evidence_status') or 'unverified'} · confidence {item.get('confidence', 'unavailable')}"
        for item in report['innovation_recommendations'] if isinstance(item, dict)
    ])
    section('Limitations', [
        f"{item.get('theme') or item.get('title') or 'Limitation'}: {item.get('evidence') or item.get('description') or ''}"
        for item in report['limitations'] if isinstance(item, dict)
    ])
    section('Research Gaps', [
        f"{item.get('title') or 'Research gap'}: {item.get('description') or ''}"
        for item in report['research_gaps'] if isinstance(item, dict)
    ])
    section('Report Notice', report.get('notice') or 'Verify source claims against the cited originals.')

    document.build(story)
    return buffer.getvalue()
